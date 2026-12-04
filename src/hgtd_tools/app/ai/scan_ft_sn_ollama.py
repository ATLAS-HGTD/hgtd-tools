"""Scan flex-PCB serial numbers from pictures with a local Ollama vision model.

The input picture directory is configurable (``--images``) and is scanned
recursively; a subdirectory named after a valid prefix (e.g.
``pictures/20WFTSP1F62/IMG_0001.jpg``) is used as a hint for the model and to
cross-check its read-out.  Results, audit tables and the contrast-enhanced
previews are written into one subdirectory per prefix below ``--out``.

Usage
-----
    scan-ft-sn --images pictures --out serial_scan
    scan-ft-sn -i pictures -o serial_scan --report-only
"""

from __future__ import annotations

import argparse
import csv
import difflib
import json
import re
import statistics
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

__all__ = [
    "VALID_PREFIXES",
    "split_readout",
    "audit_rows",
    "read_progress",
    "clean_counter",
    "match_prefix",
    "discover_images",
    "build_prompt",
    "enhance_faint_ink",
    "run_extraction",
    "build_reports",
    "main",
]

# ==========================================
# 1. CONFIGURATION & THE 62 PREFIXES
# ==========================================
VALID_PREFIXES: list[str] = [
    "20WFTSP1F62",
    "20WFTSP1F61",
    "20WFTSP1F60",
    "20WFTSP1F59",
    "20WFTGP1F58",
    "20WFTSP1F57",
    "20WFTMP1F56",
    "20WFTSP1F55",
    "20WFTMP1F54",
    "20WFTSP1F53",
    "20WFTGP1F52",
    "20WFTMP1F51",
    "20WFTGP1F50",
    "20WFTGP1F49",
    "20WFTMP1F48",
    "20WFTGP1F47",
    "20WFTGP1F46",
    "20WFTGP1F45",
    "20WFTMP1F44",
    "20WFTGP1F43",
    "20WFTGP1F42",
    "20WFTGP1F41",
    "20WFTGP1F40",
    "20WFTGP1F39",
    "20WFTGP1F38",
    "20WFTGP1F37",
    "20WFTGP1F36",
    "20WFTGP1F35",
    "20WFTGP1F34",
    "20WFTSP1F33",
    "20WFTGP1F32",
    "20WFTGP1F31",
    "20WFTGP1F30",
    "20WFTCP1F29",
    "20WFTMP1F28",
    "20WFTCP1F27",
    "20WFTCP1F26",
    "20WFTGP1F25",
    "20WFTCP1F24",
    "20WFTCP1F23",
    "20WFTCP1F22",
    "20WFTGP1F21",
    "20WFTCP1F20",
    "20WFTCP1F19",
    "20WFTGP1F18",
    "20WFTGP1F17",
    "20WFTCP1F16",
    "20WFTGP1F15",
    "20WFTGP1F14",
    "20WFTCP1F13",
    "20WFTCP1F12",
    "20WFTGP1F11",
    "20WFTCP1F10",
    "20WFTGP1F09",
    "20WFTCP1F08",
    "20WFTCP1F07",
    "20WFTCP1F06",
    "20WFTCP1F05",
    "20WFTCP1F04",
    "20WFTCP1F03",
    "20WFTGP1F02",
    "20WFTCP1F01",
]

DEFAULT_MODEL = "qwen2.5vl:3b"
DEFAULT_EXTENSIONS = (".png", ".jpg", ".jpeg")
DEFAULT_OUTLIER_WINDOW = 50  # flag counters more than +/- 50 from the lot median
DEFAULT_RETRIES = 10  # attempts per image before it is left pending
DEFAULT_RETRY_DELAY = 1.0  # seconds; scaled linearly per attempt (0 disables)
UNKNOWN_PREFIX = "_unknown"
PROGRESS_FILE = "progress.jsonl"

# JSON schema handed to Ollama's structured-output mode.
SHEET_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "position_top_to_bottom": {"type": "integer"},
                    "prefix": {"type": "string"},
                    "counter": {"type": "string"},
                    "is_counter_blurry": {"type": "boolean"},
                },
                "required": [
                    "position_top_to_bottom",
                    "prefix",
                    "counter",
                    "is_counter_blurry",
                ],
            },
        }
    },
    "required": ["items"],
}

CSV_COLUMNS = [
    "image_file",
    "pos_top_to_bottom",
    "full_serial",
    "prefix",
    "counter",
    "prefix_status",
    "counter_valid",
    "blurry_flag",
    "raw_prefix",
    "raw_counter",
    "subdir_prefix",
    "is_duplicate",
    "is_outlier",
    "needs_review",
]

AUDIT_COLUMNS = [
    "prefix",
    "passing_units_scanned",
    "total_reads",
    "counter_span",
    "est_yield_pct",
    "duplicates_to_check",
]


# ==========================================
# 2. PURE HELPERS (no third-party imports)
# ==========================================
def match_prefix(raw_prefix: str, valid_list: list[str] | None = None) -> tuple[str, str]:
    """Fuzzy-match a raw OCR prefix against the list of valid prefixes."""
    valid_list = list(valid_list or VALID_PREFIXES)
    cleaned = str(raw_prefix).strip().upper()
    if cleaned in valid_list:
        return cleaned, "EXACT"
    matches = difflib.get_close_matches(cleaned, valid_list, n=2, cutoff=0.81)
    if len(matches) == 1:
        return matches[0], f"AUTO_FIXED_FROM_{cleaned}"
    if len(matches) > 1:
        return matches[0], f"AMBIGUOUS_FIX_FROM_{cleaned}"
    return cleaned, "UNKNOWN_PREFIX"


def clean_counter(raw_counter: str) -> tuple[str, bool]:
    """Normalise OCR confusions (O->0, S->5, ...) and validate 3 digits."""
    trans = str.maketrans(
        {"O": "0", "Q": "0", "D": "0", "I": "1", "L": "1", "Z": "2", "S": "5", "B": "8"}
    )
    fixed = str(raw_counter).strip().upper().translate(trans)
    return fixed, (len(fixed) == 3 and fixed.isdigit())


def split_readout(
    raw_prefix: str,
    raw_counter: str,
    valid_list: list[str] | None = None,
) -> tuple[str, str, str, bool]:
    """Split a model read-out into prefix and counter, tolerating messy answers.

    Handles the two failure modes seen in practice: the model puts the whole
    serial into ``prefix`` (or repeats it in ``counter``), and the model returns
    a placeholder/non-numeric string as the counter.
    """
    valid_list = list(valid_list or VALID_PREFIXES)
    prefix = str(raw_prefix).strip().upper()
    counter = str(raw_counter).strip().upper()

    # the counter field repeats the prefix, e.g. ("20WFTGP1F14", "20WFTGP1F14002")
    if prefix and counter.startswith(prefix) and len(counter) > len(prefix):
        counter = counter[len(prefix) :]

    # the whole 14-character serial arrived in the prefix field
    if len(prefix) > 11:
        head, tail = prefix[:11], prefix[11:]
        if counter in ("", tail):
            prefix, counter = head, tail

    fixed_prefix, prefix_status = match_prefix(prefix, valid_list)
    fixed_counter, counter_ok = clean_counter(counter)
    return fixed_prefix, prefix_status, fixed_counter, counter_ok


def safe_dirname(prefix: str) -> str:
    """Filesystem-safe name for a per-prefix output subdirectory."""
    name = re.sub(r"[^A-Za-z0-9_.-]+", "_", prefix.strip()) or UNKNOWN_PREFIX
    return UNKNOWN_PREFIX if name.startswith(".") else name


def _natural_key(path: Path) -> list:
    """Sort key so img2 comes before img10 and results are reproducible."""
    return [
        int(part) if part.isdigit() else part.lower()
        for part in re.split(r"(\d+)", path.as_posix())
    ]


def discover_images(root: Path, extensions=DEFAULT_EXTENSIONS) -> list[Path]:
    """Return all pictures below ``root`` (recursively), in natural order."""
    exts = {e.lower() if e.startswith(".") else f".{e.lower()}" for e in extensions}
    if root.is_file():
        return [root]
    return sorted(
        (
            p
            for p in root.rglob("*")
            if p.is_file()
            and p.suffix.lower() in exts
            and not any(part.startswith(".") for part in p.relative_to(root).parts)
        ),
        key=_natural_key,
    )


def prefix_from_path(path: Path, valid_list: list[str] | None = None) -> str:
    """Prefix hint taken from a parent directory name, e.g. ``.../20WFTSP1F62/x.jpg``."""
    valid = set(valid_list or VALID_PREFIXES)
    for parent in path.parents:
        name = parent.name.strip().upper()
        if name in valid:
            return name
    return ""


def build_prompt(valid_prefixes: list[str], expected_prefix: str = "") -> str:
    """Prompt for one sheet; kept strict so the model cannot invent counters."""
    prompt = f"""
Read every flex-PCB part visible in this image from top to bottom.

Each part carries two markings:
1. A bold 11-character prefix, for example {valid_prefixes[0]}.
2. Immediately to the right of that prefix, a faint 3-digit counter (000-999).
   Look very closely at those faint digits.

Valid prefixes: {", ".join(valid_prefixes)}

Rules:
- The counter is EXACTLY three digits, 0-9 only, for example 007 or 142.
- Never return words, labels, placeholders, file names or descriptions as a counter.
- Never copy the prefix into the counter. The counter is only the three digits.
- Ignore the separate 4-digit number (such as 4426) printed on the second line below the prefix.
- If you cannot read three digits with confidence, set counter to "" (empty string)
  and set is_counter_blurry=true. An empty counter is better than a guess.
- Set is_counter_blurry=true whenever any of the three digits is uncertain.
- Report every part in the image, ordered from top to bottom, using
  position_top_to_bottom = 1, 2, 3, ...
"""
    if expected_prefix:
        prompt += (
            f"\nAll parts on this sheet belong to the prefix {expected_prefix}; "
            "if the digits differ, still report what you actually see.\n"
        )
    return prompt.strip()


def enhance_faint_ink(image_path: Path, out_path: Path) -> Path:
    """Boost contrast on yellow polyimide so faint counter digits become legible."""
    import cv2  # local import: opencv is an optional dependency

    img = cv2.imread(str(image_path))
    if img is None:
        raise RuntimeError(f"could not read image {image_path}")
    if img.ndim == 2:  # grayscale
        img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    elif img.shape[2] == 4:  # RGBA PNG
        img = cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)
    lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB)
    ll, a, b = cv2.split(lab)
    clahe = cv2.createCLAHE(clipLimit=4.0, tileGridSize=(8, 8))
    cl = clahe.apply(ll)
    enhanced = cv2.cvtColor(cv2.merge((cl, a, b)), cv2.COLOR_LAB2BGR)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out_path), enhanced)
    return out_path


# ==========================================
# 3. LOCAL EXTRACTION (no rate limits)
# ==========================================
def _parse_response(content: str) -> list[dict]:
    """Parse and normalise the model's JSON answer into a list of item dicts."""
    try:
        payload = json.loads(content)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"model did not return valid JSON: {content[:200]!r}") from exc

    if isinstance(payload, dict):
        items = payload.get("items") or payload.get("parts") or []
    else:
        items = payload
    if isinstance(items, dict):  # model wrapped a single part in an object
        items = [items]
    if not isinstance(items, list):
        raise RuntimeError(f"unexpected model payload: {str(payload)[:200]!r}")

    parsed: list[dict] = []
    for i, item in enumerate(items, 1):
        if not isinstance(item, dict):
            continue
        try:
            position = int(item.get("position_top_to_bottom") or i)
        except (TypeError, ValueError):
            position = i
        counter = item.get("counter")
        parsed.append(
            {
                "position_top_to_bottom": position,
                # ints (e.g. 42) would silently lose the leading zeros -> zero-pad
                "prefix": str(item.get("prefix") or "").strip().upper(),
                "counter": _as_counter_text(counter),
                "is_counter_blurry": _as_bool(item.get("is_counter_blurry")),
            }
        )
    return parsed


def _as_counter_text(value) -> str:
    """Normalise a model counter field to text without losing leading zeros."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return ""
    if isinstance(value, int):
        return f"{value:03d}" if 0 <= value <= 999 else str(value)
    text = str(value).strip().upper()
    # the model sometimes answers "none"/"n/a"/"unknown" instead of ""
    return "" if text in {"NONE", "NULL", "N/A", "NA", "UNKNOWN", "UNCLEAR", "-"} else text


def _as_bool(value) -> bool:
    """Interpret the model's boolean-ish answers."""
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"true", "1", "yes", "y"}


def read_progress(progress_path: Path) -> list[dict]:
    """Read the progress log, keeping only the last record per image.

    Re-runs with ``--force`` append, so the same image can appear several times;
    without this the reports would double-count it and invent duplicates.
    """
    latest: dict[str, dict] = {}
    if not progress_path.exists():
        return []
    with progress_path.open("r", encoding="utf-8") as fh:
        for lineno, line in enumerate(fh, 1):
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                print(
                    f"warning: skipping malformed line {lineno} in {progress_path}", file=sys.stderr
                )
                continue
            if "image_file" in record:
                latest[record["image_file"]] = record
    return list(latest.values())


def _chat_with_retries(
    client,
    *,
    model: str,
    prompt: str,
    image_path: Path,
    retries: int = DEFAULT_RETRIES,
    retry_delay: float = DEFAULT_RETRY_DELAY,
    log=print,
    label: str = "",
) -> list[dict]:
    """Ask the model about one image, retrying transient failures.

    A read that parses but yields no usable item is retried too: the model
    occasionally answers with an empty ``items`` list, which is not worth a
    permanent hole in the campaign.
    """
    attempts = max(1, int(retries))
    last_error: Exception | None = None

    for attempt in range(1, attempts + 1):
        try:
            response = client.chat(
                model=model,
                messages=[
                    {
                        "role": "user",
                        "content": prompt,
                        "images": [str(image_path)],
                    }
                ],
                format=SHEET_SCHEMA,
                options={"temperature": 0.0},
            )
            items = _parse_response(response.message.content)
            if items or attempt == attempts:
                return items
            last_error = RuntimeError("model returned no parts")
        except Exception as exc:  # noqa: BLE001 - retried below
            last_error = exc
        if attempt < attempts:
            log(f"  {label}: attempt {attempt}/{attempts} failed ({last_error}); retrying")
            if retry_delay > 0:
                time.sleep(retry_delay * attempt)  # linear backoff

    raise RuntimeError(str(last_error) if last_error else "unknown failure")


def run_extraction(
    images: list[Path],
    *,
    images_root: Path,
    out_dir: Path,
    model: str = DEFAULT_MODEL,
    host: str | None = None,
    valid_prefixes: list[str] | None = None,
    enhance: bool = True,
    force: bool = False,
    limit: int | None = None,
    retries: int = DEFAULT_RETRIES,
    retry_delay: float = DEFAULT_RETRY_DELAY,
    log=print,
) -> Path:
    """Run the vision model over ``images`` and append results to ``progress.jsonl``."""
    import ollama  # local import: optional dependency

    valid_prefixes = list(valid_prefixes or VALID_PREFIXES)
    out_dir.mkdir(parents=True, exist_ok=True)
    enhanced_root = out_dir / "enhanced"
    progress_path = out_dir / PROGRESS_FILE

    done: set[str] = set()
    if progress_path.exists() and not force:
        for record in read_progress(progress_path):
            done.add(record["image_file"])

    todo = [p for p in images if _rel(p, images_root) not in done]
    if limit is not None:
        todo = todo[:limit]

    log(
        f"Running {model} locally on {len(todo)} images "
        f"({len(images) - len(todo)} already done) ..."
    )
    if not todo:
        return progress_path

    client = ollama.Client(host=host)
    failures = 0

    with progress_path.open("a", encoding="utf-8") as fh:
        for idx, img_path in enumerate(todo, 1):
            rel = _rel(img_path, images_root)
            hint = prefix_from_path(img_path, valid_prefixes)
            folder = safe_dirname(hint) if hint else "unsorted"
            enhanced_path = enhanced_root / folder / f"enh_{img_path.name}"

            try:
                if enhance:
                    enhance_faint_ink(img_path, enhanced_path)
                    vision_input = enhanced_path
                else:
                    vision_input = img_path

                items = _chat_with_retries(
                    client,
                    model=model,
                    prompt=build_prompt(valid_prefixes, hint),
                    image_path=vision_input,
                    retries=retries,
                    retry_delay=retry_delay,
                    log=log,
                    label=rel,
                )
            except Exception as exc:  # noqa: BLE001 - keep going, image stays pending
                failures += 1
                log(f"[{idx}/{len(todo)}] {rel} -> FAILED after {retries} attempt(s): {exc}")
                continue

            fh.write(json.dumps({"image_file": rel, "items": items}) + "\n")
            fh.flush()
            log(f"[{idx}/{len(todo)}] {rel} -> {len(items)} parts")

    if failures:
        log(f"{failures} image(s) failed and will be retried on the next run.")
    return progress_path


def _rel(path: Path, root: Path) -> str:
    """Stable, root-relative key for the progress file."""
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.name


# ==========================================
# 4. COMPILE CSV & YIELD-AWARE AUDIT REPORT
# ==========================================
def build_reports(
    progress_path: Path,
    *,
    out_dir: Path,
    valid_prefixes: list[str] | None = None,
    outlier_window: int = DEFAULT_OUTLIER_WINDOW,
    log=print,
) -> dict[str, Path]:
    """Turn the progress log into one CSV (+audit) per prefix and a combined set."""
    valid_prefixes = list(valid_prefixes or VALID_PREFIXES)
    if not progress_path.exists():
        raise FileNotFoundError(f"no progress file at {progress_path}")

    rows: list[dict] = []
    for record in read_progress(progress_path):
        filename = record["image_file"]
        subdir_prefix = prefix_from_path(Path(filename), valid_prefixes)
        for item in record.get("items", []):
            raw_prefix = str(item.get("prefix") or "")
            raw_counter = str(item.get("counter") or "")
            fixed_prefix, prefix_status, fixed_counter, counter_ok = split_readout(
                raw_prefix, raw_counter, valid_prefixes
            )
            mismatch = bool(subdir_prefix) and fixed_prefix != subdir_prefix
            # only build a serial from a known prefix and a clean 3-digit counter;
            # anything else stays blank instead of polluting the serial column
            complete = (fixed_prefix in valid_prefixes) and counter_ok
            rows.append(
                {
                    "image_file": filename,
                    "pos_top_to_bottom": item.get("position_top_to_bottom", 0),
                    "full_serial": f"{fixed_prefix}{fixed_counter}" if complete else "",
                    "prefix": fixed_prefix,
                    "counter": fixed_counter,
                    "prefix_status": prefix_status,
                    "counter_valid": counter_ok,
                    "blurry_flag": bool(item.get("is_counter_blurry", False)),
                    "raw_prefix": raw_prefix,
                    "raw_counter": raw_counter,
                    "subdir_prefix": subdir_prefix,
                    "is_duplicate": False,
                    "is_outlier": False,
                    "needs_review": (prefix_status != "EXACT")
                    or (not counter_ok)
                    or bool(item.get("is_counter_blurry", False))
                    or mismatch,
                }
            )

    # duplicates across the whole campaign
    serial_counts = Counter(r["full_serial"] for r in rows if r["full_serial"])
    for row in rows:
        row["is_duplicate"] = bool(row["full_serial"]) and serial_counts[row["full_serial"]] > 1

    # counter outliers per prefix (relative to the lot median)
    by_prefix: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        if row["counter_valid"]:
            by_prefix[row["prefix"]].append(row)
    for group in by_prefix.values():
        if len(group) < 3:
            continue
        median_val = statistics.median(int(r["counter"]) for r in group)
        for row in group:
            if abs(int(row["counter"]) - median_val) > outlier_window:
                row["is_outlier"] = True

    for row in rows:
        row["needs_review"] = row["needs_review"] or row["is_duplicate"] or row["is_outlier"]

    written: dict[str, Path] = {}

    # combined tables
    out_dir.mkdir(parents=True, exist_ok=True)
    written["serials"] = _write_csv(out_dir / "serials_all.csv", rows, CSV_COLUMNS)
    audit = audit_rows(rows)
    written["audit"] = _write_csv(out_dir / "audit_all.csv", audit, AUDIT_COLUMNS)

    # one subdirectory per prefix
    for prefix in sorted({r["prefix"] for r in rows}):
        prefix_rows = [r for r in rows if r["prefix"] == prefix]
        folder = out_dir / safe_dirname(prefix)
        known = prefix in valid_prefixes
        if known:
            _write_csv(folder / "serials.csv", prefix_rows, CSV_COLUMNS)
            _write_csv(folder / "audit.csv", audit_rows(prefix_rows), AUDIT_COLUMNS)
            written[prefix] = folder / "serials.csv"

    flagged = sum(1 for r in rows if r["needs_review"])
    log(
        f"\nDone! Extracted {len(rows)} serials from "
        f"{len({r['image_file'] for r in rows})} images. "
        f"Flagged for review: {flagged}"
    )
    log(f"Results in {out_dir}/<prefix>/serials.csv (combined: {out_dir}/serials_all.csv)")
    return written


def audit_rows(rows: list[dict]) -> list[dict]:
    audit: list[dict] = []
    by_prefix: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        if row.get("counter_valid") and str(row.get("counter", "")).isdigit():
            by_prefix[str(row["prefix"])].append(row)

    for prefix in sorted(by_prefix):
        group = by_prefix[prefix]
        counts = Counter(int(r["counter"]) for r in group)
        dups = sorted(f"{c:03d} (x{n})" for c, n in counts.items() if n > 1)
        present = sorted(counts)
        span = present[-1] - present[0] + 1
        yield_pct = round(len(present) / span * 100, 1)
        audit.append(
            {
                "prefix": prefix,
                "passing_units_scanned": len(present),
                "total_reads": len(group),
                "counter_span": f"{present[0]:03d}-{present[-1]:03d}",
                "est_yield_pct": f"{yield_pct}%",
                "duplicates_to_check": ", ".join(dups) if dups else "None",
            }
        )
    return audit


# backwards-compatible private alias (older imports used the underscore name)
_audit_rows = audit_rows


def _write_csv(path: Path, rows: list[dict], columns: list[str]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    return path


# ==========================================
# 5. COMMAND LINE INTERFACE
# ==========================================
def _load_prefixes(args: argparse.Namespace) -> list[str]:
    prefixes = list(args.prefix or [])
    if args.prefixes_file:
        prefixes += [
            line.strip()
            for line in Path(args.prefixes_file).read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.startswith("#")
        ]
    return [p.upper() for p in prefixes] or list(VALID_PREFIXES)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="scan-ft-sn",
        description="Scan flex-PCB serial numbers from pictures with a local Ollama model.",
    )
    parser.add_argument(
        "-i",
        "--images",
        type=Path,
        default=Path("pictures"),
        help="picture directory (scanned recursively, subdirectories per prefix are used as hints)",
    )
    parser.add_argument(
        "-o",
        "--out",
        type=Path,
        default=Path("serial_scan"),
        help="output directory (one subdirectory per prefix)",
    )
    parser.add_argument("-m", "--model", default=DEFAULT_MODEL, help="Ollama model")
    parser.add_argument(
        "--host", default=None, help="Ollama host URL (default: OLLAMA_HOST or localhost)"
    )
    parser.add_argument(
        "--extensions",
        default=",".join(DEFAULT_EXTENSIONS),
        help="comma-separated picture extensions",
    )
    parser.add_argument(
        "--prefix",
        action="append",
        metavar="PREFIX",
        help="valid prefix (repeatable); overrides the built-in list",
    )
    parser.add_argument(
        "--prefixes-file", type=Path, default=None, help="file with one valid prefix per line"
    )
    parser.add_argument(
        "--outlier-window",
        type=int,
        default=DEFAULT_OUTLIER_WINDOW,
        help="flag counters further than this from the lot median",
    )
    parser.add_argument("--limit", type=int, default=None, help="process at most N new images")
    parser.add_argument(
        "--no-enhance", action="store_true", help="skip the contrast enhancement step"
    )
    parser.add_argument(
        "--report-only", action="store_true", help="skip extraction, only rebuild the CSV reports"
    )
    parser.add_argument(
        "--retries",
        type=int,
        default=DEFAULT_RETRIES,
        help=f"attempts per image before giving up (default: {DEFAULT_RETRIES})",
    )
    parser.add_argument(
        "--retry-delay",
        type=float,
        default=DEFAULT_RETRY_DELAY,
        help="base delay in seconds between retries, scaled per "
        f"attempt; 0 disables waiting (default: {DEFAULT_RETRY_DELAY})",
    )
    parser.add_argument(
        "--force", action="store_true", help="re-run images that are already in the progress log"
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    valid_prefixes = _load_prefixes(args)

    images_root: Path = args.images
    if not args.report_only and not images_root.exists():
        print(f"error: picture directory {images_root} does not exist", file=sys.stderr)
        return 2

    progress_path = args.out / PROGRESS_FILE
    try:
        if not args.report_only:
            images = discover_images(images_root, args.extensions.split(","))
            if not images:
                print(f"error: no pictures found in {images_root}", file=sys.stderr)
                return 2
            run_extraction(
                images,
                images_root=images_root,
                out_dir=args.out,
                model=args.model,
                host=args.host,
                valid_prefixes=valid_prefixes,
                enhance=not args.no_enhance,
                force=args.force,
                limit=args.limit,
                retries=args.retries,
                retry_delay=args.retry_delay,
            )
        build_reports(
            progress_path,
            out_dir=args.out,
            valid_prefixes=valid_prefixes,
            outlier_window=args.outlier_window,
        )
    except FileNotFoundError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except ModuleNotFoundError as exc:
        print(
            f"error: missing dependency {exc.name!r} - install with `pip install hgtd-tools[ai]`",
            file=sys.stderr,
        )
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
