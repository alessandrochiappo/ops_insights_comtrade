import os
import json
import requests
import pandas as pd
import streamlit as st
from dotenv import load_dotenv
from google import genai

load_dotenv()
client = genai.Client(api_key=os.getenv("GEMINI_API_KEY"))

url = "https://comtradeapi.un.org/public/v1/preview/C/A/HS"

KEEP = ["period", "reporterDesc", "partnerDesc", "partnerCode",
        "cmdCode", "cmdDesc", "flowDesc", "motCode", "motDesc",
        "primaryValue", "netWgt", "qty", "qtyUnitAbbr"]

COUNTRIES = {
    "China": "156", "Hong Kong": "344", "Japan": "392", "Korea": "410",
    "Vietnam": "704", "Thailand": "764", "Indonesia": "360",
    "Malaysia": "458", "Philippines": "608", "India": "699",
}

COMMODITIES = {
    "Iron & steel": "72", "Copper": "74", "Aluminium": "76",
    "Cement": "2523", "Cement articles": "6810",
}

MODELS = ["models/gemini-3.5-flash", "models/gemini-2.5-flash", "models/gemini-3.6-flash"]


@st.cache_data(ttl=86400)
def get_trade_data(country, commodity, year):
    params = {
        "reporterCode": country,
        "period": year,
        "cmdCode": commodity,
        "flowCode": "M",
        "includeDesc": "True",
        "customsCode": "C00",
        "partner2Code": "0",
    }
    r = requests.get(url, params=params)
    r.raise_for_status()
    df = pd.DataFrame(r.json()["data"])
    return df[KEEP]


def split(df):
    partners = df[(df["partnerDesc"] != "World")
                  & (df["partnerDesc"] != df["reporterDesc"])
                  & (df["motDesc"] == "TOTAL MOT")]
    modes = df[(df["partnerDesc"] == "World") & (df["motDesc"] != "TOTAL MOT")]
    world = df[(df["partnerDesc"] == "World") & (df["motDesc"] == "TOTAL MOT")]
    assert len(world) == 1, f"Expected 1 world row, got {len(world)}"
    return partners, modes, float(world["primaryValue"].iloc[0])


def calc_partners(partners, total, n=10):
    top = partners.nlargest(n, "primaryValue")
    return {
        "top_partners": [
            {"partner": row["partnerDesc"],
             "value_usd": int(round(row["primaryValue"])),
             "share_pct": float(round(row["primaryValue"] / total * 100, 1))}
            for _, row in top.iterrows()
        ],
        "top10_combined_share": float(round(top["primaryValue"].sum() / total * 100, 1)),
    }


def calc_hhi(partners, total):
    share = partners["primaryValue"] / partners["primaryValue"].sum()
    hhi = int(round((share ** 2).sum() * 10000))
    label = ("diversified" if hhi < 1500
             else "moderately concentrated" if hhi <= 2500
             else "concentrated")
    return {"hhi": hhi, "hhi_label": label,
            "hhi_basis_usd": int(round(partners["primaryValue"].sum())),
            "coverage_pct": float(round(partners["primaryValue"].sum() / total * 100, 1))}


def calc_modes(modes, total):
    reported = modes["primaryValue"].sum()
    if reported == 0:
        return {"modal_split": [], "mode_hhi": 0, "mode_coverage_pct": 0.0}
    modal_split = [
        {"mode": row["motDesc"],
         "value_usd": int(round(row["primaryValue"])),
         "share_pct": float(round(row["primaryValue"] / reported * 100, 1))}
        for _, row in modes.sort_values("primaryValue", ascending=False).iterrows()
    ]
    shares = modes["primaryValue"] / reported
    return {
        "modal_split": modal_split,
        "mode_hhi": int(round((shares ** 2).sum() * 10_000)),
        "mode_coverage_pct": float(round(reported / total * 100, 1)),
    }


def calc_partner_modes(df, top_partner_names):
    rows = df[(df["partnerDesc"].isin(top_partner_names)) & (df["motDesc"] != "TOTAL MOT")]
    out = []
    for name in top_partner_names:
        sub = rows[rows["partnerDesc"] == name]
        if sub.empty:
            continue
        subtotal = sub["primaryValue"].sum()
        out.append({
            "partner": name,
            "modes": [
                {"mode": r["motDesc"],
                 "share_pct": float(round(r["primaryValue"] / subtotal * 100, 1))}
                for _, r in sub.sort_values("primaryValue", ascending=False).iterrows()
            ],
        })
    return {"partner_modal_split": out}


def stats(country, commodity, year):
    df = get_trade_data(country, commodity, year)
    partners, modes, total = split(df)
    p = calc_partners(partners, total)
    names = [x["partner"] for x in p["top_partners"]]
    return {
        "reporter": df["reporterDesc"].iloc[0],
        "commodity": df["cmdDesc"].iloc[0],
        "year": year,
        "total_usd": int(round(total)),
        **p, **calc_hhi(partners, total), **calc_modes(modes, total),
        **calc_partner_modes(df, names),
    }


def build_prompt(s):
    return f"""You are a supply chain analyst writing a sourcing decision memo for an operations director.

FACTS (use ONLY these figures — do not invent, estimate, or add outside knowledge):
{json.dumps(s, indent=2)}

Write a one-page memo with these sections:
1. Headline — one sentence stating what this market looks like.
2. Supplier concentration — interpret the HHI and the top partners.
3. Route exposure — interpret the modal split and how the top suppliers ship. (Omit this section entirely if mode_coverage_pct is 0.)
4. Recommendation — one concrete action, and one risk to watch. Name one specific partner and one specific step.

Rules:
- Every number you cite must appear in the FACTS above.
- Format large values as $X.XXbn or $XXXm.
- Never place monetary figures inside parentheses. Write "the Philippines at $9.79m", not "the Philippines ($9.79m)".
- One sentence may note whether the reporting country is landlocked or has sea access, to frame the transport discussion. No other outside context — no politics, no economics, no trade history, no commentary on what the data does not show.
- Use a mix of bullet points (for top suppliers and transport splits) and plain prose. Under 400 words, hard limit.
- No TO/FROM/SUBJECT header. Plain text for review.
- Do not hedge with "may" or "could" when the data is unambiguous.
- Do not recommend supplier substitution — the data shows trade flows, not production origin. Recommend monitoring, qualification, or investigation instead.
- Do not propose actions focused on partners holding less than 5% share.
- Do not report basis or coverage fields as narrative. Mention coverage only if it is below 95%.
- If mode_coverage_pct is 0, omit section 3 and end the memo with exactly this sentence: "Transport-mode data is not reported by this country to UN Comtrade."
- Surface anything listed in data_notes as a brief closing caveat."""


def write_memo(prompt):
    for m in MODELS:
        try:
            return client.models.generate_content(model=m, contents=prompt).text
        except Exception:
            continue
    return None


st.title("Ops-Insight")
st.caption("Construction-material sourcing risk analysis across Asian markets")

col1, col2, col3 = st.columns(3)
with col1:
    country = st.selectbox("Importing country", list(COUNTRIES), index=4)
with col2:
    commodity = st.selectbox("Commodity", list(COMMODITIES), index=4)
with col3:
    year = st.selectbox("Year", ["2023", "2022", "2021"], index=1)

if st.button("Generate memo", type="primary"):
    with st.spinner("Fetching trade data..."):
        s = stats(COUNTRIES[country], COMMODITIES[commodity], year)

    st.subheader("Top partners by import value")
    chart_df = pd.DataFrame(s["top_partners"])
    chart_df["Value ($m)"] = (chart_df["value_usd"] / 1_000_000).round(1)
    chart_df = chart_df.set_index("partner").sort_values("Value ($m)")
    st.bar_chart(chart_df["Value ($m)"], horizontal=True)

    if s["mode_coverage_pct"] > 0:
        st.subheader("Modal split")
        mode_df = pd.DataFrame(s["modal_split"]).set_index("mode").sort_values("share_pct")
        st.bar_chart(mode_df["share_pct"], horizontal=True)

    with st.spinner("Writing memo..."):
        text = write_memo(build_prompt(s))

    if text:
        st.markdown(text.replace("$", "\\$"))
    else:
        st.warning("Memo generation is temporarily unavailable — the charts above reflect live data. Try again in a moment.")