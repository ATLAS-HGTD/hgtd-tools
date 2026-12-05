"""Interactively review the serials flagged by scan-ft-sn.

Walks through every row with ``needs_review == True`` in the scan output, shows
the contrast-enhanced preview next to the AI read-out and lets you confirm,
correct or delete the entry.  A cleaned CSV is written, and — when the per-prefix
subdirectories produced by ``scan-ft-sn`` exist — those tables are refreshed too,
so nothing goes stale.

Usage
-----
    review-ft-sn --out serial_scan
    review-ft-sn --out serial_scan --prefix 20WFTSP1F62 --max 20
    review-ft-sn --out serial_scan --list-only
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .scan_ft_sn_ollama import (
    VALID_PREFIXES,
    clean_counter,
    match_prefix,
    safe_dirname,
    split_readout,
)

__all__ = ["load_table", "find_preview", "review", "write_outputs", "main"]

DEFAULT_SERIALS = "serials_all.csv"
DEFAULT_VERIFIED = "serials_verified.csv"
PREVIEW_PREFIX = "enh_"


# ==========================================
# 1. INPUT / PREVIEW LOOKUP
# ==========================================
def load_table(csv_path: Path):
    """Read a scan table, keeping ``counter`` as a string (leading zeros!)."""
    import pandas as pd

    if not csv_path.exists():
        raise FileNotFoundError(f"no serial table at {csv_path}")
    df = pd.read_csv(csv_path, dtype={"counter": str, "subdir_prefix": str})
    if "needs_review" not in df.columns:
        raise ValueError(f"{csv_path} has no 'needs_review' column")

    # newer scan tables carry the raw model read-out; older ones do not
    for column in ("raw_prefix", "raw_counter"):
        if column not in df.columns:
            df[column] = ""
    for column in ("prefix", "full_serial", "subdir_prefix", "raw_prefix", "raw_counter"):
        if column in df.columns:
            df[column] = df[column].fillna("").astype(str)

    df["needs_review"] = _as_flag(df["needs_review"])
    for column in ("counter_valid", "blurry_flag", "is_duplicate", "is_outlier"):
        if column in df.columns:
            df[column] = _as_flag(df[column])
    return df


def _as_flag(series):
    """Booleans survive a CSV round-trip as strings in some pandas versions."""
    if series.dtype == bool:
        return series
    return series.astype(str).str.strip().str.lower().isin(["true", "1", "yes", "y"])


def find_preview(image_file: str, out_dir: Path, prefix: str = "") -> Path | None:
    """Locate the enhanced preview belonging to ``image_file`` (root-relative)."""
    name = Path(image_file).name
    enhanced_root = out_dir / "enhanced"
    candidates: list[Path] = []

    for folder in {
        safe_dirname(prefix) if prefix else "",
        Path(image_file).parent.name,
        "unsorted",
    }:
        if folder:
            candidates.append(enhanced_root / folder / f"{PREVIEW_PREFIX}{name}")
    candidates.append(enhanced_root / f"{PREVIEW_PREFIX}{name}")
    for candidate in candidates:
        if candidate.exists():
            return candidate

    if enhanced_root.exists():  # fallback: pictures may have been re-sorted
        for candidate in enhanced_root.rglob(f"{PREVIEW_PREFIX}{name}"):
            return candidate
    return None


# ==========================================
# 2. INTERACTIVE REVIEW
# ==========================================
def _show(image_path: Path, title: str = "Review flagged part") -> bool:
    """Show a preview if OpenCV + a display are available; never fatal."""
    try:
        import cv2
    except ModuleNotFoundError:
        return False
    try:
        img = cv2.imread(str(image_path))
        if img is None:
            return False
        h, w = img.shape[:2]
        scale = min(900 / h, 1.0)
        preview = cv2.resize(img, (int(w * scale), int(h * scale)))
        cv2.imshow(title, preview)
        cv2.waitKey(1)
        return True
    except Exception:  # noqa: BLE001 - headless session, keep the CLI usable
        return False


def _raw_hint(row) -> tuple[str, str] | None:
    """Return the raw model read-out if the scan table carries it and it differs."""
    raw_prefix = str(row.get("raw_prefix") or "")
    raw_counter = str(row.get("raw_counter") or "")
    if not raw_prefix and not raw_counter:
        return None
    if raw_prefix == str(row.get("prefix") or "") and raw_counter == str(row.get("counter") or ""):
        return None
    return raw_prefix, raw_counter


def review(
    df,
    *,
    out_dir: Path,
    prefix_filter: str | None = None,
    max_items: int | None = None,
    show_images: bool = True,
    prompt=input,
    log=print,
):
    """Ask the user about every flagged row; returns the modified table."""
    flagged = df.index[df["needs_review"]].tolist()
    if prefix_filter:
        flagged = [i for i in flagged if str(df.at[i, "prefix"]) == prefix_filter]
    if max_items is not None:
        flagged = flagged[:max_items]

    if not flagged:
        log("Nothing flagged for review.")
        return df

    log(
        f"Found {len(flagged)} rows to review.\n"
        "Controls: [ENTER] confirm AI read-out, type the three counter digits "
        "(e.g. 004) or a full serial, 'd' delete row, 's' skip.\n"
    )

    rows_to_drop: list[int] = []
    displayed = False

    for count, idx in enumerate(flagged, 1):
        row = df.loc[idx]
        image_file = str(row["image_file"])
        prefix = str(row.get("prefix") or "")
        preview = find_preview(image_file, out_dir, prefix)

        log(
            f"--- [{count}/{len(flagged)}] File: {image_file} | "
            f"Part #{row['pos_top_to_bottom']} from top ---"
        )
        raw = _raw_hint(row)
        log(
            f"AI Readout: {row['full_serial'] or '(unreadable)'}  "
            f"(Status: {row['prefix_status']}, Blurry: {row['blurry_flag']}, "
            f"Dup: {row.get('is_duplicate', False)}, "
            f"Outlier: {row.get('is_outlier', False)})"
        )
        if raw:
            log(f"  model said: prefix={raw[0]!r} counter={raw[1]!r}")

        if show_images:
            if preview is None:
                log(f"  (no preview found for {Path(image_file).name})")
            else:
                displayed |= _show(
                    preview, "Review flagged part (switch back to the terminal to type)"
                )

        try:
            answer = prompt(
                "Confirm [Enter] / Counter (e.g. 004) / Serial / Delete [d] / Skip [s]: "
            )
        except (EOFError, KeyboardInterrupt):
            log("\nStopped early; changes so far are kept.")
            break

        answer = (answer or "").strip().upper()
        if answer == "D":
            rows_to_drop.append(idx)
        elif answer == "S":
            continue
        elif answer:
            # the usual case: the human only types the three counter digits
            fixed_counter, counter_ok = clean_counter(answer) if len(answer) <= 3 else ("", False)
            if len(answer) <= 3 and counter_ok:
                # prefix is taken from the AI read-out, else from the folder hint
                prefix_hint = str(row.get("prefix") or "") or str(row.get("subdir_prefix") or "")
                fixed_prefix, prefix_status = match_prefix(prefix_hint, VALID_PREFIXES)
            else:
                fixed_prefix, prefix_status, fixed_counter, counter_ok, _ = split_readout(
                    answer[:11], answer[11:]
                )
                if len(answer) != 14:
                    log(f"  warning: {answer!r} is {len(answer)} characters, expected 14")
            df.at[idx, "full_serial"] = (
                f"{fixed_prefix}{fixed_counter}"
                if fixed_prefix in VALID_PREFIXES and counter_ok
                else ""
            )
            df.at[idx, "prefix"] = fixed_prefix
            df.at[idx, "counter"] = fixed_counter
            df.at[idx, "prefix_status"] = (
                prefix_status if prefix_status == "EXACT" else f"MANUAL_{prefix_status}"
            )
            df.at[idx, "counter_valid"] = counter_ok
            df.at[idx, "blurry_flag"] = False  # a human read it
            df.at[idx, "needs_review"] = False
        else:
            # confirmed: the human vouches for the read-out, so refresh the flags
            _, counter_ok = clean_counter(str(row["counter"]))
            df.at[idx, "counter_valid"] = bool(counter_ok) and bool(row["full_serial"])
            df.at[idx, "needs_review"] = False

    if displayed:
        try:
            import cv2

            cv2.destroyAllWindows()
        except Exception:  # noqa: BLE001
            pass

    if rows_to_drop:
        df = df.drop(index=rows_to_drop)
        log(f"Deleted {len(rows_to_drop)} row(s).")
    return df


# ==========================================
# 3. OUTPUT
# ==========================================
def write_outputs(
    df, *, out_dir: Path, verified_path: Path, refresh_prefixes: bool = True, log=print
) -> list[Path]:
    """Write the verified table and refresh the per-prefix tables it came from."""
    import pandas as pd

    verified_path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(verified_path, index=False)
    written = [verified_path]

    if refresh_prefixes:
        from .scan_ft_sn_ollama import AUDIT_COLUMNS, audit_rows

        for prefix in sorted({str(p) for p in df["prefix"].dropna()}):
            folder = out_dir / safe_dirname(prefix)
            if not (folder / "serials.csv").exists():
                continue  # folder was not created by scan-ft-sn
            sub = df[df["prefix"].astype(str) == prefix]
            sub.to_csv(folder / "serials.csv", index=False)
            written.append(folder / "serials.csv")
            # the audit table is derived, so it must follow the corrected rows
            rows = sub.to_dict("records")
            pd.DataFrame(audit_rows(rows), columns=AUDIT_COLUMNS).to_csv(
                folder / "audit.csv", index=False
            )
            written.append(folder / "audit.csv")

    log(f"\nSaved clean, verified list to {verified_path}")
    if len(written) > 1:
        log(f"Refreshed {len(written) - 1} per-prefix table(s) under {out_dir}/<prefix>/")
    return written


# ==========================================
# 4. COMMAND LINE INTERFACE
# ==========================================
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="review-ft-sn",
        description="Interactively review serials flagged by scan-ft-sn.",
    )
    parser.add_argument(
        "-o",
        "--out",
        type=Path,
        default=Path("serial_scan"),
        help="scan output directory (holds serials_all.csv)",
    )
    parser.add_argument(
        "--csv", type=Path, default=None, help=f"input table (default: <out>/{DEFAULT_SERIALS})"
    )
    parser.add_argument(
        "--verified",
        type=Path,
        default=None,
        help=f"output table (default: <out>/{DEFAULT_VERIFIED})",
    )
    parser.add_argument("--prefix", default=None, help="only review rows with this prefix")
    parser.add_argument(
        "--max", dest="max_items", type=int, default=None, help="review at most N rows"
    )
    parser.add_argument(
        "--list-only", action="store_true", help="only print the flagged rows, do not prompt"
    )
    parser.add_argument("--no-preview", action="store_true", help="do not open image previews")
    parser.add_argument(
        "--no-refresh",
        action="store_true",
        help="do not rewrite the per-prefix serials.csv / audit.csv tables",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    out_dir: Path = args.out
    csv_path = args.csv or out_dir / DEFAULT_SERIALS
    verified_path = args.verified or out_dir / DEFAULT_VERIFIED

    try:
        df = load_table(csv_path)
    except (FileNotFoundError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.list_only:
        flagged = df[df["needs_review"]]
        if args.prefix:
            flagged = flagged[flagged["prefix"].astype(str) == args.prefix]
        if flagged.empty:
            print("Nothing flagged for review.")
        else:
            import pandas as pd

            with pd.option_context("display.max_rows", None, "display.width", 200):
                print(
                    flagged[
                        [
                            "image_file",
                            "pos_top_to_bottom",
                            "full_serial",
                            "prefix_status",
                            "blurry_flag",
                        ]
                    ].to_string(index=False)
                )
        return 0

    df = review(
        df,
        out_dir=out_dir,
        prefix_filter=args.prefix,
        max_items=args.max_items,
        show_images=not args.no_preview,
    )
    write_outputs(
        df, out_dir=out_dir, verified_path=verified_path, refresh_prefixes=not args.no_refresh
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
