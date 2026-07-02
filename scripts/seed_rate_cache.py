#!/usr/bin/env python3
"""seed_rate_cache.py - one-time real-API pull that builds the rate cache.

The demo runs in mock mode off two committed files; this script is the
maintenance step that refreshes them against the real freight services:

  data/ltl_benchmarks.json  Warp's published freight benchmarks, pulled
                            from the no-auth /tools endpoints - rate per
                            mile and the major-carrier fuel surcharges.
  data/rate_cache.json      per-shipment optimized quotes, keyed by
                            shipment_id - Warp /ltl/quote for LTL loads,
                            EasyPost for parcel. rate_engine.py uses a
                            cached quote when one exists and the
                            transparent model otherwise.

Run scripts/warp_sanity_check.py first. Quote calls are free and
nothing is booked. Every phase is independent and degrades gracefully:
a down endpoint or a missing API key skips that phase with a logged
message - it never aborts the run or corrupts a file.

EasyPost parcel quoting needs EASYPOST_API_KEY in the environment; the
Warp endpoints used here need no key. Standard library only.
"""
from __future__ import annotations

import argparse
import base64
import csv
import json
import os
import random
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

# Reuse the tested Warp HTTP layer from the sanity-check probe.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from warp_sanity_check import (  # noqa: E402
    WARP_API_BASE,
    ProbeError,
    request_json,
    next_business_day,
    check_version,
    check_ltl_quote,
)

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"

EASYPOST_API_BASE = "https://api.easypost.com/v2"
FUEL_SURCHARGE_CARRIERS = ("fedex_freight", "old_dominion", "xpo",
                           "estes", "saia", "abf")
DEFAULT_SAMPLE = 300

# Standard 48x40 pallet footprint - shipments.csv carries no per-load
# dimensions, so LTL quotes use this and a parcel default below.
PALLET_LEN_IN, PALLET_WID_IN, PALLET_HEIGHT_IN = 48, 40, 48
PARCEL_LEN_IN, PARCEL_WID_IN, PARCEL_HEIGHT_IN = 12, 10, 8
COMMODITY = "molded plastic components"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# === EasyPost ============================================================

def easypost_post(path: str, payload: dict, api_key: str, timeout: int = 25) -> dict:
    """POST to EasyPost with HTTP Basic auth (API key as username).

    Returns parsed JSON; raises ProbeError on any transport or HTTP error.
    """
    token = base64.b64encode(f"{api_key}:".encode()).decode()
    req = urllib.request.Request(
        f"{EASYPOST_API_BASE}/{path}",
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers={
            "Authorization": f"Basic {token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        raise ProbeError(f"EasyPost HTTP {exc.code}") from exc
    except urllib.error.URLError as exc:
        raise ProbeError(f"EasyPost unreachable: {exc.reason}") from exc
    except json.JSONDecodeError as exc:
        raise ProbeError("EasyPost returned non-JSON") from exc


# === Phase 1: published benchmarks (Warp no-auth /tools) =================

def pull_benchmarks() -> dict:
    """Pull Warp's no-auth /tools benchmarks into the ltl_benchmarks dict.

    Raw responses are stored verbatim so a later calibration step can
    read whatever fields it needs without this script guessing at them.
    """
    benchmarks = {
        "captured_at": _utc_now(),
        "source": "Warp Freight API, no-auth /tools endpoints",
        "rate_per_mile": {},
        "fuel_surcharge": {},
    }

    for mode in ("ltl", "tl"):
        try:
            status, _, body = request_json(
                "POST", f"{WARP_API_BASE}/tools/rate-per-mile",
                {"total_cost": 1450, "miles": 480, "mode": mode})
        except ProbeError as exc:
            print(f"  --   /tools/rate-per-mile [{mode}]: {exc}")
            continue
        if status == 200:
            benchmarks["rate_per_mile"][mode] = body
            print(f"  ok   /tools/rate-per-mile [{mode}]")
        else:
            print(f"  --   /tools/rate-per-mile [{mode}]: HTTP {status}")

    for carrier in FUEL_SURCHARGE_CARRIERS:
        try:
            status, _, body = request_json(
                "POST", f"{WARP_API_BASE}/tools/fuel-surcharge",
                {"base_rate": 1000, "carrier": carrier})
        except ProbeError as exc:
            print(f"  --   /tools/fuel-surcharge [{carrier}]: {exc}")
            continue
        if status == 200:
            benchmarks["fuel_surcharge"][carrier] = body
            print(f"  ok   /tools/fuel-surcharge [{carrier}]")
        else:
            print(f"  --   /tools/fuel-surcharge [{carrier}]: HTTP {status}")

    return benchmarks


# === Phase 2: per-shipment quotes ========================================

def quote_ltl(shipment: dict, pickup_date: str) -> dict | None:
    """Quote one LTL shipment via Warp /ltl/quote. Cache entry, or None."""
    pallets = max(1, int(shipment["pallet_count"]))
    weight = float(shipment["weight_lb"])
    payload = {
        "origin_zip": shipment["origin_zip"],
        "destination_zip": shipment["dest_zip"],
        "pallets": pallets,
        "weight_lbs_per_pallet": max(1, round(weight / pallets)),
        "commodity": COMMODITY,
        "length_in": PALLET_LEN_IN,
        "width_in": PALLET_WID_IN,
        "height_in": PALLET_HEIGHT_IN,
        "pickup_date": pickup_date,
    }
    try:
        status, _, body = request_json("POST", f"{WARP_API_BASE}/ltl/quote", payload)
    except ProbeError:
        return None
    if status != 200 or not isinstance(body.get("price_usd"), (int, float)):
        return None
    return {
        "optimized_usd": round(float(body["price_usd"]), 2),
        "mode": "ltl",
        "carrier": (body.get("service") or {}).get("vehicle", "Warp LTL"),
        "source": "warp_ltl_quote",
        "quote_id": body.get("quote_id"),
        "quote_tier": body.get("quote_tier"),
        "captured_at": _utc_now(),
    }


def quote_parcel(shipment: dict, api_key: str) -> dict | None:
    """Quote one parcel shipment via EasyPost. Cache entry, or None."""
    weight_oz = round(float(shipment["weight_lb"]) * 16.0, 1)
    payload = {"shipment": {
        "from_address": {
            "street1": "1 Plant Drive", "city": shipment["origin_city"],
            "state": shipment["origin_state"], "zip": shipment["origin_zip"],
            "country": "US"},
        "to_address": {
            "street1": "1 Receiving Dock", "city": shipment["dest_city"],
            "state": shipment["dest_state"], "zip": shipment["dest_zip"],
            "country": "US"},
        "parcel": {
            "length": PARCEL_LEN_IN, "width": PARCEL_WID_IN,
            "height": PARCEL_HEIGHT_IN, "weight": weight_oz},
    }}
    try:
        body = easypost_post("shipments", payload, api_key)
    except ProbeError:
        return None
    priced = [r for r in (body.get("rates") or []) if r.get("rate") not in (None, "")]
    if not priced:
        return None
    best = min(priced, key=lambda r: float(r["rate"]))
    return {
        "optimized_usd": round(float(best["rate"]), 2),
        "mode": "parcel",
        "carrier": f"{best.get('carrier', '?')} {best.get('service', '')}".strip(),
        "source": "easypost",
        "captured_at": _utc_now(),
    }


def sample_shipments(rows: list[dict], limit: int, rng: random.Random):
    """Stratified sample of parcel and non-hot-shot LTL loads.

    Hot-shots are not quoted here: a hot-shot's optimized rate is a
    dedicated-expedite benchmark, not a standard carrier quote, so
    rate_engine.py prices those on the model.
    """
    parcel = [r for r in rows if r["mode"] == "parcel"]
    ltl = [r for r in rows
           if r["mode"] == "ltl" and r["archetype"] != "expedited_hotshot"]
    total = len(parcel) + len(ltl)
    if total == 0:
        return [], []
    n_parcel = min(len(parcel), round(limit * len(parcel) / total))
    n_ltl = min(len(ltl), max(0, limit - n_parcel))
    return rng.sample(parcel, n_parcel), rng.sample(ltl, n_ltl)


# === Orchestration =======================================================

def seed(limit: int = DEFAULT_SAMPLE, sample_seed: int = 20260522,
         data_dir: Path = DATA_DIR, shipments_csv: Path | None = None) -> dict:
    """Run the full seed: gate, benchmarks, per-shipment quotes, write files."""
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    shipments_csv = Path(shipments_csv) if shipments_csv else data_dir / "shipments.csv"

    print("seed_rate_cache - building ltl_benchmarks.json + rate_cache.json")
    print("=" * 70)

    # --- Phase 0: gate ---------------------------------------------------
    print("\n[gate] Warp reachability")
    version = check_version()
    ltl = check_ltl_quote()
    print(f"  GET  /version    {'ok  ' if version.passed else 'FAIL'} {version.summary}")
    print(f"  POST /ltl/quote  {'ok  ' if ltl.passed else 'FAIL'} {ltl.summary}")
    ltl_live = ltl.passed
    if not ltl_live:
        print("  -> Warp LTL pricing unavailable; LTL quotes will be skipped.")

    # --- Phase 1: published benchmarks ----------------------------------
    print("\n[benchmarks] Warp /tools (no-auth)")
    benchmarks = pull_benchmarks()
    bench_path = data_dir / "ltl_benchmarks.json"
    bench_path.write_text(json.dumps(benchmarks, indent=2), encoding="utf-8")
    n_bench = len(benchmarks["rate_per_mile"]) + len(benchmarks["fuel_surcharge"])
    print(f"  wrote {bench_path.name} ({n_bench} benchmark records)")

    # --- Phase 2: per-shipment quotes -----------------------------------
    print("\n[quotes] per-shipment optimized rates")
    cache: dict[str, dict] = {}
    api_key = os.environ.get("EASYPOST_API_KEY", "").strip()
    ltl_done = ltl_fail = parcel_done = 0

    try:
        with open(shipments_csv, encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
    except FileNotFoundError:
        rows = []
        print(f"  -- {shipments_csv} not found; skipping per-shipment quotes")

    if rows:
        rng = random.Random(sample_seed)
        parcel_sample, ltl_sample = sample_shipments(rows, limit, rng)
        pickup_date = next_business_day(3).isoformat()

        if ltl_live:
            for ship in ltl_sample:
                entry = quote_ltl(ship, pickup_date)
                if entry:
                    cache[ship["shipment_id"]] = entry
                    ltl_done += 1
                else:
                    ltl_fail += 1
            print(f"  LTL    {ltl_done} quoted, {ltl_fail} failed "
                  f"(of {len(ltl_sample)} sampled)")
        else:
            print(f"  LTL    skipped ({len(ltl_sample)} sampled, Warp pricing down)")

        if api_key:
            for ship in parcel_sample:
                entry = quote_parcel(ship, api_key)
                if entry:
                    cache[ship["shipment_id"]] = entry
                    parcel_done += 1
            print(f"  parcel {parcel_done} quoted (of {len(parcel_sample)} sampled)")
        else:
            print(f"  parcel skipped ({len(parcel_sample)} sampled, "
                  "EASYPOST_API_KEY not set)")

    cache_path = data_dir / "rate_cache.json"
    cache_path.write_text(json.dumps(cache, indent=2), encoding="utf-8")
    print(f"  wrote {cache_path.name} ({len(cache)} cached quotes)")

    # --- Summary --------------------------------------------------------
    print("\n" + "=" * 70)
    print(f"Done. ltl_benchmarks.json: {n_bench} records.  "
          f"rate_cache.json: {len(cache)} quotes.")
    if not cache:
        print("rate_cache.json is empty - rate_engine.py prices on the transparent")
        print("model. Re-run when Warp LTL pricing is back and/or EASYPOST_API_KEY")
        print("is set, to capture real per-shipment quotes.")
    return {
        "benchmark_records": n_bench,
        "cached_quotes": len(cache),
        "ltl_quoted": ltl_done,
        "ltl_failed": ltl_fail,
        "parcel_quoted": parcel_done,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Seed the rate cache from the real freight APIs.")
    parser.add_argument("--limit", type=int, default=DEFAULT_SAMPLE,
                        help=f"max shipments to quote (default {DEFAULT_SAMPLE})")
    parser.add_argument("--sample-seed", type=int, default=20260522,
                        help="seed for reproducible shipment sampling")
    args = parser.parse_args(argv)
    seed(limit=args.limit, sample_seed=args.sample_seed)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
