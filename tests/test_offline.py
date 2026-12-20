"""Offline mode: every tool works on the local fake ProdDB, never on the network.

The autouse guard in conftest.py fails any test that makes a real HTTP
request, so every test here also proves that offline mode stays offline.
"""

import shutil

import pytest

from hgtd_tools import api, data, offline, util

USER = "jdoe"


@pytest.fixture(scope="session")
def demo_db_template(tmp_path_factory):
    """The demo dataset written once; each test gets its own copy."""
    path = tmp_path_factory.mktemp("offline") / "template.json"
    offline.reset(path)
    return path


@pytest.fixture
def db_file(tmp_path, monkeypatch, demo_db_template):
    path = tmp_path / "offline_proddb.json"
    shutil.copy(demo_db_template, path)
    monkeypatch.setenv(offline.ENV_FLAG, "1")
    monkeypatch.setenv(offline.ENV_DB, str(path))
    monkeypatch.setattr(offline, "_forced", None)
    monkeypatch.setattr(offline, "_backend", None)
    return path


def parts(kind, **filters):
    return util.select_parts(util.get_relevant_parts(kind)[0], **filters)


def part_by_sn(kind, sn):
    (part,) = [p for p in util.get_relevant_parts(kind)[0] if p["serial_number"] == sn]
    return part


# --- switching -------------------------------------------------------------------


def test_off_by_default(monkeypatch):
    monkeypatch.delenv(offline.ENV_FLAG, raising=False)
    monkeypatch.setattr(offline, "_forced", None)
    assert not offline.is_enabled()


@pytest.mark.parametrize("value,enabled", [("1", True), ("yes", True), ("0", False), ("", False)])
def test_environment_switch(monkeypatch, value, enabled):
    monkeypatch.setenv(offline.ENV_FLAG, value)
    monkeypatch.setattr(offline, "_forced", None)
    assert offline.is_enabled() is enabled


def test_login_token_and_version_need_no_network(db_file, capsys):
    assert api.get_access_token() == offline.TOKEN
    assert api.get_user("jdoe", "any password", "")[0] == "jdoe"
    assert api.get_version()[1] == "200, OK (offline)"
    api.user_auth_cli("jdoe", db_file.parent)  # would prompt for a password online
    assert "no login needed" in capsys.readouterr().out


# --- the data the scripts read ------------------------------------------------------


def test_demo_data_covers_every_module_assembly_site(db_file):
    for site in data.MA_sites_to_monitor:
        hybrids = parts("Hybrid", location_shortname=site, no_parents_ofKind="Module")
        assert len(hybrids) >= 10, site
        assert parts("Module", location_shortname=site), site
    for p in util.get_relevant_parts("Hybrid")[0]:
        assert util.check_SN_valid(p["serial_number"])[0], p["serial_number"]


def test_parts_tree_and_relations(db_file):
    du = part_by_sn("Detector Unit", "20WDUMM1BO0501")
    (placement,) = util.get_parents(du["part_id"], ofKind="Detector")[0]
    assert placement["position"] == "V2L2Q1"
    assert placement["part_parent"]["part_id"] == data.partID_parent_Detector
    modules = util.get_children(du["part_id"], ofKind="Module")[0]
    assert len(modules) == len(data.allDUs["BO05"])
    for rel in modules:
        (slot,) = util.get_parents(rel["part"]["part_id"], ofKind="Slot")[0]
        assert slot["part_parent"]["serial_number"].startswith("V2:L2:Q1:")


def test_sensor_vbd_stored_and_from_iv_curves(db_file):
    hybrid = part_by_sn("Hybrid", "20WHNNIP010010")  # first site, last hybrid: IV only
    (sensor_rel,) = util.get_children(hybrid["part_id"], ofKind="Sensor")[0]
    sensor_sn = sensor_rel["part"]["serial_number"]
    vbd, reason = util.get_vbd_for_sensor_via_iv(sensor_sn)
    assert reason == "" and vbd in (165, 175, 185)


def test_sensor_iv_is_the_sum_of_its_pads(db_file):
    """Regression: the pad currents were added to the voltages instead of to each other."""
    hybrid = part_by_sn("Hybrid", "20WHNNIP010010")  # IV only, 3 pads with the same curve
    (sensor_rel,) = util.get_children(hybrid["part_id"], ofKind="Sensor")[0]
    sensor_sn = sensor_rel["part"]["serial_number"]
    pads, _ = util.get_ivs_for_all_pads_of_sensor(sensor_sn)
    (currents, voltages), reason = util.get_sum_iv_for_sensor(sensor_sn)
    assert reason == "" and len(pads) == 3
    pad_currents, pad_voltages = util.get_i_v_from_iv_pad_str(pads[1])
    assert voltages == pad_voltages
    assert currents == pytest.approx([3 * i for i in pad_currents])


def test_unknown_endpoint_is_a_404(db_file):
    with pytest.raises(util.requests.exceptions.HTTPError, match="404"):
        api.fetch_information("/nonexistent")


# --- writes, persistence, dry runs -----------------------------------------------------


def test_writes_are_saved_and_seen_by_the_next_run(db_file):
    mo = parts("Module", location_shortname="mainz", no_children_ofKind="Hybrid")[0]
    free_hybrid = parts("Hybrid", location_shortname="mainz", no_parents_ofKind="Module")[0]
    assert api.post_information(
        "/partstreelist",
        {"part": free_hybrid["part_id"], "part_parent": mo["part_id"], "position": "HV"},
    ).startswith("201")

    fresh = offline.OfflineProdDB(db_file)  # what another process would open
    rows, _ = fresh.get(f"/parentslist/{free_hybrid['part_id']}/")
    assert [(r["part_parent"]["part_id"], r["position"]) for r in rows] == [(mo["part_id"], "HV")]

    record = rows[0]["record_id"]
    api.delete_information(f"/partstreedelete/{record}/")
    assert util.get_parents(free_hybrid["part_id"])[0] == []
    # deleted, not forgotten: the history is still there
    assert (
        util.get_parents(free_hybrid["part_id"], onlyNonDeleted=False)[0][0]["is_record_deleted"]
        == "T"
    )


def test_dry_runs_do_not_write(db_file):
    before = db_file.read_bytes()
    api.post_information("/partstreelist", {"part": 1, "part_parent": 2}, dryrun=True)
    api.delete_information("/partstreedelete/1/", dryrun=True)
    assert db_file.read_bytes() == before


def test_invalid_writes_are_refused_like_the_server(db_file):
    with pytest.raises(util.requests.exceptions.HTTPError, match="400"):
        api.post_information("/partstreelist", {"part": 1, "part_parent": 123456789})
    existing = util.get_relevant_parts("Module")[0][0]
    payload = util.build_part_payload(existing["serial_number"], "x", "", "", USER, "mainz")
    with pytest.raises(util.requests.exceptions.HTTPError, match="already exists"):
        api.post_information(util.PARTS_ENDPOINT, payload)


def test_reset_restores_the_demo_data(db_file):
    util.update_part_by_SN("20WMOMP1000001", comment="changed offline", user=USER)
    assert part_by_sn("Module", "20WMOMP1000001")["comment_description"] == "changed offline"
    offline.reset()
    assert part_by_sn("Module", "20WMOMP1000001")["comment_description"] != "changed offline"


# --- the scripts, end to end ---------------------------------------------------------------


def test_ship_and_receive(db_file, capsys):
    from hgtd_tools.app.scripts import clever_ship, receive_shipment

    argv = ["--sn", "20WMOMP1000001", "--kind", "Module", "-u", USER]
    route = ["--from", "mainz", "--to", "cern", "--company", "dhl", "--tracking-number", "T-1"]
    assert clever_ship.main([*argv, *route]) == 0
    module = part_by_sn("Module", "20WMOMP1000001")
    assert module["location"]["location_id"] == data.relevant_location_IDs_by_shortname["mainz"]

    assert receive_shipment.main(["-u", USER, "--tracking-number", "T-1", "--yes"]) == 0
    moved = util.get_recursive_children(module["part_id"], include_parent=True)
    cern = data.relevant_location_IDs_by_shortname["cern"]
    assert len(moved) == 10
    assert all(
        part_by_sn(kind_of(p), p["serial_number"])["location"]["location_id"] == cern for p in moved
    )
    assert "10 part(s) moved" in capsys.readouterr().err


def kind_of(part):
    kop = part["kind_of_part"]["kind_of_part_id"]
    return next(k for k, v in data.KoPID_from_partKoPName.items() if v == kop)


def test_the_shipment_in_transit_can_be_received(db_file, capsys):
    from hgtd_tools.app.scripts import receive_shipment

    (shipment,) = [s for s in util.get_shipments()[0] if s["tracking_number"] == "DEMO-DHL-0001"]
    assert shipment["status"] == "Shipped" and len(shipment["shipmentitems"]) == 4
    assert receive_shipment.main(["-u", USER, "--tracking-number", "DEMO-DHL-0001", "--yes"]) == 0
    for item in shipment["shipmentitems"]:
        part = part_by_sn("Hybrid", item["serial_number"])
        assert part["location"]["location_name"] == "JGU Mainz"


def test_hybridmatch_on_the_demo_site(db_file):
    import importlib
    import sys

    saved = sys.argv
    sys.argv = ["hybridmatch", "--location", "mainz"]
    try:
        hm = importlib.import_module("hgtd_tools.app.scripts.hybridmatch")
    finally:
        sys.argv = saved
    ignored, kept, groups, total, leftover, stats = hm.hybridmatch(
        hm.MODE_BIN_BEFORE_PAIRING, "mainz", False
    )
    reasons = " | ".join(i[2] for i in ignored)
    for expected in (
        "No Sensor connected",
        "No Wafer parent connected",
        "problem with VBD retrieval",
        "below 150.0 V",
        "could not be determined",
    ):
        assert expected in reasons
    assert stats["n_pairs"] >= 3
    assert set(stats["n_by_design"]) == {"IHEP", "USTC"}


def test_bulk_module_assembly_creates_and_wires_a_module(db_file, tmp_path, monkeypatch):
    from hgtd_tools.app.scripts import bulk_module_assembly as bma

    mf = parts("Module Flex", location_shortname="mainz", no_parents_ofKind="Module")[0]
    hv, lv = parts("Hybrid", location_shortname="mainz", no_parents_ofKind="Module")[:2]
    csv_path = tmp_path / "modules.csv"
    csv_path.write_text(
        "module_sn,name_label,version,comment,module_flex_sn,hybrid_hv_sn,hybrid_lv_sn\n"
        f",offline module,v1,built offline,{mf['serial_number']},"
        f"{hv['serial_number']},{lv['serial_number']}\n"
    )
    monkeypatch.setattr(
        "sys.argv",
        ["bulk-module-assembly", "-i", str(csv_path), "-u", USER, "--site", "mainz",
         "--prod", "preprod", "--batch", "1", "-q"],
    )  # fmt: skip
    assert bma.main() in (0, None)
    (module,) = [
        p for p in util.get_relevant_parts("Module")[0] if p["name_label"] == "offline module"
    ]
    assert module["record_insertion_user"] == USER
    children = {
        (r["part"]["serial_number"], r["position"]) for r in util.get_children(module["part_id"])[0]
    }
    assert children == {
        (mf["serial_number"], ""),
        (hv["serial_number"], "HV"),
        (lv["serial_number"], "LV"),
    }


# --- the command line -------------------------------------------------------------------


def test_cli_offline_status_reset_and_run(tmp_path, monkeypatch, capsys):
    import sys

    from hgtd_tools.app import cli

    monkeypatch.setattr(offline, "_forced", None)
    monkeypatch.setattr(offline, "_backend", None)
    # registered with monkeypatch, so what the CLI changes is undone after the test
    monkeypatch.setenv(offline.ENV_FLAG, "")
    monkeypatch.setenv(offline.ENV_DB, "")
    monkeypatch.setattr(sys, "argv", list(sys.argv))
    db = tmp_path / "cli.json"
    assert cli.main(["offline", "status", "--db", str(db)]) == 0
    assert "not created yet" in capsys.readouterr().out
    assert cli.main(["offline", "reset", "--db", str(db)]) == 0
    assert db.exists()
    assert cli.main(["offline", "run", "--db", str(db), "hgtd-tree", "--sn", "20WDUMM1BO0501",
                     "--kind", "Detector Unit", "--print", "--quiet"]) == 0  # fmt: skip
    assert "20WMOMP1000101" in capsys.readouterr().out
    assert cli.main(["offline", "run", "--db", str(db), "no-such-script"]) == 2
    assert offline.is_enabled()  # the run switched this process to offline


def test_cli_check_offline(db_file, capsys):
    from hgtd_tools.app import cli

    assert cli.main(["--offline", "check"]) == 0
    assert "ProdDB API: OK (offline, fake ProdDB)" in capsys.readouterr().out
