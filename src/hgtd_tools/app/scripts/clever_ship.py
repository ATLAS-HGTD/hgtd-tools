#!/usr/bin/env python3
"""Prepare or send an HGTD shipment for one or more part subtrees.

Each root can be given as a part_id or as a serial number plus the kind of part
it belongs to; several roots may be combined, comma-separated, and are
deduplicated (a part reachable from two roots is shipped once). Roots can also be
read from a prepared one-column CSV (--csv): header serial_number, whose values
are resolved against the ProdDB, or header part_id together with
--skip-existence-check, whose values are used as given without any lookup.

By default the shipment contains each root itself plus every recursive child.
Pass --no-children to ship only the roots, and --without-parent to leave the
roots off while keeping their descendants.

Each shipment item's comment is taken automatically from the part's
comment_description; it is never typed by hand. Parts obtained by traversal whose
record lacks the field are completed from /part/{id}/ unless
--no-fetch-part-comments is given. Roots resolved from a serial number are
shipped with exactly the fields of the parts table they were resolved from, so
no /part/{id}/ request is made for them — with --no-children that is what turns a
large --csv into a single table download instead of one request per part.

The shipment is POSTed to the ProdDB unless --dry-run is passed, in which case
the payload is printed and nothing is written. A shipment cannot be created as
Received — use receive-shipment for that, which is what moves the parts.

Examples:
    # dry run, default scope: root + all descendants
    clever-ship 28833 -u anstein --from ihep --to ijclab --company dhl --dry-run
    clever-ship 28816 -u anstein --from mainz --to test --company ups --dry-run

    # two roots, comma-separated, descendants only
    clever-ship 28833,28834 -u anstein --without-parent \\
        --from cern --to ihep --company dhl --list --dry-run

    # several serial numbers of the same kind
    clever-ship --sn 20WMO...01,20WMO...02 --kind Module -u anstein \\
        --from ihep --to ijclab --company dhl --dry-run

    # serial numbers read from a one-column CSV (header: serial_number)
    clever-ship --csv sns.csv --kind Module -u anstein \\
        --from ihep --to ijclab --company dhl --dry-run

    # same CSV, kind looked up per SN (every kind is tried)
    clever-ship --csv sns.csv -u anstein --from ihep --to ijclab \\
        --company dhl --dry-run

    # CSV of part_ids (header: part_id) shipped as given: no DB lookup at all
    clever-ship --csv part_ids.csv --skip-existence-check -u anstein \\
        --from ihep --to ijclab --company dhl --dry-run

    # single part, nothing else
    clever-ship 28833 -u anstein --no-children --from mainz --to test \\
        --company ups --dry-run

    # many roots, roots only: one table download, no per-part fetch
    clever-ship --csv all_FTs_SNs.csv --no-children --kind "Flex Tail" -u anstein \\
        --from mainz --to cern --company dhl --dry-run

    # many roots, roots only: one table download, no per-part fetch
    clever-ship --csv Mainz_FTs_by_car.csv --no-children --kind "Flex Tail" -u anstein \\
        --from cern --to mainz --company astra --dry-run

    # actually POST it
    clever-ship 28833,28834 -u anstein --from ihep --to ijclab --company dhl \\
        --tracking-number trkDHL08193 --date 2026-11-07

Exit codes: 0 success, 1 runtime/API failure, 2 bad usage.
"""

import argparse
import csv
import json
import sys
from datetime import datetime
from pathlib import Path

from hgtd_tools import api, data, util

AUTO_TRACKING_PREFIX = "auto"

#: column --csv requires by default; matched case-insensitively, spaces trimmed
CSV_SN_COLUMN = "serial_number"

#: column --csv requires together with --skip-existence-check
CSV_PART_ID_COLUMN = "part_id"


def _split_csv(text):
    """'a, b,,c' -> ['a', 'b', 'c'] — tolerates spaces and stray commas."""
    return [tok.strip() for tok in str(text).split(",") if tok.strip()]


def _parse_part_ids(values, parser):
    """Flatten nargs='*' positional values, each possibly comma-separated."""
    ids = []
    for chunk in values:
        for tok in _split_csv(chunk):
            try:
                ids.append(int(tok))
            except ValueError:
                parser.error(
                    f"invalid part_id '{tok}' (expected comma-separated integers, e.g. 28833,28834)"
                )
    return ids


def _parse_sns(value, parser):
    """Split --sn into a list of serial numbers; [] when the flag is absent."""
    if value is None:
        return []
    sns = _split_csv(value)
    if not sns:
        parser.error("--sn was given but contains no serial numbers")
    return sns


def _dedupe_sns(sns, quiet=False):
    """Drop repeated serial numbers, keeping the first occurrence."""
    seen, unique = set(), []
    for sn in sns:
        if sn in seen:
            if not quiet:
                print(
                    f"warning: serial number '{sn}' given more than once; using it once",
                    file=sys.stderr,
                )
            continue
        seen.add(sn)
        unique.append(sn)
    return unique


def _read_id_csv(path, parser, column=CSV_SN_COLUMN):
    """Values from a one-column CSV whose header is `column`.

    `column` is 'serial_number' normally and 'part_id' under
    --skip-existence-check: the file then holds part_ids, not serial numbers, and
    is checked for that up front so a serial-number file cannot silently be read
    as part_ids.

    Tolerates a UTF-8 BOM, surrounding spaces, blank lines, trailing commas and
    lines starting with '#'. Everything else is a usage error (exit code 2),
    reported with the offending line number: this file drives what gets
    shipped, so a typo must not silently select the wrong parts.
    """
    csv_path = Path(path)
    try:
        text = csv_path.read_text(encoding="utf-8-sig")
    except OSError as e:
        parser.error(f"--csv: cannot read '{path}': {e.strerror or e}")

    rows = list(csv.reader(text.splitlines()))
    rows = [(i, row) for i, row in enumerate(rows, start=1) if any(c.strip() for c in row)]
    if not rows:
        parser.error(f"--csv: '{path}' is empty (expected a header '{column}')")

    header_lineno, header = rows[0]
    header = [c.strip() for c in header]
    if not header or header[0].lower() != column:
        found = ", ".join(repr(c) for c in header) or "an empty line"
        other = CSV_PART_ID_COLUMN if column == CSV_SN_COLUMN else CSV_SN_COLUMN
        hint = ""
        if header and header[0].lower() == other:
            hint = f"; this file is a '{other}' file — " + (
                "drop --skip-existence-check to look the serial numbers up"
                if other == CSV_SN_COLUMN
                else "add --skip-existence-check to pass part_ids through"
            )
        parser.error(
            f"--csv: '{path}' line {header_lineno}: first row must be the header "
            f"'{column}' (found {found}){hint}"
        )
    if len(header) > 1:
        extra = ", ".join(repr(c) for c in header[1:])
        parser.error(
            f"--csv: '{path}' line {header_lineno}: expected exactly one column, "
            f"'{column}'; unexpected column(s): {extra}"
        )

    values = []
    for lineno, row in rows[1:]:
        if row and row[0].strip().startswith("#"):
            continue
        if len(row) > 1 and any(c.strip() for c in row[1:]):
            parser.error(
                f"--csv: '{path}' line {lineno}: expected exactly one column, "
                f"'{column}'; found {len(row)} non-empty column(s)"
            )
        value = row[0].strip() if row else ""
        if not value:
            continue
        if column == CSV_PART_ID_COLUMN and not value.isdigit():
            parser.error(
                f"--csv: '{path}' line {lineno}: '{value}' is not a part_id "
                f"(the '{column}' column needs integers; serial numbers are "
                "resolved only when --skip-existence-check is off)"
            )
        values.append(value)

    if not values:
        parser.error(
            f"--csv: '{path}' contains a header but no "
            f"{'part_ids' if column == CSV_PART_ID_COLUMN else 'serial numbers'}"
        )
    return values


def build_parser():
    p = argparse.ArgumentParser(
        prog="clever-ship",
        description="Prepare or send an HGTD shipment for a part tree.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__.split("Examples:", 1)[1].strip(),
    )

    root = p.add_argument_group("root selection")
    root.add_argument(
        "roots",
        nargs="*",
        default=[],
        metavar="PART_ID[,PART_ID...]",
        help="root part_id(s), comma-separated (e.g. 28833,28834); may be combined with --sn/--csv",
    )
    root.add_argument(
        "--sn",
        default=None,
        metavar="SN[,SN...]",
        help="root serial number(s), comma-separated (e.g. 20WMO...01,20WMO...02); requires --kind",
    )
    root.add_argument(
        "--csv",
        default=None,
        metavar="PATH",
        help="read root serial numbers from a CSV file with one column, "
        f"header '{CSV_SN_COLUMN}' (one SN per line); combined with "
        "--sn and the positional part_ids. Every SN must exist in the "
        "ProdDB. Uses --kind when given, otherwise tries every kind of "
        f"part for each SN. With --skip-existence-check the header must "
        f"be '{CSV_PART_ID_COLUMN}' and the column holds part_ids",
    )
    root.add_argument(
        "--kind",
        default=None,
        metavar="KoP",
        help='kind of part the serial numbers belong to (e.g. "Detector"); '
        "applies to every --sn and --csv SN and is used only to resolve "
        "the part_ids",
    )
    root.add_argument(
        "--skip-existence-check",
        dest="skip_existence_check",
        action="store_true",
        help="do not look serial numbers up in the ProdDB: pass them through "
        "as part_ids (numeric only, no API request, much faster for a "
        f"large --csv, whose header must then be '{CSV_PART_ID_COLUMN}' "
        f"instead of '{CSV_SN_COLUMN}'). Nothing then verifies that the "
        "parts exist; also lifts the --kind requirement for --sn",
    )

    scope = p.add_argument_group("shipment scope")
    scope.add_argument(
        "--no-children",
        dest="children",
        action="store_false",
        help="ship only the part itself, without its recursive children; roots "
        "resolved from a serial number are then taken from the parts table "
        "already downloaded, without a per-part request "
        "(default: include all children)",
    )
    scope.add_argument(
        "--without-parent",
        dest="include_root",
        action="store_false",
        help="leave the root part off the shipment and only ship its "
        "descendants (default: include the root)",
    )
    scope.add_argument(
        "--child-kind",
        default="all",
        metavar="KoP",
        help="only follow children of this kind (default: all — unrelated to --kind)",
    )
    scope.add_argument(
        "--max-depth",
        type=int,
        default=None,
        metavar="N",
        help="stop N levels below the root (default: unlimited)",
    )

    ship = p.add_argument_group("shipment fields")
    ship.add_argument(
        "--from",
        dest="from_location",
        required=True,
        metavar="LOC",
        help="origin: shortname (ihep, ijclab, cern, ...), location_id or location_name",
    )
    ship.add_argument(
        "--to",
        dest="to_location",
        required=True,
        metavar="LOC",
        help="destination: shortname, location_id or location_name",
    )
    ship.add_argument(
        "--company",
        required=True,
        metavar="COMPANY",
        help="shipment company: company_id or name (dhl, ups, astra, car, train, plane)",
    )
    ship.add_argument(
        "--tracking-number",
        default=None,
        metavar="TEXT",
        help="tracking number; generated if omitted. Must be "
        "unique: util.create_shipment reads the record back "
        "by this value.",
    )
    ship.add_argument(
        "--date",
        dest="shipment_date",
        default=None,
        metavar="YYYY-MM-DD",
        help="shipment date (default: today)",
    )
    ship.add_argument(
        "--status",
        default="Created",
        choices=data.SHIPMENT_STATUSES,
        help="shipment status at creation: Created, Shipped or Cancel "
        "(Received is refused — use receive-shipment, which is what "
        "moves the parts to the destination).",
    )
    ship.add_argument("--edh-link", default=None, metavar="URL", help="EDH link")
    ship.add_argument(
        "--no-fetch-part-comments",
        dest="fetch_part_comments",
        action="store_false",
        help="do not fetch /part/{id}/ for parts whose record lacks "
        "comment_description; their items get an empty comment. Serial-number "
        "roots are never fetched, their items always come from the parts table "
        "(default: fetch)",
    )
    ship.add_argument("--from-contact", default=None, metavar="NAME")
    ship.add_argument("--from-contact-email", default=None, metavar="EMAIL")
    ship.add_argument("--to-contact", default=None, metavar="NAME")
    ship.add_argument("--to-contact-email", default=None, metavar="EMAIL")

    out = p.add_argument_group("output")
    out.add_argument(
        "--list",
        dest="list_parts",
        action="store_true",
        help="list the parts that would be shipped (to stderr)",
    )
    out.add_argument(
        "--list-file",
        default=None,
        metavar="PATH",
        help="write the part list to PATH (SN and part_id per line)",
    )
    out.add_argument(
        "--payload-file", default=None, metavar="PATH", help="write the JSON payload to PATH"
    )
    out.add_argument(
        "--dry-run",
        action="store_true",
        help="do everything except the POST: print the payload and "
        "exit (default: POST the shipment)",
    )
    p.add_argument("--quiet", action="store_true", help="suppress the summary on stderr")

    auth = p.add_argument_group("authentication")
    auth.add_argument(
        "-u",
        "--user-name",
        dest="user_name",
        required=True,
        help="Your CERN user name (used for authentication).",
    )
    auth.add_argument(
        "--local-folder",
        dest="local_folder",
        default=None,
        help="Path holding temporary DB data and the cached token. "
        "Default: ~/.hgtd_tools/local_info, falling back to "
        "./local_info in the current working directory.",
    )
    return p


# --- resolution helpers


def _resolve_location(value):
    """Location dict for a shortname, a location_id, or a location_name.

    Shortnames come from data.relevant_location_IDs_by_shortname (ihep,
    ijclab, cern, ...) and are matched case-insensitively, so "IHEP" and
    "ihep" are the same. Numeric values are treated as location_ids, anything
    else as an exact location_name.
    """
    text = str(value).strip()
    if not text:
        raise RuntimeError("empty location given")

    shortnames = data.relevant_location_IDs_by_shortname
    cache = {}

    def _locations():
        if "all" not in cache:
            cache["all"], _ = util.get_locations()
        return cache["all"]

    def _by_id(loc_id):
        for loc in _locations():
            if int(loc["location_id"]) == int(loc_id):
                return loc
        return None

    key = text.lower()

    # 1. shortname
    if key in shortnames:
        loc = _by_id(shortnames[key])
        if loc is None:
            raise RuntimeError(
                f"shortname '{value}' maps to location_id "
                f"{shortnames[key]}, which the ProdDB does not return"
            )
        return loc

    # 2. numeric id
    if text.isdigit():
        loc = _by_id(int(text))
        if loc is None:
            raise RuntimeError(f"no location with location_id {text}")
        return loc

    # 3. exact name, case-insensitive
    matches = [loc for loc in _locations() if str(loc.get("location_name", "")).lower() == key]
    if len(matches) == 1:
        return matches[0]
    if not matches:
        known = ", ".join(sorted(shortnames))
        raise RuntimeError(
            f"no location '{value}'; known shortnames: {known} "
            "(a location_id or exact location_name also works)"
        )
    raise RuntimeError(
        f"location '{value}' is ambiguous: ids {[int(m['location_id']) for m in matches]}"
    )


def _resolve_company(value, allow_offline_fallback=True):
    """Company id for a company_id or a name (case-insensitive).

    Companies come from the ProdDB via util.get_shipment_companies()
    (/shipmentcomany — the route is misspelled server-side). If that request
    fails, data.SHIPMENT_COMPANIES is used as a documented fallback and a
    warning is printed, so an endpoint problem degrades instead of aborting.
    """
    text = str(value).strip()

    pairs = None
    source = "ProdDB"
    getter = getattr(util, "get_shipment_companies", None)
    if getter is not None:
        try:
            companies, _ = getter()
            pairs = [
                (int(c["company_id"]), str(c.get("name", "")))
                for c in companies
                if str(c.get("is_record_deleted", "F")) == "F"
            ]
        except Exception as e:
            if not allow_offline_fallback:
                raise
            print(
                f"warning: could not fetch shipment companies ({e}); "
                "falling back to data.SHIPMENT_COMPANIES",
                file=sys.stderr,
            )
    if pairs is None:
        pairs = list(data.SHIPMENT_COMPANIES.items())
        source = "data.SHIPMENT_COMPANIES"

    if text.isdigit():
        cid = int(text)
        if cid in {c for c, _ in pairs}:
            return cid
        available = ", ".join(f"{n} ({i})" for i, n in pairs)
        raise RuntimeError(f"unknown company_id {cid} (source: {source}); available: {available}")

    matches = [(cid, name) for cid, name in pairs if name.lower() == text.lower()]
    if len(matches) == 1:
        return matches[0][0]
    if not matches:
        available = ", ".join(f"{name} ({cid})" for cid, name in pairs)
        raise RuntimeError(
            f"no shipment company named '{value}' (source: {source}); available: {available}"
        )
    raise RuntimeError(f"company name '{value}' is ambiguous: ids {[cid for cid, _ in matches]}")


def _auto_tracking_number():
    """Unique tracking number, e.g. auto-20261108-212447-837356.

    Microsecond suffix: create_shipment reads the record back by this value,
    so two runs in the same second must not collide.
    """
    return f"{AUTO_TRACKING_PREFIX}-{datetime.now():%Y%m%d-%H%M%S-%f}"


def _scope_label(args):
    """Short human label for the shipment scope, used in the summary."""
    if not args.children:
        return "part only"
    if args.include_root:
        return "part + all descendants"
    return "descendants only"


def _kinds_to_search(kind):
    """Kinds of part a SN is looked up in: the given one, or all of them."""
    if kind is not None:
        return [kind]
    return sorted(data.KoPID_from_partKoPName)


def _exact_sn_matches(parts, sn):
    """Parts whose serial_number equals sn.

    Mirrors util.resolve_part_id_by_sn: select_parts(sn_does_include=...) is a
    substring filter, so the exact comparison has to be repeated here.
    """
    return [p for p in parts if str(p.get("serial_number")) == str(sn)]


def _table_for_kind(kind, parts_table):
    """(parts, responseText) for one kind, fetched at most once per run.

    A single --csv can hold hundreds of SNs; resolve_part_id_by_sn fetches
    /partslistbykop/{KoP_ID}/ on every call, so calling it per SN means one full
    table download per SN. Fetching each kind's table once and matching locally
    is the same lookup, done once.
    """
    if kind not in parts_table:
        try:
            parts_table[kind] = util.get_relevant_parts(kind)
        except KeyError:
            raise RuntimeError(
                f"unknown kind of part '{kind}' for the SN lookup; choose from: "
                f"{', '.join(sorted(data.KoPID_from_partKoPName))}"
            ) from None
        except Exception as e:
            raise RuntimeError(
                f"could not load parts of kind '{kind}': {type(e).__name__}: {e}"
            ) from e
    return parts_table[kind]


def _resolve_sns(sns, kind, skip_existence_check=False):
    """([(sn, part_id, kind)], {part_id: row}) for the serial numbers.

    The second element holds the rows of the parts table(s) already downloaded
    during resolution, keyed by part_id. Callers may use them in place of a
    per-part /part/{id}/ request: they are the records the SN was resolved from,
    so their fields (serial_number, comment_description, ...) are exactly what
    the DB returned for that part.

    With skip_existence_check the values are passed through as part_ids without
    any API request: the fast path for a --csv whose column is `part_id` (or for
    SNs verified out of band). Nothing then checks that the part exists, so a
    typo surfaces later, as an empty selection or a failed traversal, instead of
    naming the value.

    Otherwise each value is verified against the ProdDB, batched per kind: the
    parts table of a kind is downloaded once per run, and an unknown or
    ambiguous SN is reported before anything is shipped. Deleted parts are not
    considered, as util.get_relevant_parts filters them.
    """
    if skip_existence_check:
        # the CSV reader has already rejected non-numeric values; values given
        # via --sn are checked here, since --kind is not required in this mode
        resolved = []
        for value in sns:
            if not value.isdigit():
                raise RuntimeError(
                    f"--skip-existence-check takes part_ids, but '{value}' is not "
                    "numeric; drop the flag to resolve serial numbers instead"
                )
            resolved.append((value, int(value), None))
        return resolved, {}

    parts_table = {}
    resolved, rows_by_pid = [], {}
    for sn in sns:
        by_pid = {}
        for candidate in _kinds_to_search(kind):
            parts, _ = _table_for_kind(candidate, parts_table)
            exact = _exact_sn_matches(parts, sn)
            if len(exact) > 1:
                raise RuntimeError(
                    f"Serial number '{sn}' of kind '{candidate}' is ambiguous: "
                    f"part_ids {[int(p['part_id']) for p in exact]}"
                )
            if exact:
                by_pid.setdefault(int(exact[0]["part_id"]), []).append(candidate)
                rows_by_pid.setdefault(int(exact[0]["part_id"]), exact[0])
        if not by_pid:
            where = f"kind '{kind}'" if kind is not None else "any kind of part"
            hint = "" if kind is not None else "; pass --kind to say which parts table to search"
            raise RuntimeError(f"No part with serial number '{sn}' of {where}{hint}")
        if len(by_pid) > 1:
            detail = "; ".join(
                f"part_id {pid}: {', '.join(kinds)}" for pid, kinds in sorted(by_pid.items())
            )
            raise RuntimeError(f"serial number '{sn}' is ambiguous ({detail}); pass --kind")
        pid = next(iter(by_pid))
        resolved.append((sn, pid, by_pid[pid][0]))
    return resolved, rows_by_pid


def _resolve_roots(args):
    """Part ids for all requested roots, deduplicated, order preserved."""
    ids = [int(r) for r in args.roots]

    sns = list(args.sn) + [sn for sn in getattr(args, "csv_ids", []) if sn not in args.sn]
    # rows of the parts table(s) already downloaded while resolving the SNs,
    # keyed by part_id; used instead of a /part/{id}/ request where possible
    args.resolved_rows = {}
    if sns:
        resolved, args.resolved_rows = _resolve_sns(
            sns, args.kind, skip_existence_check=args.skip_existence_check
        )
        for sn, pid, matched_kind in resolved:
            if not args.quiet:
                origin = matched_kind or "part_id as given"
                print(f"resolved {sn} ({origin}) -> part_id {pid}", file=sys.stderr)
            ids.append(int(pid))

    seen, unique = set(), []
    for pid in ids:
        if pid in seen:
            print(f"warning: part_id {pid} given more than once; using it once", file=sys.stderr)
            continue
        seen.add(pid)
        unique.append(pid)
    return unique


def _gather_parts(args, root_ids):
    """Parts to ship across all roots, deduplicated by part_id.

    With --no-children a root whose row was already downloaded during SN
    resolution is taken from there instead of being fetched from /part/{id}/
    again; that is what makes a large --csv cheap.

    Returns (parts, per_root_counts, skipped_duplicates). Overlapping roots
    (one root contained in another's subtree) are the common source of
    duplicates; the part is shipped once.
    """
    collected, seen = [], set()
    per_root = {}
    skipped = 0

    resolved_rows = getattr(args, "resolved_rows", {})
    args.reused_from_table = set()
    for root_id in root_ids:
        if not args.children:
            row = resolved_rows.get(int(root_id))
            if row is not None:
                # already in hand: the row the SN was resolved from, so no
                # /part/{id}/ request is needed
                batch = [row]
                args.reused_from_table.add(int(root_id))
            else:
                batch = [util.get_info_of_part_id(root_id)[0]]
        else:
            batch = util.get_recursive_children(
                root_id,
                ofKind=args.child_kind,
                max_depth=args.max_depth,
                include_parent=args.include_root,
            )
        kept = 0
        for p in batch:
            pid = int(p["part_id"])
            if pid in seen:
                skipped += 1
                continue
            seen.add(pid)
            collected.append(p)
            kept += 1
        per_root[root_id] = kept

    return collected, per_root, skipped


def _format_parts(parts):
    """One 'SN<TAB>part_id N' line per part, for --list/--list-file."""
    return [f"{p.get('serial_number') or '?'}\tpart_id {p['part_id']}" for p in parts]


def _write_lines(path, lines):
    """Write lines to path as UTF-8, creating parent directories."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _check_date(parser, value, flag):
    """Reject a value that is not YYYY-MM-DD, naming the flag in the error."""
    if value is None:
        return
    try:
        datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        parser.error(f"{flag} must be YYYY-MM-DD")


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.status == "Received":
        parser.error(
            "a shipment cannot be created as Received; create it as "
            "Created/Shipped and use receive-shipment to receive it "
            "(that is what moves the parts and sets the reception date)"
        )
    args.roots = _parse_part_ids(args.roots, parser)
    args.sn = _dedupe_sns(_parse_sns(args.sn, parser), quiet=args.quiet)
    # with --skip-existence-check the CSV holds part_ids, so its header must be
    # `part_id`; otherwise it holds serial numbers and must be `serial_number`
    args.csv_ids = _dedupe_sns(
        _read_id_csv(
            args.csv,
            parser,
            column=CSV_PART_ID_COLUMN if args.skip_existence_check else CSV_SN_COLUMN,
        )
        if args.csv is not None
        else [],
        quiet=args.quiet,
    )
    # a value given both ways is used once, keeping the explicit --sn entry
    overlap = set(args.sn) & set(args.csv_ids)
    if overlap:
        if not args.quiet:
            print(
                "warning: serial number(s) given both via --sn and --csv: "
                + ", ".join(sorted(overlap))
                + "; using them once",
                file=sys.stderr,
            )
        args.csv_ids = [v for v in args.csv_ids if v not in overlap]

    # --- root selection
    if not args.sn and not args.csv_ids and args.kind is not None:
        parser.error(
            "--kind only resolves serial numbers (--sn/--csv); use --child-kind for the traversal"
        )
    if args.sn and not args.kind and not args.skip_existence_check:
        parser.error(
            "--sn requires --kind (which parts table to search), "
            "unless --skip-existence-check is given"
        )
    if not args.roots and not args.sn and not args.csv_ids:
        parser.error("give at least one PART_ID, --sn together with --kind, or --csv")

    # --- scope sanity
    if not args.children and not args.include_root:
        parser.error("--no-children together with --without-parent selects nothing")
    if not args.children and (args.child_kind != "all" or args.max_depth is not None):
        parser.error(
            "--child-kind/--max-depth need children; drop --no-children or the traversal options"
        )

    for opt, value in (("--kind", args.kind), ("--child-kind", args.child_kind)):
        if value is not None and value != "all" and value not in data.KoPID_from_partKoPName:
            parser.error(
                f"unknown kind of part '{value}' for {opt}; choose from: "
                f"all, {', '.join(sorted(data.KoPID_from_partKoPName))}"
            )
    if args.max_depth is not None and args.max_depth < 0:
        parser.error("--max-depth must be >= 0")

    _check_date(parser, args.shipment_date, "--date")

    shipment_date = args.shipment_date or datetime.now().strftime("%Y-%m-%d")

    # --- authenticate before the first API request
    if args.local_folder is not None:
        api.set_local_folder(args.local_folder)
    try:
        api.user_auth_cli(args.user_name, api.resolve_local_folder())
        access_token = api.get_access_token()
    except Exception as e:
        print(f"error: authentication failed: {type(e).__name__}: {e}", file=sys.stderr)
        return 1
    if not args.quiet:
        print(f"authenticated as {args.user_name}", file=sys.stderr)

    # --- resolve roots
    try:
        root_ids = _resolve_roots(args)
    except Exception as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    if not root_ids:
        print("error: no roots resolved; nothing to ship", file=sys.stderr)
        return 1

    # --- gather parts
    try:
        parts, per_root, skipped = _gather_parts(args, root_ids)
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return 130
    except Exception as e:
        print(f"error: {type(e).__name__}: {e}", file=sys.stderr)
        return 1

    if not parts:
        print(
            f"error: no parts selected ({_scope_label(args)}); nothing to ship",
            file=sys.stderr,
        )
        return 1

    # --- resolve location / company
    try:
        from_location = _resolve_location(args.from_location)
        to_location = _resolve_location(args.to_location)
        company_id = _resolve_company(args.company)
    except Exception as e:
        print(f"error: {type(e).__name__}: {e}", file=sys.stderr)
        return 1

    if int(from_location["location_id"]) == int(to_location["location_id"]):
        print("warning: origin and destination are the same location", file=sys.stderr)

    tracking_number = args.tracking_number or _auto_tracking_number()

    if args.fetch_part_comments:
        # parts reused from the downloaded parts table are shipped as they are;
        # fetching /part/{id}/ just for their comment would undo the speedup
        to_fetch = [p for p in parts if int(p["part_id"]) not in args.reused_from_table]
        try:
            util.backfill_part_comments(to_fetch)
        except Exception as e:
            print(f"error: could not fetch part comments: {type(e).__name__}: {e}", file=sys.stderr)
            return 1

    payload = util.build_shipment_payload(
        from_location=from_location,
        to_location=to_location,
        company=company_id,
        items=[dict(p, part_id=p["part_id"], serial_number=p.get("serial_number")) for p in parts],
        tracking_number=tracking_number,
        status=args.status,
        shipment_date=shipment_date,
        edh_link=args.edh_link,
        from_contact=args.from_contact,
        from_contact_email=args.from_contact_email,
        to_contact=args.to_contact,
        to_contact_email=args.to_contact_email,
        record_insertion_user=args.user_name,
    )
    # --- listings
    if args.list_parts or args.list_file:
        lines = _format_parts(parts)
        if args.list_parts:
            print("\n".join(lines), file=sys.stderr)
        if args.list_file:
            _write_lines(args.list_file, lines)

    if args.payload_file:
        _write_lines(
            args.payload_file,
            json.dumps(payload, indent=2, ensure_ascii=False).split("\n"),
        )

    # --- summary
    if not args.quiet:
        n_empty = sum(1 for p in parts if not util.part_comment(p))
        if n_empty:
            print(
                f"note: {n_empty} part(s) have no comment_description; "
                "their shipment items get an empty comment",
                file=sys.stderr,
            )
        mode = "DRY RUN" if args.dry_run else "POSTING"
        roots_desc = ", ".join(str(r) for r in root_ids)
        print(
            f"[{mode}] {len(parts)} part(s) [{_scope_label(args)}] from "
            f"{len(root_ids)} root(s) ({roots_desc})",
            file=sys.stderr,
        )
        if len(root_ids) > 1:
            detail = ", ".join(f"{rid}:{n}" for rid, n in per_root.items())
            print(f"  per root (before dedupe): {detail}", file=sys.stderr)
        if skipped:
            print(
                f"  {skipped} duplicate part(s) skipped "
                "(overlapping roots or shared sub-assemblies)",
                file=sys.stderr,
            )
        print(
            f"  {from_location.get('location_name')} -> "
            f"{to_location.get('location_name')}, "
            f"company {company_id}, tracking {tracking_number}, "
            f"status {args.status}, date {shipment_date}",
            file=sys.stderr,
        )

    # --- dry run or POST
    if args.dry_run:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        print("dry run: nothing sent", file=sys.stderr)
        return 0

    if not args.tracking_number and not args.quiet:
        print(f"note: generated tracking number '{tracking_number}'", file=sys.stderr)

    try:
        created, responseText = util.create_shipment(payload, access_token=access_token)
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return 130
    except Exception as e:
        print(f"error: {type(e).__name__}: {e}", file=sys.stderr)
        return 1

    if not args.quiet:
        print(
            f"created shipment_id {created.get('shipment_id')} "
            f"with {len(parts)} item(s)  [API response: {responseText}]\n"
            " - note this down "
            "and let your contact person on the receiving end know "
            f"the shipment_id {created.get('shipment_id')} for later lookup "
            "and for marking as Received",
            file=sys.stderr,
        )

    if args.status == "Shipped":
        print("note: status Shipped — parts were NOT moved", file=sys.stderr)
    elif args.status == "Cancel":
        print("note: shipment created already canceled", file=sys.stderr)

    return 0


if __name__ == "__main__":
    sys.exit(main())
