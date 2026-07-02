#!/usr/bin/env python3
"""data_gen.py - synthetic shipment generator for MidCon Plastics.

Generates one trailing year of outbound finished-goods freight for the
fictional MidCon Plastics: roughly 13,000 shipments across four plants,
three shipment archetypes, realistic weight / class / lane / seasonality,
and a modeled status-quo cost per shipment. Output: data/shipments.csv.

The run is fully seeded - the same SEED produces a byte-identical file
every time, which is what lets the rest of the demo run reproducibly in
mock mode.

Every assumption below is a named constant. The status-quo cost a
shipment carries (cost_paid_usd) is what MidCon's decentralized,
plant-by-plant booking actually paid: a transparent market-rate model
marked up by an archetype-level inefficiency premium. rate_engine.py
later re-prices each shipment against optimized carriers; the gap
between the two is the opportunity the demo quantifies.

Standard library only - no third-party dependencies to generate data.
"""
from __future__ import annotations

import argparse
import csv
import random
from collections import Counter, namedtuple
from dataclasses import asdict, dataclass, fields
from datetime import date, timedelta
from math import asin, cos, radians, sin, sqrt
from pathlib import Path

# === Configuration =======================================================

SEED = 20260522
TARGET_YEAR_SHIPMENTS = 13_000     # approximate; the month loop sets the exact count
TARGET_ANNUAL_SPEND = 9_000_000    # the locked $9M premise, for the summary readout
DATA_START = date(2025, 5, 1)      # trailing 12 full months: May 2025 - Apr 2026
MONTHS = 12

ROAD_CIRCUITY = 1.20               # great-circle miles -> driving miles

Plant = namedtuple("Plant", "name city state zip lat lon share")
Customer = namedtuple("Customer", "name channel city state zip lat lon")

# --- Plants (origins) - share is the fraction of outbound volume --------
PLANTS = [
    Plant("Naperville (HQ)", "Naperville", "IL", "60540", 41.748, -88.166, 0.40),
    Plant("Holland",         "Holland",    "MI", "49423", 42.787, -86.109, 0.24),
    Plant("Fort Wayne",      "Fort Wayne", "IN", "46803", 41.078, -85.106, 0.20),
    Plant("Akron",           "Akron",      "OH", "44306", 41.040, -81.518, 0.16),
]

# --- Customers (destinations) -------------------------------------------
#   oem_line    = an OEM production line MidCon replenishes with parts
#   distributor = a regional distribution center MidCon ships pallets to
CUSTOMERS = [
    Customer("Lakeside Appliance Mfg",   "oem_line", "Clyde",        "OH", "43410", 41.304, -82.974),
    Customer("Bluegrass Home Products",  "oem_line", "Louisville",   "KY", "40209", 38.182, -85.736),
    Customer("Cumberland HVAC Systems",  "oem_line", "Cleveland",    "TN", "37311", 35.160, -84.876),
    Customer("Carolina Comfort Group",   "oem_line", "Anderson",     "SC", "29621", 34.520, -82.651),
    Customer("Hancock Climate OEM",      "oem_line", "Findlay",      "OH", "45840", 41.044, -83.650),
    Customer("Highland Appliance Works", "oem_line", "Springfield",  "TN", "37172", 36.509, -86.885),
    Customer("Lakeshore Cooling Co",     "oem_line", "Sheboygan",    "WI", "53081", 43.751, -87.714),
    Customer("River Valley Appliance",   "oem_line", "Fort Smith",   "AR", "72901", 35.389, -94.398),
    Customer("Buckeye Distribution Partners", "distributor", "Columbus",    "OH", "43219", 39.992, -82.887),
    Customer("Crossroads Supply Co",          "distributor", "Indianapolis","IN", "46241", 39.713, -86.294),
    Customer("Heartland Wholesale",           "distributor", "Kansas City", "MO", "64161", 39.184, -94.503),
    Customer("Music City Distributors",       "distributor", "Nashville",   "TN", "37210", 36.132, -86.741),
    Customer("Peachtree Industrial Supply",   "distributor", "Atlanta",     "GA", "30336", 33.741, -84.503),
    Customer("Lone Star Distribution",        "distributor", "Dallas",      "TX", "75212", 32.783, -96.879),
    Customer("Piedmont Supply Group",         "distributor", "Charlotte",   "NC", "28208", 35.224, -80.913),
    Customer("Northern Plains Wholesale",     "distributor", "Minneapolis", "MN", "55428", 45.063, -93.380),
    Customer("Gateway Distribution Co",       "distributor", "St. Louis",   "MO", "63110", 38.629, -90.252),
    Customer("Allegheny Supply Partners",     "distributor", "Pittsburgh",  "PA", "15225", 40.508, -80.130),
    Customer("Cream City Distributors",       "distributor", "Milwaukee",   "WI", "53214", 43.018, -87.972),
    Customer("Queen City Wholesale",          "distributor", "Cincinnati",  "OH", "45203", 39.101, -84.542),
]
OEM_CUSTOMERS = [c for c in CUSTOMERS if c.channel == "oem_line"]
DISTRIBUTOR_CUSTOMERS = [c for c in CUSTOMERS if c.channel == "distributor"]

# --- Seasonality - outbound volume multiplier by calendar month ---------
# Appliance / HVAC demand lifts through spring and summer and softens in
# late autumn. Averages to ~1.0 so the year tracks TARGET_YEAR_SHIPMENTS.
SEASONAL_MULTIPLIER = {
    1: 0.88, 2: 0.90, 3: 1.02, 4: 1.08, 5: 1.13, 6: 1.16,
    7: 1.10, 8: 1.08, 9: 1.02, 10: 0.98, 11: 0.90, 12: 0.85,
}

# --- Archetype mix ------------------------------------------------------
# Expedited hot-shots are a GROWING share of volume across the year - the
# "growing tail" in MidCon's story. Their share rises linearly from the
# start value in month 1 to the end value in month 12.
HOTSHOT_SHARE_START = 0.055
HOTSHOT_SHARE_END = 0.115
# The remaining (non-hot-shot) volume splits between the two routine
# archetypes in this ratio.
SMALL_PARTS_RATIO = 0.675   # of non-hot-shot volume; the rest is pallet distribution

# === Cost model ==========================================================
# A transparent status-quo rate model. cost_paid_usd = model rate x an
# archetype inefficiency premium (decentralized, unmanaged booking) x a
# small per-shipment noise factor.

# Parcel: a flat base, a per-pound charge, and a light distance term.
PARCEL_BASE_USD = 9.00
PARCEL_PER_LB = 0.58
PARCEL_PER_MILE = 0.012

# LTL: priced per hundredweight (CWT), scaled by distance and freight
# class, plus a fuel surcharge; never below a minimum charge.
LTL_CWT_RATE = 15.00
LTL_DIST_BASE = 0.55
LTL_DIST_SLOPE = 0.00170
LTL_MIN_CHARGE_USD = 95.0
LTL_FUEL_SURCHARGE = 0.27
CLASS_FACTOR = {55: 0.88, 60: 0.93, 70: 1.00, 77.5: 1.06,
                85: 1.12, 92.5: 1.19, 100: 1.27}
ACCESSORIAL_FEE_USD = {"liftgate": 48.0, "appointment": 40.0}
EXPEDITE_SURCHARGE_LO, EXPEDITE_SURCHARGE_HI = 1.40, 1.70   # routine expedited service

# Hot-shot: a dedicated expedited run, priced by the mile, not by weight.
HOTSHOT_DISPATCH_FEE_USD = 275.0
HOTSHOT_PER_MILE_LO = 4.35
HOTSHOT_PER_MILE_HI = 6.15
HOTSHOT_URGENCY_MAX = 1.35

# Inefficiency premium - the decentralized-booking penalty baked into
# what MidCon actually paid, on average. This is the spread rate_engine.py
# recovers. Calibrated so a realistic minority of shipments price below
# benchmark once per-shipment noise is applied - a real freight book has
# some lanes that are already sharp; not every shipment is overpriced.
INEFFICIENCY_PREMIUM = {
    "small_parts_replenishment": 0.09,
    "pallet_distribution": 0.13,
    "expedited_hotshot": 0.06,
}
COST_NOISE_LO, COST_NOISE_HI = 0.84, 1.16

# LTL freight class distribution for molded-plastic components.
FREIGHT_CLASS_WEIGHTS = {60: 0.12, 70: 0.26, 77.5: 0.24,
                         85: 0.22, 92.5: 0.12, 100: 0.04}

# --- Carriers - MidCon books these with no strategy or consolidation ----
PARCEL_CARRIERS = ["UPS Ground", "FedEx Ground"]
LTL_CARRIERS = ["Estes", "XPO", "Old Dominion", "R+L Carriers", "ABF Freight",
                "Saia", "FedEx Freight", "TForce Freight", "Averitt Express"]
EXPEDITE_CARRIERS = ["Expedite Logistics Group", "Midwest Hot Shot",
                     "Priority-1 Expedited", "Dedicated Dispatch Co"]

ARCHETYPES = ("small_parts_replenishment", "pallet_distribution", "expedited_hotshot")


# === Archetype-mix modeling parameters ==================================
# Per-shipment modeling choices that determine the shape of the book -
# accessorial frequency, archetype mix, weight distributions, transit
# proxies. Every input that affects which shipments end up in which
# lever's slice lives here as a named constant.

# Accessorial frequency on LTL shipments (roll_accessorials).
APPOINTMENT_PROB = 0.14
LIFTGATE_PROB = 0.07

# Within the small-parts-replenishment archetype, share that ships as
# parcel rather than as a single-pallet LTL.
SMALL_PARTS_PARCEL_PROB = 0.75

# Expedite probability for routine archetypes - the share flagged
# expedited at booking, separate from dedicated hot-shot runs.
SMALL_PARTS_EXPEDITE_PROB = 0.04
PALLET_EXPEDITE_PROB = 0.02

# Hot-shots usually cover an OEM line going down; distributors call them
# occasionally.
HOTSHOT_OEM_CUSTOMER_PROB = 0.80

# Weight distributions in pounds, triangular(low, mode, high).
PARCEL_WEIGHT_LB = (2, 75, 10)
SMALL_LTL_WEIGHT_LB = (180, 680, 320)
PALLET_LB_PER_PALLET = (300, 1150, 620)
HOTSHOT_LB_PER_PALLET = (220, 1050, 520)

# Pallet-count distributions.
PALLET_COUNT_CHOICES = (2, 3, 4, 5, 6, 7, 8, 9, 10, 12, 14)
PALLET_COUNT_WEIGHTS = (12, 16, 17, 15, 12, 9, 7, 5, 4, 2, 1)
HOTSHOT_PALLET_COUNT_CHOICES = (1, 2, 3, 4, 5, 6)
HOTSHOT_PALLET_COUNT_WEIGHTS = (22, 26, 20, 15, 10, 7)

# Transit-day proxies - distance / daily-miles, archetype-specific.
TRANSIT_EXPEDITE_DAILY_MILES = 750
TRANSIT_PARCEL_DAILY_MILES = 500
TRANSIT_LTL_DAILY_MILES = 550


# === Shipment record =====================================================

@dataclass
class Shipment:
    shipment_id: str
    ship_date: date
    archetype: str
    origin_plant: str
    origin_city: str
    origin_state: str
    origin_zip: str
    customer: str
    dest_channel: str
    dest_city: str
    dest_state: str
    dest_zip: str
    distance_mi: int
    mode: str
    service_level: str
    weight_lb: float
    pallet_count: int
    freight_class: str
    accessorials: str
    carrier: str
    transit_days: int
    cost_paid_usd: float


# === Helpers =============================================================

def haversine_miles(lat1, lon1, lat2, lon2):
    """Great-circle distance in statute miles."""
    r = 3958.8
    p1, p2 = radians(lat1), radians(lat2)
    dlat, dlon = radians(lat2 - lat1), radians(lon2 - lon1)
    h = sin(dlat / 2) ** 2 + cos(p1) * cos(p2) * sin(dlon / 2) ** 2
    return 2 * r * asin(sqrt(h))


def weekdays_in_month(year, month):
    """Every Monday-Friday date in the given calendar month."""
    d = date(year, month, 1)
    days = []
    while d.month == month:
        if d.weekday() < 5:
            days.append(d)
        d += timedelta(days=1)
    return days


def pick_freight_class(rng):
    return rng.choices(list(FREIGHT_CLASS_WEIGHTS),
                       weights=list(FREIGHT_CLASS_WEIGHTS.values()), k=1)[0]


def roll_accessorials(rng):
    """LTL shipments occasionally need an appointment or a liftgate."""
    acc = []
    if rng.random() < APPOINTMENT_PROB:
        acc.append("appointment")
    if rng.random() < LIFTGATE_PROB:
        acc.append("liftgate")
    return acc


def transit_days(mode, service, distance_mi):
    if service == "expedited":
        return max(1, round(distance_mi / TRANSIT_EXPEDITE_DAILY_MILES))
    if mode == "parcel":
        return max(1, 1 + round(distance_mi / TRANSIT_PARCEL_DAILY_MILES))
    return max(2, 2 + round(distance_mi / TRANSIT_LTL_DAILY_MILES))


# === Cost model ==========================================================

def parcel_cost(weight_lb, distance_mi):
    return PARCEL_BASE_USD + PARCEL_PER_LB * weight_lb + PARCEL_PER_MILE * distance_mi


def ltl_cost(weight_lb, distance_mi, freight_class, accessorials):
    cwt = weight_lb / 100.0
    dist_factor = LTL_DIST_BASE + LTL_DIST_SLOPE * distance_mi
    linehaul = LTL_CWT_RATE * cwt * dist_factor * CLASS_FACTOR[freight_class]
    linehaul = max(LTL_MIN_CHARGE_USD, linehaul)
    fuel = linehaul * LTL_FUEL_SURCHARGE
    extra = sum(ACCESSORIAL_FEE_USD[a] for a in accessorials)
    return linehaul + fuel + extra


def hotshot_cost(distance_mi, rng):
    """A dedicated expedited truck, priced by the mile with an urgency lift."""
    per_mile = rng.uniform(HOTSHOT_PER_MILE_LO, HOTSHOT_PER_MILE_HI)
    urgency = rng.uniform(1.0, HOTSHOT_URGENCY_MAX)
    return HOTSHOT_DISPATCH_FEE_USD + per_mile * distance_mi * urgency


# === Shipment generation =================================================

def make_shipment(archetype, ship_date, rng):
    """Build one Shipment of the given archetype. shipment_id is assigned
    later, once the full year is sorted by date."""
    plant = rng.choices(PLANTS, weights=[p.share for p in PLANTS], k=1)[0]

    if archetype == "small_parts_replenishment":
        customer = rng.choice(OEM_CUSTOMERS)
    elif archetype == "pallet_distribution":
        customer = rng.choice(DISTRIBUTOR_CUSTOMERS)
    else:  # expedited_hotshot - usually a line-down emergency at an OEM
        customer = rng.choice(OEM_CUSTOMERS if rng.random() < HOTSHOT_OEM_CUSTOMER_PROB
                              else DISTRIBUTOR_CUSTOMERS)

    distance = round(haversine_miles(plant.lat, plant.lon,
                                     customer.lat, customer.lon) * ROAD_CIRCUITY)

    if archetype == "small_parts_replenishment":
        if rng.random() < SMALL_PARTS_PARCEL_PROB:
            mode, pallets, fclass, accessorials = "parcel", 0, "", []
            weight = round(rng.triangular(*PARCEL_WEIGHT_LB), 1)
            base = parcel_cost(weight, distance)
            carrier = rng.choice(PARCEL_CARRIERS)
        else:
            mode, pallets = "ltl", 1
            fclass = pick_freight_class(rng)
            accessorials = roll_accessorials(rng)
            weight = float(round(rng.triangular(*SMALL_LTL_WEIGHT_LB)))
            base = ltl_cost(weight, distance, fclass, accessorials)
            carrier = rng.choice(LTL_CARRIERS)
        service = "expedited" if rng.random() < SMALL_PARTS_EXPEDITE_PROB else "ground"
        if service == "expedited":
            base *= rng.uniform(EXPEDITE_SURCHARGE_LO, EXPEDITE_SURCHARGE_HI)

    elif archetype == "pallet_distribution":
        mode = "ltl"
        pallets = rng.choices(PALLET_COUNT_CHOICES,
                              weights=PALLET_COUNT_WEIGHTS, k=1)[0]
        weight = float(round(pallets * rng.triangular(*PALLET_LB_PER_PALLET)))
        fclass = pick_freight_class(rng)
        accessorials = roll_accessorials(rng)
        base = ltl_cost(weight, distance, fclass, accessorials)
        carrier = rng.choice(LTL_CARRIERS)
        service = "expedited" if rng.random() < PALLET_EXPEDITE_PROB else "ground"
        if service == "expedited":
            base *= rng.uniform(EXPEDITE_SURCHARGE_LO, EXPEDITE_SURCHARGE_HI)

    else:  # expedited_hotshot
        mode, service = "ltl", "expedited"
        pallets = rng.choices(HOTSHOT_PALLET_COUNT_CHOICES,
                              weights=HOTSHOT_PALLET_COUNT_WEIGHTS, k=1)[0]
        weight = float(round(pallets * rng.triangular(*HOTSHOT_LB_PER_PALLET)))
        fclass = pick_freight_class(rng)
        accessorials = roll_accessorials(rng)
        base = hotshot_cost(distance, rng)
        carrier = rng.choice(EXPEDITE_CARRIERS)

    premium = INEFFICIENCY_PREMIUM[archetype]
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


def generate(seed=SEED):
    """Generate the full trailing-year shipment history, sorted by date."""
    rng = random.Random(seed)
    shipments = []

    for m in range(MONTHS):
        year = DATA_START.year + (DATA_START.month - 1 + m) // 12
        month = (DATA_START.month - 1 + m) % 12 + 1
        seasonal = SEASONAL_MULTIPLIER[month]
        month_count = round(TARGET_YEAR_SHIPMENTS / MONTHS * seasonal
                            * rng.uniform(0.96, 1.04))

        hot_share = (HOTSHOT_SHARE_START
                     + (HOTSHOT_SHARE_END - HOTSHOT_SHARE_START) * (m / (MONTHS - 1)))
        n_hot = round(month_count * hot_share)
        n_rest = month_count - n_hot
        n_small = round(n_rest * SMALL_PARTS_RATIO)
        n_pallet = n_rest - n_small

        plan = (["expedited_hotshot"] * n_hot
                + ["small_parts_replenishment"] * n_small
                + ["pallet_distribution"] * n_pallet)
        days = weekdays_in_month(year, month)
        for archetype in plan:
            shipments.append(make_shipment(archetype, rng.choice(days), rng))

    shipments.sort(key=lambda s: s.ship_date)
    for i, s in enumerate(shipments, start=1):
        s.shipment_id = f"MID-{i:05d}"
    return shipments


# === Output ==============================================================

def write_csv(shipments, out_path):
    out_path.parent.mkdir(parents=True, exist_ok=True)
    columns = [f.name for f in fields(Shipment)]
    with out_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=columns)
        writer.writeheader()
        for s in shipments:
            row = asdict(s)
            row["ship_date"] = s.ship_date.isoformat()
            writer.writerow(row)


def summarize(shipments):
    """Print a human-readable summary - doubles as the build's self-check."""
    n = len(shipments)
    total = sum(s.cost_paid_usd for s in shipments)
    print("MidCon Plastics - synthetic shipment history")
    print("=" * 64)
    print(f"Shipments          {n:,}")
    print(f"Date range         {shipments[0].ship_date} -> {shipments[-1].ship_date}")
    print(f"Total freight paid ${total:,.0f}   (premise: ${TARGET_ANNUAL_SPEND:,})")
    print(f"Avg lane distance  {sum(s.distance_mi for s in shipments) / n:,.0f} mi")
    print()

    print(f"{'Archetype':<28}{'Count':>8}{'% ct':>7}{'Spend':>14}{'% $':>7}{'Avg $':>10}")
    for a in ARCHETYPES:
        rows = [s for s in shipments if s.archetype == a]
        spend = sum(s.cost_paid_usd for s in rows)
        print(f"{a:<28}{len(rows):>8,}{len(rows) / n:>6.0%}"
              f"{spend:>14,.0f}{spend / total:>7.0%}{spend / len(rows):>10,.0f}")
    print()

    modes = Counter(s.mode for s in shipments)
    print(f"Mode split         parcel {modes['parcel']:,}  /  ltl {modes['ltl']:,}")
    plants = Counter(s.origin_plant for s in shipments)
    print("Plant volume       "
          + "  ".join(f"{name.split()[0]} {cnt / n:.0%}" for name, cnt in plants.most_common()))
    carriers = Counter(s.carrier for s in shipments)
    print(f"Carriers used      {len(carriers)} distinct, no volume concentration")

    first = [s for s in shipments if s.ship_date.month == DATA_START.month
             and s.ship_date.year == DATA_START.year]
    last_month = shipments[-1].ship_date.month
    last_year = shipments[-1].ship_date.year
    last = [s for s in shipments
            if s.ship_date.month == last_month and s.ship_date.year == last_year]
    hs_first = sum(s.archetype == "expedited_hotshot" for s in first) / len(first)
    hs_last = sum(s.archetype == "expedited_hotshot" for s in last) / len(last)
    print(f"Hot-shot tail      {hs_first:.1%} of volume in month 1 "
          f"-> {hs_last:.1%} in month 12  (the growing tail)")


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Generate MidCon Plastics' synthetic shipment history.")
    parser.add_argument("--seed", type=int, default=SEED,
                        help=f"RNG seed for reproducibility (default {SEED})")
    parser.add_argument("--out", type=Path, default=None,
                        help="output CSV path (default: <repo>/data/shipments.csv)")
    args = parser.parse_args(argv)

    out_path = args.out or (Path(__file__).resolve().parents[1] / "data" / "shipments.csv")
    shipments = generate(args.seed)
    write_csv(shipments, out_path)
    summarize(shipments)
    print(f"\nWrote {len(shipments):,} shipments -> {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
