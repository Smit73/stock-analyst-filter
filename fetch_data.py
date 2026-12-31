import random
import time
from io import StringIO
from urllib.parse import quote

import pandas as pd
import requests
import yfinance as yf

# Wikimedia's User-Agent Policy blocks spoofed browser UAs from cloud IPs with HTTP 429.
# Use an honest identifying User-Agent and the official MediaWiki Action API.
WIKI_HEADERS = {
    "User-Agent": (
        "StockAnalystFilter/1.0 "
        "(https://github.com/Smit73/stock-analyst-filter) python-requests"
    ),
    "Accept": "application/json,text/html;q=0.9,*/*;q=0.8",
}

WIKI_API_URL = "https://en.wikipedia.org/w/api.php"
WIKI_SESSION = requests.Session()
WIKI_SESSION.headers.update(WIKI_HEADERS)


def _request_with_backoff(url, params=None, max_attempts=3):
    """Performs a polite GET request with retry/backoff for HTTP 429 and transient 5xx."""
    last_exc = None
    for attempt in range(max_attempts):
        try:
            response = WIKI_SESSION.get(url, params=params, timeout=25)
            if response.status_code in (429, 500, 502, 503, 504):
                retry_after = response.headers.get("Retry-After")
                wait_seconds = (
                    float(retry_after)
                    if retry_after and retry_after.isdigit()
                    else float(2 ** (attempt + 1))
                )
                if attempt < max_attempts - 1:
                    time.sleep(min(wait_seconds, 15.0))
                    continue
            response.raise_for_status()
            return response
        except Exception as exc:
            last_exc = exc
            if attempt < max_attempts - 1:
                time.sleep(float(2 ** (attempt + 1)))
    raise last_exc


def _fetch_wiki_tables(page_title):
    """Fetches HTML tables for a Wikipedia page via the MediaWiki Action API with HTML fallback."""
    api_params = {
        "action": "parse",
        "page": page_title,
        "prop": "text",
        "redirects": "1",
        "format": "json",
    }
    try:
        response = _request_with_backoff(WIKI_API_URL, params=api_params)
        payload = response.json()
        html = payload.get("parse", {}).get("text", {}).get("*")
        if html:
            return pd.read_html(StringIO(html))
    except Exception as api_err:
        print(f"MediaWiki API fallback for '{page_title}': {api_err}")

    direct_url = f"https://en.wikipedia.org/wiki/{quote(page_title, safe='/_()-')}"
    response = _request_with_backoff(direct_url)
    return pd.read_html(StringIO(response.text))


def _extract_tickers_from_tables(tables, candidate_cols, min_rows=10, suffix=""):
    """Finds the constituent table containing one of candidate_cols and normalizes ticker strings."""
    for df in tables:
        if len(df) < min_rows:
            continue
        col = next((name for name in candidate_cols if name in df.columns), None)
        if not col:
            continue

        tickers = []
        for raw in df[col].dropna().tolist():
            t = str(raw).strip()
            if not t or t.lower() == "nan":
                continue
            # Yahoo Finance uses dashes for share classes (e.g. BRK.B -> BRK-B, TECK.B -> TECK-B.TO).
            t = t.replace(".", "-")
            if suffix and not t.endswith(suffix):
                t = f"{t}{suffix}"
            tickers.append(t)

        if tickers:
            return tickers

    return []


def get_sp500_tickers():
    """Scrapes S&P 500 constituent tickers from Wikipedia."""
    try:
        tables = _fetch_wiki_tables("List_of_S&P_500_companies")
        return _extract_tickers_from_tables(tables, ["Symbol", "Ticker"], min_rows=400)
    except Exception as e:
        print(f"Error getting S&P 500 list: {e}")
        return []


def get_nasdaq100_tickers():
    """Scrapes Nasdaq-100 constituent tickers from Wikipedia."""
    for page_title in ("List_of_NASDAQ-100_companies", "Nasdaq-100"):
        try:
            tables = _fetch_wiki_tables(page_title)
            tickers = _extract_tickers_from_tables(
                tables, ["Ticker", "Symbol", "Ticker symbol"], min_rows=80
            )
            if tickers:
                return tickers
        except Exception as e:
            print(f"Error getting Nasdaq-100 list from {page_title}: {e}")
    return []


def get_russell1000_tickers():
    """Scrapes Russell 1000 constituent tickers from Wikipedia."""
    try:
        tables = _fetch_wiki_tables("List_of_Russell_1000_companies")
        tickers = _extract_tickers_from_tables(
            tables, ["Symbol", "Ticker", "Ticker symbol"], min_rows=500
        )
        if not tickers:
            print("Warning: Russell 1000 table parsed empty.")
        return tickers
    except Exception as e:
        print(f"Error getting Russell 1000 list: {e}")
        return []


def get_tsx_composite_tickers():
    """Scrapes S&P/TSX Composite Index constituent tickers from Wikipedia."""
    try:
        tables = _fetch_wiki_tables("S&P/TSX_Composite_Index")
        return _extract_tickers_from_tables(
            tables, ["Ticker", "Symbol", "Ticker symbol"], min_rows=100, suffix=".TO"
        )
    except Exception as e:
        print(f"Error getting TSX Composite list: {e}")
        return []


def get_custom_tickers():
    """Additional high-interest tickers not guaranteed to appear in the indices above."""
    return [
        "GME",
        "AMC",
        "PLTR",
        "HOOD",
        "COIN",
        "RIVN",
        "SOFI",
        "ARKK",
        "SPY",
        "QQQ",
        "IWM",
        "APLD",
        "MARA",
        "CIFR",
        "IREN",
        "AEVA",
        "INOD",
        "NBIS",
    ]


def fetch_analyst_data(tickers):
    data_list = []
    total = len(tickers)

    print(f"Starting scan for {total} stocks (US & Canada)...")

    for i, ticker in enumerate(tickers):
        # Retry logic for Canadian stocks (TSX vs NEO exchange suffix)
        attempts = [ticker]
        if ticker.endswith(".TO"):
            attempts.append(ticker.replace(".TO", ".NE"))

        success = False

        for current_ticker in attempts:
            if success:
                break

            try:
                stock = yf.Ticker(current_ticker)
                info = stock.info

                current_price = info.get("currentPrice")
                target_mean = info.get("targetMeanPrice")

                div_yield = info.get("dividendYield", 0)
                if div_yield is None:
                    div_yield = 0

                if current_price and target_mean:
                    upside = ((target_mean - current_price) / current_price) * 100

                    strong_buy = 0
                    buy = 0
                    hold = 0
                    sell = 0
                    strong_sell = 0

                    try:
                        recs = stock.recommendations
                        if recs is not None and not recs.empty:
                            latest = recs.iloc[0]
                            strong_buy = latest.get("strongBuy", 0)
                            buy = latest.get("buy", 0)
                            hold = latest.get("hold", 0)
                            sell = latest.get("sell", 0)
                            strong_sell = latest.get("strongSell", 0)
                    except Exception:
                        pass

                    data_list.append(
                        {
                            "Ticker": current_ticker,
                            "Price": current_price,
                            "Currency": info.get("currency", "USD"),
                            "Target_Price": target_mean,
                            "Upside_Potential": round(upside, 2),
                            "Num_Analysts": info.get("numberOfAnalystOpinions", 0),
                            "Strong_Buy": int(strong_buy),
                            "Buy": int(buy),
                            "Hold": int(hold),
                            "Sell": int(sell),
                            "Strong_Sell": int(strong_sell),
                            "Rating": info.get("recommendationKey", "N/A"),
                            "Sector": info.get("sector", "Unknown"),
                            "Trailing_PE": info.get("trailingPE"),
                            "Forward_PE": info.get("forwardPE"),
                            "Dividend_Yield": div_yield,
                        }
                    )

                    print(f"[{i+1}/{total}] OK {current_ticker}")
                    success = True

            except Exception:
                pass

        if not success:
            print(f"[{i+1}/{total}] MISS {ticker}")

        time.sleep(random.uniform(0.2, 0.5))

    return pd.DataFrame(data_list)


if __name__ == "__main__":
    sp500 = get_sp500_tickers()
    time.sleep(1.0)
    nasdaq = get_nasdaq100_tickers()
    time.sleep(1.0)
    russell = get_russell1000_tickers()
    time.sleep(1.0)
    tsx = get_tsx_composite_tickers()
    custom = get_custom_tickers()

    print(
        f"Sources Found: S&P500({len(sp500)}), Nasdaq100({len(nasdaq)}), "
        f"Russell1000({len(russell)}), TSX({len(tsx)})"
    )

    master_list = list(set(sp500 + nasdaq + russell + tsx + custom))
    print(f"Total Unique Stocks after deduplication: {len(master_list)}")

    df = fetch_analyst_data(master_list)
    df.to_csv("stock_data.csv", index=False)
    print("\nSuccess! Data saved to 'stock_data.csv'. Run 'streamlit run app.py' to view.")
