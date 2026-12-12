import os
import requests
import pandas as pd
import yfinance as yf

TELEGRAM_TOKEN = os.environ["TELEGRAM_TOKEN"]
TELEGRAM_CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]

SYMBOL = "SPY"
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


def check(label, period, interval):
    data = yf.download(SYMBOL, period=period, interval=interval, progress=False, auto_adjust=True)
    closes = data["Close"].squeeze().dropna()
    if len(closes) < 30:
        print(label, "not enough data")
        return
    value = float(rsi(closes).iloc[-1])
    price = float(closes.iloc[-1])
    print(label, "SPY", round(price, 2), "RSI", round(value, 1))
    if value < RSI_LOW:
        send_telegram("SPY " + label + " RSI is " + str(round(value, 1)) + " (under " + str(RSI_LOW) + "). Price $" + format(price, ",.2f"))
    elif value > RSI_HIGH:
        send_telegram("SPY " + label + " RSI is " + str(round(value, 1)) + " (over " + str(RSI_HIGH) + "). Price $" + format(price, ",.2f"))


check("15-minute", "5d", "15m")
check("daily", "6mo", "1d")
