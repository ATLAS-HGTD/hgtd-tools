"""Tests for clever-ship (hgtd_tools.app.scripts.clever_ship).

`main(argv)` runs end to end against the fake ProdDB: root resolution by
part_id, serial number or CSV, the recursive part tree, comments completed
from /part/{id}/, locations and companies, and the shipment POST that is
read back by its tracking number. Only authentication is stubbed.
"""

import json

import pytest
from fake_proddb import FakeProdDB
from fake_records import IHEP, MAINZ, module_tree

from hgtd_tools import api, data, util
from hgtd_tools.app.scripts import clever_ship as cs

CERN = data.relevant_location_IDs_by_shortname["cern"]
ROUTE = ["-u", "jdoe", "--from", "mainz", "--to", "cern", "--company", "dhl"]
DRY = [*ROUTE, "--dry-run", "--tracking-number", "TRK-1", "--date", "2026-12-01"]


@pytest.fixture
def db(monkeypatch):
    fake = FakeProdDB().install(monkeypatch)
    monkeypatch.setattr(api, "user_auth_cli", lambda user, folder: None)
    monkeypatch.setattr(api, "resolve_local_folder", lambda create=True: "unused")
    monkeypatch.setattr(api, "get_access_token", lambda *a, **k: "token")
    return fake


@pytest.fixture
def tree(db):
    return module_tree(db, n=1)


@pytest.fixture
def table_downloads(db, monkeypatch):
    """Kinds whose full parts table was downloaded, in order."""
    kinds = []

    def counting(kind, *args, **kwargs):
        kinds.append(kind)
        return db.get_relevant_parts(kind, *args, **kwargs)

    monkeypatch.setattr(util, "get_relevant_parts", counting)
    return kinds


def ship(capsys, *argv):
    """(exit code, payload printed by --dry-run or None, stderr)."""
    rc = cs.main([str(a) for a in argv])
    out, err = capsys.readouterr()
    return rc, (json.loads(out) if out.strip() else None), err


def item_ids(payload):
    return [it["part_id"] for it in payload["shipmentitems"]]


def write_csv(tmp_path, text, name="roots.csv"):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


# --- one module and everything in it ------------------------------------------------


def test_dry_run_ships_the_whole_module(db, tree, capsys):
    rc, payload, err = ship(capsys, tree.module, *DRY)
    assert rc == 0
    assert {k: payload[k] for k in ("from_location", "to_location", "company", "status")} == {
        "from_location": str(MAINZ),
        "to_location": str(CERN),
        "company": "1",  # DHL
        "status": "Created",
    }
    # root first, then breadth-first: flex + hybrids, then sensors + ASICs
    ids = item_ids(payload)
    assert ids[0] == tree.module
    assert set(ids[1:4]) == {tree.module_flex, *tree.hybrids}
    assert sorted(ids) == sorted(tree.all_parts)
    assert db.shipments == []  # dry run: nothing written
    assert "dry run: nothing sent" in err


def test_item_comments_come_from_the_parts_themselves(db, tree, capsys):
    _, payload, err = ship(capsys, tree.module, *DRY)
    comments = {it["part_id"]: it["comment"] for it in payload["shipmentitems"]}
    assert comments[tree.module_flex] == "flex of module 1"
    assert comments[tree.hybrids[0]] == "HV hybrid of module 1"
    assert all(comments[s] == "" for s in tree.sensors)
    assert "2 part(s) have no comment_description" in err
    # the traversal returns short records, so each descendant's comment was fetched
    assert {f"/part/{pid}/" for pid in tree.descendants} <= set(db.fetches)


def test_without_fetching_comments(db, tree, capsys):
    _, payload, _ = ship(capsys, tree.module, *DRY, "--no-fetch-part-comments")
    comments = {it["part_id"]: it["comment"] for it in payload["shipmentitems"]}
    assert comments[tree.module_flex] == ""
    assert comments[tree.module] == "module 1"  # the root record is fetched in full anyway


@pytest.mark.parametrize(
    "flags,expected",
    [
        (["--without-parent"], lambda t: t.descendants),
        (["--no-children"], lambda t: [t.module]),
        (["--max-depth", "1"], lambda t: [t.module, t.module_flex, *t.hybrids]),
        (["--child-kind", "Hybrid"], lambda t: [t.module, *t.hybrids]),
        (["--without-parent", "--child-kind", "Module Flex"], lambda t: [t.module_flex]),
    ],
)
def test_scope_flags(db, tree, capsys, flags, expected):
    rc, payload, _ = ship(capsys, tree.module, *DRY, *flags)
    assert rc == 0
    assert sorted(item_ids(payload)) == sorted(expected(tree))


def test_overlapping_roots_ship_each_part_once(db, tree, capsys):
    other = module_tree(db, n=2)
    hv_hybrid = tree.hybrids[0]
    rc, payload, err = ship(capsys, f"{tree.module},{hv_hybrid}", other.module, *DRY)
    assert rc == 0
    ids = item_ids(payload)
    assert len(ids) == len(set(ids))
    assert set(ids) == set(tree.all_parts) | set(other.all_parts)
    assert "4 duplicate part(s) skipped" in err  # the hybrid, its sensor, its two ASICs


# --- roots given by serial number ------------------------------------------------------


def test_roots_by_serial_number(db, capsys, table_downloads):
    trees = [module_tree(db, n) for n in (1, 2)]
    sns = ",".join(db.parts[t.module]["serial_number"] for t in trees)
    rc, payload, err = ship(capsys, "--sn", sns, "--kind", "Module", *DRY)
    assert rc == 0
    assert set(item_ids(payload)) == set(trees[0].all_parts) | set(trees[1].all_parts)
    assert table_downloads == ["Module"]  # one table for all SNs
    assert f"resolved 20WMOMP1000001 (Module) -> part_id {trees[0].module}" in err


def test_unknown_serial_number_stops_before_shipping(db, tree, capsys):
    rc, payload, err = ship(capsys, "--sn", "20WMOMP1009999", "--kind", "Module", *DRY)
    assert rc == 1 and payload is None
    assert "No part with serial number '20WMOMP1009999' of kind 'Module'" in err


def test_serial_number_of_two_kinds_needs_kind(db, tmp_path, capsys):
    db.add_part("Module", "SAME-SN")
    db.add_part("Hybrid", "SAME-SN")
    csv_path = write_csv(tmp_path, "serial_number\nSAME-SN\n")
    rc, _, err = ship(capsys, "--csv", csv_path, *DRY)
    assert rc == 1
    assert "'SAME-SN' is ambiguous" in err and "pass --kind" in err


def test_sn_requires_kind(db, capsys):
    with pytest.raises(SystemExit) as exc:
        cs.main(["--sn", "20WMOMP1000001", *DRY])
    assert exc.value.code == 2
    assert "--sn requires --kind" in capsys.readouterr().err


# --- roots from a CSV file ---------------------------------------------------------------


def test_csv_of_flex_tails_is_one_table_download_and_no_part_requests(
    db, tmp_path, capsys, table_downloads
):
    fts = [db.add_part("Flex Tail", f"20WFTCM1F51{n:03d}", comment=f"car {n}") for n in range(19)]
    fts.append(db.add_part("Flex Tail", "20WFTCM1F51019"))  # its table row has no comment field
    rows = "\n".join(f"20WFTCM1F51{n:03d}," for n in range(20))  # trailing commas are fine
    csv_path = write_csv(tmp_path, f"\ufeff serial_number \n# FTs for car 1\n\n{rows}\n")

    rc, payload, _ = ship(capsys, "--csv", csv_path, "--kind", "Flex Tail", "--no-children", *DRY)
    assert rc == 0
    assert item_ids(payload) == fts
    comments = [it["comment"] for it in payload["shipmentitems"]]
    assert comments == [f"car {n}" for n in range(19)] + [""]
    assert table_downloads == ["Flex Tail"]
    assert not [e for e in db.fetches if e.startswith("/part/")]


def test_csv_of_part_ids_skips_the_existence_check(db, tree, tmp_path, capsys, table_downloads):
    csv_path = write_csv(tmp_path, f"part_id\n{tree.module}\n")
    rc, payload, _ = ship(capsys, "--csv", csv_path, "--skip-existence-check", *DRY)
    assert rc == 0
    assert sorted(item_ids(payload)) == sorted(tree.all_parts)
    assert table_downloads == []


@pytest.mark.parametrize(
    "text,flags,message",
    [
        ("serial_number\nX\n", ["--skip-existence-check"], "this file is a 'serial_number' file"),
        ("part_id\n12\n", [], "add --skip-existence-check to pass part_ids through"),
        ("serial_number,location\nX,mainz\n", [], "unexpected column(s): 'location'"),
        ("serial_number\nX\nY,Z\n", [], "line 3: expected exactly one column"),
        ("part_id\n12\nabc\n", ["--skip-existence-check"], "line 3: 'abc' is not a part_id"),
        ("serial_number\n# nothing yet\n", [], "contains a header but no serial numbers"),
    ],
)
def test_csv_mistakes_are_usage_errors(db, tmp_path, capsys, text, flags, message):
    csv_path = write_csv(tmp_path, text)
    with pytest.raises(SystemExit) as exc:
        cs.main(["--csv", str(csv_path), "--kind", "Module", *flags, *DRY])
    assert exc.value.code == 2
    assert message in capsys.readouterr().err
    assert db.fetches == []  # rejected before anything was looked up


# --- locations and companies ---------------------------------------------------------


@pytest.mark.parametrize("given", ["IHEP", "ihep", str(IHEP)])
def test_locations_by_shortname_or_id(db, given):
    assert cs._resolve_location(given)["location_id"] == IHEP


def test_location_by_exact_name_and_unknown(db):
    db.locations.append({"location_id": 4242, "location_name": "Lab B", "is_record_deleted": "F"})
    assert cs._resolve_location("lab b")["location_id"] == 4242
    with pytest.raises(RuntimeError, match="no location 'Mars'; known shortnames: cern"):
        cs._resolve_location("Mars")


def test_company_falls_back_to_the_bundled_list(db, tree, capsys):
    db.companies_down = True
    argv = [tree.module, "-u", "jdoe", "--from", "mainz", "--to", "cern", "--company", "Astra"]
    rc, payload, err = ship(capsys, *argv, "--dry-run")
    assert rc == 0 and payload["company"] == "1010"
    assert "falling back to data.SHIPMENT_COMPANIES" in err


def test_unknown_company_lists_the_choices(db, tree, capsys):
    argv = [tree.module, "-u", "jdoe", "--from", "mainz", "--to", "cern", "--company", "FedEx"]
    rc, payload, err = ship(capsys, *argv, "--dry-run")
    assert rc == 1 and payload is None
    assert "no shipment company named 'FedEx'" in err and "DHL (1)" in err


# --- writing the shipment ----------------------------------------------------------------


def test_shipment_is_posted_and_read_back(db, tree, capsys):
    rc = cs.main([str(tree.module), *ROUTE, "--status", "Shipped", "--edh-link", "https://edh/1"])
    err = capsys.readouterr().err
    assert rc == 0
    (shipment,) = db.shipments
    assert shipment["tracking_number"].startswith("auto-")
    assert shipment["status"] == "Shipped" and shipment["edh_link"] == "https://edh/1"
    assert sorted(item_ids(shipment)) == sorted(tree.all_parts)
    assert f"created shipment_id {shipment['shipment_id']} with 10 item(s)" in err
    assert "parts were NOT moved" in err


def test_generated_tracking_numbers_do_not_collide(db, tree, capsys):
    for _ in range(3):
        assert cs.main([str(tree.module), *ROUTE, "--no-children", "--quiet"]) == 0
    capsys.readouterr()
    assert len({s["tracking_number"] for s in db.shipments}) == 3


def test_received_cannot_be_created(db, tree, capsys):
    with pytest.raises(SystemExit) as exc:
        cs.main([str(tree.module), *ROUTE, "--status", "Received"])
    assert exc.value.code == 2
    assert "use receive-shipment" in capsys.readouterr().err
    assert db.shipments == []


def test_list_and_payload_files(db, tree, tmp_path, capsys):
    list_file, payload_file = tmp_path / "out" / "parts.txt", tmp_path / "payload.json"
    rc, payload, _ = ship(
        capsys, tree.module, *DRY, "--list-file", list_file, "--payload-file", payload_file
    )
    assert rc == 0
    lines = list_file.read_text().splitlines()
    assert lines[0] == f"20WMOMP1000001\tpart_id {tree.module}"
    assert len(lines) == len(tree.all_parts)
    assert json.loads(payload_file.read_text()) == payload


def test_failed_login_stops_before_any_lookup(db, tree, capsys, monkeypatch):
    def refuse(user, folder):
        raise RuntimeError("token expired")

    monkeypatch.setattr(api, "user_auth_cli", refuse)
    rc, payload, err = ship(capsys, tree.module, *DRY)
    assert rc == 1 and payload is None
    assert "authentication failed: RuntimeError: token expired" in err
    assert db.fetches == []
