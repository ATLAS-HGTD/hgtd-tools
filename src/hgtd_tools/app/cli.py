from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from importlib import metadata

__version__ = metadata.version("hgtd_tools")

COMMANDS = {"gui", "check", "offline"}


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="hgtd-tools",
        description="Tools for the HGTD production database.",
    )
    p.add_argument("--version", action="version", version=f"hgtd-tools {__version__}")
    p.add_argument(
        "--offline",
        action="store_true",
        help="work on the local fake ProdDB instead of the real one (same as "
        "setting HGTD_TOOLS_OFFLINE=1); nothing is sent to the ProdDB",
    )

    sub = p.add_subparsers(dest="command")

    # gui (default)
    _ = sub.add_parser("gui", help="Launch the graphical interface (default).")

    # check
    _ = sub.add_parser("check", help="Verify ProdDB API connectivity and tool version.")

    # offline
    off = sub.add_parser(
        "offline",
        help="Manage the fake ProdDB of the offline mode, or run a script against it.",
        description=(
            "Offline mode answers every ProdDB request from a local fake database "
            "(a JSON file, created from a demo dataset on first use). Enable it for "
            "any tool with the environment variable HGTD_TOOLS_OFFLINE=1, or use "
            "`hgtd-tools offline run <script> ...`."
        ),
    )
    off_sub = off.add_subparsers(dest="offline_command", required=True)
    _ = off_sub.add_parser("status", help="Show where the fake ProdDB is and what it holds.")
    _ = off_sub.add_parser("reset", help="Recreate the fake ProdDB from the demo dataset.")
    run = off_sub.add_parser(
        "run",
        help="Run any hgtd-tools script in offline mode, e.g. "
        "`hgtd-tools offline run clever-ship 28833 -u me --from mainz --to cern --company dhl`.",
    )
    run.add_argument("script", help="script name, e.g. hybridmatch, clever-ship, tree, gui")
    run.add_argument("args", nargs=argparse.REMAINDER, help="arguments for the script")
    for sp in off_sub.choices.values():  # on the parser too, argparse would reset it
        sp.add_argument(
            "--db",
            default=None,
            metavar="PATH",
            help="fake ProdDB file to use (default: $HGTD_TOOLS_OFFLINE_DB or "
            "offline_proddb.json in the local folder)",
        )
    return p


def _scripts():
    """{name: entry point} of this package's console scripts."""
    eps = metadata.entry_points(group="console_scripts")
    return {
        ep.name: ep for ep in eps if ep.value.startswith("hgtd_tools.") and ep.name != "hgtd-tools"
    }


def _offline_main(args) -> int:
    from hgtd_tools import offline

    offline.enable(args.db)

    if args.offline_command == "status":
        path = offline.db_path()
        if not path.exists():
            print(f"fake ProdDB: {path} (not created yet; the first offline request creates it)")
            return 0
        summary = offline.backend().summary()
        print(f"fake ProdDB: {path}")
        print("parts: " + ", ".join(f"{k} {n}" for k, n in summary["parts"].items()))
        print(f"relations: {summary['relations']}, shipments: {summary['shipments']}")
        return 0

    if args.offline_command == "reset":
        print(f"fake ProdDB recreated from the demo dataset: {offline.reset()}")
        return 0

    # run
    script = args.script
    if script in ("gui", "hgtd-tools-gui"):
        from hgtd_tools.app.gui import run_gui

        run_gui()
        return 0
    scripts = _scripts()
    if script not in scripts:
        print(
            f"unknown script '{script}'; choose from: gui, {', '.join(sorted(scripts))}",
            file=sys.stderr,
        )
        return 2
    sys.argv = [script, *args.args]
    result = scripts[script].load()()  # some scripts parse sys.argv on import
    return int(result or 0)


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    # default to `gui` when the user just types `hgtd-tools`
    if argv is None:
        argv = sys.argv[1:]
    argv = list(argv)
    first = next((a for a in argv if a != "--offline"), None)
    if first not in COMMANDS | {"-h", "--help", "--version"}:
        argv.insert(argv.index(first) if first is not None else len(argv), "gui")
    args = parser.parse_args(argv)

    if args.offline:
        from hgtd_tools import offline

        offline.enable()

    if args.command == "offline":
        return _offline_main(args)

    if args.command == "gui":
        from hgtd_tools.app.gui import run_gui

        run_gui()
        return 0

    if args.command == "check":
        from hgtd_tools import api, offline, util

        try:
            upstream, txt = api.get_version()
        except Exception as e:
            print(f"[ERROR] Could not reach version endpoint: {e}", file=sys.stderr)
            return 2
        print(f"hgtd-tools local version: {__version__}")
        print(f"hgtd-tools upstream version: {upstream} ({txt})")
        try:
            util.get_manufacturers()
            print("ProdDB API: OK" + (" (offline, fake ProdDB)" if offline.is_enabled() else ""))
            return 0
        except Exception as e:
            print(f"[ERROR] ProdDB API unreachable: {e}", file=sys.stderr)
            return 2

    parser.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
