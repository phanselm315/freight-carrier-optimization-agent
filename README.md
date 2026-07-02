# Freight Spend Diagnostic

**Freight is one of the last unoptimized cost lines in the mid-market — this
demo surfaces the EBITDA inside it for a single portfolio company, then
proves the play scales across a fund.**

Point the tool at a manufacturer's twelve-month shipment history. It
re-prices every shipment against managed-carrier benchmarks, isolates the
savings lever by lever, and turns the result into a board-ready EBITDA
bridge — for one portfolio company, then across the fund. A single LLM step
generates the carrier-negotiation talking points; everything else is
deterministic arithmetic.

> Built as a portfolio-company value-creation demo. All data in this repo
> is synthetic; the figures are illustrative.

---

## Why this exists

Freight is one of the largest cost lines a mid-market manufacturer never
actively manages. It sits buried inside COGS, gets booked transaction by
transaction by whoever is closest to the dock, and is almost never
benchmarked against the market. In a private-equity portfolio that makes it a
recurring, predictable opportunity: every portfolio company ships, and almost
none of them ship optimally.

Today that work is bought from freight brokers and procurement consultants —
often on a contingency fee against "savings found," or as a five-to-six-figure
audit that produces a point-in-time spreadsheet. The diagnostic itself,
though, is now automatable. Re-pricing a shipment history against live carrier
rates is arithmetic, and arithmetic scales.

| | Freight broker / procurement audit | This diagnostic |
|---|---|---|
| Cost | Five-to-six figures, or a contingency fee on "savings found" | API usage — single-digit dollars per run |
| Time to first output | 6–12 weeks of data gathering and analysis | Seconds, once shipment data is cleanly extracted |
| Cadence | One-off, point-in-time | Re-run on every shipment-data refresh |
| Output | Savings deck + carrier recommendations | EBITDA bridge + sensitivity + negotiation scorecard |
| Portfolio coverage | One company per engagement | Same diagnostic across every portfolio company |

The honest qualifier: data consolidation — pulling shipment history out of
three to five disconnected systems — is the real first step of any
engagement, and is where most of the time and value sits. This tool
automates the analysis on top, not the data plumbing underneath.

The unlock isn't the single-company saving. It's that the same diagnostic
runs against every portfolio company — turning a one-off cost cut into a
repeatable, fund-level value-creation lever.

---

## The scenario: MidCon Plastics

> MidCon Plastics is a ~$180M-revenue custom injection molder headquartered
> outside Chicago, running four plants that supply plastic components to
> appliance, HVAC, and consumer-goods OEMs. Founded as a family business in
> the 1980s, it was acquired eighteen months ago by Hadrian Capital Partners,
> Fund III as the platform for a planned plastics roll-up, underwritten on an
> operational-improvement thesis with double-digit EBITDA growth. Today MidCon
> is tracking behind the underwriting model — pricing is locked by multi-year
> OEM supply contracts, and headcount reductions are both politically and
> operationally off the table. That leaves freight: roughly $9M a year —
> small-parts replenishment to OEM lines, palletized shipments to
> distributors, and a growing tail of expedited hot-shots covering service
> slips — all booked plant-by-plant by individual operations managers, with no
> carrier strategy, no rate benchmarking, and no owner. With Hadrian's next
> value-creation review on the calendar, freight is the single largest
> controllable cost line that no one has actually examined — which is exactly
> where this agent starts.

---

## What the agent does

**Part 1 — The single-portco diagnostic.** Point the tool at MidCon's
twelve-month shipment history. It re-prices every shipment against a
managed-carrier benchmark and compares to what MidCon's unmanaged,
plant-by-plant booking actually paid. Savings are decomposed lever by lever:
carrier rate & mix, expedited-freight reduction, shipment consolidation,
mode optimization, and invoice-audit / accessorial recovery. The result
rolls into a board-ready EBITDA bridge with downside / base / upside
flow-through, a sensitivity table, a one-time implementation cost netted
into year-1, implementation-risk notes, and a one-page negotiation
scorecard — a carrier-by-carrier cheat sheet, not a prose memo — MidCon's
operators could act on the next day.

**Part 2 — The portfolio rollup.** One company is not a fund. Part 2 re-runs
the diagnostic across four freight-intensive Hadrian Capital Partners
portfolio companies — MidCon Plastics, Meridian Industrial Supply, Talon
Fabricated Metals, and Keystone Building Products — and applies a tiered
carrier-discount model (3% / 6% / 10%) reflecting the incremental
negotiating leverage a portfolio commands beyond what each company can
negotiate standalone. Choosing where the lever applies is part of the
work — the rollup covers the fund's freight-intensive manufacturers and
distributors, not a portfolio company whose freight is its own revenue. The
portfolio savings roll into a fund-level EBITDA and enterprise-value bridge,
each company valued at its entry multiple, net of per-company implementation
cost. The single-portco win becomes a recurring, fund-wide lever.

---

## Architecture

```mermaid
flowchart LR
    G[data_gen.py] --> S[shipments.csv · MidCon]
    FG[fleet_gen.py] --> FS[shipments_*.csv<br/>Meridian · Talon · Keystone]
    SEED[seed_rate_cache.py] -->|one-time, real APIs| RC[rate_cache.json<br/>ltl_benchmarks.json]
    S --> RE[rate_engine.py<br/>mock / live / fallback]
    FS --> RE
    RC --> RE
    RE --> AN[analytics.py<br/>Part 1 — savings by lever<br/>EBITDA bridge · sensitivity]
    AN --> PF[portfolio.py<br/>Part 2 — Fund III rollup<br/>tiered discount · fund bridge]
    AN --> PB[playbook.py<br/>negotiation scorecard<br/>model-written]
    AN --> VZ[viz.py · Plotly]
    PF --> VZ
    PB --> VZ
    AN --> APP[app.py · Streamlit]
    AN --> NB[notebook.ipynb]
    VZ --> APP
    VZ --> NB
```

This tool automates the analytical workflow a freight consultant runs by
hand. The analytics — rate lookups, savings math, the EBITDA bridge, and
the portfolio rollup — are fully deterministic: every figure traces to a
carrier-rate lookup and explicit arithmetic, and no model ever sits between
an input and a number, so the output is auditable line by line. A language
model is used at one step only — turning the deterministic analysis into
the negotiation scorecard's talking points — and that layer is
provider-agnostic: Claude by default, swappable for any model. Its output
is cached alongside the carrier rates, so mock mode runs fully offline and
reproducibly. The Streamlit app and the Jupyter notebook share the same
`src/` modules, so the interactive demo and the deep-dive walkthrough can
never drift apart.

---

## Methodology & assumptions

This section earns the trust of a finance reader: every assumption the agent
makes is stated here, and every one is exposed as a named, tunable parameter
in the code.

**Data.** The agent's input is `shipments.csv` — an ordinary "all
shipments" export of the kind any transportation or ERP system produces:
Oracle Transportation Management (the former G-Log), SAP, Blue Yonder, or
a parcel tool like FedEx Ship Manager. A company this size rarely keeps
that data in one place — it is usually spread across three to five
disconnected systems, so consolidating it into a single file is the real
first step of any engagement, and that fragmentation is itself a symptom
of the decentralized booking the demo sets out to fix. All 13,163
shipments here are synthetic — generated by a seeded script, modeled for
realism against industry norms, not drawn from or calibrated to a real
company. MidCon's $180M revenue and $9M freight spend are scenario
premises, not derived figures.

**Rates.** The rate engine supports cached real carrier quotes — parcel via
EasyPost and LTL via Warp Freight — captured once at a fixed "as-of" date
and committed alongside the data. In the shipped demo `rate_cache.json` is
empty and every shipment is priced on a transparent fallback model: a
managed-carrier rate construction with no model sitting between an input and
a number. Run `python scripts/seed_rate_cache.py` with the appropriate keys
to repopulate the cache against the live services. The `cache_status`
string in `rate_engine.py` always reports which path was used on a given
run, so the reader always knows real from modeled.

**Baseline.** MidCon's status-quo cost is modeled as the benchmark rate plus
an archetype-level inefficiency premium with per-shipment noise representing
decentralized, unmanaged, plant-by-plant booking. The noise is wide enough
that a realistic minority of shipments price below benchmark — not every
shipment is overpriced, the way a real freight book is not uniformly above
market. Savings are the gap between that modeled status-quo booking and the
managed-carrier benchmark. This premium is the single largest assumption in
the model and is exposed as a tunable parameter.

**Savings levers.** Gross savings are decomposed into five named levers —
carrier rate & mix, expedited-freight reduction, shipment consolidation,
mode optimization, and invoice-audit / accessorial recovery — never a
single black-box percentage. Each lever's modeled gross opportunity is cut
by its own realization rate (carrier-rate 85%, expedite 50%, consolidation
65%, mode 55%, audit 75%) to reflect how much actually lands in the field.
The Part 2 tiered portfolio-leverage discount (3% / 6% / 10%) reflects the
incremental discount a portfolio commands beyond a competent standalone bid;
the range is consistent with what procurement-optimization practitioners
report for pooled freight programmes. One-time implementation cost — TMS or
process tooling, program management, the booking-role change at the
plants — is netted into the year-1 EBITDA bridge and deducted from EV
created. Savings assume transit time and on-time performance are held
constant or better.

**EBITDA & value.** Freight savings flow to EBITDA at 70% / 80% / 90%
(downside / base / upside) to account for leakage and trade-offs. They are
treated as recurring, above-the-line opex reduction. Enterprise value
created equals the run-rate EBITDA lift times the entry multiple, minus the
one-time implementation cost as a value deduction — no multiple expansion;
value creation is purely operational. Year-1 EBITDA lift is the run-rate
lift net of implementation cost in the first year. MidCon is modeled at
roughly an 11% EBITDA margin (~$20M EBITDA) and an 8.5x entry multiple,
consistent with the Hadrian Capital Partners portfolio. All figures are
pre-tax.

**Reproducibility & scope.** Mock mode is the default — a seeded generator and
cached rates produce byte-identical results offline, and the real APIs are
touched only by the one-time seed script. Scope is outbound finished-goods
freight (parcel and LTL); inbound raw-material freight and full truckload are
noted as out of scope and roadmap.

---

## Illustrative results

Two synthetic runs — one company, then the fund.

**Part 1 — MidCon Plastics.** The five-lever model on MidCon's
13,163-shipment synthetic year ($8.56M of freight spend), with per-lever
realization rates applied to each modeled gross opportunity and a $300K
one-time implementation cost netted from the EBITDA bridge:

- **$1.80M** of realized annual freight savings — **21.1%** of spend —
  decomposed lever by lever: carrier rate & mix $1.05M, expedited-freight
  reduction $0.36M, shipment consolidation $0.21M, mode optimization $0.01M,
  invoice audit & accessorial recovery $0.16M.
- A base-case EBITDA bridge (80% flow-through): a **$1.44M** run-rate EBITDA
  lift, **$1.14M** year-1 net of the $300K implementation cost, and
  **$12.0M** of enterprise value created at the 8.5x entry multiple, also
  net of impl cost.
- Across downside / base / upside flow-through (70 / 80 / 90%): a
  **$1.26M–$1.62M** run-rate EBITDA lift and **$10.4M–$13.5M** of enterprise
  value, net of implementation cost.

**Part 2 — the Fund III rollup.** The diagnostic re-run across the four
freight-intensive Hadrian Capital Partners, Fund III portfolio companies —
MidCon Plastics, Meridian Industrial Supply, Talon Fabricated Metals and
Keystone Building Products ($258M combined revenue, $13.97M combined
freight):

- **$2.81M** of standalone realized freight savings — **20.1%** of pooled
  freight spend — before any portfolio leverage.
- A tiered portfolio-leverage carrier discount (3 / 6 / 10% for light
  pooling / base / full bloc) on the $11.15M pooled optimized freight base
  adds a further **$0.33M–$1.12M** — incremental buying power the fund
  commands beyond a competent standalone bid.
- At the base case (6% pooling, 80% flow-through): a **$2.79M** run-rate
  fund-level EBITDA lift — **9.2%** of the four companies' $30.45M combined
  entry EBITDA — **$2.27M** year-1 net of $516K combined implementation
  cost, and **$23.15M** of enterprise value created (net), each company
  held at its own entry multiple.
- Standalone optimization alone creates $18.61M of enterprise value; the
  portfolio-leverage layer adds a further **$4.54M**.

All figures are synthetic and illustrative. Reproduce them with
`python src/analytics.py` (Part 1) and `python src/portfolio.py` (Part 2).

---

## Quickstart

```bash
pip install -r requirements.txt

streamlit run app.py                  # interactive app
jupyter notebook notebook.ipynb       # deep-dive walkthrough
```

**Mock mode (default).** With no API keys set, the agent runs end to end
against the cached carrier rates and scorecard committed in `data/`. No keys,
no network, byte-identical results on every run.

**Live mode.** To rebuild the caches against the real services, copy
`.env.example` to `.env`. Add an `EASYPOST_API_KEY` to refresh carrier rates
(Warp Freight's LTL endpoint needs no auth) and a model provider key to
regenerate the negotiation scorecard live, then run
`python scripts/seed_rate_cache.py`. `python scripts/warp_sanity_check.py`
confirms the Warp endpoint is reachable before a full seed.

The Streamlit app is built to deploy as-is to Hugging Face Spaces for the
public demo.

---

## Repo structure

```
freight-carrier-optimization-agent/
├── README.md
├── LESSONS_LEARNED.md
├── requirements.txt
├── .env.example                live-mode keys: EasyPost + model provider (mock needs none)
├── app.py                      Streamlit app
├── notebook.ipynb              deep-dive walkthrough
├── data/
│   ├── shipments.csv           13,163 synthetic MidCon shipments, 12 months
│   ├── shipments_meridian.csv  Meridian Industrial Supply — Part 2 portfolio book
│   ├── shipments_talon.csv     Talon Fabricated Metals — Part 2 portfolio book
│   ├── shipments_keystone.csv  Keystone Building Products — Part 2 portfolio book
│   ├── rate_cache.json         cached parcel + LTL rates — powers reproducible mock mode
│   ├── ltl_benchmarks.json     cached LTL benchmark rates
│   └── playbook_cache.json     cached scorecard text — keeps mock mode model-free
├── src/
│   ├── data_gen.py             seeded synthetic shipment generator (MidCon)
│   ├── fleet_gen.py            Part 2 — synthetic shipment books for the other 3 portcos
│   ├── rate_engine.py          pricing — mock / live / transparent fallback
│   ├── analytics.py            Part 1 — savings by lever, EBITDA bridge, sensitivity
│   ├── portfolio.py            Part 2 — Fund III rollup, tiered discount, fund value bridge
│   ├── playbook.py             negotiation scorecard — provider-agnostic model layer
│   └── viz.py                  Plotly visualizations
└── scripts/
    ├── seed_rate_cache.py      one-time real-API pull that builds the rate cache
    └── warp_sanity_check.py    confirms the Warp LTL endpoint is reachable
```

---

## What this demo signals

This repository is a hiring artifact as much as a tool. Here is what it is
built to show:

- **He finds the lever, not just the savings.** Freight is a ~5% cost line
  most diligence skims past. The demo opens by identifying it as the largest
  *controllable, unmanaged* cost at MidCon — before optimizing anything.
  That's the judgment a value-creation team hires for: knowing where margin
  actually hides.

- **He speaks the language of a value-creation plan.** The output isn't
  "savings." It's an EBITDA bridge with downside / base / upside flow-through,
  a sensitivity table, and enterprise value held at the entry multiple — no
  multiple expansion. It's structured the way a deal team and a board expect
  to receive it.

- **He thinks at the fund level.** Part 2 takes the single-portco play and
  runs it across four Hadrian companies. He isn't optimizing one company's
  freight — he's building a repeatable, portfolio-wide value-creation lever,
  which is how operating partners are measured.

- **He builds, not just models.** This is a working application — a
  modular, reproducible analysis stack, an interactive Streamlit app, a
  walkthrough notebook, and a rate engine that plugs into real carrier APIs
  when keys are present. He can carry a thesis from data to model to
  shipped tool without a team behind him.

- **He doesn't oversell.** Every assumption is explicit and tunable,
  per-lever realization rates are stated, one-time implementation cost is
  netted into the bridge, and implementation risk is stated up front. The
  analysis is built to survive scrutiny from someone who does this for a
  living.

---

## Who built this

Built by **Peter Hanselmann** — a Chicago-based finance and accounting
professional with a private-equity background, including Kirkland & Ellis and
Kinzie Capital Partners. All code, data, and analysis in this repo are his
own.

---

## Get in touch

Two ways to take this further.

**If you build value-creation or operations teams** — this repo is a more
honest writing sample than a resume. It shows how I frame an EBITDA
opportunity, how I think across a portfolio, and that I can ship the tool, not
just the deck. If that's the kind of operator you want on your team, I'd like
to talk.

**If you run a portfolio and want this pointed at real freight data** — the
demo runs fully offline in mock mode, so you can see the logic end to end
before anything touches your numbers. Moving it onto a real company's shipment
file is a column-mapping exercise, not a rebuild. Happy to walk a team through
what that would take.

Reach me on LinkedIn:
[linkedin.com/in/peter-c-hanselmann-cpa](https://www.linkedin.com/in/peter-c-hanselmann-cpa/).

---

## Disclaimer

Every shipment, rate, customer, and figure in this repository is synthetic.
MidCon Plastics and the Hadrian Capital Partners portfolio are fictional. The
savings and EBITDA figures are illustrative and exist to demonstrate the
agent's logic. This tool supports freight-procurement analysis; it is not
legal, tax, or financial advice.

© 2026 Peter Hanselmann. All rights reserved. This repository is public so it
can be read and evaluated; it is not licensed for reuse, redistribution, or
commercial use.
