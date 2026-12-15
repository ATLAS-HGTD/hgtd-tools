"""In-memory stand-in for the ProdDB REST API, for tests.

`FakeProdDB.install(monkeypatch)` replaces the util/api functions the GUI
logic uses, so tests run offline and can inspect what would be written.
"""

from __future__ import annotations

import itertools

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

    # --- building data ---------------------------------------------------

    def add_part(self, kind, sn, location="Mainz", manufacturer="JGU", part_id=None):
        part_id = part_id if part_id is not None else next(self._ids)
        self.parts[part_id] = {
            "part_id": part_id,
            "serial_number": sn,
            "is_record_deleted": "F",
            "kind_of_part": {"kind_of_part_id": data.KoPID_from_partKoPName[kind]},
            "location": {"location_name": location, "location_id": 1},
            "manufacturer": {"manufacturer_name": manufacturer, "manufacturer_id": 1},
        }
        return part_id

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

    def post_information(self, endpoint, payload, **kwargs):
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
        monkeypatch.setattr(util, "get_locations", lambda: ([{"location_name": "Mainz"}], OK))
        monkeypatch.setattr(api, "post_information", self.post_information)
        monkeypatch.setattr(api, "delete_information", self.delete_information)
        monkeypatch.setattr(api, "get_version", lambda: ("0.0.0", OK))
        monkeypatch.setattr(api, "get_user", lambda u, p, t: (u, OK))
        return self
