import os
import time
import requests
import pandas as pd
import yfinance as yf

# ---------- SETTINGS ----------
WEEKLY_BELOW_EMA_PCT = 30.0   # weekly close at least this % below weekly 9 EMA
DAILY_BELOW_EMA_PCT = 30.0    # daily close at least this % below daily 9 EMA
RSI_MAX = 30.0                # daily RSI(14) must be under this
MIN_PRICE = 0.30
MIN_AVG_VOLUME = 300_000      # 20-day average daily volume
MAX_ALERTS = 10
DUMP_LOOKBACK = 5             # look for the dump candle in the last N daily bars
DUMP_MIN_PCT = 30.0           # dump candle fell at least this % from open to close
MAX_GAP_PCT = 5.0             # dump candle may open at most this % below prior close
CLOSE_NEAR_LOW_PCT = 25.0     # close must sit in the bottom N% of the candle range
BATCH_SIZE = 100

TOKEN = os.environ["TELEGRAM_TOKEN"]
CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]


def send_telegram(text):
    url = f"https://api.telegram.org/bot{TOKEN}/sendMessage"
    requests.post(url, data={"chat_id": CHAT_ID, "text": text}, timeout=20)


def get_tickers():
    # Official NASDAQ Trader lists: NASDAQ-listed and other exchanges (NYSE, AMEX)
    urls = [
        "https://www.nasdaqtrader.com/dynamic/symdir/nasdaqlisted.txt",
        "https://www.nasdaqtrader.com/dynamic/symdir/otherlisted.txt",
    ]
    symbols = []
    for u in urls:
        df = pd.read_csv(u, sep="|")
        df = df[df.iloc[:, 0].astype(str).str.contains("File Creation") == False]
        sym_col = "Symbol" if "Symbol" in df.columns else "ACT Symbol"
        if "ETF" in df.columns:
            df = df[df["ETF"] == "N"]
        if "Test Issue" in df.columns:
            df = df[df["Test Issue"] == "N"]
        symbols += df[sym_col].dropna().astype(str).tolist()
    # keep plain tickers only
    return sorted({s for s in symbols if s.isalpha() and len(s) <= 5})


def rsi(close, length=14):
    delta = close.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.ewm(alpha=1 / length, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1 / length, adjust=False).mean()
    rs = avg_gain / avg_loss
    return 100 - (100 / (1 + rs))


def pct_below_ema(close, span=9):
    ema = close.ewm(span=span, adjust=False).mean()
    return (ema.iloc[-1] - close.iloc[-1]) / ema.iloc[-1] * 100


def has_organic_dump(d):
    """True if one of the last few daily candles is a full body red dump
    that started near the prior close (no real gap down)."""
    d = d.tail(DUMP_LOOKBACK + 1)
    o, h, l, c = d["Open"].values, d["High"].values, d["Low"].values, d["Close"].values
    for i in range(1, len(d)):
        if o[i] <= 0:
            continue
        drop = (o[i] - c[i]) / o[i] * 100
        if drop < DUMP_MIN_PCT:
            continue
        gap = (c[i - 1] - o[i]) / c[i - 1] * 100
        if gap > MAX_GAP_PCT:
            continue
        rng = h[i] - l[i]
        if rng <= 0:
            continue
        if (c[i] - l[i]) / rng * 100 > CLOSE_NEAR_LOW_PCT:
            continue
        return True
    return False


def extract(data, ticker):
    try:
        df = data[ticker].dropna()
        return df if len(df) > 0 else None
    except Exception:
        return None


def main():
    tickers = get_tickers()
    print(f"Scanning {len(tickers)} tickers")
    hits = []

    for i in range(0, len(tickers), BATCH_SIZE):
        batch = tickers[i:i + BATCH_SIZE]
        try:
            daily = yf.download(batch, period="6mo", interval="1d",
                                group_by="ticker", auto_adjust=False,
                                progress=False, threads=True)
        except Exception as e:
            print("daily batch failed", e)
            continue

        # first pass on daily data, cheap filters
        candidates = []
        for t in batch:
            d = extract(daily, t)
            if d is None or len(d) < 30:
                continue
            close = d["Close"]
            last = close.iloc[-1]
            if last < MIN_PRICE:
                continue
            if d["Volume"].tail(20).mean() < MIN_AVG_VOLUME:
                continue
            if pct_below_ema(close) < DAILY_BELOW_EMA_PCT:
                continue
            if rsi(close).iloc[-1] >= RSI_MAX:
                continue
            if not has_organic_dump(d):
                continue
            candidates.append((t, close, d))

        if not candidates:
            continue

        # second pass: weekly check only for daily survivors
        names = [c[0] for c in candidates]
        try:
            weekly = yf.download(names, period="2y", interval="1wk",
                                 group_by="ticker", auto_adjust=False,
                                 progress=False, threads=True)
        except Exception as e:
            print("weekly batch failed", e)
            continue

        for t, dclose, d in candidates:
            w = extract(weekly, t)
            if w is None or len(w) < 12:
                continue
            w_below = pct_below_ema(w["Close"])
            if w_below < WEEKLY_BELOW_EMA_PCT:
                continue
            hits.append({
                "ticker": t,
                "price": float(dclose.iloc[-1]),
                "d_below": float(pct_below_ema(dclose)),
                "w_below": float(w_below),
                "rsi": float(rsi(dclose).iloc[-1]),
            })
        time.sleep(1)

    # strongest dumps first, capped
    hits.sort(key=lambda h: h["d_below"], reverse=True)
    hits = hits[:MAX_ALERTS]

    if not hits:
        print("No matches")
        return

    lines = ["DUMP REVERSAL SCAN"]
    for h in hits:
        lines.append(
            f"{h['ticker']}  ${h['price']:.2f}  "
            f"daily {h['d_below']:.0f}% below 9EMA, "
            f"weekly {h['w_below']:.0f}% below, RSI {h['rsi']:.0f}"
        )
    send_telegram("\n".join(lines))
    print("\n".join(lines))


if __name__ == "__main__":
    main()
File 2: the schedule
Click Add file, then Create new file. In the name box type exactly .github/workflows/dump_scanner.yml with no slash at the start. Paste this:

name: Dump Reversal Scanner

on:
  workflow_dispatch:
  schedule:
    - cron: "30 21 * * 1-5"

jobs:
  scan:
    runs-on: ubuntu-latest
    timeout-minutes: 30
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.11"
      - run: pip install yfinance pandas requests
      - run: python dump_scanner.py
        env:
          TELEGRAM_TOKEN: ${{ secrets.TELEGRAM_TOKEN }}
          TELEGRAM_CHAT_ID: ${{ secrets.TELEGRAM_CHAT_ID }}
