#!/usr/bin/env python3
"""playbook.py - the carrier negotiation scorecard for MidCon Plastics.

analytics.py's carrier-rate lever is a single number: the gap between
MidCon's decentralized, plant-by-plant booking and a well-managed
benchmark. This module turns that number into something MidCon's
operators can act on the next day - a carrier-by-carrier cheat sheet:
who MidCon overpays, by how much, on which lanes, and the talking points
to take into each renewal.

Two layers, kept strictly separate:

  - Deterministic.  Every figure - per-carrier spend, the re-priced
    benchmark, the gap, lane concentration - is arithmetic over the
    shipment file and rate_engine's re-pricing. No model touches a
    number, and the per-carrier gaps sum exactly to analytics.py's
    carrier-rate lever (modeled, before the realization haircut).

  - Model-written.  The negotiation talking points - the language and
    judgement of how to use each carrier's leverage - are written by a
    language model. That is the one place a model is used. The layer is
    provider-agnostic: model, endpoint and API-key variable are all read
    from the environment, defaulting to Anthropic. Output is cached in
    data/playbook_cache.json so mock mode runs fully offline; the model
    is called only on an explicit --rebuild.

Mock mode (default): talking points are read from the cache. Live mode
(--rebuild, with a model key in the environment): the model regenerates
every carrier's points and the cache is refreshed.

Standard library only - the live model call uses urllib.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

# src/ siblings - importable run directly or imported as a module.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from rate_engine import load_shipments, RateEngine  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
SHIPMENTS_CSV = DATA_DIR / "shipments.csv"
PLAYBOOK_CACHE_JSON = DATA_DIR / "playbook_cache.json"


# === Model layer (provider-agnostic) =====================================
# The negotiation talking points are the one model-written part of the
# project. Model, endpoint and API-key variable are read from the
# environment so the layer is provider-agnostic - Anthropic by default,
# swappable for any chat endpoint. With no key set the module runs in
# mock mode entirely off the cache.

LLM_MODEL = os.environ.get("PLAYBOOK_MODEL", "claude-sonnet-4-6")
LLM_ENDPOINT = os.environ.get("PLAYBOOK_ENDPOINT",
                              "https://api.anthropic.com/v1/messages")
LLM_KEY_ENV = os.environ.get("PLAYBOOK_KEY_ENV", "ANTHROPIC_API_KEY")
TALKING_POINTS_PER_CARRIER = 3

SYSTEM_PROMPT = (
    "You are a freight-procurement advisor preparing a mid-market "
    "manufacturer for carrier rate negotiations. You write tight, concrete "
    "talking points a non-expert operations manager can take straight into "
    "a renewal call. No preamble and no dollar figures - the scorecard "
    "already carries the numbers; you supply the angle and the language."
)


# === Per-carrier scorecard line ==========================================

@dataclass
class CarrierLine:
    """One carrier, re-priced and ranked. The numbers are deterministic;
    talking_points are the model-written layer attached afterwards."""
    carrier: str
    segment: str                 # Parcel / LTL / Expedited
    shipments: int
    annual_spend: float
    benchmark_spend: float
    gap_usd: float
    gap_pct: float
    top_lane: str
    top_lane_spend: float
    lane_concentration: float    # share of carrier spend in its top 3 lanes
    talking_points: list = field(default_factory=list)


def build_carrier_lines(shipments: list[dict], quotes: list) -> list[CarrierLine]:
    """Group every shipment by booked carrier and re-price it. Deterministic:
    the gap is paid cost less rate_engine's optimized benchmark, same lane,
    mode and service. Lines are returned ranked by overpayment, descending."""
    by_carrier: dict[str, list] = defaultdict(list)
    for row, q in zip(shipments, quotes):
        by_carrier[row["carrier"]].append((row, q))

    lines = []
    for carrier, items in by_carrier.items():
        spend = sum(float(r["cost_paid_usd"]) for r, _ in items)
        bench = sum(q.optimized_usd for _, q in items)

        # Segment - derived from the carrier's own shipments, not assumed.
        n_parcel = sum(r["mode"] == "parcel" for r, _ in items)
        n_hotshot = sum(r["archetype"] == "expedited_hotshot" for r, _ in items)
        if n_parcel > len(items) / 2:
            segment = "Parcel"
        elif n_hotshot > len(items) / 2:
            segment = "Expedited"
        else:
            segment = "LTL"

        # Lane concentration - how much of this carrier's spend rides its
        # busiest plant -> customer lanes. High concentration is leverage:
        # a clean volume commitment to put on the table.
        lane_spend: dict[tuple, float] = defaultdict(float)
        for r, _ in items:
            lane_spend[(r["origin_plant"], r["customer"])] += float(r["cost_paid_usd"])
        ranked_lanes = sorted(lane_spend.items(), key=lambda kv: kv[1],
                              reverse=True)
        (top_plant, top_customer), top_spend = ranked_lanes[0]
        top3_spend = sum(v for _, v in ranked_lanes[:3])

        lines.append(CarrierLine(
            carrier=carrier,
            segment=segment,
            shipments=len(items),
            annual_spend=round(spend, 2),
            benchmark_spend=round(bench, 2),
            gap_usd=round(spend - bench, 2),
            gap_pct=(spend - bench) / spend if spend else 0.0,
            top_lane=f"{top_plant.split()[0]} -> {top_customer}",
            top_lane_spend=round(top_spend, 2),
            lane_concentration=top3_spend / spend if spend else 0.0,
        ))

    lines.sort(key=lambda l: l.gap_usd, reverse=True)
    return lines


# === Talking-points cache ================================================

def load_cache(path: Path = PLAYBOOK_CACHE_JSON) -> dict:
    """Load cached talking points; absent or invalid -> empty dict."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return data.get("talking_points", {})
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def save_cache(talking_points: dict, path: Path = PLAYBOOK_CACHE_JSON) -> None:
    """Write the talking-points cache - the model-free input for mock mode."""
    payload = {
        "_about": "Pre-generated carrier negotiation talking points for the "
                  "MidCon Plastics scorecard. Keeps mock mode model-free; "
                  "regenerate with `python src/playbook.py --rebuild` and a "
                  "model key in the environment.",
        "model": LLM_MODEL,
        "talking_points": talking_points,
    }
    Path(path).write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


# === Model call ==========================================================

def build_prompt(line: CarrierLine, rank: int, total: int) -> str:
    """Turn one carrier's deterministic profile into a model prompt."""
    return (
        f"Carrier: {line.carrier}\n"
        f"Freight segment: {line.segment}\n"
        f"Rank by overpayment: #{rank} of {total} carriers\n"
        f"Overpayment vs. a well-managed benchmark: {line.gap_pct:.0%} "
        f"of this carrier's spend\n"
        f"Lane concentration: the top 3 plant-to-customer lanes carry "
        f"{line.lane_concentration:.0%} of this carrier's spend\n\n"
        f"Write exactly {TALKING_POINTS_PER_CARRIER} negotiation talking "
        f"points for the operations manager taking this carrier into a rate "
        f"review. One per line, one sentence each, no numbering and no "
        f"bullet characters."
    )


def call_model(prompt: str) -> list[str]:
    """Call the configured model endpoint and return its lines. Raises if no
    key is set - the caller decides whether that means mock mode."""
    key = os.environ.get(LLM_KEY_ENV, "").strip()
    if not key:
        raise RuntimeError(f"no model key in ${LLM_KEY_ENV}")
    body = json.dumps({
        "model": LLM_MODEL,
        "max_tokens": 350,
        "system": SYSTEM_PROMPT,
        "messages": [{"role": "user", "content": prompt}],
    }).encode("utf-8")
    req = urllib.request.Request(LLM_ENDPOINT, data=body, method="POST")
    req.add_header("content-type", "application/json")
    req.add_header("x-api-key", key)
    req.add_header("anthropic-version", "2023-06-01")
    with urllib.request.urlopen(req, timeout=60) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    text = "".join(b.get("text", "") for b in payload.get("content", [])
                    if b.get("type") == "text")
    points = [ln.strip(" -*•\t") for ln in text.splitlines() if ln.strip()]
    return points[:TALKING_POINTS_PER_CARRIER]


def attach_talking_points(lines: list[CarrierLine], rebuild: bool) -> str:
    """Attach talking points to every line. rebuild -> call the model and
    refresh the cache; otherwise read the cache. Returns the source used."""
    if rebuild:
        cache = {}
        for rank, line in enumerate(lines, start=1):
            try:
                line.talking_points = call_model(
                    build_prompt(line, rank, len(lines)))
            except (RuntimeError, urllib.error.URLError, OSError) as exc:
                print(f"  rebuild failed for {line.carrier}: {exc}",
                      file=sys.stderr)
                return "none"
            cache[line.carrier] = line.talking_points
        save_cache(cache)
        return "live"

    cache = load_cache()
    for line in lines:
        line.talking_points = cache.get(line.carrier, [])
    return "cache" if cache else "none"


# === Scorecard readout ===================================================

def _usd(x: float) -> str:
    return f"${x:,.0f}"


def summarize(lines: list[CarrierLine], source: str) -> None:
    """Print the one-page carrier negotiation scorecard."""
    total_gap = sum(l.gap_usd for l in lines)
    total_spend = sum(l.annual_spend for l in lines)

    print("MidCon Plastics - carrier negotiation scorecard")
    print("=" * 70)
    print(f"Carriers booked      {len(lines)}")
    print(f"Carrier spend        {_usd(total_spend)}")
    print(f"Carrier-rate gap     {_usd(total_gap)}   "
          f"({total_gap / total_spend:.1%} of carrier spend)")
    print()
    print("The gap is analytics.py's carrier-rate lever, modeled and broken")
    print("out carrier by carrier - each shipment re-priced to a well-managed")
    print("benchmark on the same lane, mode and service. analytics.py applies")
    print("a 33% realization haircut downstream; the gaps below are the")
    print("modeled target a negotiator works toward, ranked by size.")
    source_label = {
        "cache": "cached - mock mode, model-free",
        "live": f"regenerated live by {LLM_MODEL}",
        "none": "NOT AVAILABLE - run `--rebuild` with a model key",
    }[source]
    print(f"Talking points       {source_label}")
    print()

    for rank, l in enumerate(lines, start=1):
        print(f"#{rank:<2} {l.carrier:<30}{l.segment:>10}")
        print(f"    {_usd(l.annual_spend)} spend  /  {l.shipments:,} shipments"
              f"  ->  benchmark {_usd(l.benchmark_spend)}")
        print(f"    Gap {_usd(l.gap_usd)}  ({l.gap_pct:.0%} over benchmark)")
        print(f"    Top lane {l.top_lane} ({_usd(l.top_lane_spend)})  -  "
              f"top 3 lanes = {l.lane_concentration:.0%} of carrier spend")
        if l.talking_points:
            print("    Negotiate:")
            for pt in l.talking_points:
                print(f"      - {pt}")
        else:
            print("    Negotiate:  (talking points not cached - see --rebuild)")
        print()

    print("-" * 70)
    print("A carrier-by-carrier cheat sheet, not a memo. The numbers are")
    print("deterministic; the talking points are the one model-written layer,")
    print("cached so this scorecard runs offline and reproducibly.")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="MidCon carrier negotiation scorecard.")
    parser.add_argument("--shipments", type=Path, default=SHIPMENTS_CSV,
                        help="path to shipments.csv (default: data/shipments.csv)")
    parser.add_argument("--rebuild", action="store_true",
                        help="regenerate talking points live via the model "
                             "and refresh the cache (needs a model key)")
    args = parser.parse_args(argv)

    shipments = load_shipments(args.shipments)
    engine = RateEngine(DATA_DIR)
    quotes = engine.quote_all(shipments)
    lines = build_carrier_lines(shipments, quotes)
    source = attach_talking_points(lines, rebuild=args.rebuild)
    summarize(lines, source)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
