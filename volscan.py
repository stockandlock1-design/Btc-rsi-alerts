import os, json, time, datetime
import pandas as pd
import requests
import yfinance as yf

GAINERS_FILE = "gainers.txt"
MAX_PRICE = 5
MAX_CAP = 300_000_000
MIN_VOL = 50_000
MIN_RVOL = 3
RSI_MAX = 50
CHG_MIN, CHG_MAX = -5, 15
GAP_MAX = 8
HIGH_MAX = 20
TOP_N = 5
BATCH = 50
BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]
GOOD_EXCHANGES = {"NMS", "NGM", "NCM", "NYQ", "ASE", "PCX", "BTS"}


def watchlist():
    df = pd.read_csv(GAINERS_FILE, sep="\t")
    df = df[df["Symbol"] != "Symbol"]
    return sorted(df["Symbol"].dropna().unique())


def rsi(close, n=14):
    d = close.diff()
    g = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    l = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + g / l)


def has_recent_news(sym):
    try:
        items = yf.Ticker(sym).news or []
        cutoff = time.time() - 86400
        for it in items:
            t = it.get("providerPublishTime")
            if t is None:
                c = it.get("content", {}).get("pubDate")
                if c:
                    t = datetime.datetime.fromisoformat(c.replace("Z", "+00:00")).timestamp()
            if t and t > cutoff:
                return True
    except Exception:
        pass
    return False


def send(msg):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    r = requests.post(url, data={"chat_id": CHAT_ID, "text": msg}, timeout=15)
    print("Telegram:", r.status_code, r.text[:200])
    print("Message:", msg)


def scan():
    syms = watchlist()
    hits = []
    for i in range(0, len(syms), BATCH):
        b = syms[i:i + BATCH]
        data = yf.download(b, period="3mo", interval="1d", group_by="ticker", progress=False, threads=True)
        for s in b:
            try:
                d = data[s].dropna()
                if len(d) < 25:
                    continue
                last, prev = d.iloc[-1], d.iloc[-2]
                if last["Close"] >= MAX_PRICE or last["Volume"] < MIN_VOL:
                    continue
                rvol = last["Volume"] / d["Volume"].iloc[-21:-1].mean()
                if rvol < MIN_RVOL:
                    continue
                chg = (last["Close"] / prev["Close"] - 1) * 100
                gap = (last["Open"] / prev["Close"] - 1) * 100
                high = (last["High"] / prev["Close"] - 1) * 100
                r = rsi(d["Close"]).iloc[-1]
                if not (CHG_MIN <= chg <= CHG_MAX) or gap > GAP_MAX or high > HIGH_MAX or r >= RSI_MAX:
                    continue
                hits.append((s, rvol, chg, r, last["Close"]))
            except Exception as e:
                print(f"Skip {s}: {e}")
    hits.sort(key=lambda x: x[1], reverse=True)
    print(f"{len(hits)} passed price and volume filters")
    final = []
    for h in hits:
        try:
            info = yf.Ticker(h[0]).info
            cap = info.get("marketCap") or 0
            if info.get("quoteType") != "EQUITY" or info.get("exchange") not in GOOD_EXCHANGES:
                continue
            if cap == 0 or cap > MAX_CAP:
                continue
            if has_recent_news(h[0]):
                continue
            final.append(h + (cap,))
        except Exception as e:
            print(f"Skip {h[0]}: {e}")
        if len(final) >= TOP_N:
            break
    if not final:
        send("Volume scan: nothing stood out this run.")
        return
    for s, rvol, chg, r, close, cap in final:
        send(f"{s}: {rvol:.1f}x volume, {chg:+.1f}% today, RSI {r:.0f}, close ${close:.2f}, cap ${cap/1e6:.0f}M, no news in 24h")


if __name__ == "__main__":
    scan()
