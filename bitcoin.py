import os
import time
import requests
import pandas as pd

TELEGRAM_TOKEN = os.environ["TELEGRAM_TOKEN"]
TELEGRAM_CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]
MODE = os.environ.get("MODE", "alerts")   # "morning" sends the levels message, "alerts" checks RSI

PAIR = "XBTUSD"
RSI_LOW = 30
RSI_HIGH = 70
LOOKBACK_DAYS = 90      # daily candles used to find levels
SWING_WINDOW = 2        # a wick counts if it is the extreme of this many candles each side
CLUSTER_PCT = 1.2       # a zone spans at most this % from its lowest wick; wicks inside it are averaged
MIN_SPACING_PCT = 1.5   # zones shown must be at least this % apart
LEVELS_SHOWN = 3        # how many zones to show above and below price
OPEN_AIR_PCT = 4.0      # if the next level is this % or more away, call it open air


def send_telegram(text):
    url = "https://api.telegram.org/bot" + TELEGRAM_TOKEN + "/sendMessage"
    for attempt in range(3):
        try:
            requests.post(url, data={"chat_id": TELEGRAM_CHAT_ID, "text": text}, timeout=20)
            return
        except requests.exceptions.RequestException:
            time.sleep(5)


def get_candles(interval):
    url = "https://api.kraken.com/0/public/OHLC?pair=" + PAIR + "&interval=" + str(interval)
    data = requests.get(url, timeout=20).json()
    key = [k for k in data["result"] if k != "last"][0]
    rows = data["result"][key]
    return pd.DataFrame({
        "high": [float(r[2]) for r in rows],
        "low": [float(r[3]) for r in rows],
        "close": [float(r[4]) for r in rows],
    })


def rsi(close, period=14):
    delta = close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / period, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / period, adjust=False).mean()
    rs = gain / loss
    return 100 - (100 / (1 + rs))


def swing_levels(df):
    d = df.tail(LOOKBACK_DAYS).reset_index(drop=True)
    pts = []
    w = SWING_WINDOW
    for i in range(w, len(d) - w):
        hi = d["high"].iloc[i]
        lo = d["low"].iloc[i]
        if hi == d["high"].iloc[i - w:i + w + 1].max():
            pts.append(float(hi))
        if lo == d["low"].iloc[i - w:i + w + 1].min():
            pts.append(float(lo))
    pts.sort()
    zones = []
    for p in pts:
        # a zone starts at its lowest wick and can only grow CLUSTER_PCT upward from there
        if zones and (p - zones[-1]["prices"][0]) / zones[-1]["prices"][0] * 100 <= CLUSTER_PCT:
            zones[-1]["prices"].append(p)
        else:
            zones.append({"prices": [p]})
    return [{"price": sum(z["prices"]) / len(z["prices"]), "touches": len(z["prices"])} for z in zones]


def ladder(zones, anchor, above, count):
    """The nearest zones above or below the anchor, at least MIN_SPACING_PCT apart.
    When two zones are close together, the one hit more often is kept."""
    if above:
        pool = sorted((z for z in zones if z["price"] > anchor * 1.001), key=lambda z: z["price"])
    else:
        pool = sorted((z for z in zones if z["price"] < anchor * 0.999), key=lambda z: -z["price"])
    out = []
    for z in sorted(pool, key=lambda z: (-z["touches"], abs(z["price"] - anchor))):
        if any(abs(z["price"] - o["price"]) / o["price"] * 100 < MIN_SPACING_PCT for o in out):
            continue
        out.append(z)
        if len(out) == count:
            break
    out.sort(key=lambda z: z["price"], reverse=not above)
    return out


def money(x):
    return "$" + format(x, ",.0f")


def lv(z):
    return money(z["price"]) + " (" + str(z["touches"]) + "x)"


def build_plan(price, prev_close, zones):
    sup = ladder(zones, price, False, LEVELS_SHOWN)
    res = ladder(zones, price, True, LEVELS_SHOWN)
    lines = ["BITCOIN LEVELS TO WATCH", "Price: " + money(price) + "   Yesterday close: " + money(prev_close), ""]
    held = [z for z in zones if z["price"] < prev_close and abs(z["price"] - prev_close) / prev_close * 100 <= 2.0]
    lost = [z for z in zones if z["price"] > prev_close and abs(z["price"] - prev_close) / prev_close * 100 <= 2.0]
    if held:
        best = max(held, key=lambda z: z["touches"])
        lines.append("Yesterday closed above " + money(best["price"]) + ". If it holds, that is support.")
    elif lost:
        best = max(lost, key=lambda z: z["touches"])
        lines.append("Yesterday closed below " + money(best["price"]) + ". Needs a reclaim.")
    else:
        lines.append("Yesterday closed in open space, no major zone within 2 percent.")
    lines.append("")
    lines.append("IF IT BREAKS OUT (targets)")
    if res:
        prev_price = res[0]["price"]
        for i, z in enumerate(res, 1):
            note = ""
            if i > 1:
                gap = (z["price"] - prev_price) / prev_price * 100
                if gap >= OPEN_AIR_PCT:
                    note = "  open air"
            lines.append("R" + str(i) + ": " + lv(z) + note)
            prev_price = z["price"]
    else:
        lines.append("none found above (price at highs)")
    lines.append("")
    lines.append("IF IT BREAKS DOWN (floors)")
    if sup:
        for i, z in enumerate(sup, 1):
            lines.append("S" + str(i) + ": " + lv(z))
    else:
        lines.append("none found below")
    return lines


daily = get_candles(1440)
price = float(daily["close"].iloc[-1])
prev_close = float(daily["close"].iloc[-2])
zones = swing_levels(daily.iloc[:-1])
rsi_daily = float(rsi(daily["close"]).iloc[-1])
rsi_15 = float(rsi(get_candles(15)["close"]).iloc[-1])
print("BTC", money(price), "RSI 15m", round(rsi_15, 1), "RSI daily", round(rsi_daily, 1))

if MODE == "morning":
    lines = build_plan(price, prev_close, zones)
    lines.append("")
    lines.append("(Nx = how many wicks formed that zone)")
    lines.append("RSI 15m: " + str(round(rsi_15, 1)) + "   RSI daily: " + str(round(rsi_daily, 1)))
    send_telegram("\n".join(lines))
else:
    alerts = []
    if rsi_15 < RSI_LOW:
        alerts.append("OVERSOLD: Bitcoin 15m RSI is " + str(round(rsi_15, 1)))
    elif rsi_15 > RSI_HIGH:
        alerts.append("OVERBOUGHT: Bitcoin 15m RSI is " + str(round(rsi_15, 1)))
    if rsi_daily < RSI_LOW:
        alerts.append("OVERSOLD: Bitcoin daily RSI is " + str(round(rsi_daily, 1)))
    elif rsi_daily > RSI_HIGH:
        alerts.append("OVERBOUGHT: Bitcoin daily RSI is " + str(round(rsi_daily, 1)))
    if alerts:
        alerts.append("Price: " + money(price))
        sup = ladder(zones, price, False, 1)
        res = ladder(zones, price, True, 1)
        if res:
            alerts.append("Next resistance: " + money(res[0]["price"]))
        if sup:
            alerts.append("Next support: " + money(sup[0]["price"]))
        send_telegram("\n".join(alerts))
