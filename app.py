"""Trading212 AutoBot – okno programu.

Uruchomienie: python app.py
"""
import json
import os
import queue
import threading
import tkinter as tk
from datetime import datetime
from tkinter import messagebox, ttk

from bot_core import DEFAULT_STRATEGY, BotEngine, T212Client, T212Error

APP = "Trading212 AutoBot"
VERSION = "2.0"

BG, PANEL, PANEL2, BORDER = "#0d1117", "#161b22", "#1c2230", "#2a3140"
TEXT, MUTED = "#e6edf3", "#8b949e"
ACCENT, GREEN, RED, ORANGE = "#2f81f7", "#3fb950", "#f85149", "#d29922"
FONT, MONO = "Segoe UI", "Consolas"


def data_dir():
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    p = os.path.join(base, "T212AutoBot")
    os.makedirs(p, exist_ok=True)
    return p


CFG_PATH = os.path.join(data_dir(), "config.json")
STATE_PATH = os.path.join(data_dir(), "state.json")
LOG_PATH = os.path.join(data_dir(), "bot.log")

DEFAULT_CFG = {
    "api_key": "", "api_secret": "", "env": "demo", "dry_run": True,
    "budget": 100.0, "scan_minutes": 15, "qty_decimals": 2,
    "tickers": ["AAPL_US_EQ", "MSFT_US_EQ", "NVDA_US_EQ", "AMD_US_EQ",
                "AMZN_US_EQ", "META_US_EQ", "TSLA_US_EQ", "GOOGL_US_EQ"],
    "strategy": {},
}


def load_cfg():
    cfg = json.loads(json.dumps(DEFAULT_CFG))
    try:
        with open(CFG_PATH, encoding="utf-8") as f:
            cfg.update(json.load(f))
    except (OSError, ValueError):
        pass
    return cfg


def save_cfg(cfg):
    with open(CFG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


def entry(master, var, show=None, width=30):
    return tk.Entry(master, textvariable=var, show=show, width=width, bg="#0b0f14", fg=TEXT,
                    insertbackground=TEXT, relief="flat", font=(FONT, 10),
                    highlightthickness=1, highlightbackground=BORDER, highlightcolor=ACCENT)


def btn(master, text, cmd, color=PANEL2, fg=TEXT, bold=False):
    return tk.Button(master, text=text, command=cmd, bg=color, fg=fg, relief="flat", bd=0,
                     activebackground=color, activeforeground=fg, cursor="hand2",
                     font=(FONT, 10, "bold" if bold else "normal"), padx=14, pady=8)


class Card(tk.Frame):
    def __init__(self, master, title=None, **kw):
        super().__init__(master, bg=PANEL, highlightbackground=BORDER, highlightthickness=1,
                         padx=14, pady=10, **kw)
        if title:
            tk.Label(self, text=title, bg=PANEL, fg=TEXT, font=(FONT, 11, "bold")).pack(anchor="w", pady=(0, 6))


class Stat(tk.Frame):
    def __init__(self, master, label):
        super().__init__(master, bg=PANEL, highlightbackground=BORDER, highlightthickness=1,
                         padx=14, pady=10)
        tk.Label(self, text=label, bg=PANEL, fg=MUTED, font=(FONT, 9)).pack(anchor="w")
        self.v = tk.Label(self, text="—", bg=PANEL, fg=TEXT, font=(FONT, 18, "bold"))
        self.v.pack(anchor="w")

    def set(self, text, color=TEXT):
        self.v.config(text=text, fg=color)


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.cfg = load_cfg()
        self.engine = None
        self.thread = None
        self.logq = queue.Queue()
        self.title(f"{APP} {VERSION}")
        self.geometry("1240x780")
        self.minsize(1050, 680)
        self.configure(bg=BG)
        self._style()
        self._build()
        self.after(200, self._tick)
        self.protocol("WM_DELETE_WINDOW", self.on_close)

    def _style(self):
        s = ttk.Style(self)
        s.theme_use("clam")
        s.configure("Treeview", background="#0b0f14", fieldbackground="#0b0f14", foreground=TEXT,
                    rowheight=26, bordercolor=BORDER, font=(FONT, 10))
        s.configure("Treeview.Heading", background=PANEL2, foreground=MUTED, relief="flat",
                    font=(FONT, 9, "bold"))
        s.map("Treeview", background=[("selected", "#1f3a5f")])

    # --- budowa okna -------------------------------------------------------
    def _build(self):
        top = tk.Frame(self, bg=PANEL, padx=20, pady=12)
        top.pack(fill="x")
        tk.Label(top, text="Trading212 ", bg=PANEL, fg=TEXT, font=(FONT, 17, "bold")).pack(side="left")
        tk.Label(top, text="AutoBot", bg=PANEL, fg=ACCENT, font=(FONT, 17, "bold")).pack(side="left")
        self.status = tk.Label(top, text="● zatrzymany", bg=PANEL, fg=MUTED, font=(FONT, 11))
        self.status.pack(side="right")
        self.mode_lbl = tk.Label(top, bg=PANEL, font=(FONT, 10, "bold"), padx=10)
        self.mode_lbl.pack(side="right", padx=12)
        tk.Frame(self, bg=ACCENT, height=2).pack(fill="x")

        body = tk.Frame(self, bg=BG, padx=16, pady=14)
        body.pack(fill="both", expand=True)

        # lewa kolumna – ustawienia
        left = tk.Frame(body, bg=BG, width=330)
        left.pack(side="left", fill="y")
        left.pack_propagate(False)

        money = Card(left, "Kwota do gry")
        money.pack(fill="x")
        self.v_budget = tk.StringVar(value=str(self.cfg["budget"]))
        row = tk.Frame(money, bg=PANEL)
        row.pack(fill="x")
        e = tk.Entry(row, textvariable=self.v_budget, bg="#0b0f14", fg=TEXT, insertbackground=TEXT,
                     relief="flat", font=(FONT, 20, "bold"), width=10, justify="right",
                     highlightthickness=1, highlightbackground=BORDER, highlightcolor=ACCENT)
        e.pack(side="left", ipady=4)
        tk.Label(row, text=" waluta konta", bg=PANEL, fg=MUTED).pack(side="left")
        tk.Label(money, text="Bot nigdy nie zainwestuje więcej niż ta kwota.\n"
                             "Resztę ustawia automatycznie.", bg=PANEL, fg=MUTED,
                 font=(FONT, 9), justify="left").pack(anchor="w", pady=(6, 0))

        acc = Card(left, "Konto Trading 212")
        acc.pack(fill="x", pady=10)
        self.v_key = tk.StringVar(value=self.cfg["api_key"])
        self.v_sec = tk.StringVar(value=self.cfg["api_secret"])
        for label, var, show in (("Klucz API", self.v_key, None), ("Sekret API", self.v_sec, "•")):
            tk.Label(acc, text=label, bg=PANEL, fg=MUTED, font=(FONT, 9)).pack(anchor="w")
            entry(acc, var, show=show).pack(fill="x", ipady=4, pady=(0, 6))
        self.v_env = tk.StringVar(value=self.cfg["env"])
        envrow = tk.Frame(acc, bg=PANEL)
        envrow.pack(fill="x")
        for val, txt in (("demo", "Demo (wirtualne)"), ("live", "Prawdziwe pieniądze")):
            tk.Radiobutton(envrow, text=txt, value=val, variable=self.v_env, bg=PANEL, fg=TEXT,
                           selectcolor="#0b0f14", activebackground=PANEL, activeforeground=TEXT,
                           command=self._update_mode).pack(side="left", padx=(0, 10))
        self.v_dry = tk.BooleanVar(value=self.cfg["dry_run"])
        tk.Checkbutton(acc, text="Symulacja (nie wysyłaj zleceń)", variable=self.v_dry, bg=PANEL,
                       fg=TEXT, selectcolor="#0b0f14", activebackground=PANEL,
                       activeforeground=TEXT, command=self._update_mode).pack(anchor="w", pady=(6, 0))
        btn(acc, "Sprawdź połączenie", self.test_conn).pack(fill="x", pady=(8, 0))

        tick = Card(left, "Spółki (ticker Trading 212)")
        tick.pack(fill="both", expand=True)
        self.t_tickers = tk.Text(tick, height=6, bg="#0b0f14", fg=TEXT, insertbackground=TEXT,
                                 relief="flat", font=(MONO, 10))
        self.t_tickers.insert("1.0", "\n".join(self.cfg["tickers"]))
        self.t_tickers.pack(fill="both", expand=True)
        tk.Label(tick, text="Akcje z USA: AAPL_US_EQ itd.\nInne giełdy: TICKER_T212=SYMBOL_YAHOO",
                 bg=PANEL, fg=MUTED, font=(FONT, 8), justify="left").pack(anchor="w", pady=(4, 0))

        btns = tk.Frame(left, bg=BG)
        btns.pack(fill="x", pady=(10, 0))
        self.b_start = btn(btns, "▶  START", self.start, color=GREEN, fg="#0d1117", bold=True)
        self.b_start.pack(side="left", fill="x", expand=True)
        self.b_stop = btn(btns, "■  STOP", self.stop, color=RED, fg="white", bold=True)
        self.b_stop.pack(side="left", fill="x", expand=True, padx=(8, 0))
        self.b_stop.config(state="disabled")

        # prawa kolumna – podgląd
        right = tk.Frame(body, bg=BG)
        right.pack(side="left", fill="both", expand=True, padx=(14, 0))
        stats = tk.Frame(right, bg=BG)
        stats.pack(fill="x")
        self.st_inv = Stat(stats, "Zainwestowane przez bota")
        self.st_open = Stat(stats, "Niezrealizowany wynik")
        self.st_today = Stat(stats, "Wynik dziś")
        self.st_total = Stat(stats, "Wynik łącznie")
        for i, w in enumerate((self.st_inv, self.st_open, self.st_today, self.st_total)):
            w.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 10, 0))
            stats.columnconfigure(i, weight=1)

        pos = Card(right, "Pozycje bota")
        pos.pack(fill="x", pady=10)
        cols = (("t", "Spółka", 130), ("q", "Ilość", 70), ("e", "Kupno", 80), ("l", "Teraz", 80),
                ("h", "Szczyt", 80), ("p", "Wynik %", 80), ("o", "Otwarta", 130))
        self.tree = ttk.Treeview(pos, columns=[c[0] for c in cols], show="headings", height=5)
        for k, txt, w in cols:
            self.tree.heading(k, text=txt)
            self.tree.column(k, width=w, anchor="w")
        self.tree.tag_configure("plus", foreground=GREEN)
        self.tree.tag_configure("minus", foreground=RED)
        self.tree.pack(fill="x")

        nb = ttk.Notebook(right)
        nb.pack(fill="both", expand=True)
        logf = tk.Frame(nb, bg=PANEL)
        self.log_txt = tk.Text(logf, bg="#0b0f14", fg=TEXT, font=(MONO, 9), relief="flat",
                               wrap="word", state="disabled")
        sb = ttk.Scrollbar(logf, command=self.log_txt.yview)
        self.log_txt.config(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.log_txt.pack(fill="both", expand=True)
        self.log_txt.tag_configure("buy", foreground=GREEN)
        self.log_txt.tag_configure("sell", foreground=ORANGE)
        self.log_txt.tag_configure("err", foreground=RED)
        self.log_txt.tag_configure("dim", foreground=MUTED)
        nb.add(logf, text="  Dziennik decyzji  ")

        hist = tk.Frame(nb, bg=PANEL)
        hcols = (("czas", "Czas", 120), ("ticker", "Spółka", 110), ("kupno", "Kupno", 80),
                 ("sprzedaz", "Sprzedaż", 80), ("ilosc", "Ilość", 60), ("wynik", "Wynik", 80),
                 ("powod", "Powód", 380))
        self.hist = ttk.Treeview(hist, columns=[c[0] for c in hcols], show="headings")
        for k, txt, w in hcols:
            self.hist.heading(k, text=txt)
            self.hist.column(k, width=w, anchor="w")
        self.hist.tag_configure("plus", foreground=GREEN)
        self.hist.tag_configure("minus", foreground=RED)
        self.hist.pack(fill="both", expand=True)
        nb.add(hist, text="  Historia transakcji  ")

        self._update_mode()
        self.refresh_view()

    # --- logika okna --------------------------------------------------------
    def _update_mode(self):
        if self.v_dry.get():
            self.mode_lbl.config(text="SYMULACJA", fg=ACCENT)
        elif self.v_env.get() == "live":
            self.mode_lbl.config(text="PRAWDZIWE PIENIĄDZE", fg=RED)
        else:
            self.mode_lbl.config(text="KONTO DEMO", fg=ORANGE)

    def collect(self):
        try:
            budget = float(self.v_budget.get().replace(",", ".").replace(" ", ""))
        except ValueError:
            raise ValueError("Wpisz poprawną kwotę do gry, np. 200")
        if budget < 10:
            raise ValueError("Kwota do gry musi wynosić co najmniej 10.")
        self.cfg.update({
            "budget": budget, "api_key": self.v_key.get().strip(),
            "api_secret": self.v_sec.get().strip(), "env": self.v_env.get(),
            "dry_run": self.v_dry.get(),
            "tickers": [t.strip() for t in self.t_tickers.get("1.0", "end").splitlines() if t.strip()],
        })
        save_cfg(self.cfg)
        return self.cfg

    def log(self, msg):
        line = f"{datetime.now():%H:%M:%S}  {msg}"
        self.logq.put(line)
        try:
            with open(LOG_PATH, "a", encoding="utf-8") as f:
                f.write(f"{datetime.now():%Y-%m-%d} {line}\n")
        except OSError:
            pass

    def test_conn(self):
        try:
            cfg = self.collect()
        except ValueError as e:
            messagebox.showwarning(APP, str(e))
            return
        if not cfg["api_key"] or not cfg["api_secret"]:
            messagebox.showwarning(APP, "Wpisz klucz i sekret API z aplikacji Trading 212.")
            return

        def job():
            try:
                c = T212Client(cfg["api_key"], cfg["api_secret"], cfg["env"])
                s = c.summary()
                cash = (s.get("cash") or {}).get("availableToTrade")
                self.log(f"Połączono z kontem {cfg['env'].upper()} – wolne środki: {cash} {s.get('currency', '')}")
            except T212Error as e:
                self.log(f"Błąd połączenia: {e}")

        threading.Thread(target=job, daemon=True).start()

    def start(self):
        try:
            cfg = self.collect()
        except ValueError as e:
            messagebox.showwarning(APP, str(e))
            return
        client = None
        if not cfg["dry_run"]:
            if not cfg["api_key"] or not cfg["api_secret"]:
                messagebox.showwarning(APP, "Wpisz klucz i sekret API albo włącz symulację.")
                return
            if cfg["env"] == "live" and not messagebox.askyesno(
                    APP, f"Bot będzie handlował PRAWDZIWYMI pieniędzmi do kwoty {cfg['budget']:.2f}.\n\n"
                         "Automatyczny handel może przynieść straty. Kontynuować?", icon="warning"):
                return
            client = T212Client(cfg["api_key"], cfg["api_secret"], cfg["env"])
        self.engine = BotEngine(client, cfg, STATE_PATH, self.log)
        self.thread = threading.Thread(target=self.engine.run, daemon=True)
        self.thread.start()
        self.b_start.config(state="disabled")
        self.b_stop.config(state="normal")
        self.status.config(text="● działa", fg=GREEN)

    def stop(self):
        if self.engine:
            self.engine.stop()
        self.b_start.config(state="normal")
        self.b_stop.config(state="disabled")
        self.status.config(text="● zatrzymany", fg=MUTED)

    def _tick(self):
        try:
            while True:
                line = self.logq.get_nowait()
                tag = ("buy" if "KUPNO" in line else "sell" if "SPRZEDAŻ" in line
                       else "err" if "Błąd" in line else "dim" if "pomijam" in line else None)
                self.log_txt.config(state="normal")
                self.log_txt.insert("end", line + "\n", tag)
                self.log_txt.see("end")
                self.log_txt.config(state="disabled")
        except queue.Empty:
            pass
        self.refresh_view()
        if self.engine and self.thread and not self.thread.is_alive():
            self.stop()
        self.after(1500, self._tick)

    def refresh_view(self):
        st = self.engine.state if self.engine else None
        if st is None:
            try:
                with open(STATE_PATH, encoding="utf-8") as f:
                    st = json.load(f)
            except (OSError, ValueError):
                st = {"positions": {}, "trades": [], "realized_today": 0, "realized_total": 0}
        self.tree.delete(*self.tree.get_children())
        inv = unreal = 0.0
        for t, p in st.get("positions", {}).items():
            last = p.get("last", p["entry"])
            pct = (last / p["entry"] - 1) * 100
            inv += p["qty"] * p["entry"]
            unreal += (last - p["entry"]) * p["qty"]
            self.tree.insert("", "end", values=(t, p["qty"], f"{p['entry']:.2f}", f"{last:.2f}",
                                                f"{p['high']:.2f}", f"{pct:+.2f}%", p.get("opened", "")),
                             tags=("plus" if pct >= 0 else "minus",))
        col = lambda v: GREEN if v > 0 else RED if v < 0 else TEXT  # noqa: E731
        self.st_inv.set(f"{inv:.2f}")
        self.st_open.set(f"{unreal:+.2f}", col(unreal))
        self.st_today.set(f"{st.get('realized_today', 0):+.2f}", col(st.get("realized_today", 0)))
        self.st_total.set(f"{st.get('realized_total', 0):+.2f}", col(st.get("realized_total", 0)))
        trades = st.get("trades", [])
        if len(self.hist.get_children()) != len(trades):
            self.hist.delete(*self.hist.get_children())
            for tr in reversed(trades):
                self.hist.insert("", "end", values=[tr.get(k, "") for k in
                                                    ("czas", "ticker", "kupno", "sprzedaz", "ilosc", "wynik", "powod")],
                                 tags=("plus" if tr.get("wynik", 0) >= 0 else "minus",))

    def on_close(self):
        if self.engine and self.thread and self.thread.is_alive():
            if not messagebox.askyesno(APP, "Bot działa. Zatrzymać i zamknąć?\n"
                                            "Otwarte pozycje zostaną na koncie."):
                return
            self.engine.stop()
        self.destroy()


if __name__ == "__main__":
    App().mainloop()
