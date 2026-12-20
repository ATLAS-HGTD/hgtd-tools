"""Tk-free logic behind the hgtd-tools GUI.

Everything in this module is plain Python: it talks to ProdDB through
`hgtd_tools.api` / `hgtd_tools.util`, applies the HGTD assembly rules and
returns data. It never imports tkinter or customtkinter and never touches a
widget, so it is

  * safe to call from a worker thread (the GUI does exactly that), and
  * testable without a display, by patching `util` / `api`.

Errors are reported by raising:

  * `ApiFailure`      - a ProdDB request failed (network, HTTP, bad status).
  * `RelationRefused` - the request was understood but violates an assembly
                        rule; nothing has been written to ProdDB.

Writes follow a plan / confirm / execute pattern. A `plan_*` function only
reads from ProdDB and returns a `RelationPlan`: an ordered list of `Step`s,
plus an optional `Confirmation` the user has to give before an overwrite.
`execute_plan` then performs the writes. The GUI shows the confirmation
dialog in between, on the Tk main thread.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import requests

from hgtd_tools import api, data, util

# === Operation modes =========================================================

MODE_MA = "Module Assembly"
MODE_ML = "Module Loading"
MODE_DU = "Detector Assembly (CERN): DU"
MODE_PEB = "Detector Assembly (CERN): PEB"
MODE_FT = "Detector Assembly (CERN): FT"
OPERATION_MODES = (MODE_MA, MODE_ML, MODE_DU, MODE_PEB, MODE_FT)

# (parent kind, child kind) shown in the generic parent/child panel per mode
PARENT_CHILD_KINDS = {
    MODE_ML: ("Detector Unit", "Module"),
    MODE_DU: ("Detector", "Detector Unit"),
    MODE_PEB: ("Detector", "PEB"),
}

# === Selection helpers =======================================================

PLACEHOLDER = "- Select -"
SELECTION_PLACEHOLDERS = {PLACEHOLDER, "", "- automatic -", "VxLyQz"}
N_ITEMS_PER_PAGE = 16

REQUEST_EXCEPTIONS = (
    requests.exceptions.HTTPError,
    requests.exceptions.ConnectionError,
    requests.exceptions.Timeout,
    requests.exceptions.RequestException,
    ValueError,
    RuntimeError,
)


def chunk(seq, n=N_ITEMS_PER_PAGE):
    """Split a list into pages of at most `n` items."""
    seq = list(seq)
    return [seq[i : i + n] for i in range(0, len(seq), n)]


DU_TYPES_CHUNKED = chunk(["All DU types"] + data.allDUkeysList)
PEB_TYPES_CHUNKED = chunk(["All PEB types"] + data.allPEBs)


def any_placeholder(values):
    """True if any of `values` is still a placeholder (nothing selected)."""
    return any(v in SELECTION_PLACEHOLDERS for v in values)


@dataclass(frozen=True)
class PartChoices:
    """Parts offered in one paged combobox, sorted by serial number."""

    parts: tuple = ()
    sns: tuple = ()
    part_ids: tuple = ()

    @classmethod
    def from_parts(cls, parts):
        """Build the choices from part records, sorted by serial number.

        Examples:
            >>> c = PartChoices.from_parts([{"serial_number": "B", "part_id": 2},
            ...                             {"serial_number": "A", "part_id": 1}])
            >>> c.sns, c.id_of("B")
            (('A', 'B'), 2)
        """
        pairs = util.get_relevant_SNs_and_partIDs(list(parts))
        return cls(
            parts=tuple(parts),
            sns=tuple(p[0] for p in pairs),
            part_ids=tuple(p[1] for p in pairs),
        )

    @property
    def chunks(self):
        """The serial numbers split into pages of 16 for the combobox."""
        return chunk(self.sns)

    @property
    def n_pages(self):
        """Number of pages of the combobox."""
        return len(self.chunks)

    def id_of(self, sn):
        """part_id for a serial number shown in the combobox."""
        return self.part_ids[self.sns.index(sn)]

    def __len__(self):
        return len(self.sns)


EMPTY_CHOICES = PartChoices()

# === Errors ==================================================================


class ApiFailure(Exception):
    """A ProdDB request failed. `context` is a user-facing summary, `detail`
    the raw error / response text."""

    def __init__(self, detail, context=None):
        super().__init__(detail)
        self.detail = str(detail)
        self.context = context


class RelationRefused(Exception):
    """An assembly rule forbids the requested change. Nothing was written."""


def _call(fn, *args, context=None, expected_prefix="200", **kwargs):
    """Run a util/api getter returning (result, response_text).

    Converts request exceptions and unexpected status texts to ApiFailure.
    """
    try:
        result, response_text = fn(*args, **kwargs)
    except REQUEST_EXCEPTIONS as e:
        raise ApiFailure(str(e), context=context) from e
    if not str(response_text).startswith(expected_prefix):
        raise ApiFailure(str(response_text), context=context)
    return result


def get_parents(part_id, of_kind="all", context=None):
    """`util.get_parents`, but raising `ApiFailure` with `context` as message if it fails.

    Returns:
        The relation records (without the response text).
    """
    return _call(util.get_parents, part_id, ofKind=of_kind, context=context)


def get_children(part_id, of_kind="all", context=None):
    """`util.get_children`, but raising `ApiFailure` with `context` as message if it fails.

    Returns:
        The relation records (without the response text).
    """
    return _call(util.get_children, part_id, ofKind=of_kind, context=context)


def get_parts(kind, context=None, **kwargs):
    """`util.get_relevant_parts` for `kind`, but raising `ApiFailure` if it fails.

    Returns:
        The part records (without the response text).
    """
    return _call(util.get_relevant_parts, kind, context=context, **kwargs)


def _kop_id(relation, side):
    """kind_of_part_id of relation[side] ('part' or 'part_parent') as string."""
    return str(relation[side]["kind_of_part"]["kind_of_part_id"])


def _is_kind(relation, side, kind):
    return _kop_id(relation, side) == str(data.KoPID_from_partKoPName[kind])


# === Startup =================================================================


def login(username, password, totp):
    """Authenticate against CERN SSO. Returns (cern_upn or None, response_text)."""
    try:
        return api.get_user(username, password, totp)
    except REQUEST_EXCEPTIONS as e:
        return None, str(e)


def fetch_upstream_version():
    """Returns the latest published version string; raises ApiFailure."""
    return _call(
        api.get_version,
        context="Version of hgtd-tools could not be compared to upstream, "
        "check your web connection!",
    )


def compare_versions(mine, upstream):
    """'rc', 'current' or 'outdated'."""
    if "rc" in mine:
        return "rc"
    return "current" if mine == upstream else "outdated"


def load_reference_data():
    """(manufacturers, locations) from ProdDB."""
    context = "Manufacturers / locations could not be loaded from ProdDB API."
    manufacturers = _call(util.get_manufacturers, context=context)
    locations = _call(util.get_locations, context=context)
    return manufacturers, locations


def load_slots():
    """Static slot table (served from the package assets)."""
    return get_parts(
        "Slot",
        context="Slots could not be loaded from ProdDB API.",
        getFullAttributes=True,
        useLocal=True,
    )


# === Generic parent / child panel (ML, DA-DU, DA-PEB) ========================


@dataclass(frozen=True)
class PCFilters:
    """Snapshot of the filter widgets of the parent/child panel."""

    par_type: str | None = None
    chi_type: str | None = None
    child_manu: str | None = None
    child_conn: str | None = None
    child_sn_filter: str = ""


_PC_CONTEXT = "Parents / Children could not be loaded from ProdDB API."


def fetch_parent_choices(parent_kind, child_kind, filters):
    """Parents offered in Module Loading and Detector Assembly, filtered by `filters`.

    For a Detector Unit -> Module relation, the DU type filter applies.
    """
    parts = get_parts(parent_kind, context=_PC_CONTEXT)
    kwargs = {}
    if parent_kind == "Detector Unit" and child_kind == "Module":
        kwargs["sn_does_include"] = filters.par_type
    return PartChoices.from_parts(util.select_parts(parts, **kwargs))


def fetch_child_choices(parent_kind, child_kind, filters):
    """Children offered in Module Loading and Detector Assembly, filtered by `filters`.

    Applies the manufacturer filter for Modules, the type filter for Detector Units and
    PEBs (a serial number filter takes precedence), and with "Not yet connected
    children" keeps only parts without any parent.
    """
    parts = get_parts(child_kind, context=_PC_CONTEXT)
    kwargs = {}
    if parent_kind == "Detector Unit" and child_kind == "Module":
        kwargs["manu_name"] = filters.child_manu
    elif parent_kind == "Detector" and child_kind in ("Detector Unit", "PEB"):
        kwargs["sn_does_include"] = filters.chi_type
    if filters.child_sn_filter:  # takes precedence over the type filter
        kwargs["sn_does_include"] = filters.child_sn_filter
    kwargs["no_parents_ofKind"] = (
        "all" if filters.child_conn == "Not yet connected children" else None
    )
    return PartChoices.from_parts(util.select_parts(parts, **kwargs))


def du_type_from_sn(sn):
    """Detector Unit type contained in a serial number, e.g. `"BO05"` for
    `"20WDUMM1BO0501"`, or `None`.
    """
    return next((key for key in data.allDUs if key in str(sn)), None)


def peb_type_from_sn(sn):
    """PEB type contained in a serial number, e.g. `"3B"`, or `None`."""
    return next((p for p in data.allPEBs if p in str(sn)), None)


@dataclass
class DUState:
    """What the canvas needs to draw a Detector Unit."""

    du_type: str | None
    interlock_slots: list = field(default_factory=list)
    # parents of the selected child module (Module Loading only)
    module_relations_DU: list = field(default_factory=list)
    module_relations_SLOT: list = field(default_factory=list)
    # DU -> Module relations, and where the DU sits in the detector
    du_module_relations: list = field(default_factory=list)
    detector_placements: list = field(default_factory=list)

    @property
    def slots(self):
        """Module positions (slots) of this DU type, from `data.allDUs`; empty if unknown."""
        return data.allDUs[self.du_type] if self.du_type else []

    @property
    def fully_loaded(self):
        """True if every module position of the DU holds a Module."""
        return self.du_type is not None and len(self.du_module_relations) == len(self.slots)

    @property
    def used_positions(self):
        """Positions (`RxMy`) on the DU that already hold a Module."""
        return [str(r["position"]) for r in self.du_module_relations]


def fetch_du_state(du_sn, du_part_id, module_part_id=None):
    """Load a DU (and optionally the module about to be loaded into it)."""
    state = DUState(du_type=du_type_from_sn(du_sn))

    if module_part_id is not None:
        # record all parent kinds, so a module is never loaded twice
        for r in get_parents(
            module_part_id, context="Module relations could not be loaded from ProdDB API."
        ):
            if _is_kind(r, "part_parent", "Detector Unit"):
                state.module_relations_DU.append(r)
            if _is_kind(r, "part_parent", "Slot"):
                state.module_relations_SLOT.append(r)

    if state.du_type is None:
        return state

    state.interlock_slots = list(data.DU_Interlock_dict[state.du_type])
    context = "DU relations could not be loaded from ProdDB API."
    children = get_children(du_part_id, of_kind="Module", context=context)
    state.detector_placements = get_parents(du_part_id, of_kind="Detector", context=context)
    state.du_module_relations = [
        r
        for r in children
        if str(r["part_parent"]["part_id"]) == str(du_part_id) and _is_kind(r, "part", "Module")
    ]
    return state


def fetch_peb_state(peb_sn, peb_part_id):
    """(peb_type, detector placements). No request if the type is unknown."""
    peb_type = peb_type_from_sn(peb_sn)
    if peb_type is None:
        return None, []
    placements = get_parents(
        peb_part_id,
        of_kind="Detector",
        context="PEB relations could not be loaded from ProdDB API.",
    )
    return peb_type, placements


def point_in_rect(rect, x, y):
    """True if (x, y) lies inside rect = {x, y, w, h} (edges included)."""
    return rect["x"] <= x <= rect["x"] + rect["w"] and rect["y"] <= y <= rect["y"] + rect["h"]


_MSG_MODULE_HAS_PARENT = (
    "Your selected child is already connected to some parent.\n"
    "Select a different one, or disconnect the parents of this "
    "module by inspecting the Module.\nThere you can delete "
    "existing relations with the red trash button."
)
_MSG_OUTSIDE_SLOT = "Place mouse in some module slot."
_MSG_SLOT_IN_USE = (
    "This slot is already in use.\n"
    "Select a different one, or disconnect the already "
    "loaded module.\nFor unloading, use the red button."
)


def evaluate_module_loading_click(module_has_parent, mouse_in_slot, slot_occupied, slot):
    """Decide what a canvas click in Module Loading means.

    Returns (position, warning): `position` is the slot to load into, or None
    to keep "- automatic -"; `warning` is the text to show, or None.
    """
    messages = []
    if module_has_parent:
        messages.append(_MSG_MODULE_HAS_PARENT)
    if not mouse_in_slot:
        messages.append(_MSG_OUTSIDE_SLOT)
    elif slot_occupied:
        messages.append(_MSG_SLOT_IN_USE)
    if messages:
        return None, "\n\n".join(messages)
    return slot, None


# === FT panel (DA-FT) ========================================================

_FT_GEN_DEMO_V1 = (
    "20WFTC11F/20WFTS11F/20WFTG11F (old order cat 01--36), 20WFTG12F (new order cat 37--57)",
    "20WFTC11F/20WFTS11F/20WFTG11F/20WFTG12F",
)
_FT_GEN_PREPROD = (
    "20WFTCP1F/20WFTSP1F/20WFTGP1F/20WFTMP1F (cat 01--62)",
    "20WFTCP1F/20WFTSP1F/20WFTGP1F/20WFTMP1F",
)
_FT_GEN_PROD = (
    "20WFTCM1F/20WFTSM1F/20WFTGM1F/20WFTMM1F (cat 01--62)",
    "20WFTCM1F/20WFTSM1F/20WFTGM1F/20WFTMM1F",
)


def combined_slot_sn(vessel, layer, quadrant, row, module):
    """Serial number of a slot from its global coordinates.

    Examples:
        >>> combined_slot_sn("2", 2, 1, 9, 6)
        'V2:L2:Q1:R9:M6'
    """
    return f"V{vessel}:L{layer}:Q{quadrant}:R{row}:M{module}"


def find_slot(slots, slot_sn):
    """The slot with serial number `slot_sn` in the slot table `slots`, or `None`."""
    return next((s for s in slots or [] if str(s["part_serial_number"]) == str(slot_sn)), None)


@dataclass(frozen=True)
class FtRequirement:
    """Which FTs fit a slot. generation_label is None if no rule applies."""

    generation_label: str | None
    ft_filter: str  # "<gen>/<gen>...+<category>", "" if no rule applies
    type_label: str


def ft_requirement_for_slot(slot, vessel):
    """Which Flex Tails fit a slot: generation and length category.

    The generation depends on the vessel: production FTs on the full detector
    (vessels 1 and 2), pre-production FTs on Module 0 (`"M"`), and on the demonstrator
    (`"D"`) those of its PEB type. The length category comes from the slot table.

    Args:
        slot: row of the slot table (`util.get_relevant_parts("Slot", ...)`).
        vessel: `"1"`, `"2"`, `"M"` or `"D"`.

    Returns:
        An `FtRequirement`; its `ft_filter` is `""` where no rule applies.

    Examples:
        >>> ft_requirement_for_slot(find_slot(slots, "V2:L2:Q1:R9:M6"), "2").ft_filter
        '20WFTCM1F/20WFTSM1F/20WFTGM1F/20WFTMM1F+51'
    """
    if vessel == "D":
        # Demonstrator V1 sits on PEB 1F, V2 on PEB 3F
        gen = {"1F": _FT_GEN_DEMO_V1, "3F": _FT_GEN_PREPROD}.get(slot["PEB_type"])
    elif vessel == "M":  # Module 0
        gen = _FT_GEN_PREPROD
    else:  # full detector
        gen = _FT_GEN_PROD
    category = slot["FT_length_category"]
    return FtRequirement(
        generation_label=gen[0] if gen else None,
        ft_filter=f"{gen[1]}+{category}" if gen else "",
        type_label=f"{category} ({slot['FT_Length_mm']} mm)",
    )


def parse_ft_filter(ft_filter):
    """([generation substrings], category int or None)."""
    if not ft_filter:
        return [], None
    generations, category = ft_filter.rsplit("+", 1)
    return generations.split("/"), int(category)


def ft_fits_requirement(ft_sn, ft_filter):
    """True if the FT SN has an allowed generation and the slot's category."""
    try:
        gens, category = parse_ft_filter(ft_filter)
        return any(g in ft_sn for g in gens) and int(ft_sn[9:11]) == category
    except (ValueError, TypeError):
        return False


def fetch_ft_choices(ft_filter, sn_filter, ft_conn):
    """Flex Tails that fit an FT requirement, as offered in Detector Assembly: FT.

    Args:
        ft_filter: `FtRequirement.ft_filter` of the slot.
        sn_filter: extra substring of the serial number, or `None`.
        ft_conn: `"Not yet connected FTs"` to keep only FTs without a slot.
    """
    parts = get_parts("Flex Tail", context="Slots / FT could not be loaded from ProdDB API.")
    gens, category = parse_ft_filter(ft_filter)
    return PartChoices.from_parts(
        util.select_parts(
            parts,
            sn_does_include_any=" ".join(gens) or None,
            sn_does_include=sn_filter,
            sn_chars_9_to_10_eq=category,
            no_parents_ofKind=("Slot" if ft_conn == "Not yet connected FTs" else None),
        )
    )


def fetch_ft_slot_relations(ft_part_id):
    """Relations of a Flex Tail to its slot(s)."""
    return get_parents(
        ft_part_id,
        of_kind="Slot",
        context="FT relations could not be loaded from ProdDB API.",
    )


# === Module Assembly panel ===================================================

MA_BRANCHES = ("Module", "Module Flex", "HY_HV", "HY_LV")
_MA_KIND = {"Module": "Module", "Module Flex": "Module Flex", "HY_HV": "Hybrid", "HY_LV": "Hybrid"}
_MA_CONN_OFF = {"Module": "No filter"}  # all child branches use "All children"


@dataclass(frozen=True)
class MABranchFilter:
    """Filters of one Module Assembly combobox: location, manufacturer (Modules only),
    connection status and serial number substring.
    """

    location: str | None = None
    manufacturer: str | None = None  # only used for the Module branch
    connection: str | None = None
    sn_filter: str = ""


@dataclass(frozen=True)
class MAFilters:
    """Snapshot of all Module Assembly filter widgets."""

    branches: dict = field(default_factory=dict)

    def get(self, branch):
        """The filter of one branch, or an empty filter."""
        return self.branches.get(branch, MABranchFilter())


def ma_branches(update):
    """The Module Assembly branches to update: all of them for `"all"`, else just `update`."""
    return list(MA_BRANCHES) if update == "all" else [update]


def _ma_conn_active(branch, f):
    return f.connection is not None and f.connection != _MA_CONN_OFF.get(branch, "All children")


def _ma_has_cheap_filter(branch, f):
    cheap = [f.location not in (None, "", "All locations"), (f.sn_filter or "") != ""]
    if branch == "Module":
        cheap.append(f.manufacturer not in (None, "", "All manufacturers"))
    return any(cheap)


def ma_query_is_slow(filters, update="all"):
    """True if a branch filters by connection status only (one request per part)."""
    return any(
        _ma_conn_active(b, filters.get(b)) and not _ma_has_cheap_filter(b, filters.get(b))
        for b in ma_branches(update)
    )


def has_incomplete_connectivity(part_id):
    """A Module without a Module Flex or with fewer than two Hybrids."""
    return (
        len(get_children(part_id, of_kind="Module Flex")) == 0
        or len(get_children(part_id, of_kind="Hybrid")) < 2
    )


def fetch_ma_choices(filters, update="all"):
    """{branch: PartChoices} for the requested Module Assembly branches."""
    context = "Parents / Children could not be loaded from ProdDB API."
    raw = {b: get_parts(_MA_KIND[b], context=context) for b in ma_branches(update)}
    result = {}
    for branch, parts in raw.items():
        f = filters.get(branch)
        conn = _ma_conn_active(branch, f)
        if branch == "Module":
            selected = util.select_parts(
                parts,
                location_name=f.location,
                manu_name=f.manufacturer,
                sn_does_include=f.sn_filter or "",
                connection_predicate=has_incomplete_connectivity if conn else None,
            )
        else:
            selected = util.select_parts(
                parts,
                location_name=f.location,
                sn_does_include=f.sn_filter or "",
                no_parents_ofKind="Module" if conn else None,
            )
        result[branch] = PartChoices.from_parts(selected)
    return result


@dataclass
class ModuleChildren:
    """A Module's child relations, sorted: Module Flex, Hybrid at HV, Hybrid at LV, Hybrid
    without or with an invalid position, and anything unexpected; plus a text for the user.
    """

    module_flex: list = field(default_factory=list)
    hy_hv: list = field(default_factory=list)
    hy_lv: list = field(default_factory=list)
    hy_unknown_position: list = field(default_factory=list)
    hy_invalid_position: list = field(default_factory=list)
    unexpected: list = field(default_factory=list)
    info_text: str = ""


def classify_module_children(relations):
    """Sort Module -> child relations by kind and HV/LV position."""
    out = ModuleChildren()
    if not relations:
        return out
    lines = ["This Module is already connected to some children."]
    for r in relations:
        sn = r["part"]["serial_number"]
        pos = str(r["position"])
        if _is_kind(r, "part", "Module Flex"):
            out.module_flex.append(r)
            lines.append(f"Existing MF relation: {sn}.")
        elif _is_kind(r, "part", "Hybrid") and pos == "HV":
            out.hy_hv.append(r)
            lines.append(f"Existing HY HV-side relation: {sn}.")
        elif _is_kind(r, "part", "Hybrid") and pos == "LV":
            out.hy_lv.append(r)
            lines.append(f"Existing HY LV-side relation: {sn}.")
        elif _is_kind(r, "part", "Hybrid") and pos == "":
            out.hy_unknown_position.append(r)
            lines.append(
                f"Existing HY relation, at unknown empty position within module: {sn}.\n"
                "Please consider adding the child again with this tool to record a valid position."
            )
        elif _is_kind(r, "part", "Hybrid"):
            out.hy_invalid_position.append(r)
            lines.append(
                f"Existing HY relation, at invalid position {pos} within module: {sn}.\n"
                "Please consider adding the child again with this tool to record a valid "
                "position (DB convention: HV or LV)."
            )
        else:
            out.unexpected.append(r)
            lines.append(
                f"Existing unexpected relation to child: {sn}.\nPlease inspect the part and "
                "investigate why this is neither a module flex nor hybrid!"
            )
    out.info_text = "\n\n".join(lines)
    return out


def fetch_module_children(module_part_id):
    """Read a Module's children and sort them with `classify_module_children`."""
    return classify_module_children(
        get_children(
            module_part_id, context="Module relations could not be loaded from ProdDB API."
        )
    )


def fetch_module_parent(child_part_id, context):
    """Module parents of a Module Flex / Hybrid."""
    return get_parents(child_part_id, of_kind="Module", context=context)


# === Writes: plan / confirm / execute ========================================


@dataclass(frozen=True)
class Step:
    """One write. action: 'post' (target = payload), 'delete_record'
    (target = partstree record_id) or 'delete_parents' (target = part_id)."""

    action: str
    target: object
    of_kind: str = "all"


@dataclass(frozen=True)
class Confirmation:
    """The user must type `expected` before the plan may run."""

    prompt: str
    expected: str = "OVERWRITE"
    decline_message: str | None = None  # shown as warning if the user declines


@dataclass
class RelationPlan:
    """Writes planned by a `plan_*` function, to be run by `execute_plan`.

    Attributes:
        steps: the `Step`s, in order.
        confirmation: what the user must confirm before an overwrite, or `None`.
        warnings: problems the user should know about, not blocking the plan.
        rewire_vlq: after placing a DU, the `(vessel, layer, quadrant)` whose slots must be
            rewired.
    """

    steps: list
    confirmation: Confirmation | None = None
    warnings: list = field(default_factory=list)
    # DU placement: (vessel, layer, quadrant) whose slots must be rewired after
    rewire_vlq: tuple | None = None


def relation_payload(child_id, parent_id, user, position=""):
    """Payload for a new relation from `child_id` to `parent_id` at `position`.

    Raises:
        RelationRefused: if no user is logged in.

    Examples:
        >>> relation_payload(123, 456, "jdoe", "HV")
        {'position': 'HV', 'is_record_deleted': 'F', 'part': 123, 'part_parent': 456,
         'record_insertion_user': 'jdoe'}
    """
    if not user:
        raise RelationRefused("No user is logged in, so nothing was written to ProdDB API.")
    return {
        "position": position,
        "is_record_deleted": "F",
        "part": child_id,
        "part_parent": parent_id,
        "record_insertion_user": user,
    }


def _post(payload):
    return Step("post", payload)


def _delete_record(record_id):
    return Step("delete_record", record_id)


def execute_plan(plan):
    """Run the plan's steps in order. Returns the last response text.

    On failure raises ApiFailure whose context says how many steps had
    already been written, since ProdDB has no transactions.
    """
    response_text = ""
    n = len(plan.steps)
    for i, step in enumerate(plan.steps):
        try:
            if step.action == "post":
                response_text = api.post_information("/partstreelist", step.target, dryrun=False)
            elif step.action == "delete_record":
                response_text = api.delete_information(f"/partstreedelete/{step.target}/")
            elif step.action == "delete_parents":
                response_text = util.delete_parents(step.target, ofKind=step.of_kind)
            else:
                raise ValueError(f"unknown step action {step.action!r}")
            if not str(response_text).startswith("20"):
                raise RuntimeError(response_text)
        except REQUEST_EXCEPTIONS as e:
            done = f" {i} of {n} changes had already been written." if i else ""
            raise ApiFailure(
                str(e),
                context="Parent / Child relations could not be deleted or posted to ProdDB API."
                + done,
            ) from e
    return response_text


def plan_delete_parents(part_id, of_kind="all"):
    """Plan to delete all relations of a part to its parents (of one kind)."""
    return RelationPlan(steps=[Step("delete_parents", part_id, of_kind)])


_FETCH_CONTEXT = "Parent / Child relations could not be fetched from ProdDB API."


def plan_add_module_flex(mf_id, module_id, user):
    """MA: Module Flex -> Module."""
    payload = relation_payload(mf_id, module_id, user)
    if get_parents(mf_id, of_kind="Module", context=_FETCH_CONTEXT):
        raise RelationRefused(
            "You can not connect this MF to the selected module.\n"
            "First you need to delete its existing relation to a module!"
        )
    existing = get_children(module_id, of_kind="Module Flex", context=_FETCH_CONTEXT)
    if not existing:
        return RelationPlan(steps=[_post(payload)])
    # a MO <-> MF relation has no position, so every MF child is in the way
    return RelationPlan(
        steps=[_delete_record(c["record_id"]) for c in existing] + [_post(payload)],
        confirmation=Confirmation(
            prompt=(
                "This Module is already connected to (at least one) MF "
                f"{existing[-1]['part']['serial_number']}.\n"
                "Confirm by typing a confirmation: OVERWRITE to "
                "overwrite it with your selected MF:"
            )
        ),
    )


def plan_add_hybrid(hybrid_id, module_id, position, user):
    """MA: Hybrid -> Module on the HV or LV side.

    Old MO <-> HY relations had no enforced position, so only a hybrid on the
    *other* side is known to be harmless; empty or invalid positions count as
    occupying the target side and get replaced.
    """
    if position not in ("HV", "LV"):
        raise ValueError("position must be HV or LV")
    other_side = "LV" if position == "HV" else "HV"
    payload = relation_payload(hybrid_id, module_id, user, position=position)
    if get_parents(hybrid_id, of_kind="Module", context=_FETCH_CONTEXT):
        raise RelationRefused(
            "You can not connect this hybrid to the selected module.\n"
            "First you need to delete its existing relation to a module!"
        )
    in_the_way = [
        c
        for c in get_children(module_id, of_kind="Hybrid", context=_FETCH_CONTEXT)
        if str(c["position"]) != other_side
    ]
    if not in_the_way:
        return RelationPlan(steps=[_post(payload)])
    sns = ",".join(c["part"]["serial_number"] for c in in_the_way)
    positions = ",".join(str(c["position"]) for c in in_the_way)
    return RelationPlan(
        steps=[_delete_record(c["record_id"]) for c in in_the_way] + [_post(payload)],
        confirmation=Confirmation(
            prompt=(
                f"This Module is already connected to the non-{other_side}-side "
                f"HY(s) {sns}\nat position(s) {positions}.\n"
                f"Confirm by typing a confirmation: OVERWRITE to "
                f"overwrite ALL known non-{other_side}-side "
                f"hybrid children of the selected parent module "
                f"with your selected HY:"
            )
        ),
    )


def plan_add_ft(ft_sn, ft_id, slot, ft_filter, user):
    """DA-FT: FT -> Slot, and from there to the slot's Module(s), their DU(s)
    and the PEB of the right type in the same quadrant.

    Positions of the new relations:
      FT -> Slot, FT -> Module: empty
      FT -> Detector Unit, FT -> PEB: the module's local position on its DU (RxMy)

    All preconditions are checked before anything is written.
    """
    refuse = "You can not connect this FT to the selected slot.\n"
    if not ft_fits_requirement(ft_sn, ft_filter):
        raise RelationRefused(refuse + "Check the FT generation and FT category requirements!")

    slot_id = slot["part_id"]
    slot_sn = str(slot["part_serial_number"])
    quadrant_pos = f"V{slot_sn[1]}L{slot_sn[4]}Q{slot_sn[7]}"

    occupying = get_children(slot_id, of_kind="Flex Tail", context=_FETCH_CONTEXT)
    modules = get_children(slot_id, of_kind="Module", context=_FETCH_CONTEXT)
    if not modules:
        raise RelationRefused(refuse + "There is no module occupying this slot!")

    posts = [_post(relation_payload(ft_id, slot_id, user))]
    pebs = None
    for m in modules:
        module_id = m["part"]["part_id"]
        posts.append(_post(relation_payload(ft_id, module_id, user)))
        du_rels = get_parents(module_id, of_kind="Detector Unit", context=_FETCH_CONTEXT)
        if not du_rels:
            raise RelationRefused(refuse + "There is no detector unit on the cooling plate!")
        # the module's local position on its DU (RxMy); the FT gets it on the DU and the PEB
        local_positions = {str(r["position"]) for r in du_rels}
        if len(local_positions) != 1:
            raise RelationRefused(
                refuse + f"Module {m['part']['serial_number']} sits on its Detector Unit(s) "
                f"at more than one position ({', '.join(sorted(local_positions))})."
            )
        (local_position,) = local_positions
        for du_rel in du_rels:
            posts.append(
                _post(
                    relation_payload(
                        ft_id, du_rel["part_parent"]["part_id"], user, du_rel["position"]
                    )
                )
            )
        if pebs is None:
            pebs = get_children(data.partID_parent_Detector, of_kind="PEB", context=_FETCH_CONTEXT)
        peb = next(
            (
                p
                for p in pebs
                if str(p["position"]) == quadrant_pos
                and str(slot["PEB_type"]) == str(p["part"]["serial_number"][9:11])
            ),
            None,
        )
        if peb is None:
            raise RelationRefused(refuse + "There is no PEB on the cooling plate!")
        posts.append(_post(relation_payload(ft_id, peb["part"]["part_id"], user, local_position)))

    if not occupying:
        return RelationPlan(steps=posts)
    occ = occupying[0]
    occ_sn = occ["part"]["serial_number"]
    # the occupying FT loses all its parents (Slot, DU, PEB, MO)
    return RelationPlan(
        steps=[Step("delete_parents", occ["part"]["part_id"])] + posts,
        confirmation=Confirmation(
            prompt=(
                f"This Slot is already occupied by (at least one) FT {occ_sn}.\n"
                "Confirm by typing a confirmation: OVERWRITE to "
                "overwrite it with your selected FT:"
            ),
            decline_message=(
                f"{refuse}Slot {slot_sn} is still occupied by {occ_sn}.\n"
                "No changes were made to the database."
            ),
        ),
    )


def plan_load_module(module_id, du_id, slot_position, user):
    """ML: Module -> DU at a slot position chosen on the canvas."""
    return RelationPlan(steps=[_post(relation_payload(module_id, du_id, user, slot_position))])


def parse_vlq(pos):
    """'V1L0Q3' -> ('1', '0', '3'), tolerant like the original string splits."""
    vessel = pos.split("V").pop().split("L")[0]
    layer = pos.split("L").pop().split("Q")[0]
    quadrant = pos.split("Q").pop()
    return vessel, layer, quadrant


_VESSELS = ("1", "2", "M", "D")
_LAYERS = _QUADRANTS = ("0", "1", "2", "3")


def _check_vessel(vessel):
    if vessel not in _VESSELS:
        raise RelationRefused(
            "You can not load to this vessel.\nVessel attribute only accepts "
            f"1, 2, M, or D, but you selected {vessel}!"
        )


def _check_layer(layer):
    if layer not in _LAYERS:
        raise RelationRefused(
            "You can not load to this layer.\nLayer attribute only accepts "
            f"0, 1, 2, or 3, but you selected {layer}!"
        )


def _check_quadrant(quadrant):
    if quadrant not in _QUADRANTS:
        raise RelationRefused(
            "You can not load to this quadrant.\nQuadrant attribute only accepts "
            f"0, 1, 2, or 3, but you selected {quadrant}!"
        )


def du_types_at(slots, vessel, layer, quadrant):
    """DU (SU) types the slot table has at VxLyQz, sorted."""
    return sorted(
        {
            str(sl["SU_type"])
            for sl in slots or []
            if str(sl["Vessel"]) == str(vessel)
            and str(sl["Layer"]) == str(layer)
            and str(sl["Quadrant"]) == str(quadrant)
        }
    )


def _check_du_fits_slot_table(slots, vessel, layer, quadrant, du_type, pos):
    """Refuse a placement where the slot table has no unit of this DU type."""
    if not slots:
        raise RelationRefused(
            "The slot table is not available, so the DU position cannot be "
            "checked. Nothing was written to ProdDB API."
        )
    types_here = du_types_at(slots, vessel, layer, quadrant)
    if not types_here:
        raise RelationRefused(
            f"You can not place a DU at {pos}.\nThe slot table has no slots at "
            "this Vessel Layer Quadrant, so no DU can ever be placed there."
        )
    if du_type not in types_here:
        raise RelationRefused(
            f"You can not place this {du_type} DU at {pos}.\nThe slot table has no "
            f"{du_type} unit there, only: {', '.join(types_here)}."
        )


def plan_place_du(du_id, detector_id, pos, du_type, user, slots):
    """DA-DU: DU -> Detector at VxLyQz. Front DUs go to layers 0/3, back to 1/2.

    The slot table must have a unit of this DU type at VxLyQz, otherwise the
    DU's modules could never be mapped to slots and the placement is refused.

    Replacing a DU of the same type also drops the Slot relations of the old
    DU's modules. The returned plan carries rewire_vlq, after which
    plan_slot_rewiring must run for the new DU's modules.
    """
    payload = relation_payload(du_id, detector_id, user, pos)
    vessel, layer, quadrant = parse_vlq(pos)
    _check_vessel(vessel)
    _check_layer(layer)
    allowed, not_allowed = ("F", "B") if layer in ("0", "3") else ("B", "F")
    if not du_type or du_type == "None":
        raise RelationRefused(
            "The selected DU has no resolved type, so it cannot be "
            "placed in a layer. Nothing was written to ProdDB API."
        )
    if du_type[0] == not_allowed:
        raise RelationRefused(
            f"You can not load this DU to this layer.\nLayer {layer} only accepts "
            f"{allowed} DUs, but you selected a {du_type[0]} DU!"
        )
    _check_quadrant(quadrant)
    _check_du_fits_slot_table(slots, vessel, layer, quadrant, du_type, pos)

    current = next(
        (
            c
            for c in get_children(detector_id, of_kind="Detector Unit", context=_FETCH_CONTEXT)
            if str(c["position"]) == pos and du_type in c["part"]["serial_number"]
        ),
        None,
    )
    plan = RelationPlan(steps=[_post(payload)], rewire_vlq=(vessel, layer, quadrant))
    if current is None:
        return plan

    current_sn = current["part"]["serial_number"]
    deletes = [_delete_record(current["record_id"])]
    for m in get_children(current["part"]["part_id"], of_kind="Module", context=_FETCH_CONTEXT):
        for s in get_parents(m["part"]["part_id"], of_kind="Slot", context=_FETCH_CONTEXT):
            deletes.append(_delete_record(s["record_id"]))
    plan.steps = deletes + plan.steps
    plan.confirmation = Confirmation(
        prompt=(
            "This Vessel Layer Quadrant is already occupied by (at least one) "
            f"DU {current_sn}.\nConfirm by typing the desired Vessel Layer Quadrant "
            "(VxLyQz) again to overwrite it with your selected DU:"
        ),
        expected=pos,
        decline_message=f"DU {current_sn} stays at {pos}; nothing was written to ProdDB API.",
    )
    return plan


def plan_place_peb(peb_id, detector_id, pos, peb_type, user):
    """DA-PEB: PEB -> Detector at VxLyQz."""
    payload = relation_payload(peb_id, detector_id, user, pos)
    vessel, layer, quadrant = parse_vlq(pos)
    _check_vessel(vessel)
    if vessel == "D" and peb_type != "1F":
        raise RelationRefused(
            "You can not load to this vessel (demonstrator).\nDemonstratorV1 only "
            f"accepts PEB type 1F, but you selected a PEB of type {peb_type}!"
        )
    _check_layer(layer)
    if layer in ("0", "3"):
        allowed, not_allowed = data.F_PEBs, "3B"
    else:
        allowed, not_allowed = data.B_PEBs, "3F"
    if not peb_type or peb_type == "None":
        raise RelationRefused(
            "The selected PEB has no resolved type, so it cannot be "
            "placed in a layer. Nothing was written to ProdDB API."
        )
    if peb_type == not_allowed:
        raise RelationRefused(
            f"You can not load this PEB to this layer.\nLayer {layer} only accepts "
            f"{allowed} PEBs, but you selected a {peb_type} PEB!"
        )
    _check_quadrant(quadrant)

    current = next(
        (
            c
            for c in get_children(detector_id, of_kind="PEB", context=_FETCH_CONTEXT)
            if str(c["position"]) == pos and peb_type in c["part"]["serial_number"]
        ),
        None,
    )
    if current is None:
        return RelationPlan(steps=[_post(payload)])
    current_sn = current["part"]["serial_number"]
    return RelationPlan(
        steps=[_delete_record(current["record_id"]), _post(payload)],
        confirmation=Confirmation(
            prompt=(
                "This Vessel Layer Quadrant is already occupied by (at least one) "
                f"PEB {current_sn}.\nConfirm by typing the desired Vessel Layer "
                "Quadrant (VxLyQz) again to overwrite it with your selected PEB:"
            ),
            expected=pos,
            decline_message=(
                f"PEB {current_sn} stays at {pos}; nothing was written to ProdDB API."
            ),
        ),
    )


def plan_slot_rewiring(du_module_relations, slots, vlq, du_type, user):
    """After a DU was placed at vlq: point each of its modules to the matching Slot.

    Per module, the new Slot relation is posted before the old ones are deleted,
    so a failure in between never leaves a module without a slot. A module
    whose position has no slot in the slot table loses its (now stale) Slot
    relations; this is reported in plan.warnings.
    """
    vessel, layer, quadrant = vlq
    where = f"V{vessel}L{layer}Q{quadrant}"
    plan = RelationPlan(steps=[])
    for entry in du_module_relations:
        module_id = entry["part"]["part_id"]
        module_sn = entry["part"]["serial_number"]
        su_row = entry["position"].split("R").pop().split("M")[0]
        su_module = entry["position"].split("M").pop()
        targets = [
            sl
            for sl in slots or []
            if sl["Vessel"] == str(vessel)
            and str(sl["Layer"]) == str(layer)
            and str(sl["Quadrant"]) == str(quadrant)
            and str(sl["SU_type"]) == str(du_type)
            and str(sl["SU_Row"]) == str(su_row)
            and str(sl["SU_Module"]) == str(su_module)
        ]
        current = get_parents(
            module_id,
            of_kind="Slot",
            context="Parents could not be loaded from ProdDB API.",
        )
        if not targets:
            stale = ", ".join(str(r["part_parent"]["serial_number"]) for r in current)
            plan.warnings.append(
                f"No slot found for module {module_sn} at {entry['position']} of "
                f"{du_type} at {where}; "
                + (
                    f"its old slot relation(s) to {stale} were removed."
                    if current
                    else "it has no slot relation."
                )
            )
            plan.steps.extend(_delete_record(r["record_id"]) for r in current)
            continue
        target_ids = {str(t["part_id"]) for t in targets}
        current_ids = {str(r["part_parent"]["part_id"]) for r in current}
        for t in targets:
            if str(t["part_id"]) not in current_ids:
                plan.steps.append(_post(relation_payload(module_id, t["part_id"], user)))
        for r in current:
            if str(r["part_parent"]["part_id"]) not in target_ids:
                plan.steps.append(_delete_record(r["record_id"]))
    return plan
