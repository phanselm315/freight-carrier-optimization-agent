#!/usr/bin/env python3
"""fleet_gen.py - synthetic shipment generator for the Part 2 portfolio.

data_gen.py generates MidCon Plastics. This module generates the other
three freight-intensive Hadrian Capital Partners, Fund III portfolio
companies, so analytics.py's four-lever diagnostic can be re-run on each:

    Meridian Industrial Supply  - industrial distribution
    Talon Fabricated Metals     - metal fabrication
    Keystone Building Products  - building products

It is profile-driven. A CompanyProfile carries the company-specific
shape - plants, customers, archetype mix, weight and freight-class
distributions, scale and seasonality - and the generator reuses
data_gen.py's transparent cost model unchanged. data_gen.py is
deliberately NOT modified: MidCon's committed shipments.csv must stay
byte-reproducible, and the rate model must stay single-sourced.

Every CSV this module writes uses data_gen.py's exact Shipment schema
and the same three archetype names, so rate_engine.py and analytics.py
run on them with no change.

Premises tie to the Fund III canon (Hadrian_Capital_FundIII_Portfolio.pdf
/ working-capital-agent portfolio.csv): each company's revenue, entry
EBITDA and entry multiple are the fund's figures. Freight spend is the
one freight-project premise - an industry-appropriate share of revenue,
shown here as the target the generated book is tuned to.

Standard library only.
"""
from __future__ import annotations

import argparse
import random
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

# data_gen.py is a sibling in src/; make it importable run-directly or
# imported. Importing it has no side effects - generation is under main().
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
from data_gen import (  # noqa: E402  - cost model + helpers, single-sourced
    Plant,
    Customer,
    Shipment,
    parcel_cost,
    ltl_cost,
    hotshot_cost,
    haversine_miles,
    weekdays_in_month,
    transit_days,
    roll_accessorials,
    write_csv,
    ROAD_CIRCUITY,
    SEASONAL_MULTIPLIER,
    DATA_START,
    MONTHS,
    EXPEDITE_SURCHARGE_LO,
    EXPEDITE_SURCHARGE_HI,
    COST_NOISE_LO,
    COST_NOISE_HI,
    PARCEL_CARRIERS,
    LTL_CARRIERS,
    EXPEDITE_CARRIERS,
)

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"

ARCHETYPES = ("small_parts_replenishment", "pallet_distribution", "expedited_hotshot")

# Keystone ships building products: demand tracks the construction
# calendar - a strong spring/summer peak, a deep winter trough. The
# multiplier averages to ~1.0 so the year still tracks its target count.
CONSTRUCTION_SEASONALITY = {
    1: 0.72, 2: 0.74, 3: 0.92, 4: 1.12, 5: 1.22, 6: 1.28,
    7: 1.24, 8: 1.20, 9: 1.10, 10: 1.00, 11: 0.84, 12: 0.62,
}


# === Company profile =====================================================

@dataclass(frozen=True)
class CompanyProfile:
    """The company-specific shape of one portfolio company's freight book.

    Everything that differs between companies is a field here; the cost
    model and the generation logic are shared. Weight fields are
    (low, mode, high) triangular-distribution parameters in pounds.
    """
    name: str
    id_prefix: str                       # shipment_id prefix, e.g. "MER"
    seed: int                            # RNG seed - reproducible per company
    target_year_shipments: int           # approximate; the month loop sets exact
    target_annual_spend: int             # the freight-spend premise, for readout
    plants: list                         # origins
    customers: list                      # destinations
    seasonality: dict                    # month -> outbound-volume multiplier
    hotshot_share_start: float           # expedited-hotshot share, month 1
    hotshot_share_end: float             # expedited-hotshot share, month 12
    small_parts_ratio: float             # of non-hotshot volume; rest is pallet
    small_parts_parcel_prob: float       # within small parts, P(parcel) vs LTL
    small_parts_expedite_prob: float
    pallet_expedite_prob: float
    parcel_weight: tuple                 # triangular lb
    small_ltl_weight: tuple              # triangular lb
    pallet_count_choices: tuple
    pallet_count_weights: tuple
    pallet_lb_per_pallet: tuple          # triangular lb per pallet
    hotshot_count_choices: tuple
    hotshot_count_weights: tuple
    hotshot_lb_per_pallet: tuple         # triangular lb per pallet
    freight_class_weights: dict          # keys must be data_gen CLASS_FACTOR keys
    inefficiency_premium: dict           # decentralized-booking penalty, per archetype


# === The three portfolio companies =======================================
# Plants, customers and mix are synthetic and industry-shaped. Revenue,
# entry EBITDA and entry multiple are Fund III canon and live in
# portfolio.py; freight spend (target_annual_spend) is the freight-project
# premise - an industry-appropriate share of each company's revenue.

MERIDIAN = CompanyProfile(
    name="Meridian Industrial Supply",
    id_prefix="MER",
    seed=20260601,
    target_year_shipments=6_100,
    target_annual_spend=2_200_000,        # ~6.5% of $33.6M revenue
    plants=[
        Plant("Cleveland DC",    "Cleveland",    "OH", "44115", 41.499, -81.694, 0.42),
        Plant("Indianapolis DC", "Indianapolis", "IN", "46241", 39.713, -86.294, 0.34),
        Plant("Allentown DC",    "Allentown",    "PA", "18109", 40.602, -75.471, 0.24),
    ],
    customers=[
        Customer("Apex Manufacturing Co",      "plant",    "Columbus",     "OH", "43219", 39.962, -82.999),
        Customer("Granite City Tool & Die",    "plant",    "St. Louis",    "MO", "63110", 38.627, -90.199),
        Customer("Continental Equipment Co",   "plant",    "Detroit",      "MI", "48209", 42.331, -83.045),
        Customer("Beacon Facility Services",   "facility", "Pittsburgh",   "PA", "15201", 40.466, -79.965),
        Customer("Tri-State Fabrication",      "plant",    "Cincinnati",   "OH", "45203", 39.101, -84.512),
        Customer("Ironwood Industrial Supply", "reseller", "Milwaukee",    "WI", "53204", 43.017, -87.914),
        Customer("Crossroads MRO",             "reseller", "Indianapolis", "IN", "46241", 39.713, -86.294),
        Customer("Lakeland Process Equipment", "plant",    "Cleveland",    "OH", "44115", 41.499, -81.694),
        Customer("Summit Industrial Partners", "reseller", "Nashville",    "TN", "37210", 36.132, -86.741),
        Customer("Schuylkill Heavy Industries","plant",    "Allentown",    "PA", "18109", 40.602, -75.471),
        Customer("Delaware Valley Supply",     "reseller", "Philadelphia", "PA", "19112", 39.952, -75.163),
        Customer("Bluegrass Equipment Co",     "plant",    "Louisville",   "KY", "40209", 38.182, -85.736),
        Customer("Great Lakes Maintenance",    "facility", "Buffalo",      "NY", "14206", 42.890, -78.878),
        Customer("Carolina Industrial Group",  "plant",    "Charlotte",    "NC", "28208", 35.224, -80.843),
    ],
    seasonality=SEASONAL_MULTIPLIER,
    hotshot_share_start=0.030,
    hotshot_share_end=0.060,
    small_parts_ratio=0.72,
    small_parts_parcel_prob=0.70,
    small_parts_expedite_prob=0.05,
    pallet_expedite_prob=0.03,
    parcel_weight=(2, 60, 9),
    small_ltl_weight=(150, 600, 300),
    pallet_count_choices=(2, 3, 4, 5, 6, 7, 8),
    pallet_count_weights=(20, 21, 18, 14, 12, 9, 6),
    pallet_lb_per_pallet=(280, 950, 520),
    hotshot_count_choices=(1, 2, 3, 4),
    hotshot_count_weights=(34, 32, 22, 12),
    hotshot_lb_per_pallet=(200, 900, 460),
    freight_class_weights={55: 0.08, 60: 0.16, 70: 0.28, 77.5: 0.22,
                           85: 0.16, 92.5: 0.08, 100: 0.02},
    inefficiency_premium={"small_parts_replenishment": 0.08,
                          "pallet_distribution": 0.11,
                          "expedited_hotshot": 0.06},
)

TALON = CompanyProfile(
    name="Talon Fabricated Metals",
    id_prefix="TAL",
    seed=20260602,
    target_year_shipments=1_355,
    target_annual_spend=1_750_000,        # ~7.0% of $24.8M revenue
    plants=[
        Plant("Milwaukee Works", "Milwaukee", "WI", "53204", 43.017, -87.930, 0.58),
        Plant("Toledo Works",    "Toledo",    "OH", "43605", 41.651, -83.523, 0.42),
    ],
    customers=[
        Customer("Heartland Truck Bodies",  "oem",        "Springfield",  "IL", "62702", 39.802, -89.644),
        Customer("Northwind Manufacturing", "oem",        "Minneapolis",  "MN", "55428", 44.980, -93.270),
        Customer("Great Lakes Machinery",   "oem",        "Grand Rapids", "MI", "49504", 42.963, -85.668),
        Customer("Valley Forge Equipment",  "oem",        "Indianapolis", "IN", "46241", 39.713, -86.294),
        Customer("Cardinal OEM Assembly",   "oem",        "Columbus",     "OH", "43219", 39.962, -82.999),
        Customer("Riverside Fabricators",   "industrial", "St. Louis",    "MO", "63110", 38.627, -90.199),
        Customer("Copperline Industrial",   "industrial", "Nashville",    "TN", "37210", 36.132, -86.741),
        Customer("Steelhead Equipment Co",  "oem",        "Chicago",      "IL", "60638", 41.793, -87.770),
        Customer("Allegheny Components",    "industrial", "Pittsburgh",   "PA", "15201", 40.466, -79.965),
    ],
    seasonality=SEASONAL_MULTIPLIER,
    hotshot_share_start=0.050,
    hotshot_share_end=0.090,
    small_parts_ratio=0.35,
    small_parts_parcel_prob=0.15,
    small_parts_expedite_prob=0.06,
    pallet_expedite_prob=0.03,
    parcel_weight=(10, 150, 60),
    small_ltl_weight=(350, 1400, 700),
    pallet_count_choices=(2, 3, 4, 5, 6, 8, 10, 12),
    pallet_count_weights=(18, 20, 18, 14, 11, 9, 6, 4),
    pallet_lb_per_pallet=(600, 2200, 1300),
    hotshot_count_choices=(1, 2, 3, 4, 5, 6),
    hotshot_count_weights=(20, 24, 21, 16, 11, 8),
    hotshot_lb_per_pallet=(500, 1900, 1100),
    freight_class_weights={55: 0.30, 60: 0.34, 70: 0.24, 77.5: 0.12},
    inefficiency_premium={"small_parts_replenishment": 0.10,
                          "pallet_distribution": 0.14,
                          "expedited_hotshot": 0.08},
)

KEYSTONE = CompanyProfile(
    name="Keystone Building Products",
    id_prefix="KEY",
    seed=20260603,
    target_year_shipments=2_150,
    target_annual_spend=1_700_000,        # ~9.0% of $19.0M revenue
    plants=[
        Plant("Atlanta Plant",    "Atlanta",    "GA", "30336", 33.741, -84.503, 0.40),
        Plant("Charlotte Plant",  "Charlotte",  "NC", "28208", 35.224, -80.913, 0.34),
        Plant("Birmingham Plant", "Birmingham", "AL", "35211", 33.456, -86.852, 0.26),
    ],
    customers=[
        Customer("Sunbelt Building Supply",     "distributor", "Atlanta",    "GA", "30318", 33.751, -84.392),
        Customer("Coastal Lumber & Hardware",   "distributor", "Charleston", "SC", "29405", 32.780, -79.931),
        Customer("Piedmont Contractor Supply",  "contractor",  "Greensboro", "NC", "27406", 36.072, -79.792),
        Customer("Gulf Coast Building Products","distributor", "Mobile",     "AL", "36610", 30.694, -88.043),
        Customer("Tennessee Valley Supply",     "distributor", "Knoxville",  "TN", "37915", 35.961, -83.921),
        Customer("Magnolia Home Center",        "contractor",  "Jackson",    "MS", "39201", 32.299, -90.185),
        Customer("Bluegrass Building Supply",   "distributor", "Lexington",  "KY", "40505", 38.045, -84.498),
        Customer("Capital Distributors",        "distributor", "Raleigh",    "NC", "27610", 35.783, -78.642),
        Customer("Lowcountry Materials",        "contractor",  "Savannah",   "GA", "31405", 32.083, -81.099),
        Customer("Smoky Mountain Supply",       "distributor", "Asheville",  "NC", "28806", 35.601, -82.554),
    ],
    seasonality=CONSTRUCTION_SEASONALITY,
    hotshot_share_start=0.040,
    hotshot_share_end=0.075,
    small_parts_ratio=0.30,
    small_parts_parcel_prob=0.30,
    small_parts_expedite_prob=0.04,
    pallet_expedite_prob=0.03,
    parcel_weight=(5, 90, 22),
    small_ltl_weight=(250, 900, 480),
    pallet_count_choices=(2, 3, 4, 5, 6, 8, 10, 12),
    pallet_count_weights=(18, 21, 19, 15, 11, 8, 5, 3),
    pallet_lb_per_pallet=(300, 1150, 680),
    hotshot_count_choices=(1, 2, 3, 4, 5, 6),
    hotshot_count_weights=(22, 25, 21, 15, 10, 7),
    hotshot_lb_per_pallet=(380, 1300, 760),
    freight_class_weights={60: 0.10, 70: 0.26, 77.5: 0.26, 85: 0.22,
                           92.5: 0.12, 100: 0.04},
    inefficiency_premium={"small_parts_replenishment": 0.10,
                          "pallet_distribution": 0.13,
                          "expedited_hotshot": 0.07},
)

PROFILES = {"meridian": MERIDIAN, "talon": TALON, "keystone": KEYSTONE}


# === Shipment generation =================================================

def _pick_class(profile: CompanyProfile, rng: random.Random):
    return rng.choices(list(profile.freight_class_weights),
                       weights=list(profile.freight_class_weights.values()),
                       k=1)[0]


def make_shipment(profile: CompanyProfile, archetype: str, ship_date, rng):
    """Build one Shipment of the given archetype for this company.

    Mirrors data_gen.make_shipment - same archetypes, same cost model,
    same Shipment schema - but every distribution is taken from the
    CompanyProfile rather than module-level MidCon constants. shipment_id
    is assigned later, once the full year is sorted by date.
    """
    plant = rng.choices(profile.plants,
                        weights=[p.share for p in profile.plants], k=1)[0]
    customer = rng.choice(profile.customers)
    distance = round(haversine_miles(plant.lat, plant.lon,
                                     customer.lat, customer.lon) * ROAD_CIRCUITY)

    if archetype == "small_parts_replenishment":
        if rng.random() < profile.small_parts_parcel_prob:
            mode, pallets, fclass, accessorials = "parcel", 0, "", []
            lo, md, hi = profile.parcel_weight
            weight = round(rng.triangular(lo, md, hi), 1)
            base = parcel_cost(weight, distance)
            carrier = rng.choice(PARCEL_CARRIERS)
        else:
            mode, pallets = "ltl", 1
            fclass = _pick_class(profile, rng)
            accessorials = roll_accessorials(rng)
            lo, md, hi = profile.small_ltl_weight
            weight = float(round(rng.triangular(lo, md, hi)))
            base = ltl_cost(weight, distance, fclass, accessorials)
            carrier = rng.choice(LTL_CARRIERS)
        service = ("expedited" if rng.random() < profile.small_parts_expedite_prob
                   else "ground")
        if service == "expedited":
            base *= rng.uniform(EXPEDITE_SURCHARGE_LO, EXPEDITE_SURCHARGE_HI)

    elif archetype == "pallet_distribution":
        mode = "ltl"
        pallets = rng.choices(profile.pallet_count_choices,
                              weights=profile.pallet_count_weights, k=1)[0]
        lo, md, hi = profile.pallet_lb_per_pallet
        weight = float(round(pallets * rng.triangular(lo, md, hi)))
        fclass = _pick_class(profile, rng)
        accessorials = roll_accessorials(rng)
        base = ltl_cost(weight, distance, fclass, accessorials)
        carrier = rng.choice(LTL_CARRIERS)
        service = ("expedited" if rng.random() < profile.pallet_expedite_prob
                   else "ground")
        if service == "expedited":
            base *= rng.uniform(EXPEDITE_SURCHARGE_LO, EXPEDITE_SURCHARGE_HI)

    else:  # expedited_hotshot - a dedicated expedited run
        mode, service = "ltl", "expedited"
        pallets = rng.choices(profile.hotshot_count_choices,
                              weights=profile.hotshot_count_weights, k=1)[0]
        lo, md, hi = profile.hotshot_lb_per_pallet
        weight = float(round(pallets * rng.triangular(lo, md, hi)))
        fclass = _pick_class(profile, rng)
        accessorials = roll_accessorials(rng)
        base = hotshot_cost(distance, rng)
        carrier = rng.choice(EXPEDITE_CARRIERS)

    premium = profile.inefficiency_premium[archetype]
    noise = rng.uniform(COST_NOISE_LO, COST_NOISE_HI)
    cost_paid = round(base * (1 + premium) * noise, 2)

    return Shipment(
        shipment_id="",
        ship_date=ship_date,
        archetype=archetype,
        origin_plant=plant.name,
        origin_city=plant.city,
        origin_state=plant.state,
        origin_zip=plant.zip,
        customer=customer.name,
        dest_channel=customer.channel,
        dest_city=customer.city,
        dest_state=customer.state,
        dest_zip=customer.zip,
        distance_mi=distance,
        mode=mode,
        service_level=service,
        weight_lb=weight,
        pallet_count=pallets,
        freight_class=str(fclass) if fclass != "" else "",
        accessorials=";".join(accessorials) if accessorials else "none",
        carrier=carrier,
        transit_days=transit_days(mode, service, distance),
        cost_paid_usd=cost_paid,
    )


def generate(profile: CompanyProfile) -> list:
    """Generate one company's trailing-year shipment history, sorted by date.

    Uses the same trailing-12-month window as MidCon (DATA_START / MONTHS)
    so the four books form one coherent annual portfolio snapshot.
    """
    rng = random.Random(profile.seed)
    shipments = []

    for m in range(MONTHS):
        year = DATA_START.year + (DATA_START.month - 1 + m) // 12
        month = (DATA_START.month - 1 + m) % 12 + 1
        seasonal = profile.seasonality[month]
        month_count = round(profile.target_year_shipments / MONTHS * seasonal
                            * rng.uniform(0.96, 1.04))

        hot_share = (profile.hotshot_share_start
                     + (profile.hotshot_share_end - profile.hotshot_share_start)
                     * (m / (MONTHS - 1)))
        n_hot = round(month_count * hot_share)
        n_rest = month_count - n_hot
        n_small = round(n_rest * profile.small_parts_ratio)
        n_pallet = n_rest - n_small

        plan = (["expedited_hotshot"] * n_hot
                + ["small_parts_replenishment"] * n_small
                + ["pallet_distribution"] * n_pallet)
        days = weekdays_in_month(year, month)
        for archetype in plan:
            shipments.append(make_shipment(profile, archetype,
                                           rng.choice(days), rng))

    shipments.sort(key=lambda s: s.ship_date)
    for i, s in enumerate(shipments, start=1):
        s.shipment_id = f"{profile.id_prefix}-{i:05d}"
    return shipments


# === Output ==============================================================

def summarize(profile: CompanyProfile, shipments: list) -> None:
    """Print a human-readable summary - doubles as the build's self-check."""
    n = len(shipments)
    total = sum(s.cost_paid_usd for s in shipments)
    drift = total / profile.target_annual_spend - 1.0
    print(f"{profile.name} - synthetic shipment history")
    print("=" * 66)
    print(f"Shipments          {n:,}")
    print(f"Date range         {shipments[0].ship_date} -> {shipments[-1].ship_date}")
    print(f"Total freight paid ${total:,.0f}   "
          f"(target: ${profile.target_annual_spend:,};  drift {drift:+.1%})")
    print(f"Avg cost/shipment  ${total / n:,.0f}")
    print()

    print(f"{'Archetype':<28}{'Count':>8}{'% ct':>7}{'Spend':>14}{'% $':>7}")
    for a in ARCHETYPES:
        rows = [s for s in shipments if s.archetype == a]
        spend = sum(s.cost_paid_usd for s in rows)
        if rows:
            print(f"{a:<28}{len(rows):>8,}{len(rows) / n:>6.0%}"
                  f"{spend:>14,.0f}{spend / total:>7.0%}")
    modes = Counter(s.mode for s in shipments)
    print(f"\nMode split         parcel {modes['parcel']:,}  /  ltl {modes['ltl']:,}")
    services = Counter(s.service_level for s in shipments)
    print(f"Service split      ground {services['ground']:,}  /  "
          f"expedited {services['expedited']:,}")


def generate_company(key: str, out_dir: Path = DATA_DIR) -> Path:
    """Generate one company's book, write it, print the summary."""
    profile = PROFILES[key]
    shipments = generate(profile)
    out_path = Path(out_dir) / f"shipments_{key}.csv"
    write_csv(shipments, out_path)
    summarize(profile, shipments)
    print(f"\nWrote {len(shipments):,} shipments -> {out_path}\n")
    return out_path


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Generate synthetic shipment books for the Part 2 "
                    "portfolio companies (Meridian, Talon, Keystone).")
    parser.add_argument("--company", choices=list(PROFILES) + ["all"],
                        default="all", help="which company to generate")
    parser.add_argument("--out-dir", type=Path, default=DATA_DIR,
                        help="output directory (default: <repo>/data)")
    args = parser.parse_args(argv)

    keys = list(PROFILES) if args.company == "all" else [args.company]
    for key in keys:
        generate_company(key, args.out_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
