"""Tests for hgtd_tools.app.gui_logic against an in-memory ProdDB."""

import functools
import subprocess
import sys
from collections import defaultdict

import pytest
import requests
from fake_proddb import FakeProdDB
from fake_records import flex_tail_sn, loaded_slot

from hgtd_tools import data, util
from hgtd_tools.app import gui_logic as logic

USER = "jdoe"
SLOT_SN = "V2:L2:Q1:R9:M6"  # a BO05 slot, PEB 3B, FT category 51

_read_slot_table = util.get_relevant_parts  # the real reader, before any test patches util


@functools.cache
def _slot_table():
    """The bundled slot table, read once per test run: every read takes seconds."""
    return _read_slot_table("Slot", getFullAttributes=True, useLocal=True)[0]


@pytest.fixture
def db(monkeypatch):
    fake = FakeProdDB().install(monkeypatch)
    # the fake serves Slots from the bundled table; hand it the copy already read
    monkeypatch.setattr(
        fake, "_real_get_relevant_parts", lambda *a, **k: (_slot_table(), "200: Local File")
    )
    return fake


def run(plan):
    return logic.execute_plan(plan)


def test_logic_does_not_import_tkinter():
    code = "import sys, hgtd_tools.app.gui_logic; sys.exit('tkinter' in sys.modules)"
    assert subprocess.run([sys.executable, "-c", code]).returncode == 0


# --- choices / pure helpers ---------------------------------------------------


def test_part_choices_sorted_and_lookup():
    parts = [{"serial_number": "B", "part_id": 2}, {"serial_number": "A", "part_id": 1}]
    c = logic.PartChoices.from_parts(parts)
    assert c.sns == ("A", "B")
    assert c.id_of("B") == 2
    assert c.n_pages == 1 and len(c) == 2


def test_chunk_pages():
    assert logic.chunk(range(35), 16) == [list(range(16)), list(range(16, 32)), [32, 33, 34]]


def test_parse_vlq():
    assert logic.parse_vlq("V1L0Q3") == ("1", "0", "3")
    assert logic.parse_vlq("VDL2Q1") == ("D", "2", "1")


def test_parse_ft_filter_single_digit_category():
    gens, cat = logic.parse_ft_filter("20WFTCM1F/20WFTSM1F+5")
    assert gens == ["20WFTCM1F", "20WFTSM1F"] and cat == 5
    assert logic.parse_ft_filter("") == ([], None)


def test_ft_fits_requirement():
    assert logic.ft_fits_requirement("20WFTCM1F510001", "20WFTCM1F/20WFTSM1F+51")
    assert not logic.ft_fits_requirement("20WFTCM1F520001", "20WFTCM1F+51")
    assert not logic.ft_fits_requirement("20WFTXX1F510001", "20WFTCM1F+51")
    assert not logic.ft_fits_requirement("20WFTCM1F510001", "")  # no rule -> no match


def test_ft_requirement_per_vessel():
    slot = {"PEB_type": "1F", "FT_length_category": 12, "FT_Length_mm": 100.0}
    assert "20WFTG12F" in logic.ft_requirement_for_slot(slot, "D").ft_filter
    assert logic.ft_requirement_for_slot(slot, "M").ft_filter.startswith("20WFTCP1F")
    assert logic.ft_requirement_for_slot(slot, "1").ft_filter.startswith("20WFTCM1F")
    odd = logic.ft_requirement_for_slot({**slot, "PEB_type": "2B"}, "D")
    assert odd.generation_label is None and odd.ft_filter == ""
    assert odd.type_label == "12 (100.0 mm)"


@pytest.mark.parametrize(
    "vessel,peb_type,fits,does_not_fit",
    [
        ("1", "2F", "20WFTSM1F", "20WFTSP1F"),  # production only
        ("M", "2F", "20WFTSP1F", "20WFTSM1F"),  # Module 0: pre-production only
        ("D", "3F", "20WFTGP1F", "20WFTG12F"),  # demonstrator V2 (PEB 3F): pre-production
        ("D", "1F", "20WFTG12F", "20WFTGP1F"),  # demonstrator V1 (PEB 1F): old generations
    ],
)
def test_ft_generation_follows_vessel(vessel, peb_type, fits, does_not_fit):
    slot = {"PEB_type": peb_type, "FT_length_category": 40, "FT_Length_mm": 341.7}
    req = logic.ft_requirement_for_slot(slot, vessel)
    assert logic.ft_fits_requirement(f"{fits}40001", req.ft_filter)
    assert not logic.ft_fits_requirement(f"{does_not_fit}40001", req.ft_filter)
    assert not logic.ft_fits_requirement(f"{fits}41001", req.ft_filter)  # wrong length


def test_point_in_rect_edges():
    r = {"x": 10, "y": 10, "w": 5, "h": 5}
    assert logic.point_in_rect(r, 10, 10) and logic.point_in_rect(r, 15, 15)
    assert not logic.point_in_rect(r, 16, 12)


@pytest.mark.parametrize(
    "has_parent,in_slot,occupied,expected_pos,warns",
    [
        (False, True, False, "R1M1", False),
        (False, False, False, None, True),
        (False, True, True, None, True),
        (True, True, False, None, True),
    ],
)
def test_module_loading_click(has_parent, in_slot, occupied, expected_pos, warns):
    pos, warning = logic.evaluate_module_loading_click(has_parent, in_slot, occupied, "R1M1")
    assert pos == expected_pos
    assert bool(warning) == warns


def test_module_loading_click_combines_messages():
    _, warning = logic.evaluate_module_loading_click(True, False, False, None)
    assert "already connected" in warning and "Place mouse" in warning


def test_ma_query_is_slow():
    slow = logic.MAFilters({"Module Flex": logic.MABranchFilter(connection="Not yet connected")})
    assert logic.ma_query_is_slow(slow, "Module Flex")
    assert not logic.ma_query_is_slow(slow, "Module")
    fast = logic.MAFilters(
        {"Module Flex": logic.MABranchFilter(connection="Not yet connected", sn_filter="20W")}
    )
    assert not logic.ma_query_is_slow(fast)
    assert not logic.ma_query_is_slow(logic.MAFilters({"Module": logic.MABranchFilter("x")}))


def test_classify_module_children(db):
    mo = db.add_part("Module", "20WMOM00000001")
    mf = db.add_part("Module Flex", "MF1")
    hv = db.add_part("Hybrid", "HY1")
    lv = db.add_part("Hybrid", "HY2")
    old = db.add_part("Hybrid", "HY3")
    weird = db.add_part("Hybrid", "HY4")
    db.relate(mf, mo)
    db.relate(hv, mo, "HV")
    db.relate(lv, mo, "LV")
    db.relate(old, mo, "")
    db.relate(weird, mo, "XX")
    c = logic.fetch_module_children(mo)
    assert [len(x) for x in (c.module_flex, c.hy_hv, c.hy_lv)] == [1, 1, 1]
    assert len(c.hy_unknown_position) == 1 and len(c.hy_invalid_position) == 1
    assert c.info_text.startswith("This Module is already connected")
    assert logic.classify_module_children([]).info_text == ""


# --- fetching -------------------------------------------------------------------


def test_fetch_ma_choices_connection_filter(db):
    """The 'incomplete connectivity' Module filter used to crash (missing self)."""
    complete = db.add_part("Module", "20WMOM00000001")
    incomplete = db.add_part("Module", "20WMOM00000002")
    db.relate(db.add_part("Module Flex", "MF1"), complete)
    db.relate(db.add_part("Hybrid", "HY1"), complete, "HV")
    db.relate(db.add_part("Hybrid", "HY2"), complete, "LV")
    filters = logic.MAFilters({"Module": logic.MABranchFilter(connection="Incomplete")})
    choices = logic.fetch_ma_choices(filters, "Module")
    assert choices["Module"].part_ids == (incomplete,)


def test_fetch_ma_choices_unconnected_children(db):
    mo = db.add_part("Module", "20WMOM00000001")
    used = db.add_part("Module Flex", "MF1")
    free = db.add_part("Module Flex", "MF2")
    db.relate(used, mo)
    filters = logic.MAFilters({"Module Flex": logic.MABranchFilter(connection="Not connected")})
    assert logic.fetch_ma_choices(filters, "Module Flex")["Module Flex"].part_ids == (free,)
    assert set(logic.fetch_ma_choices(logic.MAFilters(), "all")) == set(logic.MA_BRANCHES)


def test_fetch_du_state(db):
    du_type = "BI01"
    du = db.add_part("Detector Unit", f"20WDU{du_type}0001")
    det = db.add_part("Detector", "DET")
    mo = db.add_part("Module", "20WMOM00000001")
    new_mo = db.add_part("Module", "20WMOM00000002")
    db.relate(mo, du, "R1M1")
    db.relate(du, det, "V1L1Q0")
    state = logic.fetch_du_state(f"20WDU{du_type}0001", du, module_part_id=new_mo)
    assert state.du_type == du_type
    assert state.used_positions == ["R1M1"]
    assert [r["position"] for r in state.detector_placements] == ["V1L1Q0"]
    assert state.module_relations_DU == [] and not state.fully_loaded
    assert logic.fetch_du_state("nonsense", du).du_type is None


def test_fetch_ft_choices_by_generation_category_and_connection(db):
    slot = _real_slot(SLOT_SN)
    req = logic.ft_requirement_for_slot(slot, "2")
    fts = {
        "china": db.add_part("Flex Tail", flex_tail_sn(51, 1, "C")),
        "germany": db.add_part("Flex Tail", flex_tail_sn(51, 2, "G")),
        "connected": db.add_part("Flex Tail", flex_tail_sn(51, 3, "S")),
        "too_short": db.add_part("Flex Tail", flex_tail_sn(52, 4, "C")),
        "preprod": db.add_part("Flex Tail", flex_tail_sn(51, 5, "C", "P1F")),
    }
    db.relate(fts["connected"], db.add_part("Slot", SLOT_SN, part_id=slot["part_id"]))

    all_fitting = logic.fetch_ft_choices(req.ft_filter, None, "All FTs")
    assert set(all_fitting.part_ids) == {fts["china"], fts["germany"], fts["connected"]}
    free = logic.fetch_ft_choices(req.ft_filter, None, "Not yet connected FTs")
    assert set(free.part_ids) == {fts["china"], fts["germany"]}
    german = logic.fetch_ft_choices(req.ft_filter, "FTG", "Not yet connected FTs")
    assert german.part_ids == (fts["germany"],)


def test_api_errors_become_api_failure(monkeypatch):
    def boom(*a, **k):
        raise util.requests.exceptions.ConnectionError("down")

    monkeypatch.setattr(util, "get_children", boom)
    with pytest.raises(logic.ApiFailure) as exc:
        logic.fetch_module_children(1)
    assert "down" in exc.value.detail
    assert exc.value.context.startswith("Module relations")


# --- writes: Module Assembly -------------------------------------------------------


def test_add_module_flex_simple(db):
    mo = db.add_part("Module", "MO")
    mf = db.add_part("Module Flex", "MF")
    plan = logic.plan_add_module_flex(mf, mo, USER)
    assert plan.confirmation is None
    run(plan)
    assert db.posts == [logic.relation_payload(mf, mo, USER)]


def test_add_module_flex_overwrite_needs_confirmation(db):
    mo = db.add_part("Module", "MO")
    old = db.add_part("Module Flex", "OLD")
    new = db.add_part("Module Flex", "NEW")
    rec = db.relate(old, mo)
    plan = logic.plan_add_module_flex(new, mo, USER)
    assert plan.confirmation.expected == "OVERWRITE" and "OLD" in plan.confirmation.prompt
    assert db.posts == [] and db.deleted == []  # planning never writes
    run(plan)
    assert db.deleted == [rec]
    assert [r["part"]["part_id"] for r in db.children_of(mo)] == [new]


def test_add_module_flex_refused_if_mf_connected(db):
    mo1, mo2 = db.add_part("Module", "MO1"), db.add_part("Module", "MO2")
    mf = db.add_part("Module Flex", "MF")
    db.relate(mf, mo1)
    with pytest.raises(logic.RelationRefused):
        logic.plan_add_module_flex(mf, mo2, USER)


def test_add_hybrid_keeps_other_side(db):
    mo = db.add_part("Module", "MO")
    lv = db.add_part("Hybrid", "LV")
    old_hv = db.add_part("Hybrid", "OLDHV")
    no_pos = db.add_part("Hybrid", "NOPOS")
    new = db.add_part("Hybrid", "NEW")
    keep = db.relate(lv, mo, "LV")
    r1 = db.relate(old_hv, mo, "HV")
    r2 = db.relate(no_pos, mo, "")
    plan = logic.plan_add_hybrid(new, mo, "HV", USER)
    assert "OLDHV" in plan.confirmation.prompt and "NOPOS" in plan.confirmation.prompt
    run(plan)
    assert sorted(db.deleted) == sorted([r1, r2])
    assert keep in [r["record_id"] for r in db.relations]
    assert db.posts[-1]["position"] == "HV"


def test_no_user_no_plan(db):
    mo, mf = db.add_part("Module", "MO"), db.add_part("Module Flex", "MF")
    with pytest.raises(logic.RelationRefused):
        logic.plan_add_module_flex(mf, mo, "")


def test_delete_parents_plan(db):
    mo, mf = db.add_part("Module", "MO"), db.add_part("Module Flex", "MF")
    db.relate(mf, mo)
    run(logic.plan_delete_parents(mf, "Module"))
    assert db.parents_of(mf) == []


def test_execute_reports_partial_writes(db):
    mo = db.add_part("Module", "MO")
    old, new = db.add_part("Module Flex", "OLD"), db.add_part("Module Flex", "NEW")
    db.relate(old, mo)
    plan = logic.plan_add_module_flex(new, mo, USER)
    db.fail_on_post = lambda payload: True
    with pytest.raises(logic.ApiFailure) as exc:
        run(plan)
    assert "1 of 2 changes had already been written" in exc.value.context


# --- writes: Detector Assembly -----------------------------------------------------------


@pytest.fixture
def detector(db, monkeypatch):
    det = db.add_part("Detector", "DET", part_id=data.partID_parent_Detector)
    return det


def _slots():
    return _slot_table()


def _parents(db, part_id, kind="all"):
    """{parent part_id: position} of a part."""
    return {r["part_parent"]["part_id"]: r["position"] for r in db.parents_of(part_id, kind)}


def test_place_du_validation(db, detector):
    du = db.add_part("Detector Unit", "20WDUBI010001")
    for pos, du_type, msg in [
        ("V9L1Q0", "BI01", "vessel"),
        ("V1L7Q0", "BI01", "layer"),
        ("V1L0Q0", "BI01", "only accepts F"),
        ("V1L1Q9", "BI01", "quadrant"),
        ("V1L1Q0", None, "no resolved type"),
    ]:
        with pytest.raises(logic.RelationRefused, match=msg):
            logic.plan_place_du(du, detector, pos, du_type, USER, _slots())


# the checks for match are inclusively, message contains at least that
# in the FM03 example below, the message continues with more SU types
@pytest.mark.parametrize(
    "pos,du_type,msg",
    [
        ("VML2Q3", "BI01", "no slots at this Vessel Layer Quadrant"),  # Module 0: L1Q0 only
        ("VDL3Q0", "FI01", "no slots at this Vessel Layer Quadrant"),  # demonstrator: L0Q0 only
        ("VDL0Q0", "FM03", "no FM03 unit there, only: FI01, FM01"),  # demonstrator lacks FM03
    ],
)
def test_place_du_refused_where_slot_table_has_no_unit(db, detector, pos, du_type, msg):
    du = db.add_part("Detector Unit", f"20WDU{du_type}0001")
    with pytest.raises(logic.RelationRefused, match=msg):
        logic.plan_place_du(du, detector, pos, du_type, USER, _slots())
    with pytest.raises(logic.RelationRefused, match="slot table is not available"):
        logic.plan_place_du(du, detector, pos, du_type, USER, None)
    assert db.posts == [] and db.deleted == []


def test_every_du_type_is_placeable_somewhere_in_vessels_1_and_2():
    slots = _slots()
    for du_type in data.allDUs:
        assert any(
            du_type in logic.du_types_at(slots, v, layer, q)
            for v in ("1", "2")
            for layer in range(4)
            for q in range(4)
        ), du_type


def test_place_du_overwrite_drops_old_slots(db, detector):
    old_du = db.add_part("Detector Unit", "20WDUBI010001")
    new_du = db.add_part("Detector Unit", "20WDUBI010002")
    mo = db.add_part("Module", "MO")
    slot = db.add_part("Slot", "V1:L1:Q0:R1:M1")
    det_rec = db.relate(old_du, detector, "V1L1Q0")
    db.relate(mo, old_du, "R1M1")
    slot_rec = db.relate(mo, slot)
    plan = logic.plan_place_du(new_du, detector, "V1L1Q0", "BI01", USER, _slots())
    assert plan.confirmation.expected == "V1L1Q0"
    assert plan.rewire_vlq == ("1", "1", "0")
    run(plan)
    assert set(db.deleted) == {det_rec, slot_rec}
    assert db.posts[-1]["part"] == new_du


def test_place_peb_rules(db, detector):
    peb = db.add_part("PEB", "20WPEB3B0001")
    with pytest.raises(logic.RelationRefused, match="demonstrator"):
        logic.plan_place_peb(peb, detector, "VDL1Q0", "3B", USER)
    with pytest.raises(logic.RelationRefused, match="only accepts"):
        logic.plan_place_peb(peb, detector, "V1L0Q0", "3B", USER)
    plan = logic.plan_place_peb(peb, detector, "V1L1Q0", "3B", USER)
    assert plan.confirmation is None
    run(plan)
    assert db.posts[-1]["position"] == "V1L1Q0"


def _real_slot(sn):
    return logic.find_slot(_slot_table(), sn)


def test_slot_rewiring_post_before_delete_and_drop_unmatched(db):
    slots = _slots()
    target = next(s for s in slots if s["Vessel"] == "2" and s["SU_type"] == "BO05")
    du = db.add_part("Detector Unit", "20WDUBO050001")
    mo = db.add_part("Module", "MO1")
    lost = db.add_part("Module", "MO2")
    bare = db.add_part("Module", "MO3")
    old_slot = db.add_part("Slot", "OLD")
    db.add_part("Slot", target["part_serial_number"], part_id=target["part_id"])
    pos = f"R{target['SU_Row']}M{target['SU_Module']}"
    db.relate(mo, du, pos)
    db.relate(lost, du, "R99M99")
    db.relate(bare, du, "R98M98")
    old_rec = db.relate(mo, old_slot)
    lost_rec = db.relate(lost, old_slot)
    vlq = (target["Vessel"], target["Layer"], target["Quadrant"])
    plan = logic.plan_slot_rewiring(db.children_of(du, "Module"), slots, vlq, "BO05", USER)
    assert [s.action for s in plan.steps] == ["post", "delete_record", "delete_record"]
    assert len(plan.warnings) == 2
    assert "MO2" in plan.warnings[0] and "OLD were removed" in plan.warnings[0]
    assert "MO3" in plan.warnings[1] and "no slot relation" in plan.warnings[1]
    run(plan)
    assert old_rec in db.deleted and lost_rec in db.deleted
    assert db.parents_of(lost, "Slot") == []
    # running it again changes nothing for the matched module
    again = logic.plan_slot_rewiring(db.children_of(du, "Module"), slots, vlq, "BO05", USER)
    assert again.steps == []


def test_add_ft_checks_everything_before_writing(db, detector):
    slot = _real_slot("V2:L2:Q1:R9:M6")
    req = logic.ft_requirement_for_slot(slot, "2")
    ft_sn = f"20WFTCM1F{slot['FT_length_category']:02d}0001"
    ft = db.add_part("Flex Tail", ft_sn)
    db.add_part("Slot", slot["part_serial_number"], part_id=slot["part_id"])

    # no module in the slot -> refused, nothing written
    with pytest.raises(logic.RelationRefused, match="no module"):
        logic.plan_add_ft(ft_sn, ft, slot, req.ft_filter, USER)

    mo = db.add_part("Module", "MO")
    db.relate(mo, slot["part_id"])
    with pytest.raises(logic.RelationRefused, match="no detector unit"):
        logic.plan_add_ft(ft_sn, ft, slot, req.ft_filter, USER)

    du = db.add_part("Detector Unit", "20WDUBO050001")
    db.relate(mo, du, "R2M2")
    with pytest.raises(logic.RelationRefused, match="no PEB"):
        logic.plan_add_ft(ft_sn, ft, slot, req.ft_filter, USER)
    assert db.posts == []

    peb = db.add_part("PEB", f"20WPEBXXX{slot['PEB_type']}01")
    db.relate(peb, detector, "V2L2Q1")
    plan = logic.plan_add_ft(ft_sn, ft, slot, req.ft_filter, USER)
    assert plan.confirmation is None
    run(plan)
    assert _parents(db, ft) == {
        slot["part_id"]: "",
        mo: "",
        du: "R2M2",  # the FT sits where its module sits on the DU
        peb: "R2M2",  # and the same local position on the PEB (docs: gui_relations.md)
    }
    assert all(p["record_insertion_user"] == USER for p in db.posts)


def test_add_ft_wrong_generation(db):
    slot = _real_slot("V2:L2:Q1:R9:M6")
    req = logic.ft_requirement_for_slot(slot, "2")
    with pytest.raises(logic.RelationRefused, match="generation"):
        logic.plan_add_ft("20WFTCP1F510001", 1, slot, req.ft_filter, USER)


def test_add_ft_to_occupied_slot_overwrites_after_confirmation(db, detector):
    here = loaded_slot(db, _real_slot(SLOT_SN), detector)
    req = logic.ft_requirement_for_slot(here.slot, "2")
    old_sn, new_sn = flex_tail_sn(51, 1), flex_tail_sn(51, 2, "G")
    old, new = db.add_part("Flex Tail", old_sn), db.add_part("Flex Tail", new_sn)
    run(logic.plan_add_ft(old_sn, old, here.slot, req.ft_filter, USER))
    assert len(_parents(db, old)) == 4

    plan = logic.plan_add_ft(new_sn, new, here.slot, req.ft_filter, USER)
    assert old_sn in plan.confirmation.prompt
    assert f"Slot {SLOT_SN} is still occupied by {old_sn}" in plan.confirmation.decline_message
    assert plan.steps[0] == logic.Step("delete_parents", old)
    n_posts = len(db.posts)
    run(plan)
    assert _parents(db, old) == {}  # loses slot, module, DU and PEB together
    assert set(_parents(db, new)) == {here.slot["part_id"], here.module, here.du, here.peb}
    assert len(db.posts) == n_posts + 4


@pytest.mark.parametrize(
    "peb_type,peb_quadrant",
    [("3F", "V2L2Q1"), ("3B", "V2L2Q2")],  # wrong type here / right type, wrong quadrant
)
def test_add_ft_needs_the_right_peb_in_the_same_quadrant(db, detector, peb_type, peb_quadrant):
    here = loaded_slot(db, _real_slot(SLOT_SN), detector, peb_type=peb_type)
    db.relations = [r for r in db.relations if r["part"]["part_id"] != here.peb]
    db.relate(here.peb, detector, peb_quadrant)
    ft_sn = flex_tail_sn(51)
    ft = db.add_part("Flex Tail", ft_sn)
    req = logic.ft_requirement_for_slot(here.slot, "2")
    with pytest.raises(logic.RelationRefused, match="no PEB"):
        logic.plan_add_ft(ft_sn, ft, here.slot, req.ft_filter, USER)
    assert db.posts == []


def test_add_ft_wrong_length_is_refused_before_any_lookup(db, monkeypatch):
    slot = _real_slot(SLOT_SN)
    req = logic.ft_requirement_for_slot(slot, "2")

    def no_lookups(*args, **kwargs):
        raise AssertionError("looked up relations for an FT that cannot fit")

    monkeypatch.setattr(util, "get_children", no_lookups)
    monkeypatch.setattr(util, "get_parents", no_lookups)
    with pytest.raises(logic.RelationRefused, match="category"):
        logic.plan_add_ft(flex_tail_sn(50), 1, slot, req.ft_filter, USER)


def test_add_ft_refuses_a_module_at_two_positions_on_its_du(db, detector):
    """The FT takes the module's local position on the DU and the PEB; it must be unique."""
    here = loaded_slot(db, _real_slot(SLOT_SN), detector)
    db.relate(here.module, here.du, "R3M3")  # a second, contradicting DU position
    ft_sn = flex_tail_sn(51)
    ft = db.add_part("Flex Tail", ft_sn)
    req = logic.ft_requirement_for_slot(here.slot, "2")
    with pytest.raises(logic.RelationRefused, match=r"more than one position \(R2M2, R3M3\)"):
        logic.plan_add_ft(ft_sn, ft, here.slot, req.ft_filter, USER)
    assert db.posts == []


def _load_du(db, detector, du_type, vlq):
    """A DU of `du_type` placed at `vlq`, with a module at every position, and its slots."""
    for s in _slot_table():
        if (s["Vessel"], str(s["Layer"]), str(s["Quadrant"])) == vlq and s[
            "part_id"
        ] not in db.parts:
            db.add_part("Slot", s["part_serial_number"], part_id=s["part_id"])
    du = db.add_part("Detector Unit", f"20WDU{du_type}0001")
    db.relate(du, detector, "V{}L{}Q{}".format(*vlq))
    modules = {}
    for i, m in enumerate(data.allDUs[du_type]):
        mo = db.add_part("Module", f"20WMOMM1{i:06d}")
        db.relate(mo, du, m["slot"])
        modules[m["slot"]] = mo
    return du, modules


def _slot_geometry(slot_id):
    slot = next(s for s in _slot_table() if s["part_id"] == slot_id)
    return (
        slot["Vessel"],
        str(slot["Layer"]),
        str(slot["Quadrant"]),
        slot["SU_type"],
        f"R{slot['SU_Row']}M{slot['SU_Module']}",
    )


def test_slot_rewiring_puts_every_module_of_a_du_into_its_own_slot(db, detector):
    du, modules = _load_du(db, detector, "BO05", ("2", "2", "1"))
    _load_du(db, detector, "BO05", ("2", "2", "2"))  # the slots of the next quadrant
    module_rels = lambda: db.children_of(du, "Module")  # noqa: E731

    plan = logic.plan_slot_rewiring(module_rels(), _slots(), ("2", 2, 1), "BO05", USER)
    assert plan.warnings == []
    assert [s.action for s in plan.steps] == ["post"] * len(modules)
    run(plan)
    for position, mo in modules.items():
        (slot_id,) = _parents(db, mo, "Slot")
        assert _slot_geometry(slot_id) == ("2", "2", "1", "BO05", position)
    assert logic.plan_slot_rewiring(module_rels(), _slots(), ("2", 2, 1), "BO05", USER).steps == []

    # the DU moves one quadrant over: per module, post the new slot before deleting the old
    moved = logic.plan_slot_rewiring(module_rels(), _slots(), ("2", 2, 2), "BO05", USER)
    assert [s.action for s in moved.steps] == ["post", "delete_record"] * len(modules)
    run(moved)
    for position, mo in modules.items():
        (slot_id,) = _parents(db, mo, "Slot")
        assert _slot_geometry(slot_id) == ("2", "2", "2", "BO05", position)


def test_flex_tails_for_a_whole_du(db, detector):
    """Every module of a DU gets an FT of its own slot's length category."""
    du, modules = _load_du(db, detector, "BO05", ("2", "2", "1"))
    run(logic.plan_slot_rewiring(db.children_of(du, "Module"), _slots(), ("2", 2, 1), "BO05", USER))
    peb = db.add_part("PEB", "20WPEB0003B01")
    db.relate(peb, detector, "V2L2Q1")

    for n, mo in enumerate(modules.values(), start=1):
        (slot_id,) = _parents(db, mo, "Slot")
        slot = next(s for s in _slot_table() if s["part_id"] == slot_id)
        req = logic.ft_requirement_for_slot(slot, "2")
        ft_sn = flex_tail_sn(slot["FT_length_category"], n)
        ft = db.add_part("Flex Tail", ft_sn)
        run(logic.plan_add_ft(ft_sn, ft, slot, req.ft_filter, USER))
        position = _parents(db, mo)[du]  # the module's local position RxMy on the DU
        assert _parents(db, ft) == {slot_id: "", mo: "", du: position, peb: position}
    assert len(db.children_of(peb, "Flex Tail")) == len(modules)


# --- slot table consistency ----------------------------------------------------------------


def _slot_table_problems():
    """(ambiguous DU positions, DU positions without a slot) in the bundled slot table."""
    by_key = defaultdict(list)
    for s in _slot_table():
        key = (s["Vessel"], s["Layer"], s["Quadrant"], s["SU_type"], s["SU_Row"], s["SU_Module"])
        by_key[key].append(s["part_serial_number"])
    ambiguous = {k: v for k, v in by_key.items() if len(v) > 1}
    missing = []
    for vessel, layer, quadrant, su_type in {k[:4] for k in by_key}:
        for m in data.allDUs[su_type]:
            row, mod = (int(x) for x in m["slot"][1:].split("M"))
            if (vessel, layer, quadrant, su_type, row, mod) not in by_key:
                missing.append((vessel, layer, quadrant, su_type, m["slot"]))
    return ambiguous, missing


def test_slot_table_maps_each_du_position_to_exactly_one_slot():
    ambiguous, missing = _slot_table_problems()
    assert not ambiguous and not missing


def test_slot_sn_encodes_its_own_geometry():
    slots = _slot_table()
    for s in slots:
        sn = logic.combined_slot_sn(s["Vessel"], s["Layer"], s["Quadrant"], s["Row"], s["Module"])
        assert sn == s["part_serial_number"]
    assert len({s["part_id"] for s in slots}) == len(slots)


def test_full_detector_ft_category_orders_ft_lengths():
    """Vessels 1 and 2: category 1 is the longest FT, 62 the shortest, no overlap."""
    lengths = defaultdict(list)
    for s in _slot_table():
        if s["Vessel"] in ("1", "2"):
            lengths[s["FT_length_category"]].append(s["FT_Length_mm"])
    assert sorted(lengths) == list(range(1, 63))
    for cat in range(1, 62):
        assert min(lengths[cat]) > max(lengths[cat + 1]), cat


def test_every_slot_has_an_ft_rule_that_a_real_ft_satisfies():
    for s in _slot_table():
        req = logic.ft_requirement_for_slot(s, s["Vessel"])
        assert req.ft_filter, s["part_serial_number"]
        generations, category = logic.parse_ft_filter(req.ft_filter)
        assert category == s["FT_length_category"]
        for gen in generations:
            ft = f"{gen}{category:02d}001"
            assert util.check_SN_valid(ft)[0], ft
            assert logic.ft_fits_requirement(ft, req.ft_filter)


def test_network_is_blocked(no_network):
    """The autouse guard in conftest.py refuses real HTTP requests."""
    with pytest.raises(requests.exceptions.ConnectionError):
        requests.get("https://hgtddb-api.web.cern.ch/hgtddb/partslist")
    assert no_network == ["GET https://hgtddb-api.web.cern.ch/hgtddb/partslist"]
    no_network.clear()  # provoked on purpose, don't fail this test


@pytest.mark.parametrize("vendor", ["C", "S", "G", "M"])
@pytest.mark.parametrize("vessel", ["M", "D"])
def test_preproduction_fts_of_every_vendor_fit_module0_and_demonstrator_v2(vendor, vessel):
    """Pre-production FTs are 20WFT<vendor>P1F..., also the German ones (G).

    Regression: the German generation was listed as 20WFTGPF, which matches no
    real SN, so no German pre-production FT could be found or connected.
    """
    slot = {"PEB_type": "3F", "FT_length_category": 38, "FT_Length_mm": 370.6}
    req = logic.ft_requirement_for_slot(slot, vessel)
    sn = f"20WFT{vendor}P1F38022"
    assert util.check_SN_valid(sn)[0]
    assert logic.ft_fits_requirement(sn, req.ft_filter)
    gens, category = logic.parse_ft_filter(req.ft_filter)
    parts = [{"serial_number": sn, "part_id": 1}]
    assert util.select_parts(
        parts, sn_does_include_any=" ".join(gens), sn_chars_9_to_10_eq=category
    )
