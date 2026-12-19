"""
Bitcoin 4h MACD scanner.

Pulls BTCUSDT 4-hour candles, checks CLOSED candles only, and sends Telegram
alerts. Every signal is its own small function. To add a new condition later,
write one function and add one line to the SIGNALS list. Nothing else changes.

Secrets (set as GitHub Actions secrets, never in the code):
    TELEGRAM_BOT_TOKEN
    TELEGRAM_CHAT_ID
"""
import json
import os
import sys
import time

import pandas as pd
import requests

SYMBOL = "BTCUSDT"
INTERVAL = "4h"
CANDLES_NEEDED = 500          # plenty of history for EMA / MACD to settle
STATE_FILE = "state.json"     # remembers the last alerted candle per signal

# ---------------------------------------------------------------- settings
FAKE_DUMP_FLOOR = 0.50        # dump-bar histogram >= 50% of tallest bar in run
FAKE_DUMP_DROP_LIMIT = 0.45   # fall from previous bar < 45% of tallest bar

# Free public data sources, tried in order. The first one that answers wins.
SOURCES = [
    ("https://api.binance.com/api/v3/klines", "binance"),
    ("https://api.binance.us/api/v3/klines", "binance"),
    ("https://data-api.binance.vision/api/v3/klines", "binance"),
]


# ------------------------------------------------------------------- data
def fetch_candles():
    """Return a DataFrame of CLOSED 4h candles, oldest first."""
    last_error = None
    for url, _ in SOURCES:
        try:
            r = requests.get(
                url,
                params={"symbol": SYMBOL, "interval": INTERVAL,
                        "limit": CANDLES_NEEDED + 1},
                timeout=30,
            )
            r.raise_for_status()
            rows = r.json()
            break
        except Exception as e:  # try the next source
            last_error = e
            rows = None
    if rows is None:
        raise RuntimeError(f"All data sources failed: {last_error}")

    df = pd.DataFrame(rows).iloc[:, :7]
    df.columns = ["open_time", "open", "high", "low", "close", "volume",
                  "close_time"]
    for col in ["open", "high", "low", "close", "volume"]:
        df[col] = df[col].astype(float)
    df["dt"] = pd.to_datetime(df["open_time"], unit="ms")

    # Drop the still-forming candle: only closed candles count.
    now_ms = int(time.time() * 1000)
    df = df[df["close_time"] < now_ms].reset_index(drop=True)
    return df


def add_indicators(df):
    c = df["close"]
    df["ema9"] = c.ewm(span=9, adjust=False).mean()
    macd = (c.ewm(span=12, adjust=False).mean()
            - c.ewm(span=26, adjust=False).mean())
    signal = macd.ewm(span=9, adjust=False).mean()
    df["hist"] = macd - signal
    return df


# ---------------------------------------------------------------- signals
# Each signal takes (df, i) where i is the index of a closed candle and
# returns an alert string if it fires, or None if it does not.

def signal_fake_dump(df, i):
    """Dump candle closes under the 9 EMA while the histogram stays strong."""
    c, ema, h = df["close"], df["ema9"], df["hist"]
    if i < 40:
        return None
    if h.iloc[i] <= 0:
        return None
    if not (c.iloc[i] < ema.iloc[i] and c.iloc[i - 1] >= ema.iloc[i - 1]):
        return None

    # Window: from the last negative-to-positive histogram flip to now.
    j = i
    while j > 0 and h.iloc[j] > 0:
        j -= 1
    start = j + 1
    if start == i:
        return None
    tallest = h.iloc[start:i + 1].max()

    if h.iloc[i] < FAKE_DUMP_FLOOR * tallest:
        return None
    if (h.iloc[i - 1] - h.iloc[i]) >= FAKE_DUMP_DROP_LIMIT * tallest:
        return None

    return ("Fake dump on the 4-hour, histogram still strong, "
            "expect a reclaim of the 9 EMA.")


# To add a new signal later: write a function like the one above, then add
# one line here, for example ("spike", signal_spike).
SIGNALS = [
    ("fake_dump", signal_fake_dump),
]


# ------------------------------------------------------------- telegram
def send_telegram(text):
    token = os.environ["TELEGRAM_BOT_TOKEN"]
    chat_id = os.environ["TELEGRAM_CHAT_ID"]
    r = requests.post(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data={"chat_id": chat_id, "text": text},
        timeout=30,
    )
    r.raise_for_status()


# ---------------------------------------------------------------- state
def load_state():
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE) as f:
            return json.load(f)
    return {}


def save_state(state):
    with open(STATE_FILE, "w") as f:
        json.dump(state, f)


# ----------------------------------------------------------------- main
def main():
    df = add_indicators(fetch_candles())
    i = len(df) - 1                      # latest CLOSED candle
    candle_time = str(df["dt"].iloc[i])
    price = df["close"].iloc[i]
    print(f"Latest closed 4h candle: {candle_time}  close {price:,.0f}")

    state = load_state()
    sent = 0
    for name, fn in SIGNALS:
        message = fn(df, i)
        if message is None:
            continue
        if state.get(name) == candle_time:   # no duplicate for same candle
            print(f"{name}: already alerted for this candle")
            continue
        send_telegram(f"BTC 4h | {candle_time} UTC | close {price:,.0f}\n{message}")
        state[name] = candle_time
        sent += 1
        print(f"{name}: alert sent")

    save_state(state)
    print(f"Done. Alerts sent: {sent}")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"Error: {e}")
        sys.exit(1)
