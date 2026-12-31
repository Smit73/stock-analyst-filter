import random
import time
from io import StringIO

import pandas as pd
import requests
import yfinance as yf

# Wikimedia blocks bare/truncated User-Agent strings on cloud runner IPs; use a full header consistently.
WIKI_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}


def _fetch_wiki_tables(url):
    """Fetches all HTML tables from a Wikipedia page using browser headers."""
    response = requests.get(url, headers=WIKI_HEADERS, timeout=20)
    response.raise_for_status()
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
    url = "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"
    try:
        tables = _fetch_wiki_tables(url)
        return _extract_tickers_from_tables(tables, ["Symbol", "Ticker"], min_rows=400)
    except Exception as e:
        print(f"Error getting S&P 500 list: {e}")
        return []


def get_nasdaq100_tickers():
    """Scrapes Nasdaq-100 constituent tickers from Wikipedia."""
    urls = [
        "https://en.wikipedia.org/wiki/List_of_NASDAQ-100_companies",
        "https://en.wikipedia.org/wiki/Nasdaq-100",
    ]
    for url in urls:
        try:
            tables = _fetch_wiki_tables(url)
            tickers = _extract_tickers_from_tables(
                tables, ["Ticker", "Symbol", "Ticker symbol"], min_rows=80
            )
            if tickers:
                return tickers
        except Exception as e:
            print(f"Error getting Nasdaq-100 list from {url}: {e}")
    return []


def get_russell1000_tickers():
    """Scrapes Russell 1000 constituent tickers from Wikipedia."""
    url = "https://en.wikipedia.org/wiki/List_of_Russell_1000_companies"
    try:
        tables = _fetch_wiki_tables(url)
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
    url = "https://en.wikipedia.org/wiki/S%26P/TSX_Composite_Index"
    try:
        tables = _fetch_wiki_tables(url)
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
    nasdaq = get_nasdaq100_tickers()
    russell = get_russell1000_tickers()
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
