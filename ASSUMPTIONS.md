# Assumptions

Every modeling input the diagnostic uses, on a single page. The rule the
project holds itself to: if a number could plausibly be different and would
change the answer, it is an assumption — it lives as a named module-level
constant, carries a short comment at the point of definition, and appears in
this catalog.

Three columns of context for each assumption: what range it could plausibly
take, what the value is grounded in (field experience, cited literature,
calibration target, judgment call), and which file and lever it shows up
in. Status-quo cost calibration items also appear in `IMPLEMENTATION_RISKS`
in `analytics.py` — the named ways they could fail to hold in the field.

---

## 1. Scenario premises (`analytics.py`, `portfolio.py`)

These are the entity-level inputs the diagnostic accepts as given. They
are the fund's underwriting figures and the freight-spend premise — not
derived from the model.

| Name | Value | Unit | Range / sensitivity | Source / basis | Where used |
|---|---|---|---|---|---|
| `REVENUE_USD` | 180,000,000 | USD | — | Scenario premise, ties to Fund III canon | `analytics.py` |
| `EBITDA_MARGIN` | 0.11 | fraction | 9–13% typical mid-market molder | Field range; ties to Hadrian Fund III portfolio | `analytics.py` |
| `CURRENT_EBITDA_USD` | ~$19.8M | USD | derived | `REVENUE_USD × EBITDA_MARGIN` | `analytics.py` |
| `ENTRY_MULTIPLE` | 8.5 | x EBITDA | 7–10x for sub-platform deals | Fund III canon (sponsor's own multiple) | `analytics.py` |
| `PORTCOS` revenue / EBITDA / multiple / invested capital | per-portco | various | — | `Hadrian_Capital_FundIII_Portfolio.pdf` (sibling project's canonical fund) | `portfolio.py` |
| `TARGET_ANNUAL_SPEND` (MidCon) | 9,000,000 | USD | — | Scenario premise; the locked $9M freight book | `data_gen.py` |
| `target_annual_spend` (fleet) | per-portco | USD | 6–9% of revenue | Industry-typical freight intensity by sector | `fleet_gen.py` (per `CompanyProfile`) |

## 2. Cost model — the transparent freight rate construction (`data_gen.py`)

Parcel and LTL pricing live in this module as a single, transparent
arithmetic model. They are also what `rate_engine.py` falls back to when
`rate_cache.json` is empty, and they generate the `cost_paid_usd` field on
every shipment (multiplied by an inefficiency premium and noise — items §3).

| Name | Value | Unit | Range / sensitivity | Source / basis | Where used |
|---|---|---|---|---|---|
| `PARCEL_BASE_USD` | 9.00 | USD | 7–12 typical | UPS/FedEx Ground published rate-card construction | `data_gen.parcel_cost` |
| `PARCEL_PER_LB` | 0.58 | USD/lb | 0.40–0.75 | Same source | `data_gen.parcel_cost` |
| `PARCEL_PER_MILE` | 0.012 | USD/mi | small distance kicker | Calibration to delivered cost benchmarks | `data_gen.parcel_cost` |
| `LTL_CWT_RATE` | 15.00 | USD/cwt | 12–18 | Spot LTL CWT typical band | `data_gen.ltl_cost` |
| `LTL_DIST_BASE` | 0.55 | fraction | distance-curve floor | Calibration | `data_gen.ltl_cost` |
| `LTL_DIST_SLOPE` | 0.00170 | per mile | distance-curve slope | Calibration | `data_gen.ltl_cost` |
| `LTL_MIN_CHARGE_USD` | 95.0 | USD | 75–125 typical | Carrier minimums | `data_gen.ltl_cost` |
| `LTL_FUEL_SURCHARGE` | 0.27 | fraction | 18–35% with diesel | DOE-indexed fuel surcharge | `data_gen.ltl_cost` |
| `CLASS_FACTOR` | dict | fraction | 0.88–1.27 by class | NMFC class-rating standard | `data_gen.ltl_cost` |
| `ACCESSORIAL_FEE_USD` | $48 / $40 | USD | per accessorial | Carrier-published rates | `data_gen.ltl_cost` |
| `EXPEDITE_SURCHARGE_LO/HI` | 1.40 / 1.70 | multiplier | 1.3–2.0 | Routine expedited service uplift band | `data_gen.make_shipment` |
| `HOTSHOT_DISPATCH_FEE_USD` | 275 | USD | 200–400 | Dedicated-truck booking fee typical | `data_gen.hotshot_cost` |
| `HOTSHOT_PER_MILE_LO/HI` | 4.35 / 6.15 | USD/mi | 3.5–7.0 | Dedicated-truck per-mile band | `data_gen.hotshot_cost` |
| `HOTSHOT_URGENCY_MAX` | 1.35 | multiplier | 1.0–1.5 | Urgency premium ceiling | `data_gen.hotshot_cost` |

## 3. Inefficiency premium and per-shipment noise (`data_gen.py`, `fleet_gen.py`)

The single largest assumption in the model. `cost_paid_usd = base × (1 +
premium) × noise` — `rate_engine.py` recovers `base`, and the gap is the
carrier-rate lever. Calibrated so a realistic minority of shipments price
below benchmark (current: ~19% below, ~81% above).

| Name | Value | Unit | Range / sensitivity | Source / basis | Where used |
|---|---|---|---|---|---|
| `INEFFICIENCY_PREMIUM` (MidCon, small_parts) | 0.09 | fraction | 0.05–0.13 | Calibration to a managed-vs-unmanaged shipper gap | `data_gen.make_shipment` |
| `INEFFICIENCY_PREMIUM` (MidCon, pallet) | 0.13 | fraction | 0.08–0.18 | Calibration | `data_gen.make_shipment` |
| `INEFFICIENCY_PREMIUM` (MidCon, hotshot) | 0.06 | fraction | 0.04–0.09 | Calibration; hot-shots are already spot-priced | `data_gen.make_shipment` |
| `inefficiency_premium` (Meridian/Talon/Keystone) | 0.05–0.14 per archetype | fraction | per-company | Calibration; varies by sector freight discipline | `fleet_gen.py` per `CompanyProfile` |
| `COST_NOISE_LO / COST_NOISE_HI` | 0.84 / 1.16 | multiplier | ±10–20% typical | Per-shipment variance; wide enough that minority price below benchmark | `data_gen.make_shipment` and `fleet_gen.make_shipment` |

**Implementation risk:** documented as "Status-quo baseline is modeled,"
severity High, in `IMPLEMENTATION_RISKS[0]`.

## 4. Shipment-archetype mix and weights (`data_gen.py`, `fleet_gen.py`)

Per-shipment modeling choices that shape which lever's slice a shipment ends
up in. These were lifted from inline literals to named constants so the
reader can scan them at the top of the file.

| Name | Value | Unit | Range / sensitivity | Source / basis | Where used |
|---|---|---|---|---|---|
| `SEED` | 20260522 | int | any | Reproducibility seed | `data_gen.generate` |
| `TARGET_YEAR_SHIPMENTS` | 13,000 | count | ±20% drift acceptable | Scenario target | `data_gen.generate` |
| `DATA_START` / `MONTHS` | May 2025 / 12 | date / int | trailing 12 months | Scenario window | `data_gen.generate` |
| `SEASONAL_MULTIPLIER` | dict, ~0.85–1.16 by month | fraction | averages to ~1.0 | Appliance / HVAC outbound demand pattern | `data_gen.generate` |
| `HOTSHOT_SHARE_START / END` | 0.055 / 0.115 | fraction | the "growing tail" narrative | Scenario premise — escalating service slip | `data_gen.generate` |
| `SMALL_PARTS_RATIO` | 0.675 | fraction | of non-hot-shot volume | Industry-typical mid-market molder mix | `data_gen.generate` |
| `APPOINTMENT_PROB` | 0.14 | fraction | 0.10–0.20 | LTL accessorial frequency typical | `data_gen.roll_accessorials` (affects audit lever base) |
| `LIFTGATE_PROB` | 0.07 | fraction | 0.04–0.12 | Same | `data_gen.roll_accessorials` |
| `SMALL_PARTS_PARCEL_PROB` | 0.75 | fraction | 0.60–0.85 | Share of small-parts that ship parcel rather than 1-pallet LTL | `data_gen.make_shipment` (affects mode lever slice) |
| `SMALL_PARTS_EXPEDITE_PROB` | 0.04 | fraction | 0.02–0.06 | Routine-expedite share | `data_gen.make_shipment` (affects expedite lever slice) |
| `PALLET_EXPEDITE_PROB` | 0.02 | fraction | 0.01–0.04 | Routine-expedite share | `data_gen.make_shipment` (affects expedite lever slice) |
| `HOTSHOT_OEM_CUSTOMER_PROB` | 0.80 | fraction | 0.70–0.90 | Hot-shots usually cover OEM line going down | `data_gen.make_shipment` |
| `PARCEL_WEIGHT_LB` | (2, 75, 10) | triangular(low, high, mode) | molded plastics parcel range | Industry-typical | `data_gen.make_shipment` |
| `SMALL_LTL_WEIGHT_LB` | (180, 680, 320) | triangular | single-pallet LTL band | Industry-typical | `data_gen.make_shipment` |
| `PALLET_LB_PER_PALLET` | (300, 1150, 620) | triangular | per-pallet weight band | Calibration | `data_gen.make_shipment` |
| `HOTSHOT_LB_PER_PALLET` | (220, 1050, 520) | triangular | per-pallet hot-shot band | Calibration | `data_gen.make_shipment` |
| `PALLET_COUNT_CHOICES / WEIGHTS` | 2–14 pallets, weighted | dist | center 3–5 pallets | Industry-typical pallet-distribution shape | `data_gen.make_shipment` |
| `HOTSHOT_PALLET_COUNT_CHOICES / WEIGHTS` | 1–6 pallets, weighted | dist | center 1–3 pallets | Hot-shots are smaller | `data_gen.make_shipment` |
| `TRANSIT_*_DAILY_MILES` | 750 / 500 / 550 | mi/day | proxies | Expedite team-driver / parcel-zip / LTL terminal speeds | `data_gen.transit_days` |
| `FREIGHT_CLASS_WEIGHTS` | dict, NMFC 60–100 | fraction | center 70–85 | Molded plastics class mix | `data_gen.pick_freight_class` |
| `ROAD_CIRCUITY` | 1.20 | multiplier | 1.15–1.30 | Great-circle to driving-distance conversion | `data_gen.make_shipment` |

The corresponding fleet generators (Meridian, Talon, Keystone) carry the
same parameter set per `CompanyProfile` in `fleet_gen.py`.

## 5. Lever assumptions — structural levers (`analytics.py`)

The three judgement-based structural levers. Each is swept in the
`SENSITIVITY_SCENARIOS` table (Conservative / Base / Upside).

| Name | Value (base) | Unit | Conservative / Upside | Source / basis | Where used |
|---|---|---|---|---|---|
| `avoidable_expedite_share` | 0.30 | fraction | 0.20 / 0.45 | Field engagements report 25–40% avoidable | `analytics.expedite_lever` |
| `consolidation_saving_rate` | 0.10 | fraction | 0.07 / 0.14 | Published consolidation-program ranges 8–15% | `analytics.consolidation_lever` |
| `mode_capture` | 0.60 | fraction | 0.40 / 0.75 | Capture rate post-friction | `analytics.mode_lever` |
| `parcel_density_threshold` | 4 | count | — | Min same-week same-lane parcels for mode shift | `analytics.mode_lever` |
| `CONSOLIDATION_MIN_SHIPMENTS_PER_LANE` | 2 | count | — | Eligibility threshold for the consolidation lever | `analytics.consolidation_lever` |
| `AUDIT_GROSS_RATE` | 0.030 | fraction | 0.020–0.040 | Real freight audit recovery is 2–4% of spend | `analytics.audit_lever` |
| `MODE_LTL_FREIGHT_CLASS` | 70 | NMFC class | — | Center of molded-plastics class mix | `analytics.expedite_lever` and `mode_lever` |
| `PLANNED_EXPEDITE_FACTOR` | 1.25 | multiplier | — | Ground → routine-expedite uplift (`rate_engine`) | `rate_engine.py` and `analytics.expedite_lever` |
| `HOTSHOT_BENCHMARK_PER_MILE` | derived (mean of LO/HI) | USD/mi | — | Benchmark per-mile for hot-shot re-pricing | `rate_engine.py` |

## 6. Realization and EBITDA flow-through (`analytics.py`)

Two distinct discounts on the way from modeled opportunity to enterprise
value: per-lever realization (how much of the modeled saving actually
lands) and EBITDA flow-through (how cleanly an opex saving becomes EBITDA).

| Name | Value | Unit | Range | Source / basis | Where used |
|---|---|---|---|---|---|
| `LEVER_REALIZATION["carrier_rate"]` | 0.85 | fraction | 0.75–0.95 | Carrier contracts hold once signed | `analytics.carrier_rate_lever` |
| `LEVER_REALIZATION["expedite"]` | 0.50 | fraction | 0.35–0.65 | Planning fixes slip; some emergencies genuine | `analytics.expedite_lever` |
| `LEVER_REALIZATION["consolidation"]` | 0.65 | fraction | 0.50–0.80 | Dock/scheduling friction | `analytics.consolidation_lever` |
| `LEVER_REALIZATION["mode"]` | 0.55 | fraction | 0.40–0.70 | Parcel→LTL schedule lock is hard | `analytics.mode_lever` |
| `LEVER_REALIZATION["audit"]` | 0.75 | fraction | 0.65–0.85 | Process is durable once stood up | `analytics.audit_lever` |
| `FLOW_THROUGH["downside" / "base" / "upside"]` | 0.70 / 0.80 / 0.90 | fraction | — | Standard PE flow-through scenario set | `analytics.build_bridge` |

## 7. Portfolio rollup (`portfolio.py`)

| Name | Value | Unit | Range | Source / basis | Where used |
|---|---|---|---|---|---|
| `PORTFOLIO_DISCOUNT_TIERS["Light pooling" / "Base" / "Full bloc"]` | 0.03 / 0.06 / 0.10 | fraction | Field range: low-single to low-double digits | A&M PEPI / Riveron / AlixPartners-cited range for pooled freight programmes | `portfolio.build_fund_bridge` |
| `BASE_TIER` | "Base" | label | — | Default sensitivity midpoint | `portfolio.summarize` |
| `BASE_FLOW_THROUGH` | 0.80 | fraction | shared with Part 1 | Same as `FLOW_THROUGH["base"]` | `portfolio.build_fund_bridge` |
| `IMPL_COST_PCT_OF_SPEND` | 0.04 | fraction | 0.03–0.06 | Per-portco impl cost scaling | `portfolio.implementation_cost` |

## 8. Implementation cost (`analytics.py`, `portfolio.py`)

| Name | Value | Unit | Range | Source / basis | Where used |
|---|---|---|---|---|---|
| `IMPLEMENTATION_COST_USD` | 300,000 | USD | 200K–500K typical | MidCon-sized TMS + program management + booking-role-change one-time | `analytics.build_bridge`; cap in `portfolio.implementation_cost` |
| Per-portco impl cost (Part 2) | `min(IMPL_COST_PCT_OF_SPEND × freight, IMPLEMENTATION_COST_USD)` | USD | scales with freight | Small portcos absorb less, capped at the MidCon-sized figure | `portfolio.build_fund_bridge` |

**Implementation risk:** documented as "Implementation cost is approximate,"
severity Medium, in `IMPLEMENTATION_RISKS[5]`.

## 9. Rate engine (`rate_engine.py`)

| Name | Value | Unit | Range | Source / basis | Where used |
|---|---|---|---|---|---|
| `RATE_CACHE_JSON` | `data/rate_cache.json` | path | — | Cached real EasyPost + Warp quotes when populated | `rate_engine.RateEngine` |
| `LTL_BENCHMARKS_JSON` | `data/ltl_benchmarks.json` | path | — | Cached Warp per-mile / fuel benchmarks | `rate_engine.RateEngine` |
| `PLANNED_EXPEDITE_FACTOR` | 1.25 | multiplier | 1.15–1.35 | Routine-expedite uplift over ground | `rate_engine.RateEngine.quote` |
| Cache priority | mock > real cache > fallback model | order | — | Ensures reproducibility in mock mode | `rate_engine.RateEngine.quote` |

## 10. Playbook (`playbook.py`)

| Name | Value | Unit | Source / basis | Where used |
|---|---|---|---|---|
| `TALKING_POINTS_PER_CARRIER` | 3 | count | Operator-readable cheat-sheet length | `playbook.attach_talking_points` |
| `LLM_MODEL` | `claude-sonnet-4-6` | string | Default; provider-agnostic via env | `playbook.py` |
| `LLM_ENDPOINT` | Anthropic Messages API | URL | Default | `playbook.py` |
| `LLM_KEY_ENV` | `ANTHROPIC_API_KEY` | env var | Default | `playbook.py` |
| `playbook_cache.json` | per-carrier prose | cache | Pre-generated; keeps mock mode model-free | `playbook.attach_talking_points(rebuild=False)` |

---

## How to use this catalog

If you're a reader scanning for credibility: every modeling number behind a
headline figure is on this page. Cross-reference any number you see in
`analytics.py`'s readout, the Streamlit app, or the notebook — its source
is here.

If you're modifying the diagnostic: change the value in code, change the
row in this catalog in the same commit. If a new assumption appears, it
appears here too. Anything in code that doesn't have a row in this catalog
is a bug.
