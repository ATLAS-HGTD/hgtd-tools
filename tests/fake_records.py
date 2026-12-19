"""Realistic ProdDB records for the tests, built on top of FakeProdDB.

Each builder adds a small but complete slice of the HGTD parts tree, with
serial numbers that pass `util.check_SN_valid`, so the scripts are exercised
on the same shapes of data they meet in production:

* `hybrid_population`  Hybrids at one assembly site, each with its Sensor and
                       Wafer and a stored (or only IV-derivable) VBD, plus the
                       broken cases hybridmatch has to report instead of pairing.
* `module_tree`        a Module with its Module Flex, two Hybrids, Sensors and
                       ASICs, ready to be shipped by clever-ship.
* `loaded_slot`        a real slot from the bundled slot table with its Module,
                       Detector Unit and PEB in place, ready for a Flex Tail.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from hgtd_tools import data

MAINZ = data.relevant_location_IDs_by_shortname["mainz"]
IHEP = data.relevant_location_IDs_by_shortname["ihep"]


def hybrid_sn(n):
    """Pre-production Hybrid SN: NCAP / NCAP / IFAE, batch 01, counter n."""
    return f"20WHNNIP01{n:04d}"


def sensor_sn(n, design="IHEP"):
    """Main sensor SN; manufacturer digit 2 = IHEP-IME, 4 = USTC-IME production."""
    manu = {"IHEP": "2", "USTC": "4"}[design]
    return f"20WS{manu}001{n:04d}01"


def wafer_sn(n, design="IHEP"):
    """Wafer SN; manufacturer digit 0 = IHEP-IME, 1 = USTC-IME."""
    manu = {"IHEP": "0", "USTC": "1"}[design]
    return f"20WS0{manu}0100{n:04d}"


@dataclass
class Population:
    """What `hybrid_population` built, by label: label -> (part_id, SN)."""

    hybrids: dict = field(default_factory=dict)
    vbd: dict = field(default_factory=dict)  # label -> VBD the test may expect
    design: dict = field(default_factory=dict)  # label -> "IHEP" / "USTC" / None

    def sn(self, label):
        return self.hybrids[label][1]

    def pid(self, label):
        return self.hybrids[label][0]

    def label_of(self, sn):
        return next(k for k, (_, s) in self.hybrids.items() if s == sn)


def add_hybrid_with_sensor(
    db,
    pop,
    label,
    n,
    design="IHEP",
    vbd=None,
    iv_vbd=None,
    location_id=MAINZ,
    with_sensor=True,
    with_wafer=True,
    sensor=None,
    wafer=None,
):
    """Hybrid -> Sensor (child, empty position) -> Wafer (parent of the sensor).

    vbd:    stored in /sensorvbdv2view for the sensor (looked up via the wafer)
    iv_vbd: only raw IV curves in /sensorivview, breaking down at this voltage,
            so the VBD has to be computed by the IV fallback
    """
    hy_sn = hybrid_sn(n)
    hy = db.add_part("Hybrid", hy_sn, location="site", location_id=location_id)
    pop.hybrids[label] = (hy, hy_sn)
    pop.design[label] = design
    pop.vbd[label] = vbd if vbd is not None else iv_vbd
    if not with_sensor:
        return hy
    s_sn = sensor or sensor_sn(n, design)
    w_sn = wafer or wafer_sn(n, design)
    s = db.add_part("Sensor", s_sn, location="site", location_id=location_id)
    db.relate(s, hy)
    if with_wafer:
        w = db.add_part("Wafer", w_sn)
        db.relate(s, w, s_sn[-2:])  # position in the wafer = last two digits of the sensor SN
    if vbd is not None:
        db.add_vbd(s_sn, w_sn, vbd)
    if iv_vbd is not None:
        db.add_sensor_ivs(s_sn, iv_vbd)
    return hy


def hybrid_population(db):
    """Hybrids waiting at Mainz for module assembly.

    Pairable (VBD stored in the DB):
        IHEP: 152.0, 157.5, 158.0 (150-160V), 163.0 (160-170V),
              171.0, 176.0 (170-180V), 195.0 (>190V)
        USTC: 154.0, 159.5 (150-160V), 181.0, 188.0 (180-190V)
    Pairable via the IV fallback (no VBD stored, raw IVs only):
        IHEP: breaks down at ~172 V
    Reported, never paired:
        low_vbd       VBD 140 V, below the 150 V cut
        no_sensor     no Sensor child
        no_wafer      Sensor without a Wafer parent
        no_vbd        neither a stored VBD nor IV curves
        unknown_design  Sensor/Wafer SNs that give no IHEP/USTC design
    Not even selected:
        assembled     already has a Module parent
        elsewhere     at IHEP, not at Mainz
    """
    pop = Population()
    add = lambda label, n, **kw: add_hybrid_with_sensor(db, pop, label, n, **kw)  # noqa: E731

    add("ihep_152", 1, vbd=152.0)
    add("ihep_157", 2, vbd=157.5)
    add("ihep_158", 3, vbd=158.0)
    add("ihep_163", 4, vbd=163.0)
    add("ihep_171", 5, vbd=171.0)
    add("ihep_176", 6, vbd=176.0)
    add("ihep_195", 7, vbd=195.0)
    add("ustc_154", 11, design="USTC", vbd=154.0)
    add("ustc_159", 12, design="USTC", vbd=159.5)
    add("ustc_181", 13, design="USTC", vbd=181.0)
    add("ustc_188", 14, design="USTC", vbd=188.0)
    add("ihep_iv_172", 20, iv_vbd=172.0)

    add("low_vbd", 21, vbd=140.0)
    add("no_sensor", 22, with_sensor=False)
    add("no_wafer", 23, vbd=165.0, with_wafer=False)
    add("no_vbd", 24)
    add(
        "unknown_design",
        25,
        vbd=166.0,
        sensor="20WS9001002501",  # manufacturer digit 9: no known design
        wafer="20WS0901000025",
    )
    pop.design["unknown_design"] = None

    add("assembled", 26, vbd=155.0)
    module = db.add_part("Module", "20WMOMP1000026", location_id=MAINZ)
    db.relate(pop.pid("assembled"), module, "HV")
    add("elsewhere", 27, vbd=156.0, location_id=IHEP)
    return pop


PAIRABLE = (
    "ihep_152 ihep_157 ihep_158 ihep_163 ihep_171 ihep_176 ihep_195 ihep_iv_172 "
    "ustc_154 ustc_159 ustc_181 ustc_188"
).split()
REPORTED = "low_vbd no_sensor no_wafer no_vbd unknown_design".split()
NOT_SELECTED = "assembled elsewhere".split()


# --- shipments -----------------------------------------------------------------


@dataclass
class ModuleTree:
    module: int
    module_flex: int
    hybrids: list
    sensors: list
    asics: list

    @property
    def descendants(self):
        return [self.module_flex, *self.hybrids, *self.sensors, *self.asics]

    @property
    def all_parts(self):
        return [self.module, *self.descendants]


def module_tree(db, n=1, location_id=MAINZ):
    """Module -> Module Flex + HV/LV Hybrid -> Sensor + 2 ASICs each.

    Every part carries a comment_description in the DB, but the relations hold
    the short part records without it, as /childslist does, so clever-ship has
    to complete the comments from /part/{id}/.
    """
    mo = db.add_part("Module", f"20WMOMP100{n:04d}", location_id=location_id, comment=f"module {n}")
    mf = db.add_part("Module Flex", f"20WMF{n:09d}", comment=f"flex of module {n}")
    db.relate(mf, mo)
    hybrids, sensors, asics = [], [], []
    for side, k in (("HV", 2 * n), ("LV", 2 * n + 1)):
        hy = db.add_part("Hybrid", hybrid_sn(100 + k), comment=f"{side} hybrid of module {n}")
        db.relate(hy, mo, side)
        s = db.add_part("Sensor", sensor_sn(100 + k), comment="")
        db.relate(s, hy)
        hybrids.append(hy)
        sensors.append(s)
        for chip in (1, 2):
            a = db.add_part("ASIC", f"ASIC-{n}-{side}-{chip}", comment=f"chip {chip}")
            db.relate(a, hy, str(chip))
            asics.append(a)
    # /childslist returns the short records: strip the comment from the relations
    for rel in db.relations:
        for side in ("part", "part_parent"):
            rel[side] = {k: v for k, v in rel[side].items() if k != "comment_description"}
    return ModuleTree(mo, mf, hybrids, sensors, asics)


# --- slots / flex tails ------------------------------------------------------------


@dataclass
class LoadedSlot:
    slot: dict  # row of the bundled slot table
    module: int
    du: int
    du_position: str  # R<row>M<module> of the module on its DU
    peb: int
    peb_position: str  # V<vessel>L<layer>Q<quadrant>
    vlq: str


def loaded_slot(db, slot, detector_id, peb_type=None):
    """Put a Module, its DU and the quadrant's PEB in place around `slot`.

    `slot` is a row of the bundled slot table; the Slot part gets its real
    part_id, so plan_add_ft and plan_slot_rewiring see the same ids as on
    the real ProdDB. peb_type defaults to the type the slot needs.
    """
    if slot["part_id"] not in db.parts:
        db.add_part("Slot", slot["part_serial_number"], part_id=slot["part_id"])
    vlq = f"V{slot['Vessel']}L{slot['Layer']}Q{slot['Quadrant']}"
    du_position = f"R{slot['SU_Row']}M{slot['SU_Module']}"
    n = len(db.parts)
    du = db.add_part("Detector Unit", f"20WDU{slot['SU_type']}{n:04d}")
    db.relate(du, detector_id, vlq)
    mo = db.add_part("Module", f"20WMOMM1{n:06d}")
    db.relate(mo, du, du_position)
    db.relate(mo, slot["part_id"])
    peb_type = peb_type or slot["PEB_type"]
    peb = db.add_part("PEB", f"20WPEB000{peb_type}{n:02d}")
    db.relate(peb, detector_id, vlq)
    return LoadedSlot(slot, mo, du, du_position, peb, vlq, vlq)


def flex_tail_sn(category, n=1, vendor="C", generation="M1F"):
    """FT SN 20WFT<vendor><generation><category:02d><counter:03d>, 14 characters."""
    return f"20WFT{vendor}{generation}{category:02d}{n:03d}"
