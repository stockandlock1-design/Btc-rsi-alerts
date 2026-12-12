import os, re, json, time, datetime
from zoneinfo import ZoneInfo
import requests

LOUD_UNDER = 10_000_000
ALERT_UNDER = 50_000_000
STATE_FILE = "spac_state.json"
UA = {"User-Agent": "SpacScanner stockandlock1@users.noreply.github.com",
      "Accept-Encoding": "gzip, deflate"}
ET = ZoneInfo("America/New_York")

BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]

RESULT_CUES = (r"(?:remain(?:s|ed|ing)?|following (?:the |such )*redemptions?|"
               r"after (?:giving effect to )?(?:the )*redemptions?|not redeemed|left outstanding)")
NUM = r"(\d{1,3}(?:,\d{3})+)"


def send(msg):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    r = requests.post(url, data={"chat_id": CHAT_ID, "text": msg,
                                 "disable_web_page_preview": True}, timeout=15)
    print("Telegram status", r.status_code)


def load_state():
    try:
        with open(STATE_FILE) as f:
            return json.load(f)
    except Exception:
        return {"seen": [], "started": False}


def save_state(state):
    state["seen"] = state["seen"][-5000:]
    with open(STATE_FILE, "w") as f:
        json.dump(state, f)


def sentences(text):
    return re.split(r"(?<=[.;])\s+(?=[A-Z])", text)


def find_remaining(text):
    hits = []
    for s in sentences(text):
        if not re.search(r"redemption|redeemed|redeem", s, re.I):
            continue
        if not re.search(RESULT_CUES, s, re.I):
            continue
        for m in re.finditer(NUM + r"\s+(?:public\s+|class a\s+|ordinary\s+|common\s+)*shares", s, re.I):
            n = int(m.group(1).replace(",", ""))
            tail = s[m.end(): m.end() + 70].lower()
            head = s[max(0, m.start() - 60): m.start()].lower()
            being_redeemed = ("exercised" in head or "elected to redeem" in head
                              or "tendered" in head or "redeemed" in tail[:25])
            if being_redeemed and not re.search(r"remain", tail):
                continue
            if 50_000 <= n <= 500_000_000:
                hits.append(n)
    return min(hits) if hits else None


def search_filings(start, end):
    params = {"q": '"redemption" "trust account"', "forms": "8-K",
              "dateRange": "custom", "startdt": start, "enddt": end}
    r = requests.get("https://efts.sec.gov/LATEST/search-index", params=params,
                     headers=UA, timeout=30)
    print("Search status", r.status_code)
    r.raise_for_status()
    hits = r.json().get("hits", {}).get("hits", [])
    out = []
    for h in hits:
        src = h.get("_source", {})
        adsh = src.get("adsh") or h.get("_id", "").split(":")[0]
        names = src.get("display_names") or ["Unknown"]
        ciks = src.get("ciks") or []
        sics = src.get("sics") or []
        fname = h.get("_id", "").split(":")[-1]
        if not (adsh and ciks and fname):
            continue
        link = (f"https://www.sec.gov/Archives/edgar/data/{int(ciks[0])}/"
                f"{adsh.replace('-', '')}/{fname}")
        out.append({"id": h.get("_id"), "name": names[0], "sics": sics, "link": link})
    return out


def main():
    state = load_state()
    seen = set(state["seen"])
    today = datetime.datetime.now(ET).date()
    start = str(today - datetime.timedelta(days=2))
    end = str(today)
    filings = search_filings(start, end)
    print(f"Found {len(filings)} filings to check")
    first_run = not state.get("started")
    alerts = 0
    for f in filings:
        if f["id"] in seen:
            continue
        seen.add(f["id"])
        state["seen"].append(f["id"])
        if f["sics"] and "6770" not in [str(x) for x in f["sics"]]:
            continue
        if first_run:
            continue
        try:
            time.sleep(0.2)
            r = requests.get(f["link"], headers=UA, timeout=30)
            text = re.sub(r"<[^>]+>", " ", r.text)
            text = re.sub(r"\s+", " ", text)
            shares = find_remaining(text)
            if shares is None or shares >= ALERT_UNDER:
                continue
            if shares < LOUD_UNDER:
                send(f"\U0001F6A8\U0001F6A8\U0001F6A8 LOW FLOAT SPAC \U0001F6A8\U0001F6A8\U0001F6A8\n{f['name']}\n~{shares:,} shares left\n{f['link']}")
            else:
                send(f"SPAC float alert: {f['name']}\n~{shares:,} shares left\n{f['link']}")
            alerts += 1
        except Exception as e:
            print(f"Skipping {f['link']}: {e}")
    if first_run:
        send("SPAC scanner connected and working. Baseline saved, alerts start with the next new filing.")
    state["started"] = True
    save_state(state)
    print(f"Done. Alerts sent: {alerts}")


if __name__ == "__main__":
    now = datetime.datetime.now(ET)
    if now.weekday() < 5:
        main()
    else:
        print("Weekend, nothing to do")
