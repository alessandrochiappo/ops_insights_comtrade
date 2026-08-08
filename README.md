# Operational Insight Memo Generator
## A tool to generate reports for Construction-material sourcing risk across Asian markets

[Live Demo](https://opsinsightscomtrade-acb.streamlit.app)

![Demo](images/demo_ops_insight.gif)

## The Problem
Assessing supply risk in a new market means pulling UN Comtrade data, cleaning it, analysing concentration measures, and writing it up. That's hours of labour per commodity-market pair, and most pairs turn out not to be worth the effort.

This tool does the first step in seconds. Pick a country, a construction material, and a year, and it returns supplier concentration, transport-mode exposure, and a written memo. It's built for triage, deciding which markets deserve real analysis, not replacing it.

The reason it computes two concentration measures rather than one: they frequently disagree. Vietnam's 2022 copper imports score 1312 on supplier concentration means proper diversification, no dependency worth flagging. The same imports score 8181 on transport mode, because 90% arrives by sea. Diversified origins, single route. A supplier analysis alone would call that market safe.

## How it works

**STEP 1 - Gather the data**
Pull annual import data from the UN Comtrade API for the selected country, commodity, and year.

**STEP 2 - Analysis**
Data analysis using python (pandas) to compute total value, top 10 partners with shares, supplier HHI (Herfindahl-Hirschman Index, 0–10,000; above 2,500 indicates concentration), and modal split.

**STEP 3 - Write**
The computed statistics are passed to Gemini AI which writes and formats the memo

**STEP 4 - Present**
Streamlit renders charts and memo; deployed on Streamlit Community Cloud.

Every figure in the memo is computed in step 2. The model receives roughly fifteen pre-computed numbers, never raw rows, and is instructed to cite only those. This is what prevents hallucinated statistics.

## Design decisions

- **Aggregate rows are mixed in with their components.** Comtrade returns the World total, the per-partner rows, and the per-mode rows in one table, structurally indistinguishable. Summing naively double-counts. Thailand exposed a worse version: it returns 21 separate World rows split by customs procedure, and taking the first produced supplier shares above 1000%. Fixed by pinning customsCode=C00 and asserting exactly one total row exists, otherwise the pipeline fails loudly instead of producing a plausible wrong number.

- **The model narrates, it never calculates.** Every figure in the memo is computed in pandas and passed to Gemini AI as a small dictionary of pre-computed statistics, never raw rows. The prompt instructs it to cite only those figures. This removes the possibility of hallucinated statistics rather than trying to detect them afterwards, and it keeps token cost near zero.

- **Transport-mode data is conditional, not assumed.** Only four of the ten countries report mode of transport to Comtrade. Rather than dropping the six that don't, the memo omits the route section when coverage is zero and states that the country doesn't report it. A tool that adapts to data availability is more useful than one that only works on cherry-picked inputs.

- **Self-trade is excluded.** China appeared as its own supplier at 2% of imports — re-imports of goods that had previously left the country. Comtrade records these literally. They're real trade, but they aren't a sourcing relationship, so they're filtered out.

- **"Other Asia, nes" is hedged, not relabelled.** UN Comtrade doesn't report Taiwan separately; it falls under this residual partner code. The code is predominantly Taiwan but can include other unspecified Asian origins, so the memo surfaces it as a caveat rather than silently renaming it.

## Limitations

- **Ten countries, five commodities, three years.** The dropdowns are hand-curated and each combination was tested before inclusion. This is a demonstrator, not a general Comtrade client.
- **No unit-price analysis.** Weight and quantity fields are optional in Comtrade reporting and come back empty for these reporters, so $/kg by transport mode isn't computable.
- **Public preview endpoint.** Capped at 500 records per call. Sufficient for every combination in the dropdowns, but larger queries would need the authenticated endpoint.
- **Trade flows, not production origin.** The data shows who a country bought from, not where the material was mined or refined. Several top suppliers are regional processors rather than primary producers, so the memo recommends investigation rather than supplier substitution.

## Data sources

- [UN Comtrade](https://comtradeplus.un.org) — annual merchandise trade statistics, HS classification
- [Google Gemini](https://ai.google.dev) — memo generation (`gemini-3.5-flash`, free tier)

## Run locally

```bash
git clone https://github.com/alessandrochiappo/ops_insights_comtrade
cd ops_insights_comtrade
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Create a `.env` file in the project root with your own Gemini API key (free tier at [aistudio.google.com](https://aistudio.google.com)):

```
GEMINI_API_KEY=your_key_here
```

Then:

```bash
streamlit run app.py
```