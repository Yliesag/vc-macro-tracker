import hmac
import html
import json
import os
import re
from typing import Any

import feedparser
import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
import streamlit.components.v1 as components
import yfinance as yf
from google import genai
from google.genai import types

# ==============================================================================
# 1. CONFIGURATION DE LA PAGE & STYLE TERMINAL FINANCIER
# ==============================================================================
st.set_page_config(
    page_title="European VC & Macro Weekly Tracker",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown(
    """
    <style>
    /* Fond profond façon macOS Sequoia / Tahoe */
    .stApp {
        background: radial-gradient(circle at 15% 15%, rgba(56, 189, 248, 0.14), transparent 35%),
                    radial-gradient(circle at 85% 20%, rgba(167, 139, 250, 0.14), transparent 40%),
                    radial-gradient(circle at 50% 90%, rgba(16, 185, 129, 0.08), transparent 40%),
                    #0B0F17;
        color: #F3F6FC;
        font-family: -apple-system, BlinkMacSystemFont, "SF Pro Display", "Inter", sans-serif;
    }

    /* Cartes Liquid Glass */
    .glass-card {
        background: rgba(255, 255, 255, 0.045);
        backdrop-filter: blur(18px) saturate(140%);
        -webkit-backdrop-filter: blur(18px) saturate(140%);
        border: 1px solid rgba(255, 255, 255, 0.12);
        border-radius: 16px;
        padding: 18px 20px;
        margin-bottom: 14px;
        box-shadow: 0 8px 32px rgba(0, 0, 0, 0.25);
    }

    /* Grille de bulles Liquid Glass (tableaux onglets 1 & 2) */
    .glass-grid {
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(290px, 1fr));
        gap: 14px;
        margin: 12px 0 18px 0;
    }
    .glass-bubble {
        background: rgba(255, 255, 255, 0.045);
        backdrop-filter: blur(18px) saturate(140%);
        -webkit-backdrop-filter: blur(18px) saturate(140%);
        border: 1px solid rgba(255, 255, 255, 0.12);
        border-radius: 16px;
        padding: 16px 18px;
        box-shadow: 0 8px 28px rgba(0, 0, 0, 0.22);
    }
    .glass-bubble-title {
        font-size: 15px;
        font-weight: 600;
        color: #F8FAFC;
        margin-bottom: 6px;
    }
    .glass-bubble-meta {
        font-size: 12px;
        color: #93C5FD;
        margin-bottom: 10px;
        line-height: 1.4;
    }
    .glass-bubble-body {
        font-size: 13.5px;
        color: #E2E8F0;
        line-height: 1.55;
        white-space: normal;
        word-break: break-word;
    }
    .glass-kv {
        display: flex;
        justify-content: space-between;
        gap: 12px;
        font-size: 13px;
        padding: 4px 0;
        border-bottom: 1px solid rgba(255, 255, 255, 0.06);
    }
    .glass-kv:last-child {
        border-bottom: none;
    }
    .glass-kv span:first-child {
        color: #94A3B8;
    }
    .glass-kv span:last-child {
        color: #F1F5F9;
        font-weight: 500;
    }

    /* Badges stade / secteur */
    .glass-badge {
        display: inline-block;
        padding: 3px 10px;
        border-radius: 999px;
        font-size: 12px;
        font-weight: 500;
        background: rgba(255, 255, 255, 0.08);
        border: 1px solid rgba(255, 255, 255, 0.14);
        margin-right: 6px;
    }

    /* Sidebar translucide */
    section[data-testid="stSidebar"] {
        background: rgba(15, 20, 30, 0.65);
        backdrop-filter: blur(22px);
        -webkit-backdrop-filter: blur(22px);
        border-right: 1px solid rgba(255, 255, 255, 0.08);
    }

    /* Métriques KPI en cartes */
    div[data-testid="stMetric"] {
        background: rgba(255, 255, 255, 0.04);
        border: 1px solid rgba(255, 255, 255, 0.10);
        border-radius: 14px;
        padding: 14px 16px;
        backdrop-filter: blur(14px);
    }

    /* Onglets épurés */
    .stTabs [data-baseweb="tab-list"] {
        gap: 8px;
        border-bottom: 1px solid rgba(255, 255, 255, 0.08);
    }
    .stTabs [data-baseweb="tab"] {
        background: rgba(255, 255, 255, 0.03);
        border-radius: 10px 10px 0 0;
        padding: 8px 18px;
        border: 1px solid rgba(255, 255, 255, 0.06);
    }
    .stTabs [aria-selected="true"] {
        background: rgba(255, 255, 255, 0.10) !important;
        border-bottom: 2px solid #38BDF8 !important;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


TICKERS: dict[str, str] = {
    "CAC 40": "^FCHI",
    "S&P 500": "^GSPC",
    "Nasdaq": "^IXIC",
    "Taux US 10 ans": "^TNX",
    "EUR/USD": "EURUSD=X",
}

RSS_FEEDS: dict[str, str] = {
    "EU-Startups": "https://www.eu-startups.com/feed/",
    "TechCrunch Venture": "https://techcrunch.com/category/venture/feed/",
    "FrenchWeb": "https://www.frenchweb.fr/feed/",
    "Tech.eu": "https://tech.eu/feed/",
}


# ==============================================================================
# 1B. ACCÈS DISCRET ONGLET 3 & EXTRACTION SOURCES ONGLET 2
# ==============================================================================
def _get_configured_value(*keys: str) -> str:
    for key in keys:
        try:
            if key in st.secrets:
                val = str(st.secrets[key]).strip()
                if val:
                    return val
        except Exception:
            pass
        env_val = os.getenv(key, "").strip()
        if env_val:
            return env_val
    return ""


def _is_valid_api_key_format(value: str) -> bool:
    v = value.strip()
    return len(v) >= 20 and not any(ch.isspace() for ch in v)


def _matches_secret(candidate: str, expected: str) -> bool:
    if not candidate or not expected:
        return False
    return hmac.compare_digest(candidate.encode("utf-8"), expected.encode("utf-8"))


def _is_tab3_unlocked(active_api_key: str) -> bool:
    if st.session_state.get("tab3_unlocked", False):
        return True
    configured_key = _get_configured_value("GEMINI_API_KEY", "GOOGLE_API_KEY")
    if configured_key and _is_valid_api_key_format(configured_key):
        return True
    if active_api_key and _is_valid_api_key_format(active_api_key):
        return True
    return False


def _normalize_http_url(raw: Any) -> str:
    if raw is None or (isinstance(raw, float) and pd.isna(raw)):
        return ""
    s = str(raw).strip()
    if not s or s.upper() in {"N/A", "NA", "NONE", "NULL"}:
        return ""
    if s.startswith("http://") or s.startswith("https://"):
        return s
    return ""


def extract_tab2_source_urls(
    articles: list[dict[str, str]],
    deals_df: pd.DataFrame | None = None,
) -> list[str]:
    seen: set[str] = set()
    urls: list[str] = []

    for art in articles or []:
        if not isinstance(art, dict):
            continue
        for field in ("url", "link"):
            u = _normalize_http_url(art.get(field))
            if u and u not in seen:
                seen.add(u)
                urls.append(u)
                break

    if deals_df is not None and not deals_df.empty:
        for row in deals_df.to_dict(orient="records"):
            for field in ("source_url", "url", "link"):
                u = _normalize_http_url(row.get(field))
                if u and u not in seen:
                    seen.add(u)
                    urls.append(u)
                    break

    return urls


def render_tab2_copy_sources_panel(urls: list[str]) -> None:
    if not urls:
        st.caption("Aucun lien disponible dans les données chargées de cet onglet.")
        return

    payload = "\n".join(urls)
    escaped_textarea = html.escape(payload, quote=True)

    components.html(
        f"""
        <div style="display:flex;align-items:center;gap:10px;font-family:-apple-system,sans-serif;">
          <button
            id="copy-sources-btn"
            type="button"
            style="
              padding:0.45rem 0.9rem;
              border-radius:10px;
              border:1px solid rgba(255,255,255,0.18);
              background:rgba(56,189,248,0.16);
              color:#F8FAFC;
              font-size:0.875rem;
              font-weight:500;
              cursor:pointer;
            "
          >
            Copier les liens ({len(urls)})
          </button>
          <span id="copy-sources-status" style="font-size:0.82rem;color:#94A3B8;"></span>
        </div>
        <textarea id="sources-clipboard-buffer" style="position:fixed;left:-9999px;top:-9999px;">{escaped_textarea}</textarea>
        <script>
          const btn = document.getElementById("copy-sources-btn");
          const status = document.getElementById("copy-sources-status");
          const buffer = document.getElementById("sources-clipboard-buffer");
          btn.addEventListener("click", async () => {{
            const text = buffer.value;
            try {{
              if (navigator.clipboard && window.isSecureContext) {{
                await navigator.clipboard.writeText(text);
                status.textContent = "Copié";
                return;
              }}
              throw new Error("clipboard unavailable");
            }} catch (_) {{
              try {{
                buffer.style.position = "static";
                buffer.select();
                document.execCommand("copy");
                buffer.style.position = "fixed";
                status.textContent = "Copié (secours)";
              }} catch (__) {{
                buffer.style.position = "fixed";
                status.textContent = "Copie bloquée : utilise le bloc ci-dessous";
              }}
            }}
          }});
        </script>
        """,
        height=46,
    )

    with st.expander(f"Liens sources ({len(urls)})", expanded=False):
        st.code(payload, language="text")
        st.download_button(
            label="Télécharger sources_onglet2.txt",
            data=payload.encode("utf-8"),
            file_name="sources_onglet2.txt",
            mime="text/plain",
            key="download_sources_tab2",
        )


# ==============================================================================
# 2. FONCTIONS QUANTITATIVES (MACRO & ASSET MANAGEMENT)
# ==============================================================================
@st.cache_data(ttl=3600)
def fetch_market_data(period: str = "1y") -> pd.DataFrame:
    series_map: dict[str, pd.Series] = {}

    for label, symbol in TICKERS.items():
        df = yf.download(
            symbol,
            period=period,
            interval="1d",
            auto_adjust=True,
            progress=False,
        )
        if df is None or df.empty or "Close" not in df.columns:
            continue

        close_col = df["Close"]
        if isinstance(close_col, pd.DataFrame):
            close_col = close_col.iloc[:, 0]

        s = pd.to_numeric(close_col, errors="coerce").dropna()
        idx = pd.to_datetime(s.index)
        if getattr(idx, "tz", None) is not None:
            idx = idx.tz_localize(None)
        s.index = idx
        s = s[~s.index.duplicated(keep="last")].sort_index()
        if not s.empty:
            series_map[label] = s

    if not series_map:
        return pd.DataFrame()

    # Union des dates sans ffill() global pour préserver l'historique réel de chaque actif
    return pd.DataFrame(series_map).sort_index()


def compute_macro_metrics(close_df: pd.DataFrame, rf_annual: float = 0.03) -> pd.DataFrame:
    if close_df is None or close_df.empty:
        return pd.DataFrame()
    rows: list[dict[str, Any]] = []
    for col in close_df.columns:
        series = pd.to_numeric(close_df[col], errors="coerce").dropna()
        if len(series) < 30:
            continue
        last_val = float(series.iloc[-1])
        base_5d = float(series.iloc[-6]) if len(series) >= 6 else np.nan
        ret_5d = ((last_val - base_5d) / base_5d) * 100.0 if (len(series) >= 6 and pd.notna(base_5d) and base_5d != 0) else np.nan
        daily_ret = series.pct_change().dropna()
        ann_return = float(daily_ret.mean() * 252.0) if not daily_ret.empty else np.nan
        ann_vol = float(daily_ret.std(ddof=1) * np.sqrt(252.0)) if len(daily_ret) > 1 else np.nan
        sharpe = (ann_return - rf_annual) / ann_vol if (pd.notna(ann_return) and pd.notna(ann_vol) and ann_vol > 0) else np.nan

        if col == "Taux US 10 ans":
            var_bps = round((last_val - base_5d) * 100.0, 0) if (len(series) >= 6 and pd.notna(base_5d)) else None
            rows.append({
                "Actif": col,
                "Dernier": round(last_val, 2),
                "Var. 5 séances": f"{int(var_bps):+d} bps" if var_bps is not None else None,
                "Var. 5 séances (%)": None,
                "Rend. Ann. (%)": None,
                "Vol. Ann. (%)": round(ann_vol * 100.0, 2) if pd.notna(ann_vol) else None,
                "Sharpe (simplifié)": None,
            })
        elif col == "EUR/USD":
            rows.append({
                "Actif": col,
                "Dernier": round(last_val, 4),
                "Var. 5 séances (%)": round(ret_5d, 2) if pd.notna(ret_5d) else None,
                "Rend. Ann. (%)": None,
                "Vol. Ann. (%)": round(ann_vol * 100.0, 2) if pd.notna(ann_vol) else None,
                "Sharpe (simplifié)": None,
            })
        else:
            rows.append({
                "Actif": col,
                "Dernier": round(last_val, 2),
                "Var. 5 séances (%)": round(ret_5d, 2) if pd.notna(ret_5d) else None,
                "Rend. Ann. (%)": round(ann_return * 100.0, 2) if pd.notna(ann_return) else None,
                "Vol. Ann. (%)": round(ann_vol * 100.0, 2) if pd.notna(ann_vol) else None,
                "Sharpe (simplifié)": round(sharpe, 2) if pd.notna(sharpe) else None,
            })
    return pd.DataFrame(rows)


def simulate_60_40_portfolio(close_df: pd.DataFrame) -> pd.Series:
    equity_cols = [c for c in ["CAC 40", "S&P 500", "Nasdaq"] if c in close_df.columns]
    eq_df = close_df[equity_cols].ffill().dropna(how="all")
    eq_first = eq_df.bfill().iloc[0]
    eq_norm = eq_df.div(eq_first) * 100.0
    eq_index = eq_norm.mean(axis=1)

    bond_ret = np.random.default_rng(42).normal(
        0.035 / 252.0, 0.0025, size=len(eq_index)
    )
    bond_index = pd.Series(100.0 * np.cumprod(1.0 + bond_ret), index=eq_index.index)

    return 0.60 * eq_index + 0.40 * bond_index


# ==============================================================================
# 3. FONCTIONS D'AFFICHAGE LIQUID GLASS (ONGLETS 1 & 2)
# ==============================================================================
def render_macro_glass(metrics_df: pd.DataFrame) -> None:
    if metrics_df is None or metrics_df.empty:
        return
    cards: list[str] = []
    for row in metrics_df.to_dict(orient="records"):
        actif = html.escape(str(row.get("Actif", "Indicateur")), quote=True)
        kv_rows = []
        for k, v in row.items():
            if k == "Actif":
                continue
            val_txt = "—" if v is None or (isinstance(v, float) and np.isnan(v)) else str(v)
            kv_rows.append(
                f'<div class="glass-kv"><span>{html.escape(str(k), quote=True)}</span>'
                f'<span>{html.escape(val_txt, quote=True)}</span></div>'
            )
        cards.append(
            f'<div class="glass-bubble">'
            f'<div class="glass-bubble-title">{actif}</div>'
            f'{"".join(kv_rows)}'
            f'</div>'
        )
    st.markdown(f'<div class="glass-grid">{"".join(cards)}</div>', unsafe_allow_html=True)


def render_deals_glass(deals_df: pd.DataFrame) -> None:
    if deals_df is None or deals_df.empty:
        return
    cards: list[str] = []
    for row in deals_df.to_dict(orient="records"):
        startup = html.escape(str(row.get("entreprise") or row.get("startup") or "Deal"), quote=True)
        montant = html.escape(str(row.get("montant", "N/A")), quote=True)
        stade = html.escape(str(row.get("stade", "N/A")), quote=True)
        secteur = html.escape(str(row.get("secteur", "N/A")), quote=True)
        fonds = html.escape(str(row.get("fonds_meneurs", "N/A")), quote=True)
        these = html.escape(str(row.get("these_1_phrase", row.get("Thèse d'investissement", ""))), quote=True)
        cards.append(
            f'<div class="glass-bubble">'
            f'<div class="glass-bubble-title">{startup}</div>'
            f'<div class="glass-bubble-meta">'
            f'<span class="glass-badge">{montant}</span>'
            f'<span class="glass-badge">{stade}</span>'
            f'<span class="glass-badge">{secteur}</span>'
            f'</div>'
            f'<div class="glass-bubble-body"><strong>Fonds meneurs :</strong> {fonds}</div>'
            f'<div class="glass-bubble-body" style="margin-top:6px;"><strong>Thèse d&#39;investissement :</strong> {these}</div>'
            f'</div>'
        )
    st.markdown(f'<div class="glass-grid">{"".join(cards)}</div>', unsafe_allow_html=True)


# ==============================================================================
# 4. FONCTIONS VENTURE CAPITAL (RSS + GEMINI SDK OFFICIEL)
# ==============================================================================
@st.cache_data(ttl=1800, show_spinner=False)
def fetch_rss_articles(max_per_feed: int = 20) -> list[dict[str, str]]:
    import ssl
    import urllib.request
    import certifi

    articles: list[dict[str, str]] = []
    ctx = ssl.create_default_context(cafile=certifi.where())
    headers = {"User-Agent": "Mozilla/5.0"}
    seen_titles: set[str] = set()
    for source, url in RSS_FEEDS.items():
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=10, context=ctx) as resp:
                parsed = feedparser.parse(resp.read())
        except Exception:
            continue
        for entry in parsed.entries[:max_per_feed]:
            title = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", entry.get("title", ""))).strip()
            norm = re.sub(r"\W+", "", title.lower())
            if not norm or norm in seen_titles:
                continue
            seen_titles.add(norm)
            raw_content = entry.content[0].get("value", "") if entry.get("content") else ""
            summary_raw = raw_content or entry.get("summary", entry.get("description", ""))
            summary_clean = " ".join(re.sub(r"<[^>]+>", " ", summary_raw).split()).strip()
            articles.append(
                {
                    "source": source,
                    "title": title,
                    "link": entry.get("link", "").strip(),
                    "summary": summary_clean[:700],
                }
            )
    return articles


def get_gemini_client(api_key: str) -> genai.Client:
    return genai.Client(api_key=api_key.strip())


def extract_vc_deals(client: genai.Client, articles: list[dict[str, str]]) -> pd.DataFrame:
    if not articles:
        return pd.DataFrame()
    compact_articles = [
        {"title": a["title"], "summary": a["summary"][:280], "link": a["link"]}
        for a in articles[:25]
    ]
    prompt = (
        "Extract European Venture Capital financing rounds and M&A/exit deals from these RSS items. "
        "Return ONLY a valid JSON array of objects with exact keys: "
        "entreprise, montant, devise, stade, fonds_meneurs, secteur, is_public, these_1_phrase, source_url. "
        "Strict rules: "
        "1) Write these_1_phrase and stade in institutional English (no French-English mix). "
        "2) Single-stage rule: NEVER use hybrid labels like 'Series E / M&A'. Classify by the single most recent primary event "
        "(e.g., 'Seed', 'Series A', 'Series B', 'Non-dilutive financing', 'M&A / Acquisition', 'Exit'). "
        "3) Amount isolation: if the primary event is M&A / Acquisition or an unpriced takeover rumor, set montant to 'N/A'. "
        "Do NOT put a past financing round amount in montant (mention historical rounds only briefly in these_1_phrase). "
        "4) Public status: set is_public to true if the company is publicly listed (default false). "
        "5) Keep the original currency symbol/code in devise when stated (e.g., 'EUR', 'USD', 'GBP'), or 'N/A'. "
        "6) Use 'N/A' for unknown fields.\n\n"
        + json.dumps(compact_articles, ensure_ascii=False)
    )
    response = client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=prompt,
        config=types.GenerateContentConfig(
            temperature=0.1,
            response_mime_type="application/json",
        ),
    )
    raw = (response.text or "").strip()
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw)
    try:
        data = json.loads(raw)
    except Exception:
        match = re.search(r"\[.*\]", raw, re.DOTALL)
        data = json.loads(match.group(0)) if match else []
    if not isinstance(data, list):
        return pd.DataFrame()
    df = pd.DataFrame(data)
    if not df.empty and "is_public" not in df.columns:
        df["is_public"] = False
    return df


def _parse_amount_to_millions(raw_amount: Any) -> float | None:
    if raw_amount is None:
        return None
    s = str(raw_amount).strip()
    if not s or s.upper() in {"N/A", "NA", "NONE", "UNDISCLOSED", "UNDISCLOSED AMOUNT"}:
        return None
    m = re.search(r"([0-9]+(?:[.,][0-9]+)?)", s.replace(" ", ""))
    if not m:
        return None
    val = float(m.group(1).replace(",", "."))
    low = s.lower()
    if any(tok in low for tok in ("billion", "bn", "mds", "milliard")) or re.search(r"(?<![a-z])b(?![a-z])", low):
        val *= 1000.0
    elif any(tok in low for tok in ("thousand", "k")) and "million" not in low:
        val /= 1000.0
    return val


def _format_deal_amount(raw_amount: Any, currency: Any) -> str | None:
    val = _parse_amount_to_millions(raw_amount)
    if val is None:
        return None
    cur = str(currency or "").strip().upper()
    raw_s = str(raw_amount or "").lower()
    if cur in {"EUR", "€"} or "€" in raw_s or "eur" in raw_s:
        sym = "€"
    elif cur in {"USD", "$"} or "$" in raw_s or "usd" in raw_s:
        sym = "$"
    elif cur in {"GBP", "£"} or "£" in raw_s or "gbp" in raw_s:
        sym = "£"
    else:
        sym = ""

    if val >= 1000.0:
        b_val = val / 1000.0
        num_str = f"{b_val:.2f}".rstrip("0").rstrip(".")
        unit = "B"
    else:
        num_str = f"{val:.2f}".rstrip("0").rstrip(".")
        unit = "M"

    return f"{sym}{num_str}{unit}" if sym else f"{num_str}{unit}"


def _is_ma_stage(stage: str) -> bool:
    s = (stage or "").lower()
    return any(k in s for k in ("m&a", "acquisition", "acquire", "exit", "buyout", "takeover"))


def prepare_deals_payload(deals_df: pd.DataFrame) -> dict[str, list[dict[str, Any]]]:
    if deals_df is None or deals_df.empty:
        return {"vc_deals": [], "ma_deals": []}
    seen: set[str] = set()
    vc_items: list[tuple[float, dict[str, Any]]] = []
    ma_items: list[dict[str, Any]] = []

    for _, row in deals_df.iterrows():
        company = str(row.get("entreprise") or row.get("company") or "").strip()
        if not company:
            continue
        key = re.sub(r"[^a-z0-9]", "", company.lower())
        if key in seen:
            continue
        seen.add(key)

        stage = str(row.get("stade", "N/A")).strip() or "N/A"
        is_public = bool(row.get("is_public", False))
        leads_raw = str(row.get("fonds_meneurs", "N/A")).strip()
        leads = None if (not leads_raw or leads_raw.upper() in {"N/A", "NA", "NONE"}) else leads_raw
        thesis = str(row.get("these_1_phrase", "")).strip()
        raw_amt = row.get("montant", "N/A")
        currency = row.get("devise", "")

        amt_num = _parse_amount_to_millions(raw_amt)
        amt_fmt = _format_deal_amount(raw_amt, currency)

        if _is_ma_stage(stage):
            ma_items.append({
                "company": company,
                "stage": stage,
                "amount": amt_fmt,
                "amount_status": "disclosed" if amt_fmt else "undisclosed amount",
                "is_public": is_public,
                "acquirer_or_advisor": leads,
                "thesis": thesis,
            })
        else:
            vc_items.append((
                amt_num if amt_num is not None else -1.0,
                {
                    "company": company,
                    "stage": stage,
                    "amount": amt_fmt,
                    "amount_status": "disclosed" if amt_fmt else "undisclosed amount",
                    "is_public": is_public,
                    "leads": leads,
                    "thesis": thesis,
                },
            ))

    vc_items.sort(key=lambda t: t[0], reverse=True)
    return {
        "vc_deals": [item for _, item in vc_items],
        "ma_deals": ma_items,
    }


def format_macro_payload(macro_df: pd.DataFrame) -> list[dict[str, Any]]:
    if macro_df is None or macro_df.empty:
        return []
    label_map = {
        "CAC 40": "CAC 40",
        "S&P 500": "S&P 500",
        "Nasdaq": "Nasdaq",
        "Taux US 10 ans": "US 10-Year Treasury Yield",
        "EUR/USD": "EUR/USD",
    }
    formatted: list[dict[str, Any]] = []
    for row in macro_df.to_dict(orient="records"):
        asset_raw = str(row.get("Actif", "")).strip()
        asset = label_map.get(asset_raw, asset_raw)
        out: dict[str, Any] = {"Asset": asset}
        for k, v in row.items():
            if k == "Actif":
                continue
            if isinstance(v, float) and not pd.isna(v):
                if asset == "US 10-Year Treasury Yield" and "Rend" in k:
                    continue
                if "%" in k or "Vol" in k or "Rend" in k:
                    sign = "+" if ("Var" in k and v > 0) else ""
                    out[k] = f"{sign}{v:.2f}%"
                elif "Dernier" in k:
                    if asset == "EUR/USD":
                        out[k] = f"{v:,.4f}"
                    elif asset == "US 10-Year Treasury Yield":
                        out[k] = f"{v:.2f}%"
                    else:
                        out[k] = f"{v:,.2f}"
                else:
                    out[k] = round(v, 2)
            else:
                out[k] = v
        formatted.append(out)
    return formatted


def generate_linkedin_newsletter(
    client: genai.Client,
    macro_df: pd.DataFrame,
    deals_df: pd.DataFrame,
    issue_number: int = 1,
    period_label: str = "the last 5 trading sessions",
) -> str:
    macro_payload = format_macro_payload(macro_df)
    deals_payload = prepare_deals_payload(deals_df)

    prompt = f"""You are an institutional financial editor. Write the LinkedIn newsletter 'Market & VC Pulse #{issue_number}' 100% in institutional English (section headers, macro commentary, VC/Corporate Finance bridge, disclaimer, and About block). Zero hype, zero emojis, Financial Times tone.

Strict rules:
1. Period & formatting: explicitly reference {period_label} in English (never French). Use US thousands commas and no space before % (e.g., 7,346.41, +6.57%). Use exact English asset names from MACRO_DATA (including "US 10-Year Treasury Yield").
2. Anti-duplication: each company must appear AT MOST ONCE across the entire newsletter.
   - Venture Capital & Structured Finance: vc_deals ONLY, sorted in descending ticket order (undisclosed amounts last).
   - M&A & Exits: ma_deals ONLY.
3. Strict amount & status template (NO hardcoded "(undisclosed amount)" after disclosed amounts):
   - If amount is non-null (e.g., €23M, $1.5B), print ONLY that amount — NEVER append "(undisclosed amount)".
   - If amount is null / N/A, write "(undisclosed amount)".
   - If is_public is true, append " (publicly listed)" immediately after the company name (apply to BOTH VC and M&A, e.g., Einride (publicly listed), Criteo (publicly listed)).
   - In M&A & Exits, NEVER use "led by". Use "acquired by <name>" for confirmed acquisitions and "bid by <name>" or "exclusive buyout talks with <name>" for unconfirmed bids/rumors.
   - In VC, if leads is null, omit investor mentions completely.
4. Asset class rigor:
   - US 10-Year Treasury Yield: report level (%) and bps change only (no annualized return, no Sharpe).
   - EUR/USD: report level and % change only (no annualized return, no Sharpe).
   - Never confuse policy rates with 10Y sovereign yields; always use "annualized volatility".
5. Structure:
   - Title: Market & VC Pulse #{issue_number} — ...
   - Key takeaway (1 sentence).
   - Markets (Asset Management): CAC 40, S&P 500, Nasdaq, US 10-Year Treasury Yield, EUR/USD.
   - Venture Capital & Structured Finance.
   - M&A & Exits.
   - Macro / Corporate Finance Bridge (2-3 nuanced lines).
   - Disclaimer: brief non-investment-advice note.
   - Exact About block:
     "About: Third-year Economics & Management undergraduate at the University of Bordeaux, seeking a Summer 2027 internship followed by a 24-month apprenticeship (alternance) starting September 2027 in Asset Management, Corporate Finance, or Venture Capital. Feel free to reach out to connect."

MACRO_DATA: {json.dumps(macro_payload, ensure_ascii=False)}
DEALS_DATA: {json.dumps(deals_payload, ensure_ascii=False)}"""

    response = client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=prompt,
        config=types.GenerateContentConfig(temperature=0.15),
    )
    return (response.text or "").strip()


# ==============================================================================
# 5. BARRE LATÉRALE (CLÉ API + CODE D'ACCÈS DISCRET + PARAMÈTRES)
# ==============================================================================
with st.sidebar:
    st.session_state.setdefault("tab3_unlocked", False)

    access_code_input = st.text_input(
        "Code / Clé API",
        value="",
        type="password",
        key="access_code_input",
        help="Accès réservé",
    )
    configured_code = _get_configured_value("NEWSLETTER_ACCESS_CODE", "ACCESS_CODE")
    configured_key = _get_configured_value("GEMINI_API_KEY", "GOOGLE_API_KEY")

    candidate = access_code_input.strip()
    if candidate:
        if (configured_code and _matches_secret(candidate, configured_code)) or (
            configured_key and _matches_secret(candidate, configured_key)
        ):
            st.session_state["tab3_unlocked"] = True
        elif _is_valid_api_key_format(candidate):
            st.session_state["session_gemini_api_key"] = candidate
            st.session_state["tab3_unlocked"] = True

    with st.expander("⚙️ Paramètres & accès IA", expanded=False):
        default_key = candidate if _is_valid_api_key_format(candidate) else (
            str(st.session_state.get("session_gemini_api_key", "")) or configured_key
        )
        api_key_input = st.text_input(
            "Clé API Google AI Studio",
            value=default_key,
            type="password",
            help="Saisie en mémoire uniquement. Prioritaire sur les Secrets Streamlit si renseignée.",
        )
        if api_key_input.strip():
            st.session_state["session_gemini_api_key"] = api_key_input.strip()
            if _is_valid_api_key_format(api_key_input):
                st.session_state["tab3_unlocked"] = True
        rf_pct = st.slider(
            "Taux sans risque simplifié (%)",
            min_value=0.0,
            max_value=6.0,
            value=3.0,
            step=0.25,
        )
        issue_num = st.number_input(
            "Numéro de newsletter",
            min_value=1,
            value=1,
            step=1,
            key="sidebar_issue_num",
        )


# ==============================================================================
# 6. EN-TÊTE & ONGLETS DYNAMIQUES
# ==============================================================================
st.title("European VC & Macro Weekly Tracker")
st.caption("Terminal léger AM / VC — Données marché (yfinance), Deal Flow RSS & synthèse Gemini")

close_df = fetch_market_data(period="1y")
if close_df.empty:
    st.error("Impossible de récupérer les données de marché pour le moment.")
    st.stop()

metrics_df = compute_macro_metrics(close_df, rf_annual=rf_pct / 100.0)
st.session_state["macro_df"] = metrics_df

active_key = (api_key_input.strip() or str(st.session_state.get("session_gemini_api_key", "")).strip())
show_tab3 = _is_tab3_unlocked(active_key)

tab_labels = [
    "1. Macro & Asset Management",
    "2. Deal Flow Venture Capital",
]
if show_tab3:
    tab_labels.append("3. Newsletter LinkedIn (1-clic)")

tabs = st.tabs(tab_labels)
tab1, tab2 = tabs[0], tabs[1]
tab3 = tabs[2] if show_tab3 else None

# --- ONGLET 1 : MACRO ---
with tab1:
    kpi_cols = st.columns(len(metrics_df))
    for idx, row in metrics_df.iterrows():
        col = kpi_cols[idx % len(kpi_cols)]
        if row["Actif"] == "Taux US 10 ans":
            delta_txt = row.get("Var. 5 séances")
        else:
            val = row.get("Var. 5 séances (%)")
            delta_txt = f"{val}%" if val is not None and pd.notna(val) else None
        col.metric(label=row["Actif"], value=row["Dernier"], delta=delta_txt)

    render_macro_glass(metrics_df)

    norm_cols = [c for c in ["CAC 40", "S&P 500", "Nasdaq", "EUR/USD"] if c in close_df.columns]
    norm_df = close_df[norm_cols].ffill().dropna(how="all")
    norm_df = norm_df.div(norm_df.bfill().iloc[0]) * 100.0
    fig_norm = px.line(norm_df, title="Performance normalisée sur 1 an (Base 100)")
    st.plotly_chart(fig_norm, use_container_width=True)

    port_60_40 = simulate_60_40_portfolio(close_df)
    fig_port = go.Figure()
    fig_port.add_trace(go.Scatter(x=port_60_40.index, y=port_60_40.values, name="Portefeuille 60/40 (Base 100)"))
    if "S&P 500" in norm_df.columns:
        fig_port.add_trace(go.Scatter(x=norm_df.index, y=norm_df["S&P 500"], name="S&P 500 (Base 100)"))
    fig_port.update_layout(title="Simulateur 60% Actions / 40% proxy obligataire (Base 100)")
    st.plotly_chart(fig_port, use_container_width=True)

# --- ONGLET 2 : DEAL FLOW VC ---
with tab2:
    articles = fetch_rss_articles()
    st.write(f"**{len(articles)}** articles récents aspirés (EU-Startups, TechCrunch Venture, FrenchWeb, Tech.eu).")

    with st.expander("Voir les titres des articles"):
        for a in articles:
            st.write("-", a.get("title", a) if isinstance(a, dict) else a)

    col_btn, col_reset, col_fallback = st.columns([1, 0.7, 2.3])
    with col_btn:
        extract_clicked = st.button("Extraire les levées de fonds (Gemini)", type="primary")
    with col_reset:
        if st.button("Réinitialiser"):
            for k in ("vc_deals", "vc_deals_done", "vc_deals_error"):
                st.session_state.pop(k, None)
            st.rerun()
    with col_fallback:
        fallback_json = st.text_area(
            "Secours manuel (coller un JSON de deals si pas de clé API)",
            height=70,
            placeholder='[{"startup":"Mistral","montant":"N/A","stade":"N/A","fonds_meneurs":"N/A","secteur":"IA","these_1_phrase":"..."}]',
        )

    if extract_clicked:
        if not active_key:
            st.warning("Aucune clé API saisie : renseigne ta clé dans la barre latérale ou utilise le secours JSON.")
        else:
            with st.spinner("Analyse des flux RSS par Gemini 3.5 Flash-Lite..."):
                try:
                    client = get_gemini_client(active_key)
                    deals = extract_vc_deals(client, articles)
                    if not deals.empty or st.session_state.get("vc_deals", pd.DataFrame()).empty:
                        st.session_state["vc_deals"] = deals
                    st.session_state["vc_deals_done"] = True
                    st.session_state.pop("vc_deals_error", None)
                except Exception as e:
                    st.session_state["vc_deals_error"] = str(e)

    if fallback_json.strip() and not st.session_state.get("vc_deals_done") and "vc_deals" not in st.session_state:
        try:
            st.session_state["vc_deals"] = pd.DataFrame(json.loads(fallback_json))
            st.session_state["vc_deals_done"] = True
            st.session_state.pop("vc_deals_error", None)
        except json.JSONDecodeError:
            st.error("JSON de secours invalide.")

    if st.session_state.get("vc_deals_error"):
        st.error(f"Erreur Gemini : {st.session_state['vc_deals_error']}")

    deals_df = st.session_state.get("vc_deals", pd.DataFrame())
    if not deals_df.empty:
        render_deals_glass(deals_df)
        with st.expander("Voir le tableau brut"):
            st.dataframe(
                deals_df.rename(columns={"these_1_phrase": "Thèse d'investissement"}),
                use_container_width=True,
                hide_index=True,
            )
    elif st.session_state.get("vc_deals_done"):
        st.info("Extraction terminée : aucune levée de fonds détectée dans ces articles.")
    else:
        st.info("Lance l'extraction pour afficher les levées de fonds.")

    tab2_urls = extract_tab2_source_urls(articles, deals_df if isinstance(deals_df, pd.DataFrame) else None)
    render_tab2_copy_sources_panel(tab2_urls)

# --- ONGLET 3 : NEWSLETTER LINKEDIN (INSTANCIÉ UNIQUEMENT SI AUTORISÉ) ---
if tab3 is not None:
    with tab3:
        st.markdown("### Newsletter LinkedIn")
        st.caption("Génère ton édition hebdomadaire prête à publier (format AM / VC).")

        if st.button("Générer la newsletter", type="primary", use_container_width=False):
            if not active_key:
                st.warning("Entre ta clé API Gemini dans « Paramètres & accès IA ».")
            else:
                with st.spinner("Rédaction en cours..."):
                    client = get_gemini_client(active_key)
                    newsletter = generate_linkedin_newsletter(
                        client,
                        macro_df=st.session_state.get("macro_df", pd.DataFrame()),
                        deals_df=st.session_state.get("vc_deals", pd.DataFrame()),
                        period_label=f"the last 5 trading sessions ended {close_df.index.max().strftime('%B %d, %Y')}",
                        issue_number=int(issue_num),
                    )
                    st.session_state["newsletter_text"] = newsletter

        if st.session_state.get("newsletter_text"):
            st.markdown(
                f'<div class="glass-card" style="white-space:pre-wrap; line-height:1.6;">{html.escape(str(st.session_state["newsletter_text"]), quote=True)}</div>',
                unsafe_allow_html=True,
            )
