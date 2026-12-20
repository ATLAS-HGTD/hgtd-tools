"""The real GUI in offline mode, on the demo dataset (no fakes patched in).

Needs tkinter, customtkinter and a display, like test_gui_smoke.py: run
`xvfb-run -a pytest` on a headless Linux machine.
"""

import os
import sys
import threading
import time

import pytest

from hgtd_tools import offline, util

if os.environ.get("HGTD_REQUIRE_GUI_TESTS"):
    import customtkinter  # noqa: F401 # fail loudly if the GUI stack is missing

    if sys.platform.startswith("linux") and not os.environ.get("DISPLAY"):
        raise RuntimeError("HGTD_REQUIRE_GUI_TESTS is set but there is no DISPLAY (use xvfb-run)")
else:
    pytest.importorskip("customtkinter")
    if sys.platform.startswith("linux") and not os.environ.get("DISPLAY"):
        pytest.skip("no display (on headless Linux use xvfb-run)", allow_module_level=True)

from hgtd_tools.app import gui  # noqa: E402


def pump(app, until=lambda: True, timeout=20.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        app.update()
        busy = any(t.daemon and t.is_alive() for t in threading.enumerate())
        if not busy and app._ui_queue.empty() and until():
            app.update()
            return
        time.sleep(0.01)
    raise AssertionError("GUI did not settle")


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv(offline.ENV_FLAG, "1")
    monkeypatch.setenv(offline.ENV_DB, str(tmp_path / "offline_proddb.json"))
    monkeypatch.setattr(offline, "_forced", None)
    monkeypatch.setattr(offline, "_backend", None)
    errors = []
    monkeypatch.setattr(gui.traceback, "print_exc", lambda *a, **k: errors.append("worker"))
    a = gui.App()
    a.report_callback_exception = lambda *exc: errors.append(exc)
    pump(a)
    yield a
    a.destroy()
    assert errors == []


def test_offline_gui_loads_the_demo_data_and_writes_to_it(app):
    assert "OFFLINE" in app.title()
    assert len(app.ma_choices["Module"].sns) > 20

    user, response = gui.logic.login("jdoe", "any password", "")
    assert (user, response) == ("jdoe", "200, OK (offline)")
    app.user = user

    app.select_operation_mode_reload(gui.MODE_FT)
    pump(app)
    app.optionmenu_slot_vessel.set("Vessel: 2")
    app.optionmenu_slot_layer.set("Layer: 2")
    app.optionmenu_slot_quadrant.set("Quadrant: 1")
    app.slot_glob_row_variable.set("9")
    app.slot_glob_mod_variable.set("6")
    app.button_find_slot_event_click()
    pump(app)
    ft = "20WFTCM1F51001"  # demo FT of this slot's length category
    assert ft in app.ft_choices.sns
    app.combobox_ft.set(ft)
    app.combobox_ft._command(ft)
    pump(app)
    app.button_add_ft_event_click()
    pump(app)

    (ft_part,) = [p for p in util.get_relevant_parts("Flex Tail")[0] if p["serial_number"] == ft]
    parents = {
        (r["part_parent"]["serial_number"], r["position"])
        for r in util.get_parents(ft_part["part_id"])[0]
    }
    assert parents == {
        ("V2:L2:Q1:R9:M6", ""),
        ("20WMOMP1000101", ""),
        ("20WDUMM1BO0501", "R2M2"),
        ("20WPEHM1G3B001", "R2M2"),  # local position RxMy, as on the DU
    }
