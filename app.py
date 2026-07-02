#!/usr/bin/env python3
"""app.py - Streamlit interactive demo for the Freight Carrier Optimization Agent.

The interactive face of the project. Part 1 walks MidCon Plastics'
single-company freight diagnostic - the four savings levers, the EBITDA
bridge, the sensitivity grid. Part 2 rolls the diagnostic across the
Hadrian Fund III portfolio. The third tab is the carrier negotiation
scorecard.

app.py arranges; it does not analyze. Every number comes from the
deterministic modules in src/ and every figure from src/viz.py, so the
app and the walkthrough notebook can never drift apart. Runs in mock
mode by default - cached carrier rates and pre-generated scorecard text,
fully offline and reproducible.

    streamlit run app.py
"""
import sys
from pathlib import Path

import streamlit as st

# src/ holds the analysis modules; make them importable from the repo root.
sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from analytics import (  # noqa: E402
    Analyzer, SENSITIVITY_SCENARIOS, LEVER_REALIZATION, IMPLEMENTATION_RISKS,
    IMPLEMENTATION_COST_USD,
)
from rate_engine import load_shipments, RateEngine, DATA_DIR  # noqa: E402
import portfolio  # noqa: E402
import playbook  # noqa: E402
import viz  # noqa: E402

st.set_page_config(page_title="Freight Spend Diagnostic",
                   layout="wide", initial_sidebar_state="expanded")


# === Analysis (run once, cached) =========================================

@st.cache_data(show_spinner="Running the freight diagnostic...")
def run_analysis() -> dict:
    """Run every deterministic module once. Mock mode is fully reproducible,
    so this executes a single time and is cached for the session."""
    analyzer = Analyzer()
    part1 = {}
    for name, assumptions in SENSITIVITY_SCENARIOS.items():
        part1[name] = {
            "levers": analyzer.levers(assumptions),
            "bridges": analyzer.all_bridges(assumptions),   # downside/base/upside
        }
    results = portfolio.run_diagnostics()

    shipments = load_shipments()
    quotes = RateEngine(DATA_DIR).quote_all(shipments)
    scorecard = playbook.build_carrier_lines(shipments, quotes)
    playbook.attach_talking_points(scorecard, rebuild=False)

    return {
        "part1": part1,
        "sensitivity": analyzer.sensitivity(),
        "status_quo": analyzer.status_quo_freight,
        "results": results,
        "scorecard": scorecard,
    }


def m(x: float) -> str:
    return f"${x / 1e6:.2f}M"


def usd(x: float) -> str:
    return f"${x:,.0f}"


def md_escape(s: str) -> str:
    """Escape '$' so Streamlit markdown does not read it as LaTeX math."""
    return s.replace("$", "\\$")


# === Header + sidebar ====================================================

st.title("Freight Spend Diagnostic")
st.markdown(
    "**Freight is one of the last unoptimized cost lines in the mid-market.** "
    "This demo surfaces the EBITDA inside it for a single portfolio company, "
    "then proves the play scales across a fund."
)

with st.sidebar:
    st.header("About this demo")
    st.markdown(
        "Re-prices a manufacturer's twelve-month shipment history against "
        "managed-carrier benchmarks, isolates the savings lever by lever, "
        "and turns the result into a board-ready EBITDA bridge - for one "
        "company, then across a fund. A single LLM step generates the "
        "carrier-negotiation talking points; everything else is "
        "deterministic arithmetic."
    )
    st.info(
        "**Mock mode.** Running on cached carrier rates and pre-generated "
        "scorecard text. Fully offline and reproducible - no API keys, no "
        "network."
    )
    st.caption(
        "All companies, shipments and figures are synthetic. MidCon "
        "Plastics and the Hadrian Capital Partners portfolio are fictional; "
        "the figures are illustrative and exist to demonstrate the agent's "
        "logic."
    )

data = run_analysis()

tab1, tab2, tab3 = st.tabs([
    "Part 1 - Single-Portco Diagnostic",
    "Part 2 - Portfolio Rollup",
    "Negotiation Scorecard",
])


# === Part 1 - MidCon diagnostic ==========================================

with tab1:
    st.subheader("MidCon Plastics - carrier-optimization diagnostic")
    st.caption(md_escape(
        "A ~$180M-revenue custom injection molder, four plants, ~$9M of "
        "annual freight booked plant-by-plant with no carrier strategy. "
        "Every shipment is re-priced against a well-managed benchmark and "
        "the savings split into four named levers."
    ))

    scenario = st.radio(
        "Savings scenario", list(SENSITIVITY_SCENARIOS), index=1,
        horizontal=True,
        help="Conservative / Base / Upside structural assumptions for the "
             "three judgement-based levers. The carrier-rate lever is "
             "data-driven and identical across all three.",
    )
    p1 = data["part1"][scenario]
    levers = p1["levers"]
    base_bridge = next(b for b in p1["bridges"] if b.scenario == "base")
    sq = data["status_quo"]
    gross = sum(l.savings_usd for l in levers)

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Status-quo freight", m(sq))
    c2.metric("Realized savings", m(gross),
              f"{gross / sq:.1%} of spend", delta_color="off")
    c3.metric("EBITDA lift (base case)", m(base_bridge.ebitda_lift),
              "80% flow-through", delta_color="off")
    c4.metric("Enterprise value created", m(base_bridge.ev_created),
              f"at {base_bridge.entry_multiple:g}x entry multiple",
              delta_color="off")
    st.caption(md_escape(
        f"Realized = modeled gross opportunity x per-lever realization "
        f"(carrier-rate {LEVER_REALIZATION['carrier_rate']:.0%}, expedite "
        f"{LEVER_REALIZATION['expedite']:.0%}, consolidation "
        f"{LEVER_REALIZATION['consolidation']:.0%}, mode "
        f"{LEVER_REALIZATION['mode']:.0%}, audit "
        f"{LEVER_REALIZATION['audit']:.0%}). Enterprise value is net of "
        f"${IMPLEMENTATION_COST_USD:,} one-time implementation cost."
    ))

    st.plotly_chart(viz.fig_savings_by_lever(levers), use_container_width=True,
                    key=f"p1_levers_{scenario}")

    st.markdown("**Savings by lever**")
    st.dataframe(
        [{"Lever": l.name, "Modeled gross": usd(l.modeled_usd),
          "Realized": usd(l.savings_usd),
          "% of spend": f"{l.savings_usd / sq:.1%}",
          "Basis": l.basis} for l in levers],
        hide_index=True, use_container_width=True,
    )

    st.plotly_chart(viz.fig_ebitda_bridge(base_bridge, levers),
                    use_container_width=True, key=f"p1_bridge_{scenario}")

    st.markdown("**EBITDA flow-through scenarios**")
    st.dataframe(
        [{"Scenario": b.scenario.capitalize(),
          "Flow-through": f"{b.flow_through_pct:.0%}",
          "EBITDA lift": usd(b.ebitda_lift),
          "Enterprise value created": usd(b.ev_created)}
         for b in p1["bridges"]],
        hide_index=True, use_container_width=True,
    )

    st.plotly_chart(viz.fig_sensitivity(data["sensitivity"]),
                    use_container_width=True, key="p1_sensitivity")

    st.markdown("#### Implementation risk")
    st.caption("The levers are not free. The cases where they could fail to "
               "land are named here, not buried.")
    for r in IMPLEMENTATION_RISKS:
        with st.expander(f"[{r.severity}]  {r.risk}"):
            st.markdown(f"{r.note}\n\n**Mitigation.** {r.mitigation}")


# === Part 2 - portfolio rollup ===========================================

with tab2:
    st.subheader("Hadrian Capital Partners, Fund III - freight value-creation rollup")
    st.caption(
        "One company is a cost cut; a portfolio is a strategy. The "
        "diagnostic is re-run across the four freight-intensive Fund III "
        "portcos, then a tiered carrier discount - the leverage a portfolio "
        "commands that a single company does not - is layered on top."
    )

    tier = st.radio(
        "Portfolio pooling tier", list(portfolio.PORTFOLIO_DISCOUNT_TIERS),
        index=1, horizontal=True,
        help="The incremental carrier discount the fund commands by pooling "
             "volume: light pooling / a base programme / a fully "
             "consolidated bloc.",
    )
    results = data["results"]
    rate = portfolio.PORTFOLIO_DISCOUNT_TIERS[tier]
    bridges = portfolio.build_fund_bridge(results, rate)
    totals = portfolio.fund_totals(bridges)
    standalone_ev = portfolio.fund_totals(
        portfolio.build_fund_bridge(results, 0.0))["ev_created"]
    layer_ev = round(totals["ev_created"] - standalone_ev, 2)
    comb_ebitda = sum(r.company.entry_ebitda_usd for r in results)

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Standalone savings", m(totals["standalone"]),
              "four-company Part 1", delta_color="off")
    c2.metric(f"Portfolio uplift ({tier})", m(totals["uplift"]),
              f"{rate:.0%} pooled discount", delta_color="off")
    c3.metric("Fund EBITDA lift", m(totals["ebitda_lift"]),
              f"{totals['ebitda_lift'] / comb_ebitda:.1%} of entry EBITDA",
              delta_color="off")
    c4.metric("Fund EV created", m(totals["ev_created"]),
              "each portco at its entry multiple", delta_color="off")

    st.plotly_chart(viz.fig_portfolio_savings(bridges, tier, rate),
                    use_container_width=True, key=f"p2_portfolio_{tier}")

    st.markdown("**Per-company rollup**")
    st.dataframe(
        [{"Company": r.company.name, "Sector": r.company.sector,
          "Freight spend": usd(r.status_quo_freight),
          "Standalone": usd(b.standalone_savings),
          "Portfolio uplift": usd(b.portfolio_uplift),
          "EBITDA lift": usd(b.ebitda_lift),
          "Entry multiple": f"{b.entry_multiple:g}x",
          "EV created": usd(b.ev_created)}
         for r, b in zip(results, bridges)],
        hide_index=True, use_container_width=True,
    )

    st.plotly_chart(viz.fig_fund_value_bridge(standalone_ev, layer_ev, tier),
                    use_container_width=True, key=f"p2_fundbridge_{tier}")
    st.caption(md_escape(
        f"Standalone optimization alone creates {usd(standalone_ev)} of "
        f"enterprise value; the portfolio-leverage layer adds {usd(layer_ev)} "
        f"more - value the fund captures that no single company commands."
    ))

    st.markdown("**Discount-tier sensitivity** (80% EBITDA flow-through)")
    st.dataframe(
        [{"Pooling tier": t,
          "Discount": f"{rt:.0%}",
          "Total savings": usd(portfolio.fund_totals(
              portfolio.build_fund_bridge(results, rt))["total_savings"]),
          "Fund EBITDA lift": usd(portfolio.fund_totals(
              portfolio.build_fund_bridge(results, rt))["ebitda_lift"]),
          "Fund EV created": usd(portfolio.fund_totals(
              portfolio.build_fund_bridge(results, rt))["ev_created"])}
         for t, rt in portfolio.PORTFOLIO_DISCOUNT_TIERS.items()],
        hide_index=True, use_container_width=True,
    )

    with st.expander("Methodology notes"):
        for i, note in enumerate(portfolio.METHODOLOGY_NOTES, start=1):
            st.markdown(f"{i}. {note}")


# === Part 3 - negotiation scorecard ======================================

with tab3:
    st.subheader("MidCon Plastics - carrier negotiation scorecard")
    st.caption(
        "The carrier-rate lever, broken out carrier by carrier: who MidCon "
        "overpays, by how much, and the talking points to take into each "
        "renewal. Numbers are deterministic; the talking points are the one "
        "model-written layer, cached for offline use."
    )

    sc = data["scorecard"]
    total_gap = sum(l.gap_usd for l in sc)
    total_spend = sum(l.annual_spend for l in sc)

    c1, c2, c3 = st.columns(3)
    c1.metric("Carriers booked", str(len(sc)))
    c2.metric("Carrier spend", m(total_spend))
    c3.metric("Carrier-rate gap", m(total_gap),
              f"{total_gap / total_spend:.1%} of carrier spend",
              delta_color="off")

    st.plotly_chart(viz.fig_carrier_scorecard(sc), use_container_width=True,
                    key="sc_chart")

    st.markdown("#### Carrier-by-carrier cheat sheet")
    for rank, l in enumerate(sc, start=1):
        header = (f"#{rank}  {l.carrier}  -  {l.segment}  -  "
                  f"gap {usd(l.gap_usd)} ({l.gap_pct:.0%} over benchmark)")
        with st.expander(header):
            st.markdown(md_escape(
                f"- **Spend:** {usd(l.annual_spend)} across "
                f"{l.shipments:,} shipments  ·  benchmark "
                f"{usd(l.benchmark_spend)}\n"
                f"- **Top lane:** {l.top_lane} ({usd(l.top_lane_spend)})  ·  "
                f"top 3 lanes carry {l.lane_concentration:.0%} of this "
                f"carrier's spend"
            ))
            if l.talking_points:
                st.markdown("**Negotiate:**")
                for pt in l.talking_points:
                    st.markdown(f"- {pt}")
