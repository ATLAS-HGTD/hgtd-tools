# Clever Ship

`clever-ship` prepares or sends an HGTD shipment for one or more part subtrees.
It resolves the parts from the ProdDB, collects the children recursively, builds
the shipment payload and POSTs it to `/shipment`.

It is meant for the routine case where e.g. a detector unit or module —
together with everything mounted inside it — has to be sent from one institute
to another.

The script runs in five phases:

1. **Authentication** against the ProdDB (before any other request).
2. **Root resolution** — `part_id`s are used as given, serial numbers from
   `--sn` and `--csv` are looked up per kind of part and converted to
   `part_id`s (skipped entirely by `--skip-existence-check`, where `--csv`
   holds `part_id`s).
3. **Traversal** — recursive children are collected breadth-first, deduplicated
   by `part_id`, with each child's position inside its parent recorded. With
   `--no-children` a root that was resolved from a serial number is taken from
   the parts table already downloaded in phase 2 instead of being fetched again.
4. **Payload build** — locations and company are resolved, the shipment date is
   defaulted, and every item's comment is taken from the part's own
   `comment_description` — from the record in hand, never typed by hand and
   never fetched just for the comment when the part came from the parts table.
5. **POST** — unless `--dry-run` is given, in which case the payload is printed
   and nothing is written.

## Shipment scope

By default a shipment contains **each root plus all of its recursive children**.

| flags | what is shipped |
|---|---|
| *(none)* | each root + all descendants |
| `--without-parent` | all descendants, roots omitted |
| `--no-children` | only the roots |
| `--no-children --without-parent` | rejected — selects nothing |

With several roots, `--without-parent` drops **every** root. Parts reachable
from more than one root are shipped once; the summary reports how many
duplicates were skipped.

## Root selection

Roots may be given as comma-separated `part_id`s, as comma-separated serial
numbers with `--kind`, as a CSV file of serial numbers or `part_id`s, or as any
mix of the three.

| flag / argument | meaning |
|---|---|
| `PART_ID[,PART_ID...]` | one or more root `part_id`s, comma-separated |
| `--sn SN[,SN...]` | root serial number(s), comma-separated; requires `--kind` unless `--skip-existence-check` is given |
| `--csv PATH` | one-column CSV of serial numbers, or of `part_id`s with `--skip-existence-check` (see below) |
| `--kind KoP` | kind of part the serial numbers belong to, e.g. `Detector`. Applies to every SN from `--sn` and `--csv`. Used **only** to resolve the `part_id`. Optional for `--csv`, and without effect under `--skip-existence-check`. |
| `--skip-existence-check` | no ProdDB lookup: `--csv` must then have the header `part_id` and `--sn` values must be `part_id`s. Also lifts the `--kind` requirement for `--sn`. |

`--kind` is deliberately not reused as a traversal filter — a part's
children can never be of same kind of part, so filtering the walk by the same would return
nothing. Use `--child-kind` for that.

### Roots from a CSV file (`--csv`)

For larger shipments the values are easier to keep in a file than on the
command line. `--csv` accepts a **single-column** CSV. Which header it needs
depends on whether the values are resolved:

| invocation | required header | values |
|---|---|---|
| `--csv PATH` | `serial_number` | serial numbers, each verified against the ProdDB |
| `--csv PATH --skip-existence-check` | `part_id` | `part_id`s, used as given — **no API request at all** |

```csv
serial_number
20WMO...01
20WMO...02
```

```csv
part_id
28833
28834
```

The file is validated before anything is sent; the check is strict because the
file decides what gets shipped:

* the first non-empty row must be the expected header (matched
  case-insensitively, surrounding spaces ignored); a different header, extra
  columns, or a header without any rows is rejected;
* a header of the *other* kind is rejected with a hint: a `part_id` file
  without `--skip-existence-check` says "add --skip-existence-check", a
  `serial_number` file with it says "drop --skip-existence-check";
* in `part_id` mode every value must be an integer, otherwise the offending
  line is named;
* a UTF-8 BOM, CRLF line endings, blank lines, surrounding spaces and lines
  starting with `#` are tolerated;
* duplicates are collapsed with a warning, also across `--sn` and `--csv`;
* values may be combined freely with `--sn` and positional `part_id`s; the
  resulting roots are deduplicated by `part_id`.

In `serial_number` mode every SN must exist in the ProdDB, otherwise the run
aborts with `No part with serial number '...' of kind '...'` (exit code 1) — a
typo in the file is an error, never a silently smaller shipment. Without
`--kind`, each SN is tried in every kind of part and must resolve to exactly
one `part_id`; if it matches parts of several kinds the error lists the
candidates and asks for `--kind`. With `--kind`, only that parts table is
searched.

With `--skip-existence-check` nothing is looked up, so nothing confirms that
the `part_id`s exist: a wrong id surfaces later as an empty selection or a
failed traversal, without the value being named in the root-resolution step.

!!! note "Serial-number roots are not fetched twice"

    Resolving a serial number means downloading the parts table of its kind
    (`/partslistbykop/{KoP_ID}/`), and the matching row already *is* the part
    record. With `--no-children` those rows are used directly as the shipment
    items, so a CSV of N serial numbers costs **one** table download instead of
    N individual `GET /part/{id}/` requests — the difference between seconds and
    minutes for a few hundred Flex Tails.

    The trade-off is that an item is built from the table row, not from the full
    part record: if that row lacks `comment_description` (or `serial_number`),
    the item simply lacks it, and the comment is not backfilled. Roots given as
    plain `part_id`s, or with `--skip-existence-check`, have no row in hand and
    are still fetched individually.

    This only applies to `--no-children`. With children enabled the traversal
    reads the tree per node, and only the roots benefit.

## Command-line parameters

**Traversal**

| flag | required | default | meaning |
|---|---|---|---|
| `--child-kind` | no | `all` | only follow children of this kind of part |
| `--max-depth` | no | unlimited | stop N levels below the root |

**Shipment fields**

| flag | required | default | meaning |
|---|---|---|---|
| `--from` | yes | — | origin: shortname, `location_id` or exact `location_name` |
| `--to` | yes | — | destination: shortname, `location_id` or exact `location_name` |
| `--company` | yes | — | shipment company: `company_id` or name (`dhl`, `ups`, `astra`, `plane`, `train`, `car`) |
| `--tracking-number` | no | generated | must be unique — the created record is read back by this value |
| `--date` | no | today | shipment date, `YYYY-MM-DD` |
| `--status` | no | `Created` | `Created`, `Shipped` or `Cancel`. `Received` is refused. |
| `--edh-link` | no | — | EDH link |
| `--no-fetch-part-comments` | no | off | do not fetch `/part/{id}/` for parts lacking `comment_description`; those items get an empty comment |
| `--from-contact`, `--from-contact-email`, `--to-contact`, `--to-contact-email` | no | — | contact fields |

**Output**

| flag | required | default | meaning |
|---|---|---|---|
| `--list` | no | off | print the parts that would be shipped, to stderr |
| `--list-file PATH` | no | — | write the part list (`SN<TAB>part_id N` per line) |
| `--payload-file PATH` | no | — | write the JSON payload |
| `--dry-run` | no | off | do everything except the POST |
| `--quiet` | no | off | suppress the summary on stderr |

**Authentication**

| flag | required | default | meaning |
|---|---|---|---|
| `-u`, `--user-name` | yes | — | your CERN user name; also recorded as `record_insertion_user` |
| `--local-folder` | no | `~/.hgtd_tools/local_info`, falling back to `./local_info` | folder that `hgtd-tools` uses for the access token |

Locations accept the shortnames from `data.relevant_location_IDs_by_shortname`
(`ihep`, `ijclab`, `cern`, `mainz`, `mascir`, `lpnhe`, `ustc`, `test`, `ifae`),
matched case-insensitively, as well as numeric ids and exact location names.

## Exit codes

| code | meaning |
|---|---|
| `0` | shipment created (or dry run completed) |
| `1` | runtime or API failure: authentication, root resolution (unknown or ambiguous serial number), traversal, location/company resolution, or the POST itself |
| `2` | bad usage — invalid flags, unparseable `part_id`, unreadable or malformed `--csv` file (wrong header for the mode, extra column, non-integer `part_id`), malformed date, unknown kind, or an empty selection |

## Examples

```
    # dry run, default scope: root + all descendants
    clever-ship 28833 -u anstein --from ihep --to ijclab --company dhl --dry-run
    clever-ship 28816 -u anstein --from mainz --to test --company ups --dry-run

    # two roots, comma-separated, descendants only
    clever-ship 28833,28834 -u anstein --without-parent
        --from cern --to ihep --company dhl --list --dry-run

    # several serial numbers of the same kind
    clever-ship --sn 20WMO...01,20WMO...02 --kind Module -u anstein
        --from ihep --to ijclab --company dhl --dry-run

    # serial numbers read from a one-column CSV (header: serial_number)
    clever-ship --csv sns.csv --kind Module -u anstein
        --from ihep --to ijclab --company dhl --dry-run

    # same CSV, kind looked up per SN (every kind is tried)
    clever-ship --csv sns.csv -u anstein --from ihep --to ijclab
        --company dhl --dry-run

    # CSV of part_ids (header: part_id), shipped as given: no DB lookup at all
    clever-ship --csv part_ids.csv --skip-existence-check -u anstein
        --from ihep --to ijclab --company dhl --dry-run

    # CSV plus an extra root part_id, and a part list for the record
    clever-ship 28833 --csv sns.csv --kind Module -u anstein
        --from ihep --to ijclab --company dhl --list-file shipped.txt --dry-run

    # single part, nothing else
    clever-ship 28833 -u anstein --no-children --from mainz --to test
        --company ups --dry-run

    # actually POST it
    clever-ship 28833,28834 -u anstein --from ihep --to ijclab --company dhl
        --tracking-number trkDHL08193 --date 2026-11-07
```

## Behaviour notes

!!! warning "A new shipment does not move any parts"

    Creating a shipment only stores it. The parts stay at the origin until the
    shipment is received — which is a separate `PUT` performed by
    `receive-shipment`. For that reason `--status Received` is rejected here.

!!! note "Item comments are never typed by hand"

    Each shipment item's comment is taken from the part's own
    `comment_description` as it appears in the record the script already has.
    Parts obtained by traversal whose record lacks the field are completed from
    `/part/{id}/` — one request per such part, run multi-threaded. Use
    `--no-fetch-part-comments` to skip those requests; the affected items then
    get an empty comment, and the summary reports how many.

    Roots resolved from a serial number (via `--sn` or a `serial_number` CSV)
    are an exception: they are shipped with exactly the fields of the parts
    table they were resolved from, so **no `/part/{id}/` request is made for
    them**, even when that row carries no `comment_description`. Such an item
    gets an empty comment rather than a fetched one — the point of reusing the
    table is not to re-fetch each root one by one.

!!! note "Tracking numbers must be unique"

    After the POST, `create_shipment` reads the created record back by
    `tracking_number`. A duplicate makes that lookup ambiguous, so the script
    generates `auto-YYYYMMDD-HHMMSS-ffffff` when `--tracking-number` is omitted.

!!! note "Serial numbers are verified, one table fetch per kind"

    Every serial number — from `--sn` or `--csv` — is matched against the
    parts table of its kind, with the same rules as
    `util.resolve_part_id_by_sn`: exact string comparison, an unknown SN and an
    ambiguous SN both abort, and deleted parts are not considered. Each kind's
    table (`/partslistbykop/{KoP_ID}/`) is downloaded **once per run**, not once
    per SN, so a large CSV costs one fetch per kind involved. Resolution still
    stops at the first bad SN rather than reporting all of them.

    `--skip-existence-check` skips all of this: the CSV header must then be
    `part_id` and the values are used verbatim, with no API request — the fast
    path for a file of `part_id`s. The trade-off is that a typo is no longer
    caught at root resolution. Positional `part_id`s are never existence-checked
    up front; a wrong one fails later, during traversal.

!!! tip "Check the scope line before sending"

    The summary echoes the mode and scope, e.g.
    `[POSTING] 42 part(s) [part + all descendants] from 1 root(s) (28833)`.
    With multi-root runs it also prints per-root counts before deduplication and
    the number of skipped duplicates — the signal that your roots overlap.
    `--list`/`--list-file` show the resolved `SN<TAB>part_id` pairs, which is the
    cheapest way to check that a CSV was read as intended.

!!! warning "Duplicates are shown, not hidden"

    A part mounted under two parents, or a bad parent link, is collected once at
    its shallowest level. Traversal also reports such edges rather than looping.
    Worth a glance before shipping a subtree that contains shared sub-assemblies.


*Last updated: {{ last_updated }}*
