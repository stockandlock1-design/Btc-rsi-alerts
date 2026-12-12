import os, time, json, datetime
import pandas as pd
import requests
import yfinance as yf

GAINERS_FILE = "gainers.txt"
RSI_PERIOD = 14
RSI_THRESHOLD = 30
BATCH_SIZE = 50
CHECK_EVERY_SECONDS = 3600
STATE_FILE = "alerted.json"

BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]


def load_watchlist(path):
    df = pd.read_csv(path, sep="\t")
    df = df[df["Symbol"] != "Symbol"]
    df = df[df["Volume Mil"] != "0M"]
    return sorted(df["Symbol"].dropna().unique())


def rsi(close, period=RSI_PERIOD):
    delta = close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / period, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / period, adjust=False).mean()
    rs = gain / loss
    return 100 - 100 / (1 + rs)


def send_telegram(msg):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    requests.post(url, data={"chat_id": CHAT_ID, "text": msg}, timeout=15)


def load_state():
    try:
        with open(STATE_FILE) as f:
            return json.load(f)
    except Exception:
        return {}


def save_state(state):
    with open(STATE_FILE, "w") as f:
        json.dump(state, f)


def scan(symbols, state):
    today = str(datetime.date.today())
    for i in range(0, len(symbols), BATCH_SIZE):
        batch = symbols[i:i + BATCH_SIZE]
        data = yf.download(batch, period="6mo", interval="1d",
                           group_by="ticker", progress=False, threads=True)
        for sym in batch:
            try:
                close = data[sym]["Close"].dropna()
                if len(close) < RSI_PERIOD + 2:
                    continue
                value = rsi(close).iloc[-1]
                if value < RSI_THRESHOLD and state.get(sym) != today:
                    send_telegram(f"{sym} RSI is {value:.1f} (below {RSI_THRESHOLD}). Last close: ${close.iloc[-1]:.2f}")
                    state[sym] = today
            except Exception as e:
                print(f"Skipping {sym}: {e}")
    save_state(state)


if __name__ == "__main__":
    symbols = load_watchlist(GAINERS_FILE)
    print(f"Watching {len(symbols)} tickers")
    state = load_state()
    while True:
        scan(symbols, state)
        time.sleep(CHECK_EVERY_SECONDS)
