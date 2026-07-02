#!/usr/bin/env python3
"""analytics.py - the freight savings model for MidCon Plastics.

rate_engine.py answers one question: what would each shipment cost if it
were booked well - same lane, same mode, same service? That gap is the
carrier-rate lever. This module takes that re-pricing and builds the rest
of the value-creation case on top of it.

  Savings are decomposed into five named levers, never a single
  black-box percentage:

    1. carrier rate & mix  - every shipment re-priced (from rate_engine)
    2. expedite reduction  - the avoidable share of expedited freight,
                             re-priced to routine ground service
    3. consolidation       - same plant -> same customer -> same week
                             LTL shipments combined into fewer loads
    4. mode optimization   - dense parcel lanes moved to scheduled LTL
    5. invoice audit       - billing-error recovery across all shipments

  The three structural levers (2-4) act on disjoint slices of the
  shipment book - expedited, ground-LTL, ground-parcel - so they sum
  with no double-counting. compute_levers() asserts that partition
  holds at run time rather than leaving it as a comment. The
  carrier-rate and invoice-audit levers are cross-cutting and do not
  overlap with the structural levers because they target rate friction
  and billing errors respectively, not the structural plays.

  Each lever's gross modeled opportunity is then cut by its own
  realization rate - higher for the carrier-rate and audit levers
  (durable once contracts and audit process are stood up), lower for
  the expedite, consolidation and mode levers (where planning fixes
  and dock realities erode the saving). The realized saving is carried
  into a board-ready EBITDA bridge with downside / base / upside
  flow-through (70 / 80 / 90 percent), the one-time implementation
  cost is netted, and a two-way sensitivity table sweeps the savings
  scenario against the flow-through rate.

  Implementation risk is stated explicitly. The levers are not free;
  the cases where they could fail to land are named here, not buried.

Every assumption is a named field on LeverAssumptions or a module-level
constant. Nothing is priced by a model sitting between an input and a
number: the carrier-rate lever traces to rate_engine, and the three
structural levers trace to explicit arithmetic over the shipment file.

Scope: Part 1, the single-portfolio-company diagnostic. The Part 2
portfolio rollup - the tiered-discount model across the Hadrian Capital
Partners portfolio - layers onto this module's gross-savings result.

Standard library only.
"""
from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from pathlib import Path

# src/ siblings - importable when run directly or imported as a module.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from rate_engine import (  # noqa: E402
    RateEngine,
    RateQuote,
    load_shipments,
    PLANNED_EXPEDITE_FACTOR,
)
from data_gen import ltl_cost  # noqa: E402  - the transparent LTL rate model

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"


# === Scenario premises ===================================================
# MidCon's shape, per the README "Methodology & assumptions" section.
# These are scenario premises, not derived figures.
REVENUE_USD = 180_000_000
EBITDA_MARGIN = 0.11
CURRENT_EBITDA_USD = round(REVENUE_USD * EBITDA_MARGIN)      # ~ $19.8M
ENTRY_MULTIPLE = 8.5

# Freight savings -> EBITDA flow-through. A dollar saved on freight is not
# a clean dollar of EBITDA: some leaks to service trade-offs, rate drift,
# and program overhead. README downside / base / upside.
FLOW_THROUGH = {"downside": 0.70, "base": 0.80, "upside": 0.90}

# Per-lever realization rates. The levers measure the gross modeled
# opportunity; not all of it is banked. Realization is highest for the
# carrier-rate lever once contracts are signed and the audit programme is
# stood up, lowest for de-expediting (where planning fixes slip and some
# emergencies prove genuinely necessary). Distinct from - and applied on
# top of - the EBITDA flow-through above.
LEVER_REALIZATION = {
    "carrier_rate": 0.85,    # high once new contracts are signed
    "expedite": 0.50,        # planning fixes slip; some hot-shots are real
    "consolidation": 0.65,   # dock and scheduling friction
    "mode": 0.55,            # parcel-to-LTL schedule lock is hard
    "audit": 0.75,           # process is durable once stood up
}

# Mode lever: the freight class assumed when a parcel lane is re-moded to
# LTL. 70 is the centre of the molded-plastics class mix in data_gen.
MODE_LTL_FREIGHT_CLASS = 70

# Consolidation lever: the minimum number of same-lane same-week LTL
# shipments that triggers a consolidation opportunity. Lanes below this
# threshold are not eligible for the lever.
CONSOLIDATION_MIN_SHIPMENTS_PER_LANE = 2

# Invoice-audit / accessorial-recovery lever: share of optimized spend
# recovered by auditing invoices against contracted rates and accessorial
# schedules. A real freight audit consistently finds 2-4% of spend in
# overcharges (mis-applied accessorials, address corrections, weight
# adjustments, duplicate billing). Acts on the optimized spend base.
AUDIT_GROSS_RATE = 0.030

# One-time implementation cost: TMS or transportation-management process
# tooling, the freight-owner role at the plants, and program management
# through the carrier transition. Netted into the EBITDA bridge so the
# "enterprise value created" figure is net of stand-up cost. Calibrated
# to a mid-market shipper of MidCon's size; portfolio.py applies the
# same figure per portco across the four-company rollup.
IMPLEMENTATION_COST_USD = 300_000


# === Lever assumptions ===================================================

@dataclass(frozen=True)
class LeverAssumptions:
    """The judgement calls behind the three structural levers.

    The carrier-rate and invoice-audit levers take no assumption from
    this dataclass - the first is rate_engine's per-shipment re-pricing,
    the second a global rate calibrated to field results. These three
    govern the structural levers, and every one is swept in the
    sensitivity table.
    """
    # Share of expedited freight that planning could have avoided - the
    # shipments expedited to cover a service slip, not a genuine
    # customer-driven deadline. Field engagements typically find 25-40%
    # avoidable; 30% is the base.
    avoidable_expedite_share: float = 0.30
    # Net saving on the consolidatable LTL spend, from LTL weight-break
    # economics and collapsed fixed charges. Benchmarked to published
    # consolidation-program ranges (8-15%); capture friction is already
    # netted into this rate.
    consolidation_saving_rate: float = 0.10
    # Fraction of the modeled parcel -> LTL re-mode saving that schedule
    # and dock realities actually allow to be captured.
    mode_capture: float = 0.60
    # A parcel lane needs at least this many shipments to one customer in
    # one week before a scheduled LTL run beats parcel-by-parcel booking.
    parcel_density_threshold: int = 4


BASE_ASSUMPTIONS = LeverAssumptions()

# The savings-scenario axis of the sensitivity table. The carrier-rate
# and invoice-audit levers are data-driven and identical across all
# three; only the judgement-based structural levers move.
SENSITIVITY_SCENARIOS = {
    "Conservative": LeverAssumptions(
        avoidable_expedite_share=0.20,
        consolidation_saving_rate=0.07,
        mode_capture=0.40,
    ),
    "Base": BASE_ASSUMPTIONS,
    "Upside": LeverAssumptions(
        avoidable_expedite_share=0.45,
        consolidation_saving_rate=0.14,
        mode_capture=0.75,
    ),
}


# === Per-shipment view ===================================================

@dataclass
class ShipmentView:
    """One shipment joined to its rate quote, with grouping keys parsed."""
    shipment_id: str
    archetype: str
    mode: str
    service_level: str
    origin_plant: str
    customer: str
    ship_week: str            # ISO year-week - the consolidation window
    distance_mi: float
    weight_lb: float
    freight_class: float | None
    accessorials: list[str]
    cost_paid_usd: float
    optimized_usd: float      # carrier-rate lever result, from rate_engine

    @property
    def lane(self) -> tuple:
        """Plant -> customer -> week: the consolidation / density key."""
        return (self.origin_plant, self.customer, self.ship_week)


def _iso_week(iso_date: str) -> str:
    """ISO 'YYYY-Www' label for a shipment's calendar week."""
    y, w, _ = date.fromisoformat(iso_date).isocalendar()
    return f"{y}-W{w:02d}"


def build_views(shipments: list[dict], quotes: list[RateQuote]) -> list[ShipmentView]:
    """Join shipment rows to rate quotes (same order) into ShipmentViews."""
    if len(shipments) != len(quotes):
        raise ValueError("shipments and quotes are not the same length")
    views = []
    for row, q in zip(shipments, quotes):
        if row["shipment_id"] != q.shipment_id:
            raise ValueError(f"row/quote mismatch at {row['shipment_id']}")
        fc = row["freight_class"]
        acc = ([] if row["accessorials"] == "none"
               else row["accessorials"].split(";"))
        views.append(ShipmentView(
            shipment_id=row["shipment_id"],
            archetype=row["archetype"],
            mode=row["mode"],
            service_level=row["service_level"],
            origin_plant=row["origin_plant"],
            customer=row["customer"],
            ship_week=_iso_week(row["ship_date"]),
            distance_mi=float(row["distance_mi"]),
            weight_lb=float(row["weight_lb"]),
            freight_class=float(fc) if fc else None,
            accessorials=acc,
            cost_paid_usd=float(row["cost_paid_usd"]),
            optimized_usd=q.optimized_usd,
        ))
    return views


# === Savings levers ======================================================

@dataclass
class LeverResult:
    """One named saving lever - what it recovered and what it acted on.

    modeled_usd is the gross opportunity the lever's arithmetic finds;
    savings_usd is what survives the per-lever realization rate and flows
    into the bridge. The headline is built on savings_usd.
    """
    key: str
    name: str
    modeled_usd: float
    savings_usd: float
    shipments_touched: int
    basis: str


def carrier_rate_lever(views: list[ShipmentView]) -> LeverResult:
    """Lever 1 - every shipment re-priced as-shipped (from rate_engine).

    This is the gap between MidCon's decentralized, plant-by-plant
    booking and a well-managed carrier program, same lane and mode. The
    gap is positive on most shipments and negative on the minority that
    happen to be priced sharply already - the lever sums the net.
    """
    savings = sum(v.cost_paid_usd - v.optimized_usd for v in views)
    modeled = round(savings, 2)
    return LeverResult(
        key="carrier_rate",
        name="Carrier rate & mix",
        modeled_usd=modeled,
        savings_usd=round(modeled * LEVER_REALIZATION["carrier_rate"], 2),
        shipments_touched=len(views),
        basis="every shipment, decentralized booking vs. optimized benchmark",
    )


def expedite_lever(views: list[ShipmentView], a: LeverAssumptions) -> LeverResult:
    """Lever 2 - the avoidable share of expedited freight, re-priced to
    routine ground service. Acts on the expedited slice only.

    The expedited book carries a time premium over and above the
    carrier-rate lever. For hot-shots that is a whole dedicated truck; for
    routine shipments flagged expedited it is rate_engine's planned
    expedite factor. The avoidable share of that premium is the lever -
    the part of the premium that better planning, not a faster carrier,
    removes.
    """
    expedited = [v for v in views if v.service_level == "expedited"]
    premium = 0.0
    for v in expedited:
        if v.archetype == "expedited_hotshot":
            # A dedicated hot-shot that did not need to be one: re-price
            # as a routine ground LTL move on the same lane.
            fc = v.freight_class if v.freight_class else MODE_LTL_FREIGHT_CLASS
            ground = ltl_cost(v.weight_lb, v.distance_mi, fc, v.accessorials)
        else:
            # A routine shipment flagged expedited: rate_engine priced it
            # at ground x PLANNED_EXPEDITE_FACTOR; strip the factor back off.
            ground = v.optimized_usd / PLANNED_EXPEDITE_FACTOR
        premium += max(0.0, v.optimized_usd - ground)
    savings = premium * a.avoidable_expedite_share
    modeled = round(savings, 2)
    return LeverResult(
        key="expedite",
        name="Expedited-freight reduction",
        modeled_usd=modeled,
        savings_usd=round(modeled * LEVER_REALIZATION["expedite"], 2),
        shipments_touched=round(len(expedited) * a.avoidable_expedite_share),
        basis=f"{a.avoidable_expedite_share:.0%} of {len(expedited):,} expedited "
              f"shipments re-priced to ground service",
    )


def consolidation_lever(views: list[ShipmentView], a: LeverAssumptions) -> LeverResult:
    """Lever 3 - routine ground-LTL shipments sharing a plant -> customer
    -> week lane, combined into fewer loads. Acts on the ground-LTL slice.

    The saving comes from LTL weight-break economics (a heavier shipment
    rates at a lower per-hundredweight cost) and from collapsing per-
    shipment fixed charges. It is applied as a benchmarked rate on the
    spend that actually sits in multi-shipment lanes - eligibility is
    measured from the data, the rate is the stated assumption.
    """
    ground_ltl = [v for v in views
                  if v.mode == "ltl" and v.service_level == "ground"]
    by_lane: dict[tuple, list] = defaultdict(list)
    for v in ground_ltl:
        by_lane[v.lane].append(v)
    eligible = [v for group in by_lane.values()
                if len(group) >= CONSOLIDATION_MIN_SHIPMENTS_PER_LANE
                for v in group]
    eligible_spend = sum(v.optimized_usd for v in eligible)
    savings = eligible_spend * a.consolidation_saving_rate
    modeled = round(savings, 2)
    return LeverResult(
        key="consolidation",
        name="Shipment consolidation",
        modeled_usd=modeled,
        savings_usd=round(modeled * LEVER_REALIZATION["consolidation"], 2),
        shipments_touched=len(eligible),
        basis=f"${eligible_spend:,.0f} of ground-LTL spend in multi-shipment "
              f"lanes, at {a.consolidation_saving_rate:.0%}",
    )


def mode_lever(views: list[ShipmentView], a: LeverAssumptions) -> LeverResult:
    """Lever 4 - dense parcel lanes re-moded to scheduled LTL. Acts on the
    ground-parcel slice.

    Where one customer takes enough small parcels in a week, a single
    scheduled LTL run beats parcel-by-parcel booking. The saving is the
    measured gap between the parcels' priced cost and one LTL load
    carrying their combined weight, haircut by a capture rate for the
    schedule and dock realities that stop every lane from consolidating.
    """
    ground_parcel = [v for v in views
                     if v.mode == "parcel" and v.service_level == "ground"]
    by_lane: dict[tuple, list] = defaultdict(list)
    for v in ground_parcel:
        by_lane[v.lane].append(v)
    modeled_saving = 0.0
    touched = 0
    for group in by_lane.values():
        if len(group) < a.parcel_density_threshold:
            continue
        current = sum(v.optimized_usd for v in group)
        total_weight = sum(v.weight_lb for v in group)
        distance = group[0].distance_mi      # same lane -> identical distance
        as_ltl = ltl_cost(total_weight, distance, MODE_LTL_FREIGHT_CLASS, [])
        group_saving = current - as_ltl
        if group_saving > 0:
            modeled_saving += group_saving
            touched += len(group)
    savings = modeled_saving * a.mode_capture
    modeled = round(savings, 2)
    return LeverResult(
        key="mode",
        name="Mode optimization (parcel -> LTL)",
        modeled_usd=modeled,
        savings_usd=round(modeled * LEVER_REALIZATION["mode"], 2),
        shipments_touched=touched,
        basis=f"{touched:,} parcels on dense lanes consolidated to LTL, "
              f"at {a.mode_capture:.0%} capture",
    )


def audit_lever(views: list[ShipmentView]) -> LeverResult:
    """Lever 5 - invoice audit and accessorial recovery. Cross-cutting,
    acts on every shipment.

    A real freight audit re-validates every carrier invoice against
    contracted rates and accessorial schedules and recovers the routine
    overcharges - mis-applied accessorials, address corrections,
    reweighs, duplicate billing. The recovery is a flat share of the
    optimized spend base. It does not overlap the carrier-rate or
    structural levers: those target rate friction; this one targets
    billing errors against whatever rate was contracted.
    """
    optimized_base = sum(v.optimized_usd for v in views)
    modeled = round(optimized_base * AUDIT_GROSS_RATE, 2)
    return LeverResult(
        key="audit",
        name="Invoice audit & accessorial recovery",
        modeled_usd=modeled,
        savings_usd=round(modeled * LEVER_REALIZATION["audit"], 2),
        shipments_touched=len(views),
        basis=f"{AUDIT_GROSS_RATE:.1%} of ${optimized_base:,.0f} optimized "
              f"spend recovered by invoice audit",
    )


def _assert_disjoint(views: list[ShipmentView]) -> None:
    """The three structural levers partition the book: every shipment is
    expedited, or ground-LTL, or ground-parcel - exactly one. This is the
    no-double-count guarantee for the structural levers, asserted rather
    than assumed. The carrier-rate and audit levers are cross-cutting and
    by construction don't overlap them (rate friction vs structural plays
    vs billing errors)."""
    expedited = {v.shipment_id for v in views if v.service_level == "expedited"}
    ground_ltl = {v.shipment_id for v in views
                  if v.service_level == "ground" and v.mode == "ltl"}
    ground_parcel = {v.shipment_id for v in views
                     if v.service_level == "ground" and v.mode == "parcel"}
    if (expedited & ground_ltl or expedited & ground_parcel
            or ground_ltl & ground_parcel):
        raise AssertionError("structural lever slices overlap - savings "
                             "would double-count")
    if len(expedited) + len(ground_ltl) + len(ground_parcel) != len(views):
        raise AssertionError("structural lever slices do not cover every "
                             "shipment")


def compute_levers(views: list[ShipmentView],
                   a: LeverAssumptions = BASE_ASSUMPTIONS) -> list[LeverResult]:
    """All five levers, in bridge order. Asserts the structural levers act
    on disjoint shipment slices before returning."""
    _assert_disjoint(views)
    return [
        carrier_rate_lever(views),
        expedite_lever(views, a),
        consolidation_lever(views, a),
        mode_lever(views, a),
        audit_lever(views),
    ]


def gross_savings(levers: list[LeverResult]) -> float:
    """Total realized annual saving - the five levers sum cleanly."""
    return round(sum(l.savings_usd for l in levers), 2)


# === EBITDA bridge =======================================================

@dataclass
class EBITDABridge:
    """A freight saving carried through to EBITDA and enterprise value,
    net of one-time implementation cost. `ebitda_lift` is the run-rate
    annual lift; `year_one_ebitda_lift` is the year-one cash impact net
    of `implementation_cost_usd`; `ev_created` values the run-rate lift
    at the entry multiple and deducts the one-time cost from the value
    created."""
    scenario: str
    flow_through_pct: float
    status_quo_freight: float
    gross_savings: float
    optimized_freight: float
    savings_pct: float
    ebitda_lift: float
    implementation_cost_usd: float
    year_one_ebitda_lift: float
    current_ebitda: float
    new_ebitda: float
    entry_multiple: float
    ev_created: float


def build_bridge(scenario: str, status_quo_freight: float, gross: float,
                 impl_cost: float = IMPLEMENTATION_COST_USD,
                 ebitda_base: float = CURRENT_EBITDA_USD,
                 entry_multiple: float = ENTRY_MULTIPLE) -> EBITDABridge:
    """Build the EBITDA / enterprise-value bridge for one flow-through
    scenario. EV is the run-rate lift at the entry multiple, minus the
    one-time implementation cost as a value deduction - no multiple
    expansion; the value created is purely operational."""
    ft = FLOW_THROUGH[scenario]
    lift = gross * ft
    return EBITDABridge(
        scenario=scenario,
        flow_through_pct=ft,
        status_quo_freight=round(status_quo_freight, 2),
        gross_savings=round(gross, 2),
        optimized_freight=round(status_quo_freight - gross, 2),
        savings_pct=round(gross / status_quo_freight, 4)
        if status_quo_freight else 0.0,
        ebitda_lift=round(lift, 2),
        implementation_cost_usd=round(impl_cost, 2),
        year_one_ebitda_lift=round(lift - impl_cost, 2),
        current_ebitda=float(ebitda_base),
        new_ebitda=round(ebitda_base + lift, 2),
        entry_multiple=entry_multiple,
        ev_created=round(lift * entry_multiple - impl_cost, 2),
    )


# === Sensitivity =========================================================

@dataclass
class SensitivityCell:
    """One cell of the savings-scenario x flow-through grid."""
    savings_scenario: str
    flow_scenario: str
    gross_savings: float
    flow_through_pct: float
    ebitda_lift: float
    ev_created: float


def sensitivity_table(views: list[ShipmentView]) -> list[SensitivityCell]:
    """Two-way sweep: savings scenario x flow-through. The carrier-rate
    and audit levers are fixed across every cell; only the structural
    levers move."""
    cells = []
    for sname, assumptions in SENSITIVITY_SCENARIOS.items():
        gross = gross_savings(compute_levers(views, assumptions))
        for fname, ft in FLOW_THROUGH.items():
            lift = gross * ft
            ev = lift * ENTRY_MULTIPLE - IMPLEMENTATION_COST_USD
            cells.append(SensitivityCell(
                savings_scenario=sname,
                flow_scenario=fname,
                gross_savings=round(gross, 2),
                flow_through_pct=ft,
                ebitda_lift=round(lift, 2),
                ev_created=round(ev, 2),
            ))
    return cells


# === Implementation risk =================================================

@dataclass
class ImplementationRisk:
    """A named way the savings could fail to land, with its mitigation."""
    risk: str
    severity: str          # High / Medium
    note: str
    mitigation: str


IMPLEMENTATION_RISKS = [
    ImplementationRisk(
        "Status-quo baseline is modeled", "High",
        "MidCon's paid cost is a competently-managed benchmark plus an "
        "archetype-level inefficiency premium with per-shipment noise; "
        "some shipments price below benchmark, most above. If actual "
        "invoiced rates sit closer to market than the calibration "
        "assumes, the carrier-rate lever compresses.",
        "Validate the premium against a sample of real carrier invoices "
        "before the carrier-rate number goes to the board."),
    ImplementationRisk(
        "Service-level risk on de-expediting", "High",
        "The expedite lever assumes the service slips that drove the "
        "hot-shot tail get fixed. Cut the hot-shots without fixing root "
        "cause and OEM line-down penalties dwarf the freight saving.",
        "Sequence it last - fix plant scheduling first, then withdraw the "
        "expedite spend the slips were buying."),
    ImplementationRisk(
        "Carrier transition friction", "Medium",
        "Re-bidding lanes and onboarding a managed carrier program runs a "
        "quarter or two; the saving ramps rather than lands on day one.",
        "Phase the cutover - highest-gap lanes first - and hold the figure "
        "as run-rate, not first-year."),
    ImplementationRisk(
        "Consolidation needs operational discipline", "Medium",
        "Holding shipments for a consolidation window adds dwell time and "
        "cross-plant scheduling that decentralized booking does not do "
        "today.",
        "Fixed weekly consolidation windows per lane; track on-time-in-full "
        "so dwell does not leak into service."),
    ImplementationRisk(
        "Rates are point-in-time, not contracted", "Medium",
        "Benchmarks are published / spot rates at a fixed as-of date. A "
        "tighter freight market lifts the floor the savings are measured "
        "against.",
        "Convert the benchmark into signed annual carrier agreements; "
        "re-baseline quarterly."),
    ImplementationRisk(
        "Implementation cost is approximate", "Medium",
        f"${IMPLEMENTATION_COST_USD:,} of one-time TMS / process tooling, "
        "carrier-transition program management, and the booking-role "
        "change at the plants is netted into the year-1 bridge and "
        "deducted from EV created. Larger TMS deployments or operating-"
        "model changes can exceed this number.",
        "Pressure-test the implementation budget against vendor quotes "
        "before final allocation."),
]


# === Analyzer ============================================================

class Analyzer:
    """Loads the shipment book, re-prices it, and computes the levers,
    bridge and sensitivity. The single entry point for app.py and the
    notebook."""

    def __init__(self, data_dir: Path = DATA_DIR,
                 shipments_csv: Path | None = None,
                 impl_cost: float = IMPLEMENTATION_COST_USD,
                 ebitda_base: float = CURRENT_EBITDA_USD,
                 entry_multiple: float = ENTRY_MULTIPLE):
        self.data_dir = Path(data_dir)
        self.engine = RateEngine(self.data_dir)
        self._shipments = (load_shipments(shipments_csv) if shipments_csv
                           else load_shipments())
        quotes = self.engine.quote_all(self._shipments)
        self.views = build_views(self._shipments, quotes)
        self.status_quo_freight = round(
            sum(v.cost_paid_usd for v in self.views), 2)
        self.impl_cost = float(impl_cost)
        self.ebitda_base = float(ebitda_base)
        self.entry_multiple = float(entry_multiple)

    def levers(self, a: LeverAssumptions = BASE_ASSUMPTIONS) -> list[LeverResult]:
        return compute_levers(self.views, a)

    def gross_savings(self, a: LeverAssumptions = BASE_ASSUMPTIONS) -> float:
        return gross_savings(self.levers(a))

    def bridge(self, scenario: str = "base",
               a: LeverAssumptions = BASE_ASSUMPTIONS) -> EBITDABridge:
        return build_bridge(scenario, self.status_quo_freight,
                            self.gross_savings(a),
                            impl_cost=self.impl_cost,
                            ebitda_base=self.ebitda_base,
                            entry_multiple=self.entry_multiple)

    def all_bridges(self, a: LeverAssumptions = BASE_ASSUMPTIONS) -> list[EBITDABridge]:
        gross = self.gross_savings(a)
        return [build_bridge(s, self.status_quo_freight, gross,
                             impl_cost=self.impl_cost,
                             ebitda_base=self.ebitda_base,
                             entry_multiple=self.entry_multiple)
                for s in FLOW_THROUGH]

    def sensitivity(self) -> list[SensitivityCell]:
        return sensitivity_table(self.views)


# === Summary readout =====================================================

def _usd(x: float) -> str:
    sign = "-" if x < 0 else ""
    return f"{sign}${abs(x):,.0f}"


def summarize(analyzer: Analyzer) -> None:
    """Print the Part 1 freight savings case - also the build self-check."""
    views = analyzer.views
    sq = analyzer.status_quo_freight
    levers = analyzer.levers()                 # carrier, expedite, consol, mode, audit
    gross = gross_savings(levers)

    print("MidCon Plastics - freight savings model (Part 1)")
    print("=" * 70)
    print(f"Rate source          {analyzer.engine.cache_status}")
    print(f"Shipments analyzed   {len(views):,}")
    print(f"Status-quo freight   {_usd(sq)}   (premise: $9,000,000)")
    print()

    # --- Savings by lever ---
    modeled_total = round(sum(l.modeled_usd for l in levers), 2)
    print("Savings by lever")
    print("-" * 70)
    print(f"{'Lever':<38}{'Modeled':>11}{'Realiz.':>8}{'Realized':>13}")
    for l in levers:
        rate = LEVER_REALIZATION[l.key]
        print(f"{l.name:<38}{_usd(l.modeled_usd):>11}{rate:>7.0%}"
              f"{_usd(l.savings_usd):>13}")
    print(f"{'-' * 38}{'-' * 11}{'-' * 8}{'-' * 13}")
    print(f"{'Total annual savings':<38}{_usd(modeled_total):>11}"
          f"{'':>8}{_usd(gross):>13}")
    print(f"{'  as % of freight spend':<38}{'':>11}{'':>8}{gross / sq:>13.1%}")
    print()
    print("  Realized = modeled gross opportunity x per-lever realization")
    print("  rate. Realization is distinct from the EBITDA flow-through")
    print("  applied downstream.")
    print()
    for l in levers:
        print(f"  - {l.name}: {l.basis}.")
    print()
    print("  Levers 2-4 act on disjoint shipment slices (expedited /")
    print("  ground-LTL / ground-parcel); compute_levers() asserts the")
    print("  partition. The carrier-rate and audit levers are cross-")
    print("  cutting and don't overlap them.")
    print()

    # --- EBITDA bridge, base case ---
    b = analyzer.bridge("base")
    print(f"EBITDA bridge - base case ({b.flow_through_pct:.0%} flow-through)")
    print("-" * 70)
    print(f"{'Status-quo freight spend':<46}{_usd(sq):>22}")
    for l in levers:
        print(f"{'  less ' + l.name:<46}{('-' + _usd(l.savings_usd)):>22}")
    print(f"{'Optimized freight spend':<46}{_usd(b.optimized_freight):>22}")
    print(f"{'Realized annual savings':<46}"
          f"{_usd(gross) + f'  ({b.savings_pct:.1%})':>22}")
    print(f"{'  flow-through to EBITDA  x ' + f'{b.flow_through_pct:.0%}':<46}"
          f"{_usd(b.ebitda_lift):>22}")
    print(f"{'  less implementation cost (one-time)':<46}"
          f"{('-' + _usd(b.implementation_cost_usd)):>22}")
    print(f"{'Year-1 EBITDA lift, net of implementation':<46}"
          f"{_usd(b.year_one_ebitda_lift):>22}")
    print(f"{'Current EBITDA  (~11% margin)':<46}{_usd(b.current_ebitda):>22}")
    print(f"{'Run-rate EBITDA after freight program':<46}{_usd(b.new_ebitda):>22}")
    print(f"{'Enterprise value created  x ' + f'{b.entry_multiple:g}x':<46}"
          f"{_usd(b.ev_created):>22}")
    print(f"{'  (run-rate lift x multiple, less impl cost)':<46}{'':>22}")
    print()

    # --- Downside / base / upside ---
    print("Flow-through scenarios")
    print("-" * 70)
    print(f"{'Scenario':<16}{'Flow-through':>14}{'EBITDA lift':>16}"
          f"{'EV created':>18}")
    for br in analyzer.all_bridges():
        print(f"{br.scenario.capitalize():<16}{br.flow_through_pct:>13.0%}"
              f"{_usd(br.ebitda_lift):>16}{_usd(br.ev_created):>18}")
    print()

    # --- Sensitivity grid ---
    print("Sensitivity - annual EBITDA lift ($000)")
    print("-" * 70)
    sens = analyzer.sensitivity()
    print(f"{'Savings scenario':<20}{'70% flow':>12}{'80% flow':>12}"
          f"{'90% flow':>12}")
    for sname in SENSITIVITY_SCENARIOS:
        by_flow = {c.flow_scenario: c for c in sens
                   if c.savings_scenario == sname}
        gross_s = next(iter(by_flow.values())).gross_savings
        vals = "".join(f"{by_flow[f].ebitda_lift / 1000:>12,.0f}"
                       for f in FLOW_THROUGH)
        print(f"{sname + f'  ({_usd(gross_s)})':<20}{vals}")
    print()
    print("  Carrier-rate and audit levers are data-driven and identical")
    print("  across all three savings scenarios; only the judgement-based")
    print("  structural levers move.")
    print()

    # --- Implementation risk ---
    print("Implementation risk")
    print("-" * 70)
    for r in IMPLEMENTATION_RISKS:
        print(f"[{r.severity:<6}] {r.risk}")
        print(f"           {r.note}")
        print(f"           Mitigation: {r.mitigation}")
        print()

    print("This is the single-portco diagnostic. Part 2 layers the tiered")
    print("carrier-discount model across the Hadrian Capital Partners")
    print("portfolio onto this gross-savings result.")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="MidCon freight savings model (Part 1).")
    parser.add_argument("--shipments", type=Path, default=None,
                        help="path to shipments.csv (default: data/shipments.csv)")
    args = parser.parse_args(argv)

    analyzer = Analyzer(shipments_csv=args.shipments)
    summarize(analyzer)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
