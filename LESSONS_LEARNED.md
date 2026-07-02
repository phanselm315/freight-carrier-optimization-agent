# Lessons Learned

A running log of the decisions and course-corrections behind this demo,
updated as the build proceeds. It is kept in the repo on purpose — how a
problem was diagnosed is often more instructive than the finished code.

## 1. README-first, build-second

The project began with a structured intake that locked the demo's
narrative before any code existed: the one-sentence anchor, the
portfolio-company backstory, the methodology and its explicit
assumptions, and what the demo is meant to signal to a reader. A
positioning decision made in prose is deliberate; the same decision left
implicit in code is an accident waiting to be found later. Locking the
README first gave every module a fixed target.

## 2. The marketing page is not the contract — the OpenAPI spec is

Warp's freight-API marketing page described an LTL quote endpoint at
`/api/v1/freight/quote` and a public rate endpoint at `/api/ltl-rates`.
Warp's authoritative OpenAPI specification — published at
`/.well-known/openapi.json` — lists neither: the real LTL quote endpoint
is `POST /api/v1/ltl/quote`. Marketing copy drifts ahead of, or behind,
the running service. The machine-readable spec is the contract, and it
is what this project built against.

## 3. Confirm the auth model — don't assume it

The demo was scoped on the premise that Warp exposes a genuinely no-auth
public LTL endpoint. Rather than trust the premise, it was checked
against the spec directly: `/ltl/quote`, the `/tools/*` utilities, and
`/version` carry no security requirement, while every booking endpoint
requires a `wak_live_*` Bearer token. The premise held — but it was
verified, not assumed, and `warp_sanity_check.py` exists to make that
verification repeatable.

## 4. Probe before you seed

`warp_sanity_check.py` exists so a full rate-cache seed never fails
halfway through. It confirms the API is reachable and returning
well-formed quotes, and it exits non-zero on any failure so the seed
step can refuse to run against a broken endpoint. It depends on nothing
outside the Python standard library — a connectivity probe should be
runnable before project dependencies are installed, not after.

## 5. A plausible diagnosis is not a confirmed fix

The first live run of the probe returned `HTTP 500` with an empty body.
A `500` is the server's failure and a `400` is the caller's, so a
schema-valid request that draws a `500` points at the server — useful,
but it does not say *why*. The first hypothesis: the probe had set its
pickup date to "today + 3 days," which on the run date landed on
**May 25, 2026 — Memorial Day**, a federal holiday no carrier schedules
pickups on.

The fix — a `next_business_day()` helper that skips weekends and US
federal holidays — was correct hygiene and shipped. But the next run,
with a valid Tuesday pickup date, *still* returned `500`. The holiday
was a real bug to fix; it was not this bug.

The lesson is the discipline, not the date. A plausible hypothesis is
not a confirmed one until the fix is re-tested against the live system,
and guessing a third time is worse than instrumenting. So the probe
gained a diagnostic mode: on an `/ltl/quote` failure it now exercises
the canonical example payload, a second no-auth quote endpoint, and the
utility surface in one run — localizing the fault instead of feeding
another round of guesses.

The diagnostic pass settled it. Warp's own documented example payload
returned the same `500`; an LTL request missing dimensions came back as
a clean `400` with a precise message; `/ftl/quote` `500`ed after the
same ten-second hang; and `/version` and the `/tools` calculators
answered in under a second. The pattern is unambiguous — every endpoint
that prices freight against Warp's live network was timing out, every
endpoint that does not was healthy. The fault was never the MidCon
payload or the `/ltl/quote` contract; it was Warp's upstream pricing
service. `warp_sanity_check.py` did exactly the job it exists for: it
caught a live outage before a seed run could bake the failure into the
cache. The demo absorbs this by design — mock mode runs off cached
rates, and the seed script retries before falling back to a transparent
rate model, so a carrier outage degrades the data, never the demo.

The first full seed run, a day on, added a final wrinkle. The same
`/ltl/quote` request now failed as `HTTP 502 — Upstream quote error
(404)`, not the original bare `500`. The changed code is itself a
clue: a `502` is a gateway reporting that *its* upstream failed, and
the `404` it surfaced is that upstream's own answer. Warp's API
gateway is healthy and honest about the problem; the pricing service
behind it is still missing. The seed did exactly what it was built
to do — the no-auth `/tools` benchmark phase succeeded and captured
genuine Warp rate data into `ltl_benchmarks.json`, the per-shipment
LTL phase skipped cleanly, and the demo kept running on the
transparent model. A multi-day outage whose error code shifts
underneath you is ordinary weather when building on someone else's
API. The discipline holds: instrument for the failure, not the
status code it happens to wear.

## 6. Run the deliverable past adversaries before the audience does

After a first version of the demo was shipped, three independent expert
reviews — an AI-for-finance educator, a PE deal/model specialist, and a
senior A&M PEPI partner — were run on it in parallel. They converged on
the same handful of issues without coordinating: the carrier-rate lever
was structurally circular (the savings were the inefficiency premium
the data generator had injected, recovered as a "finding"); 100% of
shipments overpaid, which a real freight book never does; the headline
savings were too high relative to field reality (22.6% net / ~34%
gross); the pooled-discount tiers were asserted without sourcing; the
"real EasyPost / Warp quotes" framing in the README contradicted a
shipped `rate_cache.json` of `{}`; and a flat 33% realization haircut
sitting alongside a separate 70/80/90% flow-through left an unexplained
double discount. Reading the same artifact from three different
operating lenses caught problems no single review would have found.

## 7. Three knobs together produced the recalibration

Three changes addressed the substance of the reviewers' converging
complaints. Inefficiency premiums dropped about a third (MidCon's
archetype premiums went from 13/18/9% to 9/13/6%) and cost noise
widened from ±8% to ±16%, so a realistic minority of shipments now
price below benchmark — 81% overpriced, not 100%. The flat 33%
realization haircut was replaced with per-lever realization rates
(carrier-rate 85%, expedite 50%, consolidation 65%, mode 55%, audit
75%), which lets the bridge accept that contract renegotiation lands
durably while expedite cuts slip in practice. And a fifth lever —
invoice-audit / accessorial-recovery at 3% of optimized spend — was
added; its conspicuous absence was the loudest single tell that the
author hadn't run a real freight diagnostic. None of these required
restructuring the analysis; each is a constant or function with a
docstring explaining what it represents.

## 8. The reviewers also fixed framing, not just math

Beyond the calibration, the reviews surfaced four credibility issues
that had nothing to do with arithmetic and everything to do with
presentation: calling a deterministic analytics pipeline an "AI agent"
is the cheapest oversell to spot and the most expensive to leave; the
"under a minute vs. 6–12 weeks" comparison table compared a synthetic
demo run to a real engagement that includes data consolidation the
tool doesn't do; "production-grade logic" reads as marketing on a
single-author prototype; and implementation cost was named as a risk
but never actually netted into the bridge. The product is now
"Freight Spend Diagnostic," the table is rewritten honestly, the
oversells are gone, and $300K of one-time TMS / program-management
cost is deducted from year-1 EBITDA and EV created. Calibrated
framing protects the work the math does.

## 9. The pooled-discount tier was the one part of Part 2 that needed
real sourcing

The Part 2 portfolio rollup added a pooled-carrier-discount layer on
top of each company's standalone result. The first version applied
8 / 15 / 22% tiers with the phrase "benchmarked to published
portfolio-GPO ranges" and no actual citation; the A&M reviewer flagged
this as not surviving thirty seconds with a real carrier rep, since
$15M of combined freight across four heterogeneous companies isn't
GPO-scale leverage. Field reality is 3–8% incremental on a competently
managed standalone bid, only after lane harmonization. The tiers are
now 3 / 6 / 10% and the methodology note cites the
procurement-optimization practitioners who report that range. A
discount layer the model declares is fund-thesis-defining must, at
minimum, point to where the number came from.
