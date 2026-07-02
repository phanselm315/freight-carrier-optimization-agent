#!/usr/bin/env python3
"""warp_sanity_check.py - Warp Freight API connectivity probe.

Run this BEFORE scripts/seed_rate_cache.py. It confirms that Warp's
public, no-auth LTL surface is reachable and returning well-formed
quotes, so a full rate-cache seed does not fail halfway through.

Two checks, both against endpoints that require no API key:

    1. GET  /version    Is the API up, and what build is live?
    2. POST /ltl/quote  Does the no-auth LTL quote endpoint return a
                        usable rate for a representative MidCon lane?

If the LTL check fails, the probe runs a diagnostic pass - a handful of
no-auth probes (the canonical example payload, a second quote endpoint,
the utility surface) that localize the fault instead of leaving it to
guesswork.

The probe picks a pickup date that is a real business day - freight
carriers cannot schedule weekend or holiday pickups. Quote calls are
free and nothing is booked. Transient 5xx responses and transport
errors are retried. The exit code is 0 when every check passes and 1
when any check fails, so a caller can gate on it. Standard library
only - no `pip install` required.
"""

from __future__ import annotations

import argparse
import json
import textwrap
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import date, timedelta

# --- Configuration -------------------------------------------------------

WARP_API_BASE = "https://www.wearewarp.com/api/v1"
REQUEST_TIMEOUT_S = 20
MAX_RETRIES = 2          # extra attempts after the first, on 5xx / transport faults
RETRY_BACKOFF_S = 1.5

# US federal holidays, 2026-2027. Freight carriers do not schedule
# pickups on these dates; extend this set for later years as needed.
US_HOLIDAYS = frozenset({
    "2026-01-01", "2026-01-19", "2026-02-16", "2026-05-25", "2026-06-19",
    "2026-07-03", "2026-09-07", "2026-10-12", "2026-11-11", "2026-11-26",
    "2026-12-25",
    "2027-01-01", "2027-01-18", "2027-02-15", "2027-05-31", "2027-06-18",
    "2027-07-05", "2027-09-06", "2027-10-11", "2027-11-11", "2027-11-25",
    "2027-12-24",
})

# A representative MidCon Plastics LTL lane: a palletized run from the
# Naperville plant to an OEM customer in Detroit. Used only to exercise
# the endpoint - nothing is booked.
SAMPLE_LTL_SHIPMENT = {
    "origin_zip": "60540",       # Naperville, IL - MidCon plant
    "destination_zip": "48201",  # Detroit, MI - OEM customer
    "pallets": 6,
    "weight_lbs_per_pallet": 800,
    "commodity": "injection-molded plastic components",
    "length_in": 48,
    "width_in": 40,
    "height_in": 48,
    "stackable": False,
}

# QuoteResponse fields the downstream rate engine depends on.
REQUIRED_QUOTE_FIELDS = ("quote_id", "price_usd", "transit_days")


# --- Date helper ---------------------------------------------------------

def next_business_day(min_days_ahead: int = 3, start: date | None = None) -> date:
    """Return a date at least `min_days_ahead` out that is a weekday and
    not a US federal holiday.

    A freight carrier cannot schedule a pickup on a weekend or holiday,
    so no date sent to a carrier API should be one.
    """
    candidate = (start or date.today()) + timedelta(days=min_days_ahead)
    while candidate.weekday() >= 5 or candidate.isoformat() in US_HOLIDAYS:
        candidate += timedelta(days=1)
    return candidate


# --- HTTP helper ---------------------------------------------------------

class ProbeError(Exception):
    """A request could not complete: network, timeout, or non-JSON body."""


def _single_request(method, url, payload=None):
    """Issue exactly one HTTP request; return (status, elapsed_ms, json).

    A 4xx/5xx status is returned rather than raised - the error body is
    itself useful diagnostic output. ProbeError is raised only when the
    request cannot complete at all.
    """
    data = None
    headers = {"Accept": "application/json"}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"

    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    start = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT_S) as resp:
            status, body = resp.status, resp.read()
    except urllib.error.HTTPError as exc:        # server answered 4xx/5xx
        status, body = exc.code, exc.read()
    except urllib.error.URLError as exc:         # DNS, refused, TLS, timeout
        raise ProbeError(f"could not reach {url} - {exc.reason}") from exc
    elapsed_ms = (time.perf_counter() - start) * 1000.0

    try:
        parsed = json.loads(body) if body else {}
    except json.JSONDecodeError as exc:
        raise ProbeError(f"{url} returned non-JSON ({len(body)} bytes)") from exc
    return status, elapsed_ms, parsed


def request_json(method, url, payload=None,
                 retries=MAX_RETRIES, backoff_s=RETRY_BACKOFF_S):
    """Issue an HTTP request, retrying transient failures.

    A 5xx response or a transport error (ProbeError) is retried up to
    `retries` times with a fixed backoff. A 2xx/3xx/4xx response is
    returned immediately. Returns (status, elapsed_ms, parsed_json);
    raises ProbeError only when every attempt fails to complete.
    """
    attempt = 0
    while True:
        try:
            status, ms, parsed = _single_request(method, url, payload)
        except ProbeError:
            if attempt >= retries:
                raise
        else:
            if status < 500 or attempt >= retries:
                return status, ms, parsed
        attempt += 1
        time.sleep(backoff_s)


def _snippet(body, limit=160):
    """A compact one-line view of a response body, for diagnostics."""
    if not body:
        return "(empty body)"
    if isinstance(body, dict):
        if body.get("price_usd") is not None:
            return (f"price_usd={body.get('price_usd')}  "
                    f"quote_id={body.get('quote_id', '?')}  "
                    f"tier={body.get('quote_tier', '?')}")
        for key in ("error", "message", "detail"):
            if body.get(key):
                return f"{key}: {body[key]}"
    text = json.dumps(body)
    return text if len(text) <= limit else text[:limit] + "..."


# --- Checks --------------------------------------------------------------

@dataclass
class CheckResult:
    label: str
    passed: bool
    summary: str
    lines: list[str] = field(default_factory=list)
    body: dict | None = None


def check_version() -> CheckResult:
    """GET /version - confirm the API is up and report the live build."""
    label = "GET /version"
    try:
        status, ms, body = request_json("GET", f"{WARP_API_BASE}/version")
    except ProbeError as exc:
        return CheckResult(label, False, str(exc))

    if status != 200:
        return CheckResult(label, False, f"HTTP {status} (expected 200)", body=body)

    lines = [f"api={body.get('api', '?')}  "
             f"commit={body.get('commit', '?')}  "
             f"built_at={body.get('built_at', '?')}"]
    return CheckResult(label, True, f"HTTP 200, {ms:.0f} ms", lines, body)


def check_ltl_quote() -> CheckResult:
    """POST /ltl/quote - confirm the no-auth LTL quote endpoint works."""
    label = "POST /ltl/quote"
    pickup_date = next_business_day(min_days_ahead=3).isoformat()
    payload = dict(SAMPLE_LTL_SHIPMENT, pickup_date=pickup_date)
    url = f"{WARP_API_BASE}/ltl/quote"

    def with_request(result: CheckResult) -> CheckResult:
        """On failure, attach the exact request payload for debugging."""
        if not result.passed:
            result.lines.append(f"request sent: {json.dumps(payload)}")
        return result

    try:
        status, ms, body = request_json("POST", url, payload)
    except ProbeError as exc:
        return with_request(CheckResult(label, False, str(exc)))

    if status != 200:
        reason = body.get("error") or body.get("message") or "no error message in body"
        return with_request(CheckResult(
            label, False, f"HTTP {status} (expected 200) - {reason}", body=body))

    missing = [f for f in REQUIRED_QUOTE_FIELDS if body.get(f) in (None, "")]
    if missing:
        return with_request(CheckResult(
            label, False, f"HTTP 200 but response is missing: {', '.join(missing)}",
            body=body))

    price = body.get("price_usd")
    if not isinstance(price, (int, float)) or price <= 0:
        return with_request(CheckResult(
            label, False,
            f"HTTP 200 but price_usd is not a positive number: {price!r}",
            body=body))

    total_lbs = payload["pallets"] * payload["weight_lbs_per_pallet"]
    tier = body.get("quote_tier", "?")
    lines = [
        f"lane {payload['origin_zip']} -> {payload['destination_zip']}, "
        f"{payload['pallets']} pallets / {total_lbs:,} lbs, pickup {pickup_date}",
        f"quote_id={body['quote_id']}  price=${price:,.2f}  "
        f"transit={body.get('transit_days', '?')} days  tier={tier}",
    ]
    if tier == "indicative" and body.get("missing_for_ship"):
        lines.append("indicative quote - missing for a firm rate: "
                      f"{', '.join(body['missing_for_ship'])}")
    return CheckResult(label, True, f"HTTP 200, {ms:.0f} ms", lines, body)


# --- Diagnostics ---------------------------------------------------------

def run_diagnostics() -> None:
    """Localize an /ltl/quote failure with a handful of no-auth probes.

    Runs only when the main LTL check fails. Each probe is single-shot
    (no retry) so the raw status is visible, and none of this changes
    the exit code - the gate has already failed. The point is to answer
    one question: is the MidCon payload wrong, or is the endpoint?
    """
    pickup = next_business_day(3).isoformat()
    probes = (
        ("POST /ltl/quote      canonical example payload", "POST", "/ltl/quote",
         {"origin_zip": "90012", "destination_zip": "94105", "pallets": 6,
          "weight_lbs_per_pallet": 800, "commodity": "auto parts",
          "length_in": 48, "width_in": 40, "height_in": 48,
          "pickup_date": pickup}),
        ("POST /ltl/quote      required fields only, no dims", "POST",
         "/ltl/quote",
         {"origin_zip": "90012", "destination_zip": "94105", "pallets": 6,
          "weight_lbs_per_pallet": 800, "commodity": "auto parts",
          "pickup_date": pickup}),
        ("POST /ftl/quote      a different no-auth quote endpoint", "POST",
         "/ftl/quote",
         {"origin_zip": "90012", "destination_zip": "94105",
          "pickup_date": pickup}),
        ("GET  /tools/density  no-auth utility surface", "GET",
         "/tools/density?length=48&width=40&height=48&weight=4800", None),
        ("POST /freight/quote  marketing-page endpoint, camelCase", "POST",
         "/freight/quote",
         {"pickupZip": "90012", "deliveryZip": "94105", "pickupDate": pickup,
          "pallets": 6, "weightPerPallet": 800}),
    )

    print("-" * 64)
    print("Diagnostics - localizing the /ltl/quote failure")
    print("no-auth probes, single-shot; does not change the result above\n")
    for label, method, path, payload in probes:
        try:
            status, ms, body = request_json(
                method, f"{WARP_API_BASE}{path}", payload, retries=0)
            mark = "ok " if status == 200 else "   "
            print(f"  [{mark}] HTTP {status}  {label}  ({ms:.0f} ms)")
            print(f"         {_snippet(body)}")
        except ProbeError as exc:
            print(f"  [   ] ERR   {label}")
            print(f"         {exc}")
        print()
    print("How to read it: if the canonical example passes, the MidCon")
    print("payload carries a bad value. If every /ltl/quote variant 500s")
    print("but /ftl/quote or /tools answer, the LTL endpoint is the fault.")


# --- Runner --------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Probe the Warp Freight API before seeding the rate cache.")
    parser.add_argument("-v", "--verbose", action="store_true",
                        help="print the full JSON response for each check")
    args = parser.parse_args(argv)

    print("Warp Freight API - sanity check")
    print("=" * 64)
    print(f"Base URL: {WARP_API_BASE}\n")

    checks = (check_version, check_ltl_quote)
    results: list[CheckResult] = []
    for index, check in enumerate(checks, start=1):
        result = check()
        results.append(result)
        marker = "PASS" if result.passed else "FAIL"
        print(f"[{index}/{len(checks)}] {result.label:<18} {marker}  {result.summary}")
        for line in result.lines:
            print(f"          {line}")
        if args.verbose and result.body is not None:
            print(textwrap.indent(json.dumps(result.body, indent=2), " " * 10))
        print()

    # When the LTL endpoint fails, localize the fault before reporting.
    if not results[-1].passed:
        run_diagnostics()
        print()

    passed = sum(r.passed for r in results)
    total = len(results)
    if passed == total:
        print(f"Result: {passed}/{total} passed - Warp's no-auth LTL endpoint "
              "is live. Safe to seed.")
        return 0
    print(f"Result: {passed}/{total} passed - resolve the failures above "
          "before seeding.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
