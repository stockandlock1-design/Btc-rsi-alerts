import os
import requests
import pandas as pd

TELEGRAM_TOKEN = os.environ["TELEGRAM_TOKEN"]
TELEGRAM_CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]
MODE = os.environ.get("MODE", "alerts")   # "morning" sends the levels message, "alerts" checks RSI

PAIR = "XBTUSD"
RSI_LOW = 30
RSI_HIGH = 70
LOOKBACK_DAYS = 90      # daily candles used to find levels
SWING_WINDOW = 3        # a swing high or low must be the extreme of this many candles each side
CLUSTER_PCT = 0.8       # swing points within this % of each other merge into one zone
MIN_SPACING_PCT = 1.0   # levels shown must be at least this % apart
FAR_LEVEL_PCT = 3.0     # a second level must be at least this % beyond the first
OPEN_AIR_PCT = 4.0      # if the next level is this % or more away, call it open air


def send_telegram(text):
    url = "https://api.telegram.org/bot" + TELEGRAM_TOKEN + "/sendMessage"
    requests.post(url, data={"chat_id": TELEGRAM_CHAT_ID, "text": text}, timeout=20)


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
        if zones and (p - zones[-1]["top"]) / zones[-1]["top"] * 100 <= CLUSTER_PCT:
            zones[-1]["prices"].append(p)
            zones[-1]["top"] = p
        else:
            zones.append({"prices": [p], "top": p})
    return [{"price": sum(z["prices"]) / len(z["prices"]), "touches": len(z["prices"])} for z in zones]


def ladder(zones, anchor, above, count):
    """Nearest level, then the next level that has at least 2 touches and sits well beyond it."""
    if above:
        pool = sorted((z for z in zones if z["price"] > anchor * 1.001), key=lambda z: z["price"])
    else:
        pool = sorted((z for z in zones if z["price"] < anchor * 0.999), key=lambda z: -z["price"])
    spaced_pool = []
    for z in pool:
        if spaced_pool and abs(z["price"] - spaced_pool[-1]["price"]) / spaced_pool[-1]["price"] * 100 < MIN_SPACING_PCT:
            if z["touches"] > spaced_pool[-1]["touches"]:
                spaced_pool[-1] = z
            continue
        spaced_pool.append(z)
    if not spaced_pool:
        return []
    out = [spaced_pool[0]]
    for z in spaced_pool[1:]:
        if len(out) >= count:
            break
        far_enough = abs(z["price"] - out[-1]["price"]) / out[-1]["price"] * 100 >= FAR_LEVEL_PCT
        if z["touches"] >= 2 and far_enough:
            out.append(z)
    if len(out) < count:
        for z in spaced_pool[1:]:
            if z not in out and len(out) < count:
                out.append(z)
    if above:
        out.sort(key=lambda z: z["price"])
    else:
        out.sort(key=lambda z: -z["price"])
    return out[:count]


def money(x):
    return "$" + format(x, ",.0f")


def lv(z):
    return money(z["price"]) + " (" + str(z["touches"]) + "x)"


def build_plan(price, prev_close, zones):
    sup = ladder(zones, price, False, 2)
    res = ladder(zones, price, True, 2)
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
        lines.append("Yesterday closed in open space, no major level within 2 percent.")
    lines.append("")
    for i, z in enumerate(res[:2], 1):
        lines.append("Resistance " + str(i) + ": " + lv(z))
    if not res:
        lines.append("Resistance: none found above (price at highs)")
    for i, z in enumerate(sup[:2], 1):
        lines.append("Support " + str(i) + ": " + lv(z))
    if not sup:
        lines.append("Support: none found below")
    lines.append("")
    if res:
        top = res[0]
        nxt = res[1] if len(res) > 1 else None
        line = "If " + money(top["price"]) + " breaks: "
        if nxt:
            gap = (nxt["price"] - top["price"]) / top["price"] * 100
            if gap >= OPEN_AIR_PCT:
                line += "open air up to " + money(nxt["price"]) + " (" + str(round(gap)) + "% of room)."
            else:
                line += "next stop " + money(nxt["price"]) + "."
        else:
            line += "no known resistance above."
        lines.append(line)
    if sup:
        line = "If " + money(sup[0]["price"]) + " fails: "
        if len(sup) > 1:
            line += "next floor " + money(sup[1]["price"]) + "."
        else:
            line += "no known floor below."
        lines.append(line)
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
