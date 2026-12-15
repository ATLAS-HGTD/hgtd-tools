"""Drive the real GUI against the in-memory ProdDB.

Needs tkinter, customtkinter and a display. On a headless Linux machine run
`xvfb-run -a pytest`. Without them these tests are skipped, unless the
environment variable HGTD_REQUIRE_GUI_TESTS is set (as in CI): then a missing
GUI stack is an error instead of a silent skip.
"""

import os
import sys
import threading
import time
from types import SimpleNamespace

import pytest
from fake_proddb import FakeProdDB

from hgtd_tools import data

if os.environ.get("HGTD_REQUIRE_GUI_TESTS"):
    import customtkinter  # noqa: F401  # fail loudly if the GUI stack is missing

    if sys.platform.startswith("linux") and not os.environ.get("DISPLAY"):
        raise RuntimeError("HGTD_REQUIRE_GUI_TESTS is set but there is no DISPLAY (use xvfb-run)")
else:
    pytest.importorskip("customtkinter")
    # only X11 needs DISPLAY; macOS and Windows draw natively
    if sys.platform.startswith("linux") and not os.environ.get("DISPLAY"):
        pytest.skip("no display (on headless Linux use xvfb-run)", allow_module_level=True)

from hgtd_tools.app import gui  # noqa: E402

USER = "jdoe"
DU_SN = "20WDUTT1BO0501"
SLOT_SN = "V2:L2:Q1:R9:M6"  # a BO05 slot, PEB 3B, FT category 51


def pump(app, until=lambda: True, timeout=10.0):
    """Process Tk events until no worker runs, the UI queue is empty and `until()`."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        app.update()
        busy = any(t.daemon and t.is_alive() for t in threading.enumerate())
        if not busy and app._ui_queue.empty() and until():
            app.update()
            return
        time.sleep(0.01)
    raise AssertionError("GUI did not settle")


def select(combobox, value, app):
    combobox.set(value)
    combobox._command(value)
    pump(app)


@pytest.fixture
def world(monkeypatch):
    db = FakeProdDB().install(monkeypatch)
    det = db.add_part("Detector", "DET", part_id=data.partID_parent_Detector)
    ids = {
        "det": det,
        "mo": db.add_part("Module", "20WMOM00000001"),
        "mo2": db.add_part("Module", "20WMOM00000002"),
        "mf": db.add_part("Module Flex", "20WMF0000001"),
        "hv": db.add_part("Hybrid", "20WHPMI0000001"),
        "du": db.add_part("Detector Unit", DU_SN),
        "peb": db.add_part("PEB", "20WPEBXXX3B01"),
        "ft": db.add_part("Flex Tail", "20WFTCM1F510001"),
    }
    return db, ids


@pytest.fixture
def app(world, monkeypatch):
    errors = []
    monkeypatch.setattr(gui.traceback, "print_exc", lambda *a, **k: errors.append("worker"))
    monkeypatch.setattr(gui.App, "_confirm_by_typing", lambda self, prompt, expected="": True)
    a = gui.App()
    a.report_callback_exception = lambda *exc: errors.append(exc)
    pump(a)
    yield a
    a.destroy()
    assert errors == []


def test_module_assembly(app, world):
    db, ids = world
    assert app.ma_choices["Module"].sns == ("20WMOM00000001", "20WMOM00000002")
    app.user = USER
    select(app.combobox_MA_mod_par, "20WMOM00000001", app)
    select(app.combobox_MA_MF_chi, "20WMF0000001", app)
    app.button_add_child_module_flex_event_click()
    pump(app)
    assert db.posts[-1] == {
        "position": "",
        "is_record_deleted": "F",
        "part": ids["mf"],
        "part_parent": ids["mo"],
        "record_insertion_user": USER,
    }
    assert "added successfully" in app.label_info.cget("text")

    # MF now has a parent: selecting it enables the delete button, which works
    select(app.combobox_MA_MF_chi, "20WMF0000001", app)
    assert str(app.button_delete_child_MF.cget("state")) == "normal"
    app.button_delete_child_module_flex_event_click()
    pump(app)
    assert db.parents_of(ids["mf"]) == []

    select(app.combobox_MA_HY_HV_chi, "20WHPMI0000001", app)
    app.button_add_child_HY_HV_event_click()
    pump(app)
    assert db.posts[-1]["position"] == "HV"


def test_write_requires_login(app, world):
    db, _ = world
    select(app.combobox_MA_mod_par, "20WMOM00000001", app)
    select(app.combobox_MA_MF_chi, "20WMF0000001", app)
    app.button_add_child_module_flex_event_click()
    pump(app)
    assert db.posts == []
    assert "login" in app.label_info.cget("text")


def test_module_loading_canvas_and_load(app, world):
    db, ids = world
    app.user = USER
    app.select_operation_mode_reload(gui.MODE_ML)
    pump(app)
    assert app.parent_choices.sns == (DU_SN,)
    select(app.combobox_child, "20WMOM00000002", app)
    select(app.combobox_parent, DU_SN, app)
    assert app.du_state is not None and app.du_state.du_type == "BO05"
    slot = app.du_state.slots[0]
    app.canvas_event_click(SimpleNamespace(x=slot["x"] + 5, y=slot["y"] + 5))
    assert app.position_variable.get() == slot["slot"]
    app.button_add_event_click()
    pump(app)
    assert db.posts[-1]["part"] == ids["mo2"] and db.posts[-1]["position"] == slot["slot"]
    # redrawn: the slot is occupied now, a click activates the module
    assert app.du_state.used_positions == [slot["slot"]]
    app.canvas_event_click(SimpleNamespace(x=slot["x"] + 5, y=slot["y"] + 5))
    assert app.clicked_module["part"]["part_id"] == ids["mo2"]
    app.button_delete_clicked_event_click()
    pump(app)
    assert db.parents_of(ids["mo2"]) == []


def test_detector_assembly_du_rewires_slots(app, world):
    db, ids = world
    slot = next(s for s in app.slots if s["part_serial_number"] == SLOT_SN)
    db.add_part("Slot", SLOT_SN, part_id=slot["part_id"])
    db.relate(ids["mo"], ids["du"], "R2M2")  # SU position of SLOT_SN inside a BO05 unit
    app.user = USER
    app.select_operation_mode_reload(gui.MODE_DU)
    pump(app)
    select(app.combobox_parent, "DET", app)
    select(app.combobox_child, DU_SN, app)
    app.position_variable.set("V2L2Q1")
    app.button_add_event_click()
    pump(app)
    placements = db.parents_of(ids["du"], "Detector")
    assert [r["position"] for r in placements] == ["V2L2Q1"]
    slots = db.parents_of(ids["mo"], "Slot")
    assert [str(r["part_parent"]["serial_number"]) for r in slots] == [SLOT_SN]


def test_detector_assembly_du_refuses_wrong_layer(app, world):
    db, _ = world
    app.user = USER
    app.select_operation_mode_reload(gui.MODE_DU)
    pump(app)
    select(app.combobox_parent, "DET", app)
    select(app.combobox_child, DU_SN, app)
    app.position_variable.set("V2L0Q1")  # back DU on a front layer
    app.button_add_event_click()
    pump(app)
    assert db.posts == []
    assert "only accepts F" in app.label_info.cget("text")


def test_detector_assembly_peb(app, world):
    db, ids = world
    app.user = USER
    app.select_operation_mode_reload(gui.MODE_PEB)
    pump(app)
    select(app.combobox_parent, "DET", app)
    select(app.combobox_child, "20WPEBXXX3B01", app)
    assert app.peb_type == "3B"
    app.position_variable.set("V2L2Q1")
    app.button_add_event_click()
    pump(app)
    assert db.posts[-1]["part"] == ids["peb"]


def test_detector_assembly_ft(app, world):
    db, ids = world
    slot = next(s for s in app.slots if s["part_serial_number"] == SLOT_SN)
    db.add_part("Slot", SLOT_SN, part_id=slot["part_id"])
    db.relate(ids["mo"], slot["part_id"])
    db.relate(ids["mo"], ids["du"], "R2M2")
    db.relate(ids["peb"], ids["det"], "V2L2Q1")
    app.user = USER
    app.select_operation_mode_reload(gui.MODE_FT)
    pump(app)
    app.optionmenu_slot_vessel.set("Vessel: 2")
    app.optionmenu_slot_layer.set("Layer: 2")
    app.optionmenu_slot_quadrant.set("Quadrant: 1")
    app.slot_glob_row_variable.set("9")
    app.slot_glob_mod_variable.set("6")
    app.button_find_slot_event_click()
    pump(app)
    assert app.ft_choices.sns == ("20WFTCM1F510001",)
    select(app.combobox_ft, "20WFTCM1F510001", app)
    app.button_add_ft_event_click()
    pump(app)
    parents = {r["part_parent"]["part_id"] for r in db.parents_of(ids["ft"])}
    assert parents == {slot["part_id"], ids["mo"], ids["du"], ids["peb"]}


def test_api_failure_is_shown_not_raised(app, world, monkeypatch):
    def down(*a, **k):
        raise gui.logic.requests.exceptions.ConnectionError("network down")

    monkeypatch.setattr(gui.util, "get_relevant_parts", down)
    app.select_operation_mode_reload(gui.MODE_PEB)
    pump(app)
    assert "network down" in app.label_info.cget("text")
    assert app.api_status == 0


def test_du_outside_slot_table_is_refused(app, world):
    """Module 0 only has slots at L1Q0: a DU can never be placed elsewhere in it."""
    db, ids = world
    du = db.add_part("Detector Unit", "20WDUBI010001")
    old_slot = db.add_part("Slot", "OLD")
    db.relate(ids["mo"], du, "R1M1")
    db.relate(ids["mo"], old_slot)
    app.user = USER
    app.select_operation_mode_reload(gui.MODE_DU)
    pump(app)
    select(app.combobox_parent, "DET", app)
    select(app.combobox_child, "20WDUBI010001", app)
    app.position_variable.set("VML2Q3")
    app.button_add_event_click()
    pump(app)
    assert "no slots at this Vessel Layer Quadrant" in app.label_info.cget("text")
    assert db.posts == [] and db.deleted == []
    assert len(db.parents_of(ids["mo"], "Slot")) == 1  # untouched
