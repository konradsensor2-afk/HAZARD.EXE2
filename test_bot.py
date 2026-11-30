"""Testy strategii i silnika bez internetu (sztuczne dane i sztuczny broker)."""
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bot_core import BotEngine, entry_signal, exit_signal, floor_qty, yahoo_symbol  # noqa: E402


def make_candles(spike=True):
    now = time.time()
    out = []
    price = 100.0
    for i in range(60):
        price += 0.3 if i % 2 else -0.2
        out.append({"t": now - (60 - i) * 900, "o": price - 0.05, "h": price + 0.1,
                    "l": price - 0.1, "c": price, "v": 1000})
    if spike:
        out[-2]["v"] = 3500  # ostatnia zamknięta świeca ze skokiem wolumenu
    return out


class FakeBroker:
    def __init__(self):
        self.pos = {}
        self.orders = []
        self.price = 106.0

    def positions(self):
        return {t: {"currentPrice": self.price, "quantity": q, "quantityAvailableForTrading": q}
                for t, q in self.pos.items()}

    def cash_available(self):
        return 10000.0

    def market_order(self, t, q):
        self.orders.append((t, q))
        self.pos[t] = round(self.pos.get(t, 0) + q, 6)
        if self.pos[t] <= 0:
            del self.pos[t]


def main():
    assert yahoo_symbol("AAPL_US_EQ") == "AAPL"
    assert yahoo_symbol("BRK.B_US_EQ") == "BRK-B"
    assert floor_qty(1.239, 2) == 1.23
    ok, why = entry_signal(make_candles(True))
    assert ok, why
    ok, why = entry_signal(make_candles(False))
    assert not ok and "wolumenu" in why
    assert exit_signal({"entry": 100, "high": 100}, 96)[0]          # stop-loss
    assert exit_signal({"entry": 100, "high": 105}, 102.3)[0]       # trailing
    assert not exit_signal({"entry": 100, "high": 103}, 102.5)[0]   # trzymaj
    assert exit_signal({"entry": 100, "high": 100}, 106.5)[0]       # take profit

    broker = FakeBroker()
    state = os.path.join(tempfile.mkdtemp(), "state.json")
    cfg = {"budget": 300, "tickers": ["AAPL_US_EQ", "MSFT_US_EQ"], "dry_run": False,
           "qty_decimals": 2, "env": "demo"}
    logs = []
    bot = BotEngine(broker, cfg, state, logs.append, candle_source=lambda s: make_candles(True))
    bot.scan_entries()
    assert len(bot.state["positions"]) == 2, logs
    assert bot.invested() <= 300
    assert all(q > 0 for _, q in broker.orders)
    broker.price = 96.0  # spadek – stop-loss
    bot.manage_exits()
    assert not bot.state["positions"], logs
    assert broker.pos == {}, broker.pos
    assert bot.state["realized_today"] < 0
    # cooldown – nie kupuje od razu ponownie
    bot.scan_entries()
    assert not bot.state["positions"]
    print("OK - testy bota przeszly")
    for line in logs:
        print("  ", line.encode("ascii", "replace").decode())


if __name__ == "__main__":
    main()
