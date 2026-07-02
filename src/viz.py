#!/usr/bin/env python3
"""viz.py - Plotly visualizations for the freight-optimization agent.

Every chart in the Streamlit app and the walkthrough notebook is built
here, from one set of functions, so the interactive demo and the
deep-dive can never drift apart. Each function takes the result objects
the analysis modules already produce - analytics.py's levers, EBITDA
bridge and sensitivity grid; portfolio.py's fund bridge; playbook.py's
carrier lines - and returns a Plotly figure. No analysis happens here:
viz.py only draws what the deterministic modules computed.

Run directly, viz.py builds every figure and writes a standalone HTML
preview of each into a figures/ directory - a self-check that the whole
chart set renders end to end.

Requires plotly (see requirements.txt). The analysis modules it draws
from are standard-library only.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import plotly.graph_objects as go

sys.path.insert(0, str(Path(__file__).resolve().parent))

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"


# === Shared style ========================================================

TEMPLATE = "plotly_white"
INK = "#1f3a5f"        # deep navy - totals and structure
STEEL = "#3d6b8c"      # mid blue
TEAL = "#4f9d8c"       # teal - secondary
SAGE = "#9cc2b5"       # pale green - tertiary
ACCENT = "#e07a3f"     # warm - savings and the gap
MUTED = "#c2cdd9"      # pale gray-blue - modeled baseline
GRID = "#9aa7b4"

LEVER_COLORS = [INK, STEEL, TEAL, SAGE]
SEGMENT_COLORS = {"Expedited": ACCENT, "LTL": INK, "Parcel": TEAL}


def _theme(fig: go.Figure, title: str, subtitle: str | None = None,
           legend: bool = False) -> go.Figure:
    """Apply the shared layout - one look across every figure. The (two-line)
    title sits at the top; any legend is placed below the plot, so the title
    and the legend never compete for the same strip of space."""
    text = title if not subtitle else f"{title}<br><sub>{subtitle}</sub>"
    fig.update_layout(
        template=TEMPLATE,
        title=dict(text=text, x=0.015, xanchor="left",
                   font=dict(size=18, color=INK)),
        font=dict(size=13, color="#23303d"),
        plot_bgcolor="white", paper_bgcolor="white",
        bargap=0.30,
    )
    if legend:
        fig.update_layout(
            showlegend=True,
            legend=dict(orientation="h", yanchor="top", y=-0.16,
                        xanchor="left", x=0),
            margin=dict(l=80, r=50, t=100, b=120),
        )
    else:
        fig.update_layout(showlegend=False,
                          margin=dict(l=80, r=50, t=100, b=70))
    return fig


def _money_axis(fig: go.Figure, axis: str = "y", title: str = "") -> None:
    """Format an axis as whole US dollars."""
    opts = dict(tickprefix="$", tickformat=",.0f", title=title,
                gridcolor="#edf1f4")
    (fig.update_yaxes if axis == "y" else fig.update_xaxes)(**opts)


# === Part 1 figures ======================================================

def fig_savings_by_lever(levers: list) -> go.Figure:
    """Grouped bar - the four Part 1 levers, modeled gross vs. realized."""
    names = [l.name for l in levers]
    fig = go.Figure()
    fig.add_bar(name="Modeled gross", x=names,
                y=[l.modeled_usd for l in levers], marker_color=MUTED,
                text=[f"${l.modeled_usd / 1e6:.2f}M" for l in levers],
                textposition="outside", cliponaxis=False)
    fig.add_bar(name="Realized (after 33% haircut)", x=names,
                y=[l.savings_usd for l in levers], marker_color=INK,
                text=[f"${l.savings_usd / 1e6:.2f}M" for l in levers],
                textposition="outside", cliponaxis=False)
    fig.update_layout(barmode="group")
    _money_axis(fig, "y", "Annual savings")
    return _theme(fig, "Freight savings by lever",
                  "MidCon Plastics - Part 1, four-lever model", legend=True)


def fig_ebitda_bridge(bridge, levers: list) -> go.Figure:
    """Waterfall - status-quo freight down through the four realized levers
    to optimized freight spend. The board-ready bridge."""
    x = ["Status-quo<br>freight"]
    y = [bridge.status_quo_freight]
    measure = ["absolute"]
    labels = [f"${bridge.status_quo_freight / 1e6:.2f}M"]
    for l in levers:
        x.append(l.name.replace(" ", "<br>", 1))
        y.append(-l.savings_usd)
        measure.append("relative")
        labels.append(f"-${l.savings_usd / 1e6:.2f}M")
    x.append("Optimized<br>freight")
    y.append(0)
    measure.append("total")
    labels.append(f"${bridge.optimized_freight / 1e6:.2f}M")

    fig = go.Figure(go.Waterfall(
        orientation="v", measure=measure, x=x, y=y,
        text=labels, textposition="outside", cliponaxis=False,
        connector=dict(line=dict(color=GRID)),
        decreasing=dict(marker=dict(color=ACCENT)),
        increasing=dict(marker=dict(color=ACCENT)),
        totals=dict(marker=dict(color=INK)),
    ))
    _money_axis(fig, "y", "Annual freight spend")
    sub = (f"Realized savings ${bridge.gross_savings / 1e6:.2f}M "
           f"({bridge.savings_pct:.1%} of spend)  →  "
           f"${bridge.ebitda_lift / 1e6:.2f}M EBITDA lift  →  "
           f"${bridge.ev_created / 1e6:.1f}M enterprise value at "
           f"{bridge.entry_multiple:g}x")
    return _theme(fig, "Freight-to-optimized bridge", sub)


def fig_sensitivity(cells: list) -> go.Figure:
    """Heatmap - annual EBITDA lift across the savings-scenario x
    flow-through grid."""
    savings, flows = [], []
    for c in cells:
        if c.savings_scenario not in savings:
            savings.append(c.savings_scenario)
        if c.flow_scenario not in flows:
            flows.append(c.flow_scenario)
    idx = {(c.savings_scenario, c.flow_scenario): c for c in cells}
    z = [[idx[(s, f)].ebitda_lift for f in flows] for s in savings]
    text = [[f"${idx[(s, f)].ebitda_lift / 1e6:.2f}M" for f in flows]
            for s in savings]

    fig = go.Figure(go.Heatmap(
        z=z, x=[f.capitalize() for f in flows], y=savings,
        colorscale=[[0, "#eef3f6"], [1, STEEL]],
        text=text, texttemplate="%{text}",
        textfont=dict(size=14, color=INK),
        showscale=True,
        colorbar=dict(title="EBITDA lift", tickprefix="$", tickformat=",.0s"),
        hovertemplate="Savings: %{y}<br>Flow-through: %{x}"
                      "<br>EBITDA lift %{z:$,.0f}<extra></extra>",
    ))
    fig.update_xaxes(title="EBITDA flow-through scenario")
    fig.update_yaxes(title="Savings scenario")
    return _theme(fig, "Sensitivity - annual EBITDA lift",
                  "Savings scenario x flow-through; carrier-rate lever fixed")


# === Part 2 figures ======================================================

def fig_portfolio_savings(bridges: list, tier_label: str = "Base",
                          tier_rate: float = 0.15) -> go.Figure:
    """Stacked bar - per-company realized savings: standalone Part 1 result
    plus the portfolio-leverage uplift."""
    names = [b.name.replace(" ", "<br>", 1) for b in bridges]
    fig = go.Figure()
    fig.add_bar(name="Standalone (Part 1)", x=names,
                y=[b.standalone_savings for b in bridges], marker_color=INK,
                text=[f"${b.standalone_savings / 1e6:.2f}M" for b in bridges],
                textposition="inside")
    fig.add_bar(name="Portfolio-leverage uplift", x=names,
                y=[b.portfolio_uplift for b in bridges], marker_color=ACCENT,
                text=[f"+${b.portfolio_uplift / 1e6:.2f}M" for b in bridges],
                textposition="inside")
    fig.update_layout(barmode="stack")
    _money_axis(fig, "y", "Realized annual savings")
    return _theme(fig, "Portfolio freight savings by company",
                  f"Part 2 - Fund III · {tier_label} pooling tier "
                  f"({tier_rate:.0%} carrier discount)", legend=True)


def fig_fund_value_bridge(standalone_ev: float, portfolio_layer_ev: float,
                          tier_label: str = "Base") -> go.Figure:
    """Waterfall - fund enterprise value created: standalone optimization,
    then the portfolio-leverage layer stacked on top."""
    total = standalone_ev + portfolio_layer_ev
    fig = go.Figure(go.Waterfall(
        orientation="v",
        measure=["absolute", "relative", "total"],
        x=["Standalone<br>optimization", "+ Portfolio<br>leverage",
           "Total fund<br>EV created"],
        y=[standalone_ev, portfolio_layer_ev, 0],
        text=[f"${standalone_ev / 1e6:.1f}M",
              f"+${portfolio_layer_ev / 1e6:.1f}M",
              f"${total / 1e6:.1f}M"],
        textposition="outside", cliponaxis=False,
        connector=dict(line=dict(color=GRID)),
        increasing=dict(marker=dict(color=ACCENT)),
        totals=dict(marker=dict(color=INK)),
    ))
    _money_axis(fig, "y", "Enterprise value created")
    return _theme(fig, "Fund III - freight value creation",
                  f"{tier_label} pooling tier · each company at its own "
                  f"entry multiple, no multiple expansion")


# === Negotiation scorecard figure ========================================

def fig_carrier_scorecard(lines: list) -> go.Figure:
    """Horizontal bar - the 15 carriers ranked by overpayment, colored by
    freight segment."""
    ranked = sorted(lines, key=lambda l: l.gap_usd, reverse=True)
    # Horizontal bars draw bottom-up; reverse so the largest gap sits on top.
    order = [l.carrier for l in reversed(ranked)]

    fig = go.Figure()
    for segment in ("Expedited", "LTL", "Parcel"):
        seg = [l for l in ranked if l.segment == segment]
        if not seg:
            continue
        fig.add_bar(
            name=segment, orientation="h",
            y=[l.carrier for l in seg], x=[l.gap_usd for l in seg],
            marker_color=SEGMENT_COLORS[segment],
            text=[f"${l.gap_usd / 1e3:.0f}k" for l in seg],
            textposition="outside", cliponaxis=False,
            hovertemplate="%{y}<br>" + segment +
                          "<br>Gap %{x:$,.0f}<extra></extra>",
        )
    fig.update_layout(barmode="overlay", height=620)
    fig.update_yaxes(categoryorder="array", categoryarray=order)
    _money_axis(fig, "x", "Annual overpayment vs. benchmark")
    return _theme(fig, "Carrier negotiation scorecard",
                  "MidCon Plastics - carrier-rate gap, ranked", legend=True)


# === Standalone build (self-check) =======================================

def build_all_figures() -> dict:
    """Run the analysis modules and build every figure. The single wiring
    point shared by main(), app.py and the notebook."""
    from analytics import Analyzer
    from rate_engine import load_shipments, RateEngine
    import portfolio
    import playbook

    # Part 1 - MidCon
    analyzer = Analyzer()
    levers = analyzer.levers()
    bridge = analyzer.bridge("base")
    sensitivity = analyzer.sensitivity()

    # Part 2 - Fund III rollup
    results = portfolio.run_diagnostics()
    base_rate = portfolio.PORTFOLIO_DISCOUNT_TIERS[portfolio.BASE_TIER]
    bridges = portfolio.build_fund_bridge(results, base_rate)
    standalone_ev = portfolio.fund_totals(
        portfolio.build_fund_bridge(results, 0.0))["ev_created"]
    base_ev = portfolio.fund_totals(bridges)["ev_created"]
    portfolio_layer_ev = round(base_ev - standalone_ev, 2)

    # Carrier scorecard
    shipments = load_shipments()
    quotes = RateEngine(DATA_DIR).quote_all(shipments)
    carrier_lines = playbook.build_carrier_lines(shipments, quotes)

    return {
        "savings_by_lever": fig_savings_by_lever(levers),
        "ebitda_bridge": fig_ebitda_bridge(bridge, levers),
        "sensitivity": fig_sensitivity(sensitivity),
        "portfolio_savings": fig_portfolio_savings(bridges),
        "fund_value_bridge": fig_fund_value_bridge(standalone_ev,
                                                   portfolio_layer_ev),
        "carrier_scorecard": fig_carrier_scorecard(carrier_lines),
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Build every freight-agent figure and write HTML previews.")
    parser.add_argument("--out-dir", type=Path, default=ROOT / "figures",
                        help="directory for the HTML previews (default: figures/)")
    args = parser.parse_args(argv)

    figures = build_all_figures()
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    print(f"Freight-optimization agent - {len(figures)} figures")
    print("=" * 60)
    for name, fig in figures.items():
        path = out_dir / f"{name}.html"
        fig.write_html(path, include_plotlyjs="cdn")
        traces = len(fig.data)
        print(f"  {name:<22} {traces} trace(s)  ->  {path.name}")
    print(f"\nWrote {len(figures)} HTML previews to {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
