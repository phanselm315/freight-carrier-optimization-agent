# LinkedIn Post — Freight Carrier Optimization Agent

Drafted 2026-05-23. Format: demo video + caption. Voice: Peter's own —
problem-solver, low-ego, no Wacker marketing tone. Job-search signal kept
to one soft closing line.

---

## Post copy (paste-ready)

Freight is one of the largest costs a mid-market manufacturer never actually manages. It sits buried in COGS, booked shipment by shipment by whoever's closest to the dock, and almost never gets benchmarked. It's not a hard problem — it's an unowned one.

So I built an AI agent to take a run at it. Short demo below.

You point it at a company's twelve-month shipment history. It re-prices every shipment against real carrier rates, splits the savings into named levers — carrier mix, mode, consolidation, expedited freight — and turns the result into a board-ready EBITDA bridge and a carrier-by-carrier negotiation scorecard. The analysis a procurement consultant would build by hand over 6–12 weeks, in under a minute.

Two things I want to be straight about.

The data is fully synthetic — I'm showing the logic, not real company numbers.

And the analytics are deterministic by design. Every figure traces to a carrier-rate lookup and plain arithmetic; the language model only writes the negotiation talking points, never a number. In finance work, knowing where to keep a model out matters as much as knowing where to put it in.

What I find exciting isn't the single-company saving. It's the speed — once messy shipment data is synthesized into decision-able pieces, the same agent can run across every company in a portfolio. A one-off consulting engagement becomes a repeatable lever.

The full repo — code, data, every assumption — is linked in the first comment.

I've been building a few of these. If you work on value creation or operations, I'd enjoy comparing notes on where tools like this fit.

---

## First comment (paste right after you post)

The full repo — code, the synthetic data, and the methodology with every assumption stated and tunable — is here: [GitHub repo link]

It's public on purpose: built to be read and stress-tested by someone who does this for a living. Happy to get into any of it here in the thread.

*(Replace the bracketed link with your repo URL before posting.)*

---

## Demo video — shot list (~60–90 sec)

- Open on Part 1 (MidCon). Let the four top-line metrics sit on screen a beat so a viewer can read them.
- Click one savings lever, or the EBITDA bridge, so the decomposition is visible — not just a single total.
- Switch to the Negotiation Scorecard tab and expand one carrier. That expanded card *is* the "decision-able bite" — show it.
- Optional: a quick pass through Part 2 to show the same diagnostic running across the portfolio.
- Make sure the "mock mode / synthetic data" caption is on screen at least once.

---

## Tone notes — choices made, and where to adjust

- No "revolutionary," no "most firms get this wrong." Overclaiming is exactly what gets a post torched by people who know the freight/PE space. The post claims only what the demo actually does.
- No specific dollar figures in the caption text. The video shows them, and the synthetic-data line covers them — keeping numbers out of the text keeps the caption unimpeachable on its own.
- The job search is one soft line at the end ("I'd enjoy comparing notes"), not a pitch. "I've been building a few of these" signals range without asking for anything.
- The one deliberate AI flex is the deterministic-design line — it demonstrates judgment about where an LLM belongs rather than claiming novelty. It reads as humble and is torch-proof.
- To adjust: for a shorter post, the two "straight about" lines can compress into one. For a warmer close, lean on the final line. For a more direct job signal, swap the last line for a plain statement of the role you're after.
