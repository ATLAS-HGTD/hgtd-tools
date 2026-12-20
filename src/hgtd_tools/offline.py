"""Offline mode: answer every ProdDB request from a local fake database.

Switch it on with the environment variable ``HGTD_TOOLS_OFFLINE=1`` (every
script and the GUI), with ``hgtd-tools --offline`` (GUI), or with
``hgtd-tools offline run <script> [args...]`` (any script). While it is on,
``api.fetch_information`` / ``post_information`` / ``put_information`` /
``delete_information`` and the login / token / version calls never touch the
network: they are answered by :class:`OfflineProdDB`, which mimics the
response shapes of the real ProdDB REST API.

The fake database is a JSON file, by default ``offline_proddb.json`` in the
local folder (``~/.hgtd_tools/local_info``), or wherever
``HGTD_TOOLS_OFFLINE_DB`` points. It is created from :func:`build_demo_dataset`
on first use and every write is saved, so consecutive runs see each other's
changes (e.g. a shipment created by clever-ship can be received by
receive-shipment). ``hgtd-tools offline reset`` restores the demo data.
"""

from __future__ import annotations

import json
import os
import random
import sys
import threading
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from hgtd_tools import data

ENV_FLAG = "HGTD_TOOLS_OFFLINE"
ENV_DB = "HGTD_TOOLS_OFFLINE_DB"
DB_FILENAME = "offline_proddb.json"
TOKEN = "offline-token"
OFFLINE_USER = "offline-user"
SCHEMA_VERSION = 1

OK = "200, OK"
CREATED = "201, Created"

_TRUE = {"1", "true", "yes", "on"}
_forced = None  # set by enable()/disable(); None -> follow the environment
_backend = None
_backend_lock = threading.Lock()


# === switching ==================================================================


def is_enabled():
    """True if requests go to the fake database instead of the real ProdDB."""
    if _forced is not None:
        return _forced
    return os.environ.get(ENV_FLAG, "").strip().lower() in _TRUE


def enable(db_path=None):
    """Turn offline mode on for this process and for processes it starts."""
    global _forced, _backend
    _forced = True
    os.environ[ENV_FLAG] = "1"
    if db_path is not None:
        os.environ[ENV_DB] = str(Path(db_path).expanduser())
        _backend = None


def disable():
    """Turn offline mode off for this process and for processes it starts."""
    global _forced, _backend
    _forced = False
    os.environ.pop(ENV_FLAG, None)
    _backend = None


def db_path():
    """Where the fake database lives: $HGTD_TOOLS_OFFLINE_DB or the local folder."""
    explicit = os.environ.get(ENV_DB)
    if explicit:
        return Path(explicit).expanduser()
    from hgtd_tools import api  # late import: api imports this module

    return api.resolve_local_folder() / DB_FILENAME


def backend():
    """The fake database of this process, opened (and announced) on first use."""
    global _backend
    with _backend_lock:
        path = db_path()
        if _backend is None or _backend.path != path:
            _backend = OfflineProdDB(path)
            print(
                f"[OFFLINE] hgtd-tools is using the fake ProdDB in {path}; "
                "nothing is read from or written to the real ProdDB.",
                file=sys.stderr,
            )
        return _backend


def reset(path=None):
    """Replace the fake database with a fresh copy of the demo dataset."""
    path = Path(path) if path is not None else db_path()
    db = OfflineProdDB(path, create=False)
    db.replace_state(build_demo_dataset())
    return path


# === errors ======================================================================


def _http_error(status, endpoint, detail=""):
    """Raise like api.* does when the real server answers with an error status."""
    import requests

    reason = {400: "Bad Request", 404: "Not Found", 405: "Method Not Allowed"}.get(status, "")
    text = f"{status} Client Error: {reason} for url: offline://hgtddb{endpoint}"
    if detail:
        text += f" ({detail})"
    raise requests.exceptions.HTTPError("Http Error:", text)


def _now():
    return datetime.now().replace(microsecond=0).isoformat()


def _kop_name(kop_id):
    return next((k for k, v in data.KoPID_from_partKoPName.items() if str(v) == str(kop_id)), "?")


# === the fake database =============================================================


class OfflineProdDB:
    """A JSON-file-backed stand-in for the ProdDB REST API.

    Thread-safe (the GUI calls it from worker threads); re-reads the file when
    another process has written it since.
    """

    def __init__(self, path, create=True):
        self.path = Path(path)
        self._lock = threading.RLock()
        self._state = None
        self._mtime = None
        self._create = create

    # --- persistence ------------------------------------------------------------

    def _load(self):
        if not self.path.exists():
            if not self._create:
                self._state = None
                return
            self.replace_state(build_demo_dataset())
            return
        mtime = self.path.stat().st_mtime_ns
        if self._state is not None and mtime == self._mtime:
            return
        state = json.loads(self.path.read_text(encoding="utf-8"))
        if state.get("schema") != SCHEMA_VERSION:
            raise RuntimeError(
                f"{self.path} was written by another version of the offline mode; "
                "run `hgtd-tools offline reset` to recreate it"
            )
        self._state, self._mtime = state, mtime

    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._state, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)
        self._mtime = self.path.stat().st_mtime_ns

    def replace_state(self, state):
        """Replace the whole fake database by `state` and save it."""
        with self._lock:
            self._state = state
            self._save()

    @property
    def state(self):
        """The fake database as a dict (parts, relations, shipments, views), loaded from disk."""
        with self._lock:
            self._load()
            return self._state

    def _next_id(self, key):
        self._state["next_ids"][key] += 1
        return self._state["next_ids"][key]

    # --- records as the API returns them ---------------------------------------------

    def _part(self, part_id):
        part = self._state["parts"].get(str(part_id))
        if part is None:
            part = _slot_part(part_id)  # the 8376 slots are not stored, only used
        return part

    def _relation_row(self, rel):
        return {
            "record_id": rel["record_id"],
            "is_record_deleted": rel["is_record_deleted"],
            "position": rel["position"],
            "record_insertion_user": rel.get("record_insertion_user"),
            "record_insertion_time": rel.get("record_insertion_time"),
            "part": dict(self._part(rel["part"])),
            "part_parent": dict(self._part(rel["part_parent"])),
        }

    def _shipment(self, shipment, with_items=True):
        out = {k: v for k, v in shipment.items() if k != "shipmentitems"}
        out["from_location"] = self._location(shipment["from_location"])
        out["to_location"] = self._location(shipment["to_location"])
        out["company"] = self._company(shipment["company"])
        if with_items:
            out["shipmentitems"] = [dict(it) for it in shipment.get("shipmentitems", [])]
        return out

    def _location(self, location_id):
        return next(
            (
                dict(loc)
                for loc in self._state["locations"]
                if str(loc["location_id"]) == str(location_id)
            ),
            {"location_id": location_id, "location_name": "?"},
        )

    def _manufacturer(self, manufacturer_id):
        return next(
            (
                dict(m)
                for m in self._state["manufacturers"]
                if str(m["manufacturer_id"]) == str(manufacturer_id)
            ),
            {"manufacturer_id": manufacturer_id, "manufacturer_name": "?"},
        )

    def _company(self, company_id):
        return next(
            (dict(c) for c in self._state["companies"] if str(c["company_id"]) == str(company_id)),
            {"company_id": company_id, "name": "?"},
        )

    # --- GET ----------------------------------------------------------------------

    def get(self, endpoint):
        """Answer a GET request for an API endpoint, like ProdDB would.

        Args:
            endpoint: the path with query string, e.g. `"/parentslist/123"`.

        Returns:
            `(json, response_text)`, as `api.fetch_information` returns them.

        Raises:
            requests.HTTPError: for an endpoint the fake database does not know (404).
        """
        with self._lock:
            self._load()
            url = urlsplit(endpoint)
            path = [p for p in url.path.split("/") if p]
            query = {k: v[0] for k, v in parse_qs(url.query).items()}
            st = self._state
            head = path[0] if path else ""

            if head in ("childslist", "childrenlist", "parentslist") and len(path) == 2:
                side = "part_parent" if head != "parentslist" else "part"
                pid = int(path[1])
                rows = [self._relation_row(r) for r in st["relations"] if r[side] == pid]
                return rows, OK
            if head == "partstreelist" and len(path) == 1:
                return [self._relation_row(r) for r in st["relations"]], OK
            if head == "part" and len(path) == 2:
                part = self._part(int(path[1]))
                if part is None:
                    _http_error(404, endpoint)
                return dict(part), OK
            if head in ("partslistbykop", "partattributelistbykop") and len(path) == 2:
                kop = int(path[1])
                if kop == data.KoPID_from_partKoPName["Slot"]:
                    return _slot_rows(attributes=head == "partattributelistbykop"), OK
                rows = [
                    dict(p)
                    for p in st["parts"].values()
                    if str(p["kind_of_part"]["kind_of_part_id"]) == str(kop)
                ]
                return rows, OK
            if head == "partattrlist" and len(path) == 2:
                return list(st["part_attributes"].get(path[1], [])), OK
            if head == "locations":
                return [dict(x) for x in st["locations"]], OK
            if head == "manufacturers":
                return [dict(x) for x in st["manufacturers"]], OK
            if head == "shipmentcomany":  # sic, the real route is misspelled
                return [dict(x) for x in st["companies"]], OK
            if head == "shipment" and len(path) == 1:
                with_items = query.get("include_children", "true").lower() != "false"
                return [self._shipment(s, with_items) for s in st["shipments"]], OK
            if head == "shipment" and len(path) == 2:
                s = next((s for s in st["shipments"] if str(s["shipment_id"]) == path[1]), None)
                if s is None:
                    _http_error(404, endpoint)
                return self._shipment(s), OK
            if head == "sensorvbdv2view":
                wafer = query.get("serial_number")
                return [dict(r) for r in st["sensor_vbd"] if r["WAFER_SERIAL_NUMBER"] == wafer], OK
            if head == "sensorivview":
                rows = [
                    r for r in st["sensor_iv"] if r["SERIAL_NUMBER"] == query.get("serial_number")
                ]
                if "run_type" in query:
                    rows = [r for r in rows if r["RUN_TYPE"] == query["run_type"]]
                return [dict(r) for r in rows], OK
            if head == "hybridivview":
                return [dict(r) for r in st["hybrid_iv"]], OK
            if head == "moduleivview":
                return [dict(r) for r in st["module_iv"]], OK
            if head == "module_threshold_run_type":
                sn = query.get("serial_number")
                return [dict(r) for r in st["module_run_types"] if r["serial_number"] == sn], OK
            _http_error(404, endpoint, "not available in offline mode")

    # --- POST / PUT / DELETE ---------------------------------------------------------

    def post(self, endpoint, payload, files=None):
        """Answer a POST request (new relation, part, shipment, ...) and save the database.

        Returns:
            `(json, "201, Created")`.
        """
        with self._lock:
            self._load()
            path = [p for p in urlsplit(endpoint).path.split("/") if p]
            head = path[0] if path else ""
            payload = dict(payload or {})
            if head == "partstreelist":
                self._post_relation(endpoint, payload)
            elif head == "partslist":
                self._post_part(endpoint, payload)
            elif head == "shipment" and len(path) == 1:
                self._post_shipment(endpoint, payload)
            elif head == "shipmentcomany":
                cid = self._next_id("company")
                self._state["companies"].append({"company_id": cid, **payload})
            elif head == "flex_tail_measurements_new":
                self._state["flex_tail_measurements"].append(
                    {
                        **{k: str(v) for k, v in payload.items()},
                        "files": sorted((files or {}).keys()),
                        "record_insertion_time": _now(),
                    }
                )
            else:
                _http_error(405, endpoint, "POST not available in offline mode")
            self._save()
            return CREATED

    def _post_relation(self, endpoint, payload):
        try:
            child, parent = int(payload["part"]), int(payload["part_parent"])
        except (KeyError, TypeError, ValueError):
            _http_error(400, endpoint, "part and part_parent must be part_ids")
        for pid in (child, parent):
            part = self._part(pid)
            if part is None:
                _http_error(400, endpoint, f"no part with part_id {pid}")
            self._state["parts"].setdefault(str(pid), part)  # a slot becomes stored once used
        self._state["relations"].append(
            {
                "record_id": self._next_id("record"),
                "part": child,
                "part_parent": parent,
                "position": str(payload.get("position") or ""),
                "is_record_deleted": str(payload.get("is_record_deleted") or "F"),
                "record_insertion_user": payload.get("record_insertion_user"),
                "record_insertion_time": _now(),
            }
        )

    def _post_part(self, endpoint, payload):
        sn = str(payload.get("serial_number") or "")
        kop = payload.get("kind_of_part")
        if not sn or kop in (None, ""):
            _http_error(400, endpoint, "serial_number and kind_of_part are required")
        clash = any(
            p["serial_number"] == sn and str(p["kind_of_part"]["kind_of_part_id"]) == str(kop)
            for p in self._state["parts"].values()
        )
        if clash:
            _http_error(400, endpoint, f"serial number {sn} already exists")
        pid = self._next_id("part")
        self._state["parts"][str(pid)] = {
            "part_id": pid,
            "serial_number": sn,
            "barcode": payload.get("barcode", ""),
            "name_label": payload.get("name_label", ""),
            "version": payload.get("version", ""),
            "comment_description": payload.get("comment_description", ""),
            "batch_number": payload.get("batch_number"),
            "is_record_deleted": payload.get("is_record_deleted", "F"),
            "kind_of_part": {"kind_of_part_id": int(kop), "kind_of_part_name": _kop_name(kop)},
            "location": self._location(payload.get("location")),
            "manufacturer": self._manufacturer(payload.get("manufacturer")),
            "record_insertion_user": payload.get("record_insertion_user"),
            "record_insertion_time": _now(),
        }

    def _post_shipment(self, endpoint, payload):
        for key in ("from_location", "to_location", "company", "tracking_number"):
            if payload.get(key) in (None, ""):
                _http_error(400, endpoint, f"{key} is required")
        items = []
        for it in payload.pop("shipmentitems", []) or []:
            if self._part(int(it["part_id"])) is None:
                _http_error(400, endpoint, f"no part with part_id {it['part_id']}")
            items.append(
                {
                    "shipmentitem_id": self._next_id("shipmentitem"),
                    "part_id": int(it["part_id"]),
                    "serial_number": it.get("serial_number"),
                    "comment": it["comment"],  # the real view also requires the key
                }
            )
        self._state["shipments"].append(
            {
                **payload,
                "shipment_id": self._next_id("shipment"),
                "reception_date": payload.get("reception_date"),
                "is_record_deleted": payload.get("is_record_deleted", "F"),
                "record_insertion_time": _now(),
                "shipmentitems": items,
            }
        )

    def put(self, endpoint, payload, files=None):
        """Answer a PUT request (update a part or shipment) and save the database."""
        with self._lock:
            self._load()
            path = [p for p in urlsplit(endpoint).path.split("/") if p]
            head = path[0] if path else ""
            payload = dict(payload or {})
            if head == "part" and len(path) == 2:
                part = self._state["parts"].get(path[1])
                if part is None:
                    _http_error(404, endpoint)
                self._put_part(part, payload)
            elif head == "shipment" and len(path) == 2:
                s = next(
                    (s for s in self._state["shipments"] if str(s["shipment_id"]) == path[1]), None
                )
                if s is None:
                    _http_error(404, endpoint)
                self._put_shipment(s, payload)
            else:
                _http_error(405, endpoint, "PUT not available in offline mode")
            self._save()
            return OK

    def _put_part(self, part, payload):
        for key in ("location", "manufacturer", "kind_of_part"):
            if payload.get(key) in (None, ""):
                # the real view resolves these unconditionally and fails with a 500
                _http_error(400, f"/part/{part['part_id']}/", f"{key} is required")
        part["location"] = self._location(payload.pop("location"))
        part["manufacturer"] = self._manufacturer(payload.pop("manufacturer"))
        kop = payload.pop("kind_of_part")
        part["kind_of_part"] = {"kind_of_part_id": int(kop), "kind_of_part_name": _kop_name(kop)}
        part.update(payload)
        part["record_lastupdate_time"] = _now()

    def _put_shipment(self, shipment, payload):
        was_received = shipment.get("status") == "Received"
        shipment.update(payload)
        shipment["record_lastupdate_time"] = _now()
        if shipment.get("status") == "Received" and not was_received:
            # like the real server: receiving moves every item to the destination
            destination = self._location(shipment["to_location"])
            for it in shipment.get("shipmentitems", []):
                part = self._state["parts"].get(str(it["part_id"]))
                if part is not None:
                    part["location"] = dict(destination)

    def delete(self, endpoint):
        """Answer a DELETE request. Only relations can be deleted; they are marked as deleted
        (`is_record_deleted = "T"`), like in ProdDB.
        """
        with self._lock:
            self._load()
            path = [p for p in urlsplit(endpoint).path.split("/") if p]
            if len(path) == 2 and path[0] == "partstreedelete":
                rel = next(
                    (r for r in self._state["relations"] if str(r["record_id"]) == path[1]), None
                )
                if rel is None:
                    _http_error(404, endpoint)
                rel["is_record_deleted"] = "T"
                rel["record_lastupdate_time"] = _now()
            else:
                _http_error(405, endpoint, "DELETE not available in offline mode")
            self._save()
            return OK

    # --- overview -------------------------------------------------------------------------

    def summary(self):
        """What the fake database holds, as shown by `hgtd-tools offline status`.

        Returns:
            `{"parts": {kind: count}, "relations": n_not_deleted, "shipments": n}`.
        """
        st = self.state
        by_kind = {}
        for p in st["parts"].values():
            name = p["kind_of_part"].get("kind_of_part_name") or _kop_name(
                p["kind_of_part"]["kind_of_part_id"]
            )
            by_kind[name] = by_kind.get(name, 0) + 1
        return {
            "parts": dict(sorted(by_kind.items())),
            "relations": sum(1 for r in st["relations"] if r["is_record_deleted"] == "F"),
            "shipments": len(st["shipments"]),
        }


# === the slot table (served from the package assets, like the GUI does) ==============

_slot_cache = {}


def _slot_assets():
    if not _slot_cache:
        from hgtd_tools.asset_helpers import load_json_from_assets

        slots = load_json_from_assets("Slot_fullJuly2026_withPreliminaryNTC_unambiguous.json")
        _slot_cache["by_id"] = {int(s["Part ID"]): s["Serial #"] for s in slots}
        _slot_cache["table"] = load_json_from_assets(
            "Slot_Table_fullJuly2026_withPreliminaryNTC_unambiguous.json"
        )
    return _slot_cache


def _slot_part(part_id):
    sn = _slot_assets()["by_id"].get(int(part_id))
    if sn is None:
        return None
    return {
        "part_id": int(part_id),
        "serial_number": sn,
        "barcode": "",
        "name_label": "",
        "version": "",
        "comment_description": "",
        "is_record_deleted": "F",
        "kind_of_part": {
            "kind_of_part_id": data.KoPID_from_partKoPName["Slot"],
            "kind_of_part_name": "Slot",
        },
        "location": {"location_id": 900, "location_name": "CERN-ATLAS (somewhere)"},
        "manufacturer": {"manufacturer_id": 0, "manufacturer_name": "ProdDB-Virtual Manufacturer"},
    }


def _slot_rows(attributes):
    assets = _slot_assets()
    if attributes:
        return [dict(row) for row in assets["table"]]
    return [_slot_part(pid) for pid in assets["by_id"]]


# === demo dataset ====================================================================

LOCATION_NAMES = {
    "ifae": "IFAE Barcelona",
    "ihep": "IHEP Beijing",
    "ijclab": "IJCLab Orsay",
    "lpnhe": "LPNHE Paris",
    "mainz": "JGU Mainz",
    "mascir": "MAScIR Rabat",
    "ustc": "USTC Hefei",
    "cern-cleanroom": "CERN clean room",
    "cern": "CERN-ATLAS (somewhere)",
    "jsi": "JSI Ljubljana",
    "test": "HGTD Database test",
}


class _Builder:
    def __init__(self):
        self.state = {
            "schema": SCHEMA_VERSION,
            "description": "hgtd-tools offline demo dataset (not real production data)",
            "created": _now(),
            "next_ids": {
                "part": 900000,
                "record": 5000000,
                "shipment": 0,
                "shipmentitem": 0,
                "company": max(data.SHIPMENT_COMPANIES) + 1000,
            },
            "parts": {},
            "relations": [],
            "locations": [
                {
                    "location_id": loc_id,
                    "location_name": LOCATION_NAMES.get(short, short),
                    "is_record_deleted": "F",
                }
                for short, loc_id in data.relevant_location_IDs_by_shortname.items()
            ],
            "manufacturers": [
                {"manufacturer_id": man_id, "manufacturer_name": short, "is_record_deleted": "F"}
                for short, man_id in data.relevant_manufacturer_IDs_by_shortname.items()
            ],
            "companies": [
                {"company_id": cid, "name": name, "is_record_deleted": "F"}
                for cid, name in data.SHIPMENT_COMPANIES.items()
            ],
            "shipments": [],
            "sensor_vbd": [],
            "sensor_iv": [],
            "hybrid_iv": [],
            "module_iv": [],
            "module_run_types": [],
            "part_attributes": {},
            "flex_tail_measurements": [],
        }
        self.db = OfflineProdDB(Path("unused"), create=False)
        self.db._state = self.state
        self.n_sensor = 0
        self.serials = {}

    def part(self, kind, sn, site="cern", manufacturer=None, comment="", part_id=None, label=""):
        pid = part_id if part_id is not None else self.db._next_id("part")
        loc_id = data.relevant_location_IDs_by_shortname[site]
        man_id = data.relevant_manufacturer_IDs_by_shortname.get(manufacturer or site, 0)
        self.state["parts"][str(pid)] = {
            "part_id": pid,
            "serial_number": sn,
            "barcode": "",
            "name_label": label or f"{kind} {sn}",
            "version": "",
            "comment_description": comment,
            "is_record_deleted": "F",
            "kind_of_part": {
                "kind_of_part_id": data.KoPID_from_partKoPName[kind],
                "kind_of_part_name": kind,
            },
            "location": self.db._location(loc_id),
            "manufacturer": self.db._manufacturer(man_id),
            "record_insertion_user": "demo",
            "record_insertion_time": "2026-10-01T09:00:00",
        }
        self.serials.setdefault(kind, set()).add(sn)
        return pid

    def relate(self, child, parent, position=""):
        self.db._post_relation(
            "/partstreelist", {"part": child, "part_parent": parent, "position": position}
        )
        self.state["relations"][-1]["record_insertion_user"] = "demo"

    def sensor_on_hybrid(self, hy, site, design="IHEP", vbd=None, iv_vbd=None, wafer=True, sn=None):
        """Sensor child of a hybrid, its wafer, and a stored VBD or raw IV curves."""
        self.n_sensor += 1
        n = self.n_sensor
        manu = {"IHEP": ("2", "0"), "USTC": ("4", "1")}.get(design, ("9", "9"))
        sensor_sn = sn or f"20WS{manu[0]}001{n:04d}01"
        wafer_sn = f"20WS0{manu[1]}0100{n:04d}"
        maker = {"IHEP": "IHEP-IME", "USTC": "USTC-IME"}.get(design, site)
        s = self.part("Sensor", sensor_sn, site, maker)
        self.relate(s, hy)
        if wafer:
            w = self.part("Wafer", wafer_sn, site, maker)
            self.relate(s, w, sensor_sn[-2:])
        if vbd is not None:
            self.state["sensor_vbd"].append(
                {
                    "SERIAL_NUMBER": sensor_sn,
                    "WAFER_SERIAL_NUMBER": wafer_sn,
                    "VBD_AVERAGE": vbd,
                    "RUN_END_TIMESTAMP": "2026-09-15T12:00:00",
                }
            )
        if iv_vbd is not None:
            # 5 V steps; reaches the 500 nA threshold exactly at iv_vbd (a multiple of 5)
            iv = _iv_curve(iv_vbd, threshold=5e-7, floor=1e-10, compliance=1e-5, key=sensor_sn)
            for pad in (1, 2, 3):
                self.state["sensor_iv"].append(
                    {
                        "SERIAL_NUMBER": sensor_sn,
                        "RUN_TYPE": "15x15",
                        "RUN_NUMBER": 1,
                        "PAD_LOCATION": pad,
                        "GUARD_RING": "",
                        "IV_GUARD_RING": "",
                        "RUN_END_TIMESTAMP": "2026-09-15T12:00:00",
                        "IV_PAD": json.dumps(iv),
                    }
                )
        return s

    def asics(self, hy, site, count=2):
        for chip in range(count):
            n = len(self.serials.get("ASIC", ()))
            a = self.part("ASIC", f"20WASHP0{n // 100 + 1:03d}{n % 100 + 1:03d}", site, "ihep")
            self.relate(a, hy, str(chip + 1))

    def hybrid(self, site, n, design="IHEP", vbd=None, iv_vbd=None, **sensor):
        sn = f"20WHNNIP01{n:04d}"
        maker = "ifae" if n % 2 else "ihep"
        hy = self.part("Hybrid", sn, site, maker, comment=f"waiting at {site}")
        if sensor.pop("with_sensor", True):
            self.sensor_on_hybrid(hy, site, design, vbd, iv_vbd, **sensor)
        hy_vbd = vbd if vbd is not None else iv_vbd
        if hy_vbd is not None:
            self.state["hybrid_iv"].append(_view_row(sn, len(self.state["hybrid_iv"]) + 1, hy_vbd))
        return hy

    def module(self, site, n, complete=True):
        prefix = f"20WMO{data.MO_site_id[site]}P1"
        mo = self.part("Module", f"{prefix}{n:06d}", site, comment=f"demo module {n} at {site}")
        mf = self.part(
            "Module Flex",
            f"20WMFHP1J{len(self.serials.get('Module Flex', ())) + 1:05d}",
            site,
            "ihep",
        )
        self.relate(mf, mo)
        if complete:
            rng = random.Random(f"{site}-{n}")
            vbds = [round(rng.uniform(155, 195), 1) for _ in ("HV", "LV")]
            for side, vbd in zip(("HV", "LV"), vbds):
                hy = self.hybrid(site, self._next_hybrid(), vbd=vbd)
                self.state["parts"][str(hy)]["comment_description"] = f"{side} side of module {n}"
                self.relate(hy, mo, side)
                self.asics(hy, site)
            # a module breaks down with its weaker hybrid, and leaks about twice as much
            self.state["module_iv"].append(
                _view_row(
                    f"{prefix}{n:06d}",
                    len(self.state["module_iv"]) + 1,
                    min(vbds),
                    leakage=2e-8,
                    compliance=2e-4,
                )
            )
            self.state["module_run_types"].append(
                {"serial_number": f"{prefix}{n:06d}", "run_type": "threshold_scan"}
            )
        return mo

    def _next_hybrid(self):
        return len(self.serials.get("Hybrid", ())) + 1


def _iv_curve(vbd, threshold, floor, compliance, key="", step=5):
    """A plausible IV curve, as strings like the ProdDB views store them.

    Below the breakdown, a leakage current of about `floor` that grows slowly with the
    voltage and differs a little from part to part (seeded by `key`). From the breakdown
    voltage `vbd` on, the current rises tenfold every 5 V, until the power supply's
    `compliance` limit. The curve reaches `threshold` at `vbd`: on the voltage grid
    exactly when `vbd` is a multiple of `step`, otherwise between two grid points.
    """
    spread = random.Random(f"iv-{key}").uniform(0.7, 1.4)
    voltages = list(range(0, 251, step))
    currents = []
    for v in voltages:
        leakage = floor * spread * (1 + v / 250)
        current = leakage if v < vbd else max(leakage, threshold * 10 ** ((v - vbd) / 5))
        currents.append(min(current, compliance))
    return {"I": [repr(i) for i in currents], "V": [str(v) for v in voltages]}


def _view_row(sn, sr_no, vbd, leakage=1e-8, compliance=1e-4):
    """A /hybridivview or /moduleivview row; 100x the sensor threshold, as for hybrids."""
    return {
        "SERIAL_NUMBER": sn,
        "SR_NO": sr_no,
        "RUN_END_TIMESTAMP": "2026-09-20T15:00:00",
        "IV": json.dumps(
            _iv_curve(vbd, threshold=5e-5, floor=leakage, compliance=compliance, key=sn, step=2)
        ),
    }


def build_demo_dataset():
    """A small but complete HGTD production snapshot to try every tool on.

    * every module assembly site: ~10 Hybrids waiting for pairing (Sensor,
      Wafer, VBD), free Module Flexes, assembled Modules with ASICs, an
      incomplete Module; Mainz also has the cases hybridmatch must report
      (no sensor, no wafer, no VBD, VBD < 150 V, unknown design, IV-only VBD)
    * CERN: the Detector, a BO05 Detector Unit at V2L2Q1 loaded with Modules
      wired to their Slots, its PEB, free Flex Tails of the matching lengths,
      free DUs and PEBs to place
    * shipments: one in transit IHEP -> Mainz, one created Mainz -> CERN, one
      received
    """
    b = _Builder()
    rng = random.Random(20261219)

    for site in data.MA_sites_to_monitor:
        for i in range(10):
            design = "IHEP" if i % 3 else "USTC"
            if i == 9:
                b.hybrid(site, b._next_hybrid(), design, iv_vbd=rng.choice([165, 175, 185]))
            else:
                b.hybrid(site, b._next_hybrid(), design, vbd=round(rng.uniform(150, 199), 1))
        for _ in range(4):
            n = len(b.serials.get("Module Flex", ())) + 1
            b.part("Module Flex", f"20WMFHP1J{n:05d}", site, "ihep")
        for n in range(1, 4):
            b.module(site, n)
        b.module(site, 4, complete=False)

    # Mainz: everything hybridmatch has to explain instead of pairing
    b.hybrid("mainz", b._next_hybrid(), vbd=140.0)
    b.hybrid("mainz", b._next_hybrid(), with_sensor=False)
    b.hybrid("mainz", b._next_hybrid(), vbd=165.0, wafer=False)
    b.hybrid("mainz", b._next_hybrid())  # neither VBD nor IV
    b.hybrid("mainz", b._next_hybrid(), design="unknown", vbd=166.0, sn="20WS9001009901")

    # CERN: detector assembly
    det = b.part(
        "Detector",
        "HGTD-DETECTOR",
        "cern",
        part_id=data.partID_parent_Detector,
        label="HGTD detector",
    )
    du = b.part("Detector Unit", "20WDUMM1BO0501", "cern", "mainz")
    b.relate(du, det, "V2L2Q1")
    peb = b.part("PEB", "20WPEHM1G3B001", "cern", "ihep")
    b.relate(peb, det, "V2L2Q1")
    slot_ids = {sn: pid for pid, sn in _slot_assets()["by_id"].items()}
    table = [
        s
        for s in _slot_assets()["table"]
        if (s["Vessel"], s["Layer"], s["Quadrant"], s["SU_type"]) == ("2", 2, 1, "BO05")
    ]
    for k, s in enumerate(table, start=1):
        mo = b.module("mainz", 100 + k)
        b.state["parts"][str(mo)]["location"] = b.db._location(900)
        b.relate(mo, du, f"R{s['SU_Row']}M{s['SU_Module']}")
        b.relate(mo, slot_ids[s["part_serial_number"]])
        for vendor in "CG":
            b.part(
                "Flex Tail",
                f"20WFT{vendor}M1F{s['FT_length_category']:02d}{k:03d}",
                "cern",
                f"FT_{vendor}",
            )
    for vendor, cat in (("S", 1), ("M", 62), ("C", 30)):
        b.part("Flex Tail", f"20WFT{vendor}M1F{cat:02d}900", "cern", f"FT_{vendor}")
    b.part("Flex Tail", "20WFTCP1F38001", "cern", "FT_C")  # pre-production: Module 0 only
    # fresh from production, waiting for their QC measurements at the FT test sites
    for site, vendor in (("mainz", "G"), ("mascir", "M")):
        for k, cat in enumerate((12, 27, 44), start=1):
            b.part("Flex Tail", f"20WFT{vendor}M1F{cat:02d}{800 + k:03d}", site, f"FT_{vendor}")
    for du_type in ("BI01", "BO05", "FI01", "FM03"):
        b.part("Detector Unit", f"20WDUMM1{du_type}02", "cern", "mainz")
    for peb_type in ("1F", "1B", "2F", "3F"):
        b.part("PEB", f"20WPEHM1G{peb_type}002", "cern", "ihep")

    # shipments
    in_transit = [b.hybrid("ihep", b._next_hybrid(), vbd=v) for v in (158.0, 161.5, 177.0, 183.5)]
    mainz_module = b.module("mainz", 50)
    b.db._post_shipment(
        "/shipment",
        {
            "from_location": "1401",
            "to_location": "1481",
            "company": "1",
            "tracking_number": "DEMO-DHL-0001",
            "status": "Shipped",
            "shipment_date": "2026-12-10",
            "record_insertion_user": "demo",
            "shipmentitems": [
                {
                    "part_id": pid,
                    "serial_number": b.state["parts"][str(pid)]["serial_number"],
                    "comment": "",
                }
                for pid in in_transit
            ],
        },
    )
    b.db._post_shipment(
        "/shipment",
        {
            "from_location": "1481",
            "to_location": "900",
            "company": "1013",
            "tracking_number": "DEMO-CAR-0002",
            "status": "Created",
            "shipment_date": "2026-12-18",
            "record_insertion_user": "demo",
            "shipmentitems": [
                {
                    "part_id": mainz_module,
                    "serial_number": b.state["parts"][str(mainz_module)]["serial_number"],
                    "comment": "demo module 50",
                }
            ],
        },
    )
    b.db._post_shipment(
        "/shipment",
        {
            "from_location": "1441",
            "to_location": "1401",
            "company": "2",
            "tracking_number": "DEMO-UPS-0003",
            "status": "Received",
            "shipment_date": "2026-11-02",
            "reception_date": "2026-11-09",
            "record_insertion_user": "demo",
            "shipmentitems": [],
        },
    )
    return b.state
