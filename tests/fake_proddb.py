"""In-memory stand-in for the ProdDB REST API, for tests.

`FakeProdDB.install(monkeypatch)` replaces the util/api functions the GUI
logic uses, so tests run offline and can inspect what would be written.

Besides the parts tree, the fake also answers the read-only endpoints the
scripts go through `api.fetch_information` for (part details, locations,
shipment companies, shipments, sensor VBD / IV views), so the real util
helpers on top of them (get_info_of_part_id, get_recursive_children,
get_vbd_for_sensor_via_wafer, get_vbd_for_sensor_via_iv, create_shipment, ...)
run unchanged. Every endpoint that was read is logged in `fetches`; an endpoint
the fake does not know fails the test instead of silently returning nothing.
"""

from __future__ import annotations

import itertools
import json
from urllib.parse import parse_qs, urlsplit

from hgtd_tools import api, data, util

OK = "200, OK"
CREATED = "201, Created"


class FakeProdDB:
    def __init__(self):
        self.parts = {}
        self.relations = []
        self.posts = []  # payloads posted to /partstreelist
        self.deleted = []  # record ids deleted
        self.fail_on_post = None  # callable(payload) -> bool
        self._ids = itertools.count(1)
        self._records = itertools.count(1000)
        # read-only tables behind api.fetch_information
        self.fetches = []  # endpoints read via api.fetch_information
        self.locations = [
            {"location_id": loc_id, "location_name": name.upper(), "is_record_deleted": "F"}
            for name, loc_id in data.relevant_location_IDs_by_shortname.items()
        ]
        self.companies = [
            {"company_id": cid, "name": name, "is_record_deleted": "F"}
            for cid, name in data.SHIPMENT_COMPANIES.items()
        ]
        self.companies_down = False  # make /shipmentcomany fail
        self.shipments = []
        self._shipment_ids = itertools.count(500)
        self.vbd_rows = {}  # wafer SN -> rows of /sensorvbdv2view
        self.iv_rows = {}  # sensor SN -> rows of /sensorivview

    # --- building data ---------------------------------------------------

    def add_part(
        self,
        kind,
        sn,
        location="Mainz",
        manufacturer="JGU",
        part_id=None,
        location_id=1,
        comment=None,
    ):
        part_id = part_id if part_id is not None else next(self._ids)
        self.parts[part_id] = {
            "part_id": part_id,
            "serial_number": sn,
            "is_record_deleted": "F",
            "kind_of_part": {"kind_of_part_id": data.KoPID_from_partKoPName[kind]},
            "location": {"location_name": location, "location_id": location_id},
            "manufacturer": {"manufacturer_name": manufacturer, "manufacturer_id": 1},
        }
        if comment is not None:
            self.parts[part_id]["comment_description"] = comment
        return part_id

    def add_vbd(self, sensor_sn, wafer_sn, vbd, timestamp="2026-01-01T00:00:00", **extra):
        """A /sensorvbdv2view row: the VBD stored for a sensor, looked up via its wafer."""
        self.vbd_rows.setdefault(wafer_sn, []).append(
            {
                "SERIAL_NUMBER": sensor_sn,
                "VBD_AVERAGE": vbd,
                "RUN_END_TIMESTAMP": timestamp,
                **extra,
            }
        )

    def add_sensor_ivs(self, sensor_sn, vbd, pads=(1, 2, 3), run_type="15x15"):
        """/sensorivview rows: one IV curve per pad that breaks down at `vbd` volts.

        1 V steps; the current is 100 pA below `vbd`, reaches exactly the 500 nA
        threshold of get_vbd_for_sensor_via_iv at `vbd` (an integer) and rises
        tenfold per volt above, so the IV fallback recovers `vbd` exactly.
        """
        voltages = list(range(0, 251))
        currents = [1e-10 if v < vbd else 5e-7 * 10 ** (v - vbd) for v in voltages]
        iv_pad = json.dumps({"I": [repr(i) for i in currents], "V": [str(v) for v in voltages]})
        for pad in pads:
            self.iv_rows.setdefault(sensor_sn, []).append(
                {
                    "RUN_TYPE": run_type,
                    "PAD_LOCATION": pad,
                    "GUARD_RING": "",
                    "IV_GUARD_RING": "",
                    "RUN_END_TIMESTAMP": "2026-01-01T00:00:00",
                    "RUN_NUMBER": 1,
                    "IV_PAD": iv_pad,
                }
            )

    def relate(self, child_id, parent_id, position=""):
        rel = {
            "record_id": next(self._records),
            "is_record_deleted": "F",
            "position": position,
            "part": self.parts[child_id],
            "part_parent": self.parts[parent_id],
        }
        self.relations.append(rel)
        return rel["record_id"]

    # --- queries -----------------------------------------------------------

    def _kind_ok(self, part, of_kind):
        return of_kind == "all" or str(part["kind_of_part"]["kind_of_part_id"]) == str(
            data.KoPID_from_partKoPName[of_kind]
        )

    def parents_of(self, part_id, of_kind="all"):
        return [
            r
            for r in self.relations
            if r["part"]["part_id"] == part_id and self._kind_ok(r["part_parent"], of_kind)
        ]

    def children_of(self, part_id, of_kind="all"):
        return [
            r
            for r in self.relations
            if r["part_parent"]["part_id"] == part_id and self._kind_ok(r["part"], of_kind)
        ]

    # --- fake util / api ---------------------------------------------------

    def get_parents(self, part_id, onlyNonDeleted=True, ofKind="all"):
        return self.parents_of(part_id, ofKind), OK

    def get_children(self, part_id, onlyNonDeleted=True, ofKind="all"):
        return self.children_of(part_id, ofKind), OK

    def get_relevant_parts(
        self, kind, onlyNonDeleted=True, getFullAttributes=False, useLocal=False
    ):
        if kind == "Slot":
            return self._real_get_relevant_parts(kind, getFullAttributes=True, useLocal=True)
        return [p for p in self.parts.values() if self._kind_ok(p, kind)], OK

    def delete_parents(self, part_id, onlyNonDeleted=True, ofKind="all", dryrun=False):
        for r in self.parents_of(part_id, ofKind):
            self.delete_information(f"/partstreedelete/{r['record_id']}/")
        return OK

    def fetch_information(self, endpoint, authorized=True, debug=False, existing_token=None):
        self.fetches.append(endpoint)
        url = urlsplit(endpoint)
        path, query = url.path.strip("/").split("/"), parse_qs(url.query)
        if path[0] == "part" and len(path) == 2:
            part = self.parts.get(int(path[1]))
            if part is None:
                raise api.requests.exceptions.HTTPError("Http Error: 404 Not Found")
            return dict(part), OK
        if path == ["locations"]:
            return [dict(loc) for loc in self.locations], OK
        if path == ["shipmentcomany"]:  # sic, the real route is misspelled
            if self.companies_down:
                raise api.requests.exceptions.ConnectionError("shipment companies unavailable")
            return [dict(c) for c in self.companies], OK
        if path == ["shipment"]:
            return [dict(s) for s in self.shipments], OK
        if path == ["sensorvbdv2view"]:
            return list(self.vbd_rows.get(query["serial_number"][0], [])), OK
        if path == ["sensorivview"]:
            rows = self.iv_rows.get(query["serial_number"][0], [])
            if "run_type" in query:
                rows = [r for r in rows if r["RUN_TYPE"] == query["run_type"][0]]
            return list(rows), OK
        raise AssertionError(f"FakeProdDB has no fake for GET {endpoint}")

    def post_information(self, endpoint, payload, **kwargs):
        if endpoint == "/shipment":
            shipment = dict(payload, shipment_id=next(self._shipment_ids))
            self.shipments.append(shipment)
            return CREATED
        assert endpoint == "/partstreelist"
        if self.fail_on_post and self.fail_on_post(payload):
            raise api.requests.exceptions.HTTPError("Http Error: 500 Server Error")
        self.posts.append(payload)
        self.relate(payload["part"], payload["part_parent"], payload["position"])
        return CREATED

    def delete_information(self, endpoint, **kwargs):
        record_id = int(endpoint.strip("/").split("/")[-1])
        self.deleted.append(record_id)
        self.relations = [r for r in self.relations if r["record_id"] != record_id]
        return OK

    def install(self, monkeypatch):
        self._real_get_relevant_parts = util.get_relevant_parts
        monkeypatch.setattr(util, "get_parents", self.get_parents)
        monkeypatch.setattr(util, "get_children", self.get_children)
        monkeypatch.setattr(util, "get_relevant_parts", self.get_relevant_parts)
        monkeypatch.setattr(util, "delete_parents", self.delete_parents)
        monkeypatch.setattr(util, "get_manufacturers", lambda: ([{"manufacturer_name": "JGU"}], OK))
        monkeypatch.setattr(util, "get_locations", lambda: self.fetch_information("/locations"))
        monkeypatch.setattr(api, "fetch_information", self.fetch_information)
        monkeypatch.setattr(api, "post_information", self.post_information)
        monkeypatch.setattr(api, "delete_information", self.delete_information)
        monkeypatch.setattr(api, "get_version", lambda: ("0.0.0", OK))
        monkeypatch.setattr(api, "get_user", lambda u, p, t: (u, OK))
        return self
