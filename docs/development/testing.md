# Automated tests (pytest)

hgtd-tools comes with a [pytest](https://docs.pytest.org/){target="_blank"} suite for the GUI and its logic, for the scripts (hybridmatch, clever-ship, report-stats) and for the [offline mode](../getting_started/offline_mode.md). It runs completely offline against stand-ins for the ProdDB, so it needs no account, no `config_api` and no network, and it can never write to the production database.

## What is tested

| File | What it covers |
|---|---|
| `tests/test_gui_logic.py` | The Tk-free logic in `hgtd_tools/app/gui_logic.py`: fetching and filtering part lists, all assembly rules (which connections are allowed, overwrite confirmations, DU/PEB placement, slot rewiring), error handling, and the consistency of the bundled slot table. Slots and Flex Tails in detail: the FT rule (generation and length category) of every slot, choosing an FT, connecting it to slot, module, DU and PEB with the right positions, overwriting an occupied slot, rewiring and equipping a whole Detector Unit. |
| `tests/test_gui_smoke.py` | The real GUI window, driven like a user would: every operation mode, adding and deleting relations, canvas clicks, refusals and error messages. |
| `tests/test_hybridmatch.py` | The hybrid matching recommender: VBD bin edges, optimal pairing (checked against a brute-force search), both pair-then-bin sub-modes, the sensor design axis, `--hybrid-sns` and its rejection reasons, the IV fallback, and the logbook. |
| `tests/test_clever_ship.py` | `clever-ship` end to end: shipment scopes, de-duplication of overlapping roots, roots by part_id, serial number or CSV, locations and companies, and the POST read back by its tracking number. |
| `tests/test_report_stats.py` | The command line of `report-stats`: the category sets and the usage error for anything else. |
| `tests/test_offline.py` | The offline mode: the fake ProdDB file, persistence between runs, dry runs, server-like refusals, the scripts end to end on the demo dataset, and `hgtd-tools offline`. |
| `tests/test_gui_offline.py` | The real GUI in offline mode, on the demo dataset. |
| `tests/fake_proddb.py` | Not a test: the in-memory ProdDB used by the GUI and script tests. |
| `tests/fake_records.py` | Not a test: builders for realistic records on top of it (a site full of Hybrids for pairing, a complete Module, a loaded slot). |
| `tests/conftest.py` | Shared setup. Blocks all real network access during tests. |

The GUI itself is split into `gui.py` (widgets only) and `gui_logic.py` (ProdDB access and assembly rules, no tkinter). Most rules are therefore tested quickly and without a display in `test_gui_logic.py`, while `test_gui_smoke.py` checks that the window wires everything together correctly.

## Running the tests locally

Install the package with the `dev` and `gui` extras into your development environment:

```shell
pip install -e ".[dev,gui]"
```

Then, from the repository root:

```shell
pytest
```

The GUI tests open real (but invisible to you, as they close again quickly) windows, so they need tkinter and a display:

- **macOS and Windows**: nothing extra, `pytest` is enough.
- **Linux desktop**: nothing extra either.
- **Linux without a display** (lxplus over plain `ssh`, a server, a container): run them inside a virtual X server with `xvfb-run -a pytest`. `xvfb-run` comes with the `xvfb` package of your distribution.

If tkinter, customtkinter or the display is missing, the GUI tests are **skipped** and only the logic tests run. `pytest -rs` lists the skip reasons. On Linux, tkinter from the system often does not work inside conda; the `env-312-withTk-linux.yml` environment brings a working Tk.

!!! tip "Useful options"

    ```shell
    pytest -x                       # stop at the first failure
    pytest -k ft                    # only tests whose name contains "ft"
    pytest tests/test_gui_logic.py  # only the logic tests (fast, no display needed)
    pytest tests/test_hybridmatch.py tests/test_clever_ship.py  # only these scripts
    pytest -rs                      # show why tests were skipped
    ```

!!! note "Strict mode"

    Setting the environment variable `HGTD_REQUIRE_GUI_TESTS=1` turns a missing GUI stack (tkinter, customtkinter or, on Linux, the display) into an error instead of a skip. CI uses this, so a broken image cannot make the GUI tests disappear silently.

## How the fake database works

`FakeProdDB` keeps parts and part-tree relations in memory. The `db` fixture in `test_gui_logic.py` (and `world` in `test_gui_smoke.py`) installs it with pytest's [`monkeypatch`](https://docs.pytest.org/en/stable/how-to/monkeypatch.html){target="_blank"} fixture: for the duration of one test, `util.get_parents`, `util.get_children`, `util.get_relevant_parts`, `util.delete_parents`, `api.post_information`, `api.delete_information` and friends are replaced by in-memory versions, and restored automatically afterwards.

Writes are recorded instead of sent: posted payloads land in `db.posts`, deleted record IDs in `db.deleted`, and the relations are updated so later reads see them. Slots are the exception: they come from the real slot table bundled in `hgtd_tools/assets`, exactly as in the application.

The fake also replaces `api.fetch_information` and answers the read-only endpoints the scripts use: part details (`/part/{id}/`), locations, shipment companies, shipments, and the sensor VBD and IV views. Helpers built on top of them (`get_info_of_part_id`, `get_recursive_children`, `get_vbd_for_sensor_via_wafer`, the IV fallback `get_vbd_for_sensor_via_iv`, `create_shipment`, ...) therefore run unchanged. Every endpoint that was read is logged in `db.fetches`, so a test can check that something was *not* requested. An endpoint the fake does not know fails the test instead of silently returning nothing. `db.add_vbd(...)` and `db.add_sensor_ivs(...)` store a VBD or raw IV curves for a sensor; `db.shipments` holds the shipments that were posted.

`tests/fake_records.py` builds realistic data on top of the fake, with serial numbers that pass `util.check_SN_valid`:

- `hybrid_population(db)`: Hybrids waiting at Mainz, each with its Sensor, Wafer and VBD, plus every case hybridmatch must report instead of pairing (no Sensor, no Wafer, no VBD, VBD below 150 V, unknown design, IV-only VBD, already in a Module, at another site).
- `module_tree(db)`: a Module with its Module Flex, two Hybrids, Sensors and ASICs, ready to ship.
- `loaded_slot(db, slot, detector_id)`: a real slot with its Module, Detector Unit and PEB in place, ready for a Flex Tail.

As a safety net, `conftest.py` refuses every HTTP request made through `requests` and **fails** any test that tried one, even if the code under test caught the error. If you see "test tried to reach the network", a call is missing from the fake: patch the `util`/`api` function in question instead.

## Writing new tests

A logic test builds a small world, plans an operation, and checks what would be written:

```python
def test_add_module_flex_simple(db):
    mo = db.add_part("Module", "MO")
    mf = db.add_part("Module Flex", "MF")
    plan = logic.plan_add_module_flex(mf, mo, USER)
    assert plan.confirmation is None  # nothing to overwrite
    logic.execute_plan(plan)
    assert db.posts == [logic.relation_payload(mf, mo, USER)]
```

Rule violations raise `logic.RelationRefused` and should be tested with `pytest.raises(..., match="part of the message")`. Check that nothing was written in that case (`db.posts == []`).

A GUI test uses the `app` fixture (a real window with the fake database) and the helpers at the top of `test_gui_smoke.py`:

- `select(combobox, value, app)` picks a value as a user would, including the combobox callback.
- `pump(app)` processes Tk events until all background work has finished and its results are shown.
- Confirmation dialogs are answered "yes" automatically; the window's info label (`app.label_info.cget("text")`) holds what the user would read.

The `app` fixture also fails the test if any callback raised an exception, even one that only showed up in the console.

Guidelines:

- Put assembly rules and anything else that does not need a widget into `gui_logic.py`, and test it in `test_gui_logic.py`. Keep GUI tests for wiring and user flows.
- Use real serial number formats and real slots where a rule depends on them. In `test_gui_logic.py`, take the slot table from `_slots()` and a single slot from `_real_slot("V2:L2:Q1:R9:M6")`: reading the bundled table takes a few seconds, so the file reads it once per test run and the `db` fixture serves that copy. Elsewhere it is available via `util.get_relevant_parts("Slot", getFullAttributes=True, useLocal=True)`.
- `test_slot_table_maps_each_du_position_to_exactly_one_slot` checks that every position inside every DU type maps to exactly one slot, and further slot-table tests check that every slot's serial number matches its geometry and has an FT rule a real Flex Tail can meet. If you update the slot table assets and one of them fails, the table is inconsistent, not the test.

### Testing a script

Scripts are tested through their `main()` against the fake database, so argument parsing, the ProdDB calls and the output are all exercised:

- `clever-ship` takes its arguments as `main(argv)`. The test stubs only the login (`api.user_auth_cli`, `api.get_access_token`) and reads the printed payload and messages with pytest's `capsys`.
- Scripts that read `sys.argv` themselves are given one with `monkeypatch.setattr("sys.argv", [...])`. `hybridmatch` even parses it at import time; `test_hybridmatch.py` imports it once with a valid command line and then calls `hybridmatch()` and `main()` directly.
- Usage errors end in `SystemExit` with code 2: test them with `pytest.raises(SystemExit)` and check the message in `capsys.readouterr().err`.

## Fake database or offline mode?

There are two stand-ins for the ProdDB, for different jobs:

| | `FakeProdDB` (`tests/fake_proddb.py`) | offline mode (`hgtd_tools/offline.py`) |
|---|---|---|
| used by | unit tests of the GUI logic and the scripts | users, and the end-to-end tests in `test_offline.py` / `test_gui_offline.py` |
| replaces | individual `util` / `api` functions, for one test | everything behind `api.py`, for the whole process |
| data | exactly what the test builds | the demo dataset, in a JSON file |
| writes | recorded in memory (`db.posts`, `db.deleted`) | saved to the file, seen by later runs |

Use `FakeProdDB` to check a rule with a minimal, explicit world. Use offline mode to check that a whole workflow runs against realistic data. In `test_offline.py`, the `db_file` fixture gives every test its own copy of the demo dataset and switches offline mode on with `monkeypatch`, so nothing leaks into other tests.

## In CI

The `pytest` job in `.gitlab-ci.yml` runs the whole suite on every merge request and every push to `master`:

- It runs in the `test` stage but starts immediately (`needs: []`), in parallel with the other jobs, and takes a few minutes.
- It uses the same `python:3.12` image as the `pre-commit` job, installs `xvfb`, and runs `xvfb-run -a pytest` in strict mode.
- Results are uploaded as a JUnit report, so failing tests appear directly in the merge request widget.
- It needs no secrets, so it also runs for merge requests coming from forks.
- Like the other `test`-stage jobs, it is skipped for commits whose message contains `[skip report]`, and it does not run in scheduled pipelines. Use `[skip report]` only for commits that do not change any code.

*Last updated: {{ last_updated }}*
