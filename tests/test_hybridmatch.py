"""Tests for the hybridmatch recommender (hgtd_tools.app.scripts.hybridmatch).

The pure parts (VBD binning, optimal 1D pairing, pair-then-bin) are checked
against hand-worked examples and a brute-force reference; the whole pipeline
runs against the fake ProdDB population from fake_records, where every
Hybrid is either paired or reported with a reason.
"""

import importlib
import itertools
import random
import sys

import pytest
from fake_proddb import FakeProdDB
from fake_records import (
    MAINZ,
    NOT_SELECTED,
    PAIRABLE,
    REPORTED,
    hybrid_population,
    hybrid_sn,
)

from hgtd_tools import util


def _import_hybridmatch():
    """The script parses sys.argv at import time, so give it a valid command line."""
    saved = sys.argv
    sys.argv = ["hybridmatch", "--location", "mainz"]
    try:
        return importlib.import_module("hgtd_tools.app.scripts.hybridmatch")
    finally:
        sys.argv = saved


hm = _import_hybridmatch()

BIN = hm.MODE_BIN_BEFORE_PAIRING
PAIR = hm.MODE_PAIR_BEFORE_BINNING


@pytest.fixture
def db(monkeypatch):
    return FakeProdDB().install(monkeypatch)


@pytest.fixture
def pop(db):
    return hybrid_population(db)


def rec(pid, vbd, design="IHEP"):
    """A kept record as the scoring step produces it."""
    return [pid, f"HY{pid}", vbd, design]


def labels_of_pairs(pop, group):
    return [tuple(sorted((pop.label_of(a[1]), pop.label_of(b[1])))) for a, b in group["pairs"]]


def by_title(groups):
    return {g["title"]: g for g in groups}


# --- VBD binning ------------------------------------------------------------------


@pytest.mark.parametrize(
    "vbd,label",
    [
        (149.99, None),
        (150.0, "150-160V"),
        (159.999, "150-160V"),
        (160.0, "160-170V"),
        (189.9, "180-190V"),
        (190.0, ">190V"),
        (400.0, ">190V"),
    ],
)
def test_vbd_bins_are_half_open_on_the_right(vbd, label):
    assert hm.vbd_bin_label(vbd) == label


def test_assign_vbd_bin_reports_why_a_part_is_dropped():
    assert hm.assign_vbd_bin(rec(1, 140.0)) == (
        "ignore",
        "VBD (140.0 V) is below 150.0 V; excluded from pairing",
    )
    kind, reason = hm.assign_vbd_bin(rec(1, "n/a"))
    assert kind == "ignore" and "not a valid number" in reason
    assert hm.assign_vbd_bin(rec(1, "165.5")) == ("group", "160-170V")


# --- optimal pairing --------------------------------------------------------------


def brute_force_total(vbds):
    """Smallest total |dVBD| over every way to pair the values (one left over if odd)."""
    best = float("inf")
    leftovers = range(len(vbds)) if len(vbds) % 2 else [None]
    for skip in leftovers:
        rest = [v for i, v in enumerate(vbds) if i != skip]
        for perm in itertools.permutations(rest):
            total = sum(abs(perm[i] - perm[i + 1]) for i in range(0, len(perm), 2))
            best = min(best, total)
    return best


def test_pairing_hand_example_with_leftover():
    parts = [rec(1, 150.0), rec(2, 151.0), rec(3, 158.0), rec(4, 158.5), rec(5, 170.0)]
    pairs, total, leftover = hm.get_optimal_pairs_with_leftover_1D_On2(parts)
    assert [(a[0], b[0]) for a, b in pairs] == [(1, 2), (3, 4)]
    assert total == pytest.approx(1.5)
    assert [lo[0] for lo in leftover] == [5]


@pytest.mark.parametrize("n", range(1, 9))
def test_pairing_is_optimal_against_brute_force(n):
    rng = random.Random(n)
    for _ in range(5):
        vbds = [round(rng.uniform(150, 200), 1) for _ in range(n)]
        parts = [rec(i, v) for i, v in enumerate(vbds)]
        pairs, total, leftover = hm.get_optimal_pairs_with_leftover_1D_On2(parts)
        used = [a[0] for a, b in pairs] + [b[0] for a, b in pairs] + [lo[0] for lo in leftover]
        assert sorted(used) == list(range(n)), "every part exactly once"
        assert len(leftover) == n % 2
        assert total == pytest.approx(brute_force_total(vbds))


def test_pairing_nothing():
    assert hm.get_optimal_pairs_with_leftover_1D_On2([]) == ([], 0.0, [])
    assert hm.run_pairing([], BIN) == ([], 0.0, [])
    with pytest.raises(ValueError, match="pair_then_bin"):
        hm.run_pairing([rec(1, 160.0)], PAIR)


# --- pair first, bin afterwards ---------------------------------------------------------


@pytest.mark.parametrize("submode,label", [("min", "150-160V"), ("average", "160-170V")])
def test_pair_then_bin_straddling_pair(submode, label):
    """The docstring example: 158 V + 163 V straddle the 160 V edge."""
    groups, ignored, kept, info = hm.pair_then_bin([rec(1, 158.0), rec(2, 163.0)], submode=submode)
    (group,) = [g for g in groups if g["pairs"]]
    assert (group["design"], group["label"]) == ("IHEP", label)
    assert group["pair_rule"] == submode
    assert info == {"n_straddling_pairs": 1, "n_unoccupied_bin_pairs": 0}
    assert ignored == [] and len(kept) == 2


def test_pair_then_bin_average_can_land_in_an_empty_bin():
    """176 V + 195 V average to 185.5 V: a bin neither part is in. "min" never does that."""
    parts = [rec(1, 176.0), rec(2, 195.0)]
    _, _, _, info = hm.pair_then_bin(parts, submode="average")
    assert info["n_unoccupied_bin_pairs"] == 1
    _, _, _, info = hm.pair_then_bin(parts, submode="min")
    assert info["n_unoccupied_bin_pairs"] == 0


def test_pair_then_bin_min_never_uses_an_unoccupied_bin():
    rng = random.Random(7)
    for _ in range(50):
        parts = [
            rec(i, round(rng.uniform(150, 210), 1), rng.choice(["IHEP", "USTC"]))
            for i in range(rng.randint(2, 14))
        ]
        _, _, _, info = hm.pair_then_bin(parts, submode="min")
        assert info["n_unoccupied_bin_pairs"] == 0


def test_pair_then_bin_drops_low_vbd_before_pairing():
    groups, ignored, kept, _ = hm.pair_then_bin([rec(1, 120.0), rec(2, 151.0), rec(3, 152.0)])
    assert [i[0] for i in ignored] == [1]
    assert [r[0] for r in kept] == [2, 3]
    with pytest.raises(ValueError, match="sub-mode"):
        hm.pair_then_bin([], submode="median")


# --- sensor design axis -----------------------------------------------------------------


def test_designs_are_grouped_separately_by_default():
    records = [rec(1, 155.0, "IHEP"), rec(2, 156.0, "USTC"), rec(3, 157.0, None)]
    grouped, ignored, kept = hm.group_by_vbd_bin(records)
    assert [r[0] for r in grouped[("IHEP", "150-160V")]] == [1]
    assert [r[0] for r in grouped[("USTC", "150-160V")]] == [2]
    assert ignored == [[3, "HY3", hm.DESIGN_UNKNOWN_REASON]]
    assert len(kept) == 2

    grouped, ignored, kept = hm.group_by_vbd_bin(records, allow_mixed_sensor_designs=True)
    assert [r[0] for r in grouped[(None, "150-160V")]] == [1, 2, 3]
    assert ignored == []


# --- --hybrid-sns / --manual_ignore_hybrid_sns parsing ----------------------------------------


def test_sn_list_inline_and_deduplicated():
    assert hm._parse_sn_list(None, "--x") == []
    assert hm._parse_sn_list(" A ", "--x") == ["A"]
    assert hm._parse_sn_list("A, B,,A ,C", "--x") == ["A", "B", "C"]


def test_sn_list_from_file(tmp_path):
    f = tmp_path / "sns.txt"
    f.write_text("# hybrids for tray 3\nA\n\n  B  \n# B is next to A\nA\n")
    assert hm._parse_sn_list(str(f), "--hybrid-sns") == ["A", "B"]
    with pytest.raises(FileNotFoundError, match="--hybrid-sns"):
        hm._parse_sn_list(str(tmp_path / "missing.txt"), "--hybrid-sns")


# --- the whole pipeline on the fake population ------------------------------------------------


def run(mode=BIN, location="mainz", **kwargs):
    ignored, kept, groups, total, leftover, stats = hm.hybridmatch(mode, location, False, **kwargs)
    return ignored, kept, by_title(groups), total, leftover, stats


def test_every_hybrid_at_the_site_is_paired_or_explained(pop):
    ignored, kept, groups, total, leftover, stats = run()
    ignored_labels = {pop.label_of(i[1]): i[2] for i in ignored}
    kept_labels = {pop.label_of(k[1]) for k in kept}

    assert kept_labels == set(PAIRABLE)
    assert set(ignored_labels) == set(REPORTED)
    assert not (kept_labels | set(ignored_labels)) & set(NOT_SELECTED)

    assert ignored_labels["no_sensor"].startswith("No Sensor connected")
    assert "No Wafer parent connected" in ignored_labels["no_wafer"]
    assert "problem with VBD retrieval" in ignored_labels["no_vbd"]
    assert ignored_labels["low_vbd"] == "VBD (140.0 V) is below 150.0 V; excluded from pairing"
    assert ignored_labels["unknown_design"] == hm.DESIGN_UNKNOWN_REASON
    assert stats["n_kept"] == 12 and stats["n_by_design"] == {"IHEP": 8, "USTC": 4}


def test_pairs_inside_each_design_and_bin(pop):
    _, _, groups, total, leftover, stats = run()
    expected = {
        # 152 | 157.5 158: the closest two pair up, the odd one out waits
        "IHEP | 150-160V": ([("ihep_157", "ihep_158")], ["ihep_152"]),
        "IHEP | 160-170V": ([], ["ihep_163"]),
        "IHEP | 170-180V": ([("ihep_171", "ihep_iv_172")], ["ihep_176"]),
        "IHEP | >190V": ([], ["ihep_195"]),
        "USTC | 150-160V": ([("ustc_154", "ustc_159")], []),
        "USTC | 180-190V": ([("ustc_181", "ustc_188")], []),
    }
    for title, group in groups.items():
        pairs, left = expected.get(title, ([], []))
        assert labels_of_pairs(pop, group) == pairs, title
        assert [pop.label_of(lo[1]) for lo in group["leftover"]] == left, title
    assert total == pytest.approx(0.5 + 1.0 + 5.5 + 7.0)
    assert stats["n_pairs"] == 4


def test_vbd_falls_back_to_iv_curves_when_not_stored(pop, db):
    _, kept, *_ = run()
    vbd = {pop.label_of(k[1]): k[2] for k in kept}
    assert vbd["ihep_iv_172"] == pytest.approx(172.0)
    assert vbd["ihep_163"] == 163.0
    iv_lookups = [e for e in db.fetches if e.startswith("/sensorivview")]
    # only sensors without a stored VBD go to the raw IVs: the fallback one and no_vbd
    assert {e.split("serial_number=")[1].split("&")[0] for e in iv_lookups} == {
        "20WS2001002001",
        "20WS2001002401",
    }


def test_designs_are_mixed_only_on_request(pop):
    _, kept, groups, *_ = run(allow_mixed_sensor_designs=True)
    assert "unknown_design" in {pop.label_of(k[1]) for k in kept}
    assert all(g["design"] is None for g in groups.values())
    # 152 154 157.5 158 159.5 in one bin: leaving 159.5 out is cheapest
    assert labels_of_pairs(pop, groups["150-160V"]) == [
        ("ihep_152", "ustc_154"),
        ("ihep_157", "ihep_158"),
    ]
    # without the flag a pair never crosses designs
    _, _, groups, *_ = run()
    for g in groups.values():
        for a, b in g["pairs"]:
            assert a[3] == b[3] == g["design"]


def test_explicit_sn_list_reports_every_rejection(pop, db):
    bad_spec = db.add_part("Hybrid", "20WHXNIP010099", location_id=MAINZ)
    typo = hybrid_sn(9999)
    sns = [pop.sn("ihep_157"), pop.sn("ihep_158"), pop.sn("assembled"), pop.sn("elsewhere")]
    sns += [typo, db.parts[bad_spec]["serial_number"]]

    ignored, kept, groups, *_, stats = run(hybrid_sns=sns)
    reasons = dict(stats["rejected_sns"])
    assert reasons == {
        pop.sn("assembled"): hm.SN_REJECT_ASSEMBLED,
        pop.sn("elsewhere"): hm.SN_REJECT_LOCATION.format(location="mainz"),
        typo: hm.SN_REJECT_UNKNOWN,
        "20WHXNIP010099": hm.SN_REJECT_INVALID,
    }
    assert {pop.label_of(k[1]) for k in kept} == {"ihep_157", "ihep_158"}
    assert labels_of_pairs(pop, groups["IHEP | 150-160V"]) == [("ihep_157", "ihep_158")]


def test_sn_list_without_location_ignores_where_parts_are(pop):
    _, kept, *_, stats = run(location=None, hybrid_sns=[pop.sn("elsewhere"), pop.sn("ihep_152")])
    assert stats["rejected_sns"] == []
    assert {pop.label_of(k[1]) for k in kept} == {"elsewhere", "ihep_152"}


def test_location_or_sns_is_a_union(pop):
    _, kept, *_, stats = run(hybrid_sns=[pop.sn("elsewhere")], location_scope="or")
    assert stats["rejected_sns"] == []
    assert {pop.label_of(k[1]) for k in kept} == set(PAIRABLE) | {"elsewhere"}


def test_manually_ignored_hybrids_are_reported(pop):
    ignored, kept, groups, *_, stats = run(manual_ignore_hybrid_sns=[pop.sn("ihep_158")])
    assert [pop.label_of(i[1]) for i in ignored][:1] == ["ihep_158"]
    assert stats["n_manual"] == 1
    # 152 157.5 left in the bin: they now pair up
    assert labels_of_pairs(pop, groups["IHEP | 150-160V"]) == [("ihep_152", "ihep_157")]


def test_one_failing_lookup_does_not_abort_the_run(pop, monkeypatch):
    real = util.get_vbd_for_sensor_via_wafer

    def flaky(sensor_sn, wafer_sn, metric="VBD_AVERAGE"):
        if sensor_sn == "20WS2001000501":  # sensor of ihep_171
            raise util.requests.exceptions.ConnectionError("read timed out")
        return real(sensor_sn, wafer_sn, metric)

    monkeypatch.setattr(util, "get_vbd_for_sensor_via_wafer", flaky)
    ignored, kept, *_ = run()
    reasons = {pop.label_of(i[1]): i[2] for i in ignored}
    assert reasons["ihep_171"] == (
        "Unhandled exception during scoring: ConnectionError: read timed out"
    )
    assert len(kept) == len(PAIRABLE) - 1


@pytest.mark.parametrize("submode,straddling,unoccupied", [("min", 2, 0), ("average", 2, 1)])
def test_pair_before_binning_on_the_population(pop, submode, straddling, unoccupied):
    """IHEP pairs across the whole range: 152+157.5, 158+163, 171+172, 176+195."""
    _, _, groups, _, leftover, stats = run(mode=PAIR, pair_binning_submode=submode)
    assert leftover == []
    assert stats["n_pairs"] == 6
    assert stats["n_straddling_pairs"] == straddling
    assert stats["n_unoccupied_bin_pairs"] == unoccupied
    where = "IHEP | 180-190V" if submode == "average" else "IHEP | 170-180V"
    assert ("ihep_176", "ihep_195") in labels_of_pairs(pop, groups[where])


def test_nothing_to_pair(db):
    db.add_part("Hybrid", hybrid_sn(1), location_id=MAINZ)  # no sensor
    ignored, kept, groups, total, leftover, stats = run()
    assert kept == [] and total == 0.0 and stats["n_algo"] == 1
    assert all(g["n"] == 0 for g in groups.values())


# --- logbook (main) ---------------------------------------------------------------------


def test_main_writes_the_logbook(pop, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    assert hm.main() == 0
    (logbook,) = tmp_path.glob("pairings_*.md")
    assert logbook.name == "pairings_Only_Sensor_VBD_closest_mainz.md"
    text = logbook.read_text()
    assert "### Group `IHEP | 150-160V` (3 parts)" in text
    assert "### Group `USTC | 180-190V` (2 parts)" in text
    assert "No Sensor connected" in text
    pair_line = (
        f"- {pop.pid('ustc_181')}, {pop.sn('ustc_181')}, 181.0, USTC + "
        f"{pop.pid('ustc_188')}, {pop.sn('ustc_188')}, 188.0, USTC"
    )
    assert pair_line in [" ".join(line.split()) for line in text.splitlines()]


def test_strict_sns_fails_the_run_on_a_rejected_sn(pop, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(hm, "hybrid_sns", [pop.sn("ihep_152"), hybrid_sn(9999)])
    monkeypatch.setattr(hm.args, "strict_sns", True)
    assert hm.main() == 1
    text = next(tmp_path.glob("pairings_*.md")).read_text()
    assert f"`{hybrid_sn(9999)}`: {hm.SN_REJECT_UNKNOWN}" in text
