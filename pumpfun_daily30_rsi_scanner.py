import os, time, json, requests

URL = "https://api.hyperliquid.xyz/info"
TOKEN = os.environ["TELEGRAM_TOKEN"]
CHAT = os.environ["TELEGRAM_CHAT_ID"]
STATE = "alerted.json"
LIMIT = 30
SECONDS = {"1d": 86400, "15m": 900}
WATCHLIST = {
    # your top-volume list
    "BTC", "ANTHROPIC", "ANT", "ETH", "XYZ100", "SP500", "HYPE", "NVDA",
    "ZEC", "SOXL", "SKHX", "SOL", "MU", "GOOGL", "SPCX", "CL", "STRK",
    "NATGAS", "MSTR", "AMD", "IREN", "KIOXIA", "CRWV", "SOXS", "PUMP", "WLD",
    # earlier extras
    "BNB", "MSFT", "ONDO", "INTC", "LLY", "META", "TSLA", "PLTR", "NET", "MRNA"}

def post(body):
    for attempt in range(3):
        time.sleep(1.3)  # stay under the rate limit
        r = requests.post(URL, json=body, timeout=20)
        if r.status_code != 429:
            break
        time.sleep(30)
    r.raise_for_status()
    return r.json()

def markets():
    found = {}
    for body in ({"type": "meta", "dex": "xyz"}, {"type": "meta"}):
        for u in post(body)["universe"]:
            short = u["name"].split(":")[-1]
            if short in WATCHLIST and not u.get("isDelisted"):
                found.setdefault(short, u["name"])
    print("Not found:", WATCHLIST - set(found))
    return found

def rsi(coin, interval, n=14):
    end = int(time.time() * 1000)
    start = end - 200 * SECONDS[interval] * 1000
    data = post({"type": "candleSnapshot", "req": {
        "coin": coin, "interval": interval,
        "startTime": start, "endTime": end}})
    c = [float(x["c"]) for x in data]
    if len(c) <= n:
        return None
    d = [b - a for a, b in zip(c, c[1:])]
    g = sum(max(x, 0) for x in d[:n]) / n
    l = sum(max(-x, 0) for x in d[:n]) / n
    for x in d[n:]:
        g = (g * (n - 1) + max(x, 0)) / n
        l = (l * (n - 1) + max(-x, 0)) / n
    return 100.0 if l == 0 else 100 - 100 / (1 + g / l)

def send(text):
    requests.post(f"https://api.telegram.org/bot{TOKEN}/sendMessage",
                  data={"chat_id": CHAT, "text": text}, timeout=20).raise_for_status()

def main():
    if os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch":
        send("RSI scanner connected")
    seen = json.load(open(STATE)) if os.path.exists(STATE) else {}
    for name, coin in markets().items():
        try:
            daily = rsi(coin, "1d")
            if daily is None:
                print(name, "not enough daily history")
                continue
            if daily > LIMIT:
                seen.pop(name, None)
                continue
            m15 = rsi(coin, "15m")
            m15_txt = "n/a" if m15 is None else f"{m15:.1f}"
            if name not in seen:
                send(f"{name} OVERSOLD\nDaily RSI: {daily:.1f}\n15m RSI: {m15_txt}")
                seen[name] = False
            if m15 is not None and m15 <= LIMIT and not seen[name]:
                send(f"{name} follow-up: 15m also oversold at {m15:.1f} "
                     f"(daily {daily:.1f})")
                seen[name] = True
        except Exception as e:
            print(name, type(e).__name__)
    with open(STATE, "w") as f:
        json.dump(seen, f)

main()
