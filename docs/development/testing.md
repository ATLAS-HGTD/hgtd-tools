# Automated tests (pytest)

hgtd-tools comes with a [pytest](https://docs.pytest.org/){target="_blank"} suite for the GUI and its logic. It runs completely offline against a small in-memory stand-in for the ProdDB, so it needs no account, no `config_api` and no network, and it can never write to the production database.

## What is tested

| File | What it covers |
|---|---|
| `tests/test_gui_logic.py` | The Tk-free logic in `hgtd_tools/app/gui_logic.py`: fetching and filtering part lists, all assembly rules (which connections are allowed, overwrite confirmations, DU/PEB placement, FT requirements, slot rewiring), error handling, and a consistency check of the bundled slot table. |
| `tests/test_gui_smoke.py` | The real GUI window, driven like a user would: every operation mode, adding and deleting relations, canvas clicks, refusals and error messages. |
| `tests/fake_proddb.py` | Not a test: the in-memory ProdDB used by both files above. |
| `tests/conftest.py` | Shared setup. Blocks all real network access during tests. |

The GUI itself is split into `gui.py` (widgets only) and `gui_logic.py` (ProdDB access and assembly rules, no tkinter). Most rules are therefore tested quickly and without a display in `test_gui_logic.py`, while `test_gui_smoke.py` checks that the window wires everything together correctly.

## Running the tests locally

Install the package with the `gui` and `test` extras into your development environment:

```shell
pip install -e ".[gui,test]"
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
    pytest -rs                      # show why tests were skipped
    ```

!!! note "Strict mode"

    Setting the environment variable `HGTD_REQUIRE_GUI_TESTS=1` turns a missing GUI stack (tkinter, customtkinter or, on Linux, the display) into an error instead of a skip. CI uses this, so a broken image cannot make the GUI tests disappear silently.

## How the fake database works

`FakeProdDB` keeps parts and part-tree relations in memory. The `db` fixture in `test_gui_logic.py` (and `world` in `test_gui_smoke.py`) installs it with pytest's [`monkeypatch`](https://docs.pytest.org/en/stable/how-to/monkeypatch.html){target="_blank"} fixture: for the duration of one test, `util.get_parents`, `util.get_children`, `util.get_relevant_parts`, `util.delete_parents`, `api.post_information`, `api.delete_information` and friends are replaced by in-memory versions, and restored automatically afterwards.

Writes are recorded instead of sent: posted payloads land in `db.posts`, deleted record IDs in `db.deleted`, and the relations are updated so later reads see them. Slots are the exception: they come from the real slot table bundled in `hgtd_tools/assets`, exactly as in the application.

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
- Use real serial number formats and real slots where a rule depends on them; the slot table is available offline via `util.get_relevant_parts("Slot", getFullAttributes=True, useLocal=True)`.
- `test_slot_table_maps_each_du_position_to_exactly_one_slot` checks that every position inside every DU type maps to exactly one slot. If you update the slot table assets and this test fails, the table is inconsistent, not the test.

## In CI

The `pytest` job in `.gitlab-ci.yml` runs the whole suite on every merge request and every push to `master`:

- It runs in the `test` stage but starts immediately (`needs: []`), in parallel with the other jobs, and takes a few minutes.
- It uses the same `python:3.12` image as the `pre-commit` job, installs `xvfb`, and runs `xvfb-run -a pytest` in strict mode.
- Results are uploaded as a JUnit report, so failing tests appear directly in the merge request widget.
- It needs no secrets, so it also runs for merge requests coming from forks.
- Like the other `test`-stage jobs, it is skipped for commits whose message contains `[skip report]`, and it does not run in scheduled pipelines. Use `[skip report]` only for commits that do not change any code.

*Last updated: {{ last_updated }}*
