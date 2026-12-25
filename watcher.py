"""TradeLens: reads daily prices, applies one simple rule, sends new BUY/SELL signals to Telegram
and saves data.json for the website. It places no trades. Python standard library only.

Rule: BUY when the 20-day average crosses above the 50-day average and RSI(14) is below 70.
      SELL (close the buy) when the 20-day average crosses back below the 50-day average."""
import json
import os
import time
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
import urllib.parse
import urllib.request
from datetime import datetime, timezone

# Edit freely. The left side is the Yahoo Finance symbol.
MARKETS = {
    "GC=F": ("Gold (futures)", "Gold"),
    "AAPL": ("Apple", "Stocks"),
    "MSFT": ("Microsoft", "Stocks"),
    "NVDA": ("Nvidia", "Stocks"),
    "EURUSD=X": ("EUR/USD", "Forex"),
    "GBPUSD=X": ("GBP/USD", "Forex"),
    "JPY=X": ("USD/JPY", "Forex"),
    "NGN=X": ("USD/NGN", "Forex"),
    "BTC-USD": ("Bitcoin", "Crypto"),
    "ETH-USD": ("Ethereum", "Crypto"),
}
FAST, SLOW, RSI_DAYS, RSI_MAX = 20, 50, 14, 70
COST = 0.001  # assumed 0.1% cost on each buy and each sell; your broker may charge more
DATA_FILE = "data.json"
NEWS_FEEDS = {
    "Yahoo Finance": "https://finance.yahoo.com/news/rssindex",
    "CNBC": "https://www.cnbc.com/id/10000664/device/rss/rss.html",
    "FXStreet": "https://www.fxstreet.com/rss/news",
    "Investing.com": "https://www.investing.com/rss/news_1.rss",
    "CoinDesk": "https://www.coindesk.com/arc/outboundfeeds/rss/",
    "Cointelegraph": "https://cointelegraph.com/rss",
}


def fetch(symbol):
    """Return finished daily bars as (date, open, close). Today's unfinished bar is left out."""
    url = ("https://query1.finance.yahoo.com/v8/finance/chart/"
           f"{urllib.parse.quote(symbol)}?range=5y&interval=1d")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 TradeLens"})
    with urllib.request.urlopen(req, timeout=30) as r:
        res = json.load(r)["chart"]["result"][0]
    off = res["meta"].get("gmtoffset", 0)
    day = lambda t: datetime.fromtimestamp(t + off, timezone.utc).date().isoformat()
    today = day(time.time())
    q = res["indicators"]["quote"][0]
    bars = {}
    for t, o, c in zip(res["timestamp"], q["open"], q["close"]):
        if c and day(t) < today:
            bars[day(t)] = (day(t), o or c, c)
    return [bars[d] for d in sorted(bars)]


def parse_news(xml, source):
    """Return up to 8 headlines from one RSS feed."""
    items = []
    for it in ET.fromstring(xml).iter("item"):
        title = " ".join((it.findtext("title") or "").split())
        link = (it.findtext("link") or "").strip()
        text = (it.findtext("pubDate") or "").strip()
        try:
            try:
                when = parsedate_to_datetime(text)
            except (TypeError, ValueError):
                when = datetime.fromisoformat(text.replace("Z", "+00:00"))
            if when.tzinfo is None:
                when = when.replace(tzinfo=timezone.utc)
            ts = int(when.timestamp() * 1000)
        except ValueError:
            ts = 0
        if title and link.startswith(("https://", "http://")):
            items.append({"title": title[:200], "link": link, "source": source, "ts": ts})
    return sorted(items, key=lambda x: x["ts"], reverse=True)[:8]


def get_news(old):
    """Read every news feed. A broken feed keeps its previous headlines."""
    news = []
    for source, url in NEWS_FEEDS.items():
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 TradeLens"})
            with urllib.request.urlopen(req, timeout=30) as r:
                items = parse_news(r.read(), source)
            if not items:
                raise ValueError("no headlines")
        except Exception as e:
            print(f"WARNING: news from {source}: {e}")
            items = [x for x in old if x["source"] == source]
        news += items
    return sorted(news, key=lambda x: x["ts"], reverse=True)


def sma(values, i, n):
    return sum(values[i - n + 1:i + 1]) / n


def rsi(values, i, n=RSI_DAYS):
    """Simple-average RSI over the last n days."""
    moves = [values[k] - values[k - 1] for k in range(i - n + 1, i + 1)]
    up = sum(m for m in moves if m > 0)
    down = -sum(m for m in moves if m < 0)
    return 50.0 if up + down == 0 else 100 * up / (up + down)


def analyse(bars):
    """Replay the rule over history. A trade fills at the NEXT day's open, after costs."""
    closes = [b[2] for b in bars]
    signals, trades, entry, pending = [], [], None, None
    for i in range(SLOW, len(bars)):
        if pending == "BUY":
            entry = bars[i][1]
        elif pending == "SELL" and entry:
            trades.append(bars[i][1] * (1 - COST) / (entry * (1 + COST)) - 1)
            entry = None
        pending = None
        before = sma(closes, i - 1, FAST) - sma(closes, i - 1, SLOW)
        now = sma(closes, i, FAST) - sma(closes, i, SLOW)
        holding = bool(signals) and signals[-1]["type"] == "BUY"
        if before <= 0 < now and not holding and rsi(closes, i) < RSI_MAX:
            pending = "BUY"
        elif before >= 0 > now and holding:
            pending = "SELL"
        if pending:
            signals.append({"type": pending, "date": bars[i][0], "price": closes[i]})
    total = 1.0
    for t in trades:
        total *= 1 + t
    first = bars[SLOW + 1][1]
    return {
        "price": closes[-1], "date": bars[-1][0], "rsi": round(rsi(closes, len(closes) - 1), 1),
        "signals": signals[-5:],
        "past": {"trades": len(trades), "wins": sum(t > 0 for t in trades),
                 "rule": round((total - 1) * 100, 1),
                 "hold": round((closes[-1] * (1 - COST) / (first * (1 + COST)) - 1) * 100, 1),
                 "worst": round(min(trades) * 100, 1) if trades else 0,
                 "since": bars[SLOW][0]},
    }


def send(text):
    """True if Telegram accepted the message. A failure never stops the run."""
    token, chat = os.environ.get("TELEGRAM_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat:
        print("Telegram secrets are missing; no message sent.")
        return False
    data = urllib.parse.urlencode({"chat_id": chat, "text": text}).encode()
    try:
        urllib.request.urlopen(f"https://api.telegram.org/bot{token}/sendMessage", data=data, timeout=30).read()
        return True
    except Exception as e:
        print(f"WARNING: Telegram failed: {type(e).__name__}")
        return False


def message(name, sig, past):
    return (f"{sig['type']} signal: {name}\nDaily close {sig['date']}: {sig['price']:.5g}\n"
            f"Past test since {past['since']}: {past['wins']} of {past['trades']} trades won, "
            f"rule {past['rule']}% vs buy-and-hold {past['hold']}%.\n"
            "Not financial advice. Past results do not guarantee future results.")


def main():
    try:
        with open(DATA_FILE, encoding="utf-8") as f:
            old = json.load(f)
    except (OSError, ValueError):
        old = {}
    markets, sent = {}, dict(old.get("sent", {}))
    for symbol, (name, group) in MARKETS.items():
        try:
            bars = fetch(symbol)
            if len(bars) < SLOW + 2:
                raise ValueError("not enough history")
            m = analyse(bars)
        except Exception as e:  # one broken market must not stop the others
            print(f"WARNING: {symbol}: {e}")
            prev = old.get("markets", {}).get(symbol)
            if prev:
                markets[symbol] = {**prev, "stale": True}
            continue
        markets[symbol] = {"name": name, "group": group, **m}
        if m["signals"]:
            last = m["signals"][-1]
            key = f"{last['date']} {last['type']}"
            if symbol not in sent:        # first time: remember it, do not alert old signals
                sent[symbol] = key
            elif key > sent[symbol] and send(message(name, last, m["past"])):
                sent[symbol] = key        # saved only after Telegram accepts, so it retries
    if not any(not m.get("stale") for m in markets.values()):
        raise SystemExit("No market could be read; keeping the old data.")
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump({"updated": int(time.time() * 1000), "markets": markets, "sent": sent,
                   "news": get_news(old.get("news", []))}, f, indent=1)


if __name__ == "__main__":
    main()
