"""Trading212 AutoBot – rdzeń: API Trading 212, dane cenowe, strategia, silnik.

Tylko biblioteka standardowa Pythona (bez pip install).
"""
import base64
import json
import math
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, date


# =============================================================================
# API Trading 212
# =============================================================================
class T212Error(Exception):
    pass


class T212Client:
    URLS = {
        "demo": "https://demo.trading212.com/api/v0",
        "live": "https://live.trading212.com/api/v0",
    }

    def __init__(self, api_key, api_secret, env="demo"):
        self.base = self.URLS[env]
        token = base64.b64encode(f"{api_key}:{api_secret}".encode()).decode()
        self.auth = f"Basic {token}"
        self._last = {}

    def _wait(self, key, interval):
        """Pilnuje limitów zapytań Trading 212."""
        last = self._last.get(key, 0)
        delay = interval - (time.time() - last)
        if delay > 0:
            time.sleep(delay)
        self._last[key] = time.time()

    def _req(self, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method)
        req.add_header("Authorization", self.auth)
        req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                raw = r.read().decode()
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as e:
            msg = e.read().decode(errors="ignore")
            if e.code == 401:
                raise T212Error("Zły klucz API lub sekret (401).") from e
            if e.code == 403:
                raise T212Error("Klucz API nie ma uprawnień do tej operacji (403).") from e
            if e.code == 429:
                raise T212Error("Za dużo zapytań do Trading 212 (429) – spróbuję później.") from e
            raise T212Error(f"Trading 212 HTTP {e.code}: {msg[:300]}") from e
        except urllib.error.URLError as e:
            raise T212Error(f"Brak połączenia z Trading 212: {e.reason}") from e

    def summary(self):
        self._wait("summary", 5.2)
        return self._req("GET", "/equity/account/summary")

    def cash_available(self):
        s = self.summary() or {}
        return float((s.get("cash") or {}).get("availableToTrade", 0))

    def positions(self):
        self._wait("positions", 1.2)
        res = self._req("GET", "/equity/positions") or []
        out = {}
        for p in res if isinstance(res, list) else [res]:
            t = (p.get("instrument") or {}).get("ticker") or p.get("ticker")
            if t:
                out[t] = p
        return out

    def market_order(self, ticker, quantity):
        """quantity > 0 kupno, quantity < 0 sprzedaż."""
        self._wait("order", 1.3)
        return self._req("POST", "/equity/orders/market",
                         {"ticker": ticker, "quantity": quantity})


# =============================================================================
# Dane cenowe (świece 15 min z Yahoo Finance)
# =============================================================================
def yahoo_symbol(t212_ticker, mapping=None):
    """AAPL_US_EQ -> AAPL. Inne giełdy wymagają podania mapowania."""
    if mapping and t212_ticker in mapping:
        return mapping[t212_ticker]
    if t212_ticker.endswith("_US_EQ"):
        return t212_ticker[:-6].replace(".", "-")
    return t212_ticker.split("_")[0]


def fetch_candles(symbol, interval="15m", rng="5d"):
    """Zwraca listę świec: dict(t, o, h, l, c, v), najstarsze pierwsze."""
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/"
           f"{urllib.parse.quote(symbol)}?interval={interval}&range={rng}")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as r:
        data = json.loads(r.read().decode())
    res = (data.get("chart") or {}).get("result")
    if not res:
        raise ValueError(f"Brak danych dla {symbol}")
    res = res[0]
    ts = res.get("timestamp") or []
    q = res["indicators"]["quote"][0]
    candles = []
    for i, t in enumerate(ts):
        vals = [q.get(k, [None])[i] for k in ("open", "high", "low", "close", "volume")]
        if None in vals:
            continue
        o, h, l, c, v = vals
        candles.append({"t": t, "o": o, "h": h, "l": l, "c": c, "v": v})
    return candles


# =============================================================================
# Wskaźniki i strategia
# =============================================================================
def ema(values, period):
    if len(values) < period:
        return None
    k = 2 / (period + 1)
    e = sum(values[:period]) / period
    for v in values[period:]:
        e = v * k + e * (1 - k)
    return e


def rsi(values, period=14):
    if len(values) <= period:
        return None
    gains = losses = 0.0
    for i in range(1, period + 1):
        d = values[i] - values[i - 1]
        gains += max(d, 0)
        losses += max(-d, 0)
    ag, al = gains / period, losses / period
    for i in range(period + 1, len(values)):
        d = values[i] - values[i - 1]
        ag = (ag * (period - 1) + max(d, 0)) / period
        al = (al * (period - 1) + max(-d, 0)) / period
    if al == 0:
        return 100.0
    return 100 - 100 / (1 + ag / al)


DEFAULT_STRATEGY = {
    "volume_mult": 2.0,      # wolumen świecy ≥ 2× średnia z 20 świec
    "ema_period": 20,        # cena nad EMA20 = trend w górę
    "rsi_max": 72,           # nie kupuj, gdy RSI za wysoko (wykupienie)
    "trail_pct": 2.5,        # trailing stop: sprzedaj 2,5% poniżej szczytu
    "stop_loss_pct": 3.5,    # twardy stop-loss od ceny zakupu
    "take_profit_pct": 6.0,  # realizacja zysku (0 = wyłączone)
    "max_positions": 3,      # na ile części dzielić kwotę do gry
    "daily_loss_pct": 5.0,   # dzienny limit straty (% kwoty) – potem stop zakupów
    "cooldown_min": 15,      # przerwa przed ponownym kupnem tej samej spółki
    "max_candle_age_min": 40,  # pomiń, gdy rynek zamknięty (stare dane)
}


def entry_signal(candles, s=DEFAULT_STRATEGY):
    """Sprawdza ostatnią ZAMKNIĘTĄ świecę. Zwraca (bool, powód)."""
    if len(candles) < 30:
        return False, "za mało danych"
    closed = candles[:-1]  # ostatnia świeca może być jeszcze w trakcie
    last = closed[-1]
    age_min = (time.time() - last["t"]) / 60
    if age_min > s["max_candle_age_min"] + 15:
        return False, "rynek zamknięty / stare dane"
    closes = [c["c"] for c in closed]
    vols = [c["v"] for c in closed[-21:-1]]
    avg_v = sum(vols) / len(vols) if vols else 0
    e = ema(closes, s["ema_period"])
    r = rsi(closes)
    if not avg_v or e is None or r is None:
        return False, "brak wskaźników"
    vm = last["v"] / avg_v
    info = f"wol. {vm:.1f}× śr., cena {last['c']:.2f} / EMA{s['ema_period']} {e:.2f}, RSI {r:.0f}"
    if vm < s["volume_mult"]:
        return False, f"brak skoku wolumenu ({info})"
    if last["c"] <= last["o"]:
        return False, f"skok wolumenu, ale świeca spadkowa ({info})"
    if last["c"] <= e:
        return False, f"cena pod EMA – brak trendu ({info})"
    if r > s["rsi_max"]:
        return False, f"RSI za wysoko – rynek wykupiony ({info})"
    return True, f"SKOK WOLUMENU + trend w górę ({info})"


def exit_signal(pos, price, s=DEFAULT_STRATEGY):
    """pos: dict(entry, high). Zwraca (bool, powód)."""
    entry, high = pos["entry"], max(pos["high"], price)
    change = (price / entry - 1) * 100
    drop = (1 - price / high) * 100
    if change <= -s["stop_loss_pct"]:
        return True, f"STOP-LOSS {change:.2f}% od zakupu"
    if s["take_profit_pct"] and change >= s["take_profit_pct"]:
        return True, f"REALIZACJA ZYSKU +{change:.2f}%"
    if high > entry * 1.005 and drop >= s["trail_pct"]:
        return True, f"TRAILING STOP – spadek {drop:.2f}% od szczytu {high:.2f} (wynik {change:+.2f}%)"
    return False, f"trzymam ({change:+.2f}%, szczyt {high:.2f})"


def floor_qty(q, decimals):
    f = 10 ** decimals
    return math.floor(q * f) / f


# =============================================================================
# Silnik bota
# =============================================================================
class BotEngine:
    """Zarządza TYLKO pozycjami otwartymi przez bota (zapisanymi w state.json)."""

    def __init__(self, client, cfg, state_path, log, candle_source=fetch_candles):
        self.c = client
        self.cfg = cfg
        self.s = {**DEFAULT_STRATEGY, **cfg.get("strategy", {})}
        self.state_path = state_path
        self.log = log
        self.candles = candle_source
        self.stop_event = threading.Event()
        self.state = self._load()

    # --- stan -------------------------------------------------------------
    def _load(self):
        try:
            with open(self.state_path, encoding="utf-8") as f:
                st = json.load(f)
        except (OSError, ValueError):
            st = {}
        st.setdefault("positions", {})
        st.setdefault("cooldown", {})
        st.setdefault("day", str(date.today()))
        st.setdefault("realized_today", 0.0)
        st.setdefault("realized_total", 0.0)
        st.setdefault("trades", [])
        return st

    def save(self):
        tmp = self.state_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.state, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.state_path)

    def _new_day(self):
        today = str(date.today())
        if self.state["day"] != today:
            self.state["day"] = today
            self.state["realized_today"] = 0.0

    # --- pomocnicze ---------------------------------------------------------
    @property
    def budget(self):
        return float(self.cfg["budget"])

    def invested(self):
        return sum(p["qty"] * p["entry"] for p in self.state["positions"].values())

    def tickers(self):
        out = []
        for line in self.cfg.get("tickers", []):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if "=" in line:
                t, y = [x.strip() for x in line.split("=", 1)]
            else:
                t, y = line, yahoo_symbol(line)
            out.append((t, y))
        return out

    # --- sprzedaż (sprawdzana co minutę) --------------------------------------
    def manage_exits(self):
        if not self.state["positions"]:
            return
        dry = self.cfg.get("dry_run")
        broker = {} if dry else self.c.positions()
        ymap = dict(self.tickers())
        for t, pos in list(self.state["positions"].items()):
            if dry:
                try:
                    price = self.candles(ymap.get(t, yahoo_symbol(t)))[-1]["c"]
                except Exception:  # noqa: BLE001
                    continue
                bp = {"quantityAvailableForTrading": pos["qty"]}
            else:
                bp = broker.get(t)
                if not bp:
                    self.log(f"{t}: pozycji nie ma już na koncie (sprzedana ręcznie?) – usuwam z bota.")
                    del self.state["positions"][t]
                    continue
                price = float(bp.get("currentPrice") or 0)
            if price <= 0:
                continue
            pos["high"] = max(pos["high"], price)
            pos["last"] = price
            sell, why = exit_signal(pos, price, self.s)
            if not sell:
                continue
            avail = float(bp.get("quantityAvailableForTrading", bp.get("quantity", 0)) or 0)
            qty = floor_qty(min(pos["qty"], avail), self.cfg.get("qty_decimals", 2))
            if qty <= 0:
                self.log(f"{t}: chcę sprzedać ({why}), ale brak dostępnych akcji.")
                continue
            self.log(f"SPRZEDAŻ {t} {qty} szt. @ ~{price:.2f} – {why}")
            if self.cfg.get("dry_run"):
                self.log("   (tryb symulacji – zlecenie NIE wysłane)")
            else:
                self.c.market_order(t, -qty)
            pnl = (price - pos["entry"]) * qty
            self.state["realized_today"] += pnl
            self.state["realized_total"] += pnl
            self.state["trades"].append({
                "czas": datetime.now().strftime("%Y-%m-%d %H:%M"), "ticker": t,
                "kupno": round(pos["entry"], 4), "sprzedaz": round(price, 4),
                "ilosc": qty, "wynik": round(pnl, 2), "powod": why})
            self.state["trades"] = self.state["trades"][-300:]
            del self.state["positions"][t]
            self.state["cooldown"][t] = time.time()
        self.save()

    # --- kupno (sprawdzane co interwał, domyślnie 15 min) -----------------------
    def scan_entries(self):
        self._new_day()
        if self.state["realized_today"] <= -self.budget * self.s["daily_loss_pct"] / 100:
            self.log(f"Dzienny limit straty osiągnięty ({self.state['realized_today']:.2f}) – "
                     "dziś bez nowych zakupów.")
            return
        slots = int(self.s["max_positions"]) - len(self.state["positions"])
        if slots <= 0:
            self.log("Wszystkie miejsca na pozycje zajęte – czekam na sprzedaż.")
            return
        per_trade = self.budget / int(self.s["max_positions"])
        free_budget = self.budget - self.invested()
        broker = None
        for t, ysym in self.tickers():
            if self.stop_event.is_set() or slots <= 0:
                break
            if t in self.state["positions"]:
                continue
            cd = self.state["cooldown"].get(t, 0)
            if time.time() - cd < self.s["cooldown_min"] * 60:
                continue
            try:
                candles = self.candles(ysym)
            except Exception as e:  # noqa: BLE001
                self.log(f"{t}: brak danych ({e})")
                continue
            ok, why = entry_signal(candles, self.s)
            if not ok:
                self.log(f"{t}: pomijam – {why}")
                continue
            price = candles[-1]["c"]
            value = min(per_trade, free_budget)
            if broker is None:
                if self.cfg.get("dry_run"):
                    broker = {}
                else:
                    broker = self.c.positions()
                    cash = self.c.cash_available()
                    free_budget = min(free_budget, cash * 0.98)
                    value = min(value, free_budget)
            if t in broker:
                self.log(f"{t}: sygnał, ale masz tę spółkę poza botem – nie mieszam pozycji.")
                continue
            qty = floor_qty(value / price, self.cfg.get("qty_decimals", 2))
            if qty <= 0 or qty * price < 1:
                self.log(f"{t}: sygnał, ale za mało środków na zakup.")
                continue
            self.log(f"KUPNO {t} {qty} szt. @ ~{price:.2f} (≈{qty * price:.2f}) – {why}")
            if self.cfg.get("dry_run"):
                self.log("   (tryb symulacji – zlecenie NIE wysłane)")
            else:
                self.c.market_order(t, qty)
            self.state["positions"][t] = {
                "qty": qty, "entry": price, "high": price, "last": price,
                "opened": datetime.now().strftime("%Y-%m-%d %H:%M")}
            free_budget -= qty * price
            slots -= 1
            self.save()

    # --- pętla --------------------------------------------------------------
    def run(self):
        interval = int(self.cfg.get("scan_minutes", 15)) * 60
        next_scan = 0
        mode = "SYMULACJA" if self.cfg.get("dry_run") else self.cfg.get("env", "demo").upper()
        self.log(f"Bot wystartował ({mode}). Kwota do gry: {self.budget:.2f}, "
                 f"skan co {interval // 60} min, sprawdzanie sprzedaży co minutę.")
        while not self.stop_event.is_set():
            try:
                self.manage_exits()
                if time.time() >= next_scan:
                    self.scan_entries()
                    next_scan = time.time() + interval
            except T212Error as e:
                self.log(f"Błąd Trading 212: {e}")
            except Exception as e:  # noqa: BLE001
                self.log(f"Błąd: {e}")
            self.stop_event.wait(60)
        self.log("Bot zatrzymany. Otwarte pozycje zostają na koncie.")

    def stop(self):
        self.stop_event.set()
