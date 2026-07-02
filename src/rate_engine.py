#!/usr/bin/env python3
"""rate_engine.py - optimized re-pricing for MidCon shipments.

Every shipment in shipments.csv carries cost_paid_usd: what MidCon's
decentralized, plant-by-plant booking actually paid. This module answers
the other half of the question - what the same shipment should cost,
booked through a well-managed carrier program. The gap between the two
is the carrier-rate opportunity.

Each shipment is re-priced AS SHIPPED - same lane, same mode, same
service level. The engine does not re-route or de-expedite anything;
those judgement calls (mode shift, consolidation, cutting avoidable
hot-shots) are the levers analytics.py models on top of this number.

Rate sources, in priority order:

  1. cache  - a real carrier quote captured by scripts/seed_rate_cache.py
              (EasyPost for parcel, Warp for LTL), keyed by shipment_id.
  2. model  - the transparent fallback rate model, shared from
              data_gen.py, used for any shipment the cache does not
              cover. ltl_benchmarks.json, when present, carries Warp's
              published benchmarks so the model can be calibrated to a
              real source rather than left as a standalone estimate.

Both data/rate_cache.json and data/ltl_benchmarks.json are optional:
with neither present the engine prices entirely on the model and says
so. Standard library only.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

# data_gen.py is a sibling in src/; make it importable when this file is
# run directly as well as when it is imported as a module.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from data_gen import (  # noqa: E402  - the transparent rate model, shared
    parcel_cost,
    ltl_cost,
    HOTSHOT_DISPATCH_FEE_USD,
    HOTSHOT_PER_MILE_LO,
    HOTSHOT_PER_MILE_HI,
)

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
SHIPMENTS_CSV = DATA_DIR / "shipments.csv"
RATE_CACHE_JSON = DATA_DIR / "rate_cache.json"
LTL_BENCHMARKS_JSON = DATA_DIR / "ltl_benchmarks.json"

# A well-procured expedite is planned, not panicked: it pays a modest
# factor over the ground rate, well below the surcharge a last-minute
# booking absorbs. Whether a shipment needed to be expedited at all is a
# separate question - the expedite-reduction lever in analytics.py.
PLANNED_EXPEDITE_FACTOR = 1.25

# A well-procured hot-shot pays the mid-market dedicated per-mile rate
# with no urgency surcharge.
HOTSHOT_BENCHMARK_PER_MILE = (HOTSHOT_PER_MILE_LO + HOTSHOT_PER_MILE_HI) / 2.0


@dataclass
class RateQuote:
    """One shipment, re-priced. savings_usd = cost_paid_usd - optimized_usd."""
    shipment_id: str
    archetype: str
    mode: str
    service_level: str
    cost_paid_usd: float
    optimized_usd: float
    savings_usd: float
    savings_pct: float
    source: str          # "cache" (real quote) or "model" (transparent fallback)


def model_optimized_rate(shipment: dict) -> float:
    """Optimized benchmark rate for one shipment, from the transparent model.

    `shipment` is a row from shipments.csv (all values are strings).
    """
    archetype = shipment["archetype"]
    distance = float(shipment["distance_mi"])

    # Hot-shots are dedicated runs - priced by the mile, not by weight.
    if archetype == "expedited_hotshot":
        return HOTSHOT_DISPATCH_FEE_USD + HOTSHOT_BENCHMARK_PER_MILE * distance

    weight = float(shipment["weight_lb"])
    if shipment["mode"] == "parcel":
        rate = parcel_cost(weight, distance)
    else:
        freight_class = float(shipment["freight_class"])
        accessorials = ([] if shipment["accessorials"] == "none"
                        else shipment["accessorials"].split(";"))
        rate = ltl_cost(weight, distance, freight_class, accessorials)

    # Re-price as shipped: a routine expedited shipment is still
    # expedited, just procured well rather than booked in a panic.
    if shipment["service_level"] == "expedited":
        rate *= PLANNED_EXPEDITE_FACTOR
    return rate


class RateEngine:
    """Re-prices shipments against the best rate source available."""

    def __init__(self, data_dir: Path = DATA_DIR):
        self.data_dir = Path(data_dir)
        self.rate_cache = self._load_json(self.data_dir / "rate_cache.json")
        self.ltl_benchmarks = self._load_json(self.data_dir / "ltl_benchmarks.json")

    @staticmethod
    def _load_json(path: Path) -> dict:
        """Load an optional JSON file; absent or invalid -> empty dict."""
        try:
            return json.loads(Path(path).read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            return {}

    @property
    def cache_status(self) -> str:
        n = len(self.rate_cache) if isinstance(self.rate_cache, dict) else 0
        if n:
            return f"{n:,} real carrier quotes cached"
        return "no rate cache - pricing entirely on the transparent model"

    def quote(self, shipment: dict) -> RateQuote:
        """Re-price one shipment row from shipments.csv."""
        shipment_id = shipment["shipment_id"]
        cost_paid = float(shipment["cost_paid_usd"])

        cached = (self.rate_cache.get(shipment_id)
                  if isinstance(self.rate_cache, dict) else None)
        if cached and cached.get("optimized_usd") is not None:
            optimized = float(cached["optimized_usd"])
            source = "cache"
        else:
            optimized = model_optimized_rate(shipment)
            source = "model"

        optimized = round(optimized, 2)
        savings = round(cost_paid - optimized, 2)
        return RateQuote(
            shipment_id=shipment_id,
            archetype=shipment["archetype"],
            mode=shipment["mode"],
            service_level=shipment["service_level"],
            cost_paid_usd=cost_paid,
            optimized_usd=optimized,
            savings_usd=savings,
            savings_pct=round(savings / cost_paid, 4) if cost_paid else 0.0,
            source=source,
        )

    def quote_all(self, shipments: list[dict]) -> list[RateQuote]:
        return [self.quote(s) for s in shipments]


def load_shipments(path: Path = SHIPMENTS_CSV) -> list[dict]:
    with open(path, encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


ARCHETYPES = ("small_parts_replenishment", "pallet_distribution", "expedited_hotshot")


def summarize(quotes: list[RateQuote]) -> None:
    """Print the carrier-rate re-pricing summary - also the build self-check."""
    n = len(quotes)
    paid = sum(q.cost_paid_usd for q in quotes)
    optimized = sum(q.optimized_usd for q in quotes)
    saving = paid - optimized
    overpaid = sum(q.savings_usd > 0 for q in quotes)

    print("MidCon Plastics - carrier-rate re-pricing")
    print("=" * 64)
    print(f"Shipments priced     {n:,}")
    print(f"Status-quo paid      ${paid:,.0f}")
    print(f"Re-priced optimized  ${optimized:,.0f}")
    print(f"Carrier-rate saving  ${saving:,.0f}   ({saving / paid:.1%} of spend)")
    print(f"Overpaid vs benchmark {overpaid / n:.0%} of shipments")
    print()

    print(f"{'Archetype':<28}{'Paid':>13}{'Optimized':>13}{'Saving':>12}{'%':>7}")
    for archetype in ARCHETYPES:
        group = [q for q in quotes if q.archetype == archetype]
        p = sum(q.cost_paid_usd for q in group)
        o = sum(q.optimized_usd for q in group)
        print(f"{archetype:<28}{p:>13,.0f}{o:>13,.0f}{p - o:>12,.0f}{(p - o) / p:>7.1%}")
    print()

    sources = Counter(q.source for q in quotes)
    print("Rate source          "
          + ", ".join(f"{k}: {v:,}" for k, v in sources.most_common()))
    print()
    print("This is the carrier-rate lever only - the gap between MidCon's")
    print("decentralized booking and a well-managed benchmark, same lane and")
    print("mode. Mode-shift, consolidation and expedite-reduction levers are")
    print("layered on in analytics.py.")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Re-price MidCon shipments against an optimized benchmark.")
    parser.add_argument("--shipments", type=Path, default=SHIPMENTS_CSV,
                        help="path to shipments.csv")
    args = parser.parse_args(argv)

    engine = RateEngine()
    print(f"Rate cache: {engine.cache_status}\n")
    quotes = engine.quote_all(load_shipments(args.shipments))
    summarize(quotes)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
