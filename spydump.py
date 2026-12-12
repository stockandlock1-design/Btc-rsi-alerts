import os, json, datetime
from zoneinfo import ZoneInfo
import requests
import yfinance as yf

DROP_PCT = -1.5
NEAR_LOW = 0.15
STATE_FILE = "spy_dump_state.json"
ET = ZoneInfo("America/New_York")

BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]


def send(msg):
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


def main():
    now = datetime.datetime.now(ET)
    if now.weekday() >= 5:
        print("Weekend, nothing to do")
        return

    df = yf.Ticker("SPY").history(period="10d", interval="1d")
    if len(df) < 2 or df.index[-1].date() != now.date():
        print("No trading data for today yet")
        return

    last = df.iloc[-1]
    prev_close = float(df.iloc[-2]["Close"])
    price = float(last["Close"])
    low = float(last["Low"])
    high = float(last["High"])
    pct = (price / prev_close - 1) * 100
    rng = high - low
    pos = (price - low) / rng if rng > 0 else 0.5

    today = str(now.date())
    state = load_state()
    day = state.get(today, {})

    t = now.time()
    market_open = datetime.time(9, 30) <= t < datetime.time(16, 0)
    after_close = t >= datetime.time(16, 5)

    if market_open and pct <= DROP_PCT and not day.get("initial"):
        where = "near the low of the day" if pos <= NEAR_LOW else "off the low of the day"
        send(f"SPY dump alert: down {pct:.2f}% at ${price:.2f}, {where}.")
        day["initial"] = True

    if after_close and day.get("initial") and not day.get("final"):
        verdict = "closed near the low, dump candle confirmed" if pos <= NEAR_LOW else "bounced off the low"
        send(f"SPY closed at ${price:.2f}, {pct:.2f}% on the day. It {verdict}.")
        day["final"] = True

    save_state({today: day})


if __name__ == "__main__":
    main()
