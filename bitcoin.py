import os
import requests
import pandas as pd

TELEGRAM_TOKEN = os.environ["TELEGRAM_TOKEN"]
TELEGRAM_CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]

PAIR = "XBTUSD"
INTERVAL = 15
RSI_LOW = 30
RSI_HIGH = 70


def send_telegram(text):
    url = "https://api.telegram.org/bot" + TELEGRAM_TOKEN + "/sendMessage"
    requests.post(url, data={"chat_id": TELEGRAM_CHAT_ID, "text": text}, timeout=20)


def rsi(close, period=14):
    delta = close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / period, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / period, adjust=False).mean()
    rs = gain / loss
    return 100 - (100 / (1 + rs))


url = "https://api.kraken.com/0/public/OHLC?pair=" + PAIR + "&interval=" + str(INTERVAL)
data = requests.get(url, timeout=20).json()
key = [k for k in data["result"] if k != "last"][0]
closes = pd.Series([float(c[4]) for c in data["result"][key]])
value = rsi(closes).iloc[-1]
price = closes.iloc[-1]
print("BTC", round(price), "RSI", round(value, 1))

if value < RSI_LOW:
    send_telegram("OVERSOLD: Bitcoin 15m RSI is " + str(round(value, 1)) + " (under " + str(RSI_LOW) + "). Price $" + format(price, ",.0f"))
elif value > RSI_HIGH:
    send_telegram("OVERBOUGHT: Bitcoin 15m RSI is " + str(round(value, 1)) + " (over " + str(RSI_HIGH) + "). Price $" + format(price, ",.0f"))
