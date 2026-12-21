"""Spec v3 (diversified daily trend following): data check and the two one-time tests.

    python scripts/run_v3.py check-data                         # 1. data only, no results
    python scripts/run_v3.py costs                              #    cost table per market, no results
    python scripts/run_v3.py step1 --confirm-once               # 2. 2008-2023, once
    python scripts/run_v3.py step2 --confirm-once               # 3. 2024-2026, once, only if step 1 passed

Inputs: data/daily/*.csv (scripts/download_yahoo.py; Stooq format), data/costs_v3.csv
(scripts/measure_costs_mt5.py). Rules: smcbot/research/trend_v3.py.
Pass criteria are fixed in the approved spec (21 Dec 2026) and copied here.
Reports are written in German to reports/.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from smcbot.research import trend_v3 as T  # noqa: E402

STEP1 = ("2008-01-01", "2023-12-31")
STEP2_START = "2024-01-01"
REPORTS = Path("reports")
KEEP_FILE = Path("data/v3_markets.txt")


def _load(args, until: str | None):
    tables, missing = T.load_folder(args.stooq_dir)
    if until is not None:
        tables = {s: df.loc[:until] for s, df in tables.items()}   # never look past the window
    return tables, missing


def check_data(args) -> None:
    tables, missing = _load(args, STEP1[1])
    rows = T.quality_check(tables, test_from=STEP1[0], test_to=STEP1[1])
    keep = [r.symbol for r in rows if r.ok]
    out = ["# Spec v3: Datenprüfung", "",
           "Prüft nur die Datenqualität 2007 bis 2023, keine Gewinne. Regeln: Daten ab spätestens 1.1.2007, "
           "mindestens 95% der Handelstage, höchstens 0.5% fehlerhafte Zeilen, höchstens 6 Roll-Lücken pro Jahr. "
           "Hoch/Tief-Abweichungen bis 0.1% werden vorher repariert (Entscheid Nico, 21.12.2026).", "",
           "| Markt | Symbol | Daten ab | Abdeckung | Roll-Lücken | repariert | Ergebnis |",
           "| --- | --- | --- | --- | --- | --- | --- |"]
    for r in rows:
        first = r.first.date() if r.first is not None else "-"
        rep = tables[r.symbol].attrs.get("repaired", 0) if r.symbol in tables else 0
        out.append(f"| {T.BY_SYMBOL[r.symbol].name} | {r.symbol} | {first} | {r.coverage:.0%} | {r.rolls} | {rep} | "
                   f"{'ok' if r.ok else 'RAUS: ' + r.reason} |")
    out += ["", f"**{len(keep)} von {len(rows)} Märkten** gehen in den Test.", ""]
    groups = sorted({T.BY_SYMBOL[s].group for s in keep})
    out.append(f"Gruppen im Test: {', '.join(groups)}.")
    if len(keep) < 15:
        out += ["", "WARNUNG: Weniger als 15 Märkte. Die Spec verlangt 20 bis 25. Vor dem Test mit Nico besprechen."]
    REPORTS.mkdir(exist_ok=True)
    (REPORTS / "v3_datenpruefung.md").write_text("\n".join(out), encoding="utf-8")
    KEEP_FILE.parent.mkdir(parents=True, exist_ok=True)
    KEEP_FILE.write_text("\n".join(keep), encoding="utf-8")
    print("\n".join(out))
    if missing:
        print(f"\nFehlende Dateien in {args.stooq_dir}: {', '.join(missing)}")


def _costs(args, tables) -> dict[str, T.Cost]:
    """Published costs (default, Nico's choice 21 Dec 2026) or an MT5-measured file."""
    if not args.costs.exists():
        sys.exit(f"{args.costs} fehlt.")
    if "spread_price" in pd.read_csv(args.costs, nrows=1).columns:
        return T.costs_from_published(args.costs, tables)
    return T.costs_from_csv(args.costs)


def _keep() -> list[str]:
    if not KEEP_FILE.exists():
        sys.exit("Zuerst 'check-data' laufen lassen.")
    return [s for s in KEEP_FILE.read_text(encoding="utf-8").split() if s]


def _fmt(x, pct=False):
    if x is None or (isinstance(x, float) and np.isnan(x)):
        return "-"
    return f"{x:.1%}" if pct else f"{x:.2f}"


def show_costs(args) -> None:
    keep = _keep()
    tables, _ = _load(args, None)
    costs = _costs(args, tables)
    out = ["# Spec v3: Kosten pro Markt", "",
           f"Quelle: {args.costs}. Umgerechnet mit dem letzten Schlusskurs. Swap-Gutschriften = 0.", "",
           "| Markt | Spread (bp) | Kommission je Seite (bp) | Swap long (% pro Jahr) | Swap short (% pro Jahr) |",
           "| --- | --- | --- | --- | --- |"]
    for s in keep:
        c = costs.get(s)
        if c is None:
            out.append(f"| {T.BY_SYMBOL[s].name} | FEHLT | | | |")
            continue
        out.append(f"| {T.BY_SYMBOL[s].name} | {c.spread_frac * 1e4:.2f} | {c.commission_frac * 1e4:.2f} | "
                   f"{c.swap_long_frac * 365 * 100:.1f} | {c.swap_short_frac * 365 * 100:.1f} |")
    REPORTS.mkdir(exist_ok=True)
    (REPORTS / "v3_kosten.md").write_text("\n".join(out), encoding="utf-8")
    print("\n".join(out))


def step1(args) -> None:
    out_path = REPORTS / "v3_schritt1.md"
    if not args.confirm_once:
        sys.exit("Einmaliger Test. Mit --confirm-once starten.")
    if out_path.exists():
        sys.exit(f"{out_path} existiert: Schritt 1 lief schon. Kein zweiter Lauf.")
    keep = _keep()
    tables, _ = _load(args, None)
    costs = _costs(args, tables)      # converted at today's prices, as published today
    no_cost = [s for s in keep if s not in costs]
    if no_cost:
        sys.exit(f"Keine Brokerkosten für: {', '.join(no_cost)}. Erst nachtragen (oder Markt fehlt beim Broker -> "
                 "mit Nico klären, bevor der Test läuft).")
    tables, _ = _load(args, STEP1[1])
    data = T.prepare(tables, keep)
    s0, s1 = STEP1
    base = T.run(data, costs, s0, s1, 1.0)
    stress = T.run(data, costs, s0, s1, 1.5)
    st0, st = T.stats(base), T.stats(stress)
    no_swap = {k: T.Cost(v.spread_frac, v.commission_frac, 0.0, 0.0) for k, v in costs.items()}
    st_noswap = T.stats(T.run(data, no_swap, s0, s1, 1.5))
    swap_cost = st_noswap["final"] - st["final"]
    rnd = []
    for k in range(args.random_repeats):
        rnd.append(T.stats(T.run(data, costs, s0, s1, 1.5, signal_override=T.shifted_signals(data, k)))["sharpe"])
        if (k + 1) % 10 == 0:
            print(f"Zufall {k + 1}/{args.random_repeats}", flush=True)
    rnd = np.array(rnd)
    bh = T.stats(T.run(data, costs, s0, s1, 1.5, signal_override=T.long_only_signals(data)))
    ftmo = T.ftmo_check(data, costs, s0, s1, 1.5)
    breach = float((ftmo["outcome"] == "Regelbruch").mean())

    checks = [
        ("Profitfaktor nach Kosten x1.5 mindestens 1.3", st["pf"] >= 1.3, _fmt(st["pf"])),
        ("Sharpe pro Jahr über 0.5 (Kosten x1.5)", st["sharpe"] > 0.5, _fmt(st["sharpe"])),
        ("Sharpe höher als bei 95 von 100 Zufallsläufen", st["sharpe"] > np.percentile(rnd, 95),
         f"{_fmt(st['sharpe'])} vs. 95%-Grenze {_fmt(float(np.percentile(rnd, 95)))}"),
        ("Sharpe höher als Kaufen-und-Halten", st["sharpe"] > bh["sharpe"], f"{_fmt(st['sharpe'])} vs. {_fmt(bh['sharpe'])}"),
        ("Kein Markt über 25% des Gewinns", st["max_market_share"] <= 0.25, _fmt(st["max_market_share"], True)),
        ("Kein Jahr über 25% des Gewinns", st["max_year_share"] <= 0.25, _fmt(st["max_year_share"], True)),
        ("FTMO-Regelbruch in weniger als 10% der Startmonate", breach < 0.10, _fmt(breach, True)),
        ("Gewinn nach allen Swaps positiv", st["final"] > 1.0, f"Endkapital x{st['final']:.3f}, Swaps kosten {swap_cost:.1%}"),
    ]
    passed = all(ok for _, ok, _ in checks)
    contrib = stress.contrib.sort_values(ascending=False)
    ev = pd.Series([e[1].split(" ")[0] if e[1].startswith("Notfall") else e[1] for e in stress.events]).value_counts()
    out = [
        "# Spec v3: Schritt 1 (2008 bis 2023), einmaliger Test", "",
        f"Märkte ({len(keep)}): {', '.join(T.BY_SYMBOL[s].name for s in keep)}.", "",
        "## Kennzahlen", "",
        "| Wert | Kosten x1 | Kosten x1.5 |", "| --- | --- | --- |",
        f"| Rendite pro Jahr | {_fmt(st0['cagr'], True)} | {_fmt(st['cagr'], True)} |",
        f"| Schwankung pro Jahr | {_fmt(st0['vol'], True)} | {_fmt(st['vol'], True)} |",
        f"| Sharpe | {_fmt(st0['sharpe'])} | {_fmt(st['sharpe'])} |",
        f"| Profitfaktor | {_fmt(st0['pf'])} | {_fmt(st['pf'])} |",
        f"| Grösster Drawdown | {_fmt(st0['max_dd'], True)} | {_fmt(st['max_dd'], True)} |",
        f"| Trades | {st0['trades']} | {st['trades']} |",
        f"| Trefferquote | {_fmt(st0['win_rate'], True)} | {_fmt(st['win_rate'], True)} |", "",
        f"Zufall ({args.random_repeats} Läufe, Kosten x1.5): Median-Sharpe {_fmt(float(np.median(rnd)))}, "
        f"95%-Grenze {_fmt(float(np.percentile(rnd, 95)))}. Kaufen-und-Halten: Sharpe {_fmt(bh['sharpe'])}, "
        f"Rendite {_fmt(bh['cagr'], True)} pro Jahr.", "",
        f"FTMO-Simulation ({len(ftmo)} Startmonate, Kosten x1.5): "
        + ", ".join(f"{k} {v}" for k, v in ftmo["outcome"].value_counts().items())
        + (f". Median bis +10%: {int(ftmo.loc[ftmo['outcome'] == 'bestanden', 'days'].median())} Tage."
           if (ftmo["outcome"] == "bestanden").any() else "."), "",
        "Ereignisse (Kosten x1.5): " + (", ".join(f"{k} {v}x" for k, v in ev.items()) or "keine"), "",
        "## Pro Jahr (Kosten x1.5)", "", "| Jahr | Rendite |", "| --- | --- |",
        *[f"| {y} | {_fmt(v, True)} |" for y, v in st["by_year"].items()], "",
        "## Pro Markt (Beitrag, Anteil vom Startkapital, Kosten x1.5)", "", "| Markt | Beitrag |", "| --- | --- |",
        *[f"| {T.BY_SYMBOL[s].name} | {_fmt(v, True)} |" for s, v in contrib.items()], "",
        "## Bestehenskriterien (fix seit 21.12.2026)", "", "| Kriterium | erfüllt | Wert |", "| --- | --- | --- |",
        *[f"| {n} | {'ja' if ok else 'NEIN'} | {v} |" for n, ok, v in checks], "",
        "## Ergebnis", "",
        "ERGEBNIS: BESTANDEN. Nächster Schritt: Schritt 2 auf 2024 bis 2026, genau einmal." if passed else
        "ERGEBNIS: DURCHGEFALLEN. Laut Spec wird nicht nachgebessert.", "",
    ]
    REPORTS.mkdir(exist_ok=True)
    out_path.write_text("\n".join(out), encoding="utf-8")
    stress.curve.to_csv(REPORTS / "v3_schritt1_kurve.csv")
    print("\n".join(out))


def step2(args) -> None:
    out_path = REPORTS / "v3_schritt2.md"
    s1 = REPORTS / "v3_schritt1.md"
    if not args.confirm_once:
        sys.exit("Einmaliger Test. Mit --confirm-once starten.")
    if not s1.exists() or "ERGEBNIS: BESTANDEN" not in s1.read_text(encoding="utf-8"):
        sys.exit("Schritt 2 ist nur erlaubt, wenn Schritt 1 bestanden hat.")
    if out_path.exists():
        sys.exit(f"{out_path} existiert: Schritt 2 lief schon. Kein zweiter Lauf.")
    keep = _keep()
    tables, _ = _load(args, None)
    costs = _costs(args, tables)
    data = T.prepare(tables, keep)
    end = str(max(df.index.max() for df in data.values()).date())
    st = T.stats(T.run(data, costs, STEP2_START, end, 1.5))
    ftmo = T.ftmo_check(data, costs, STEP2_START, end, 1.5)
    breach = float((ftmo["outcome"] == "Regelbruch").mean())
    checks = [("Profitfaktor nach Kosten x1.5 mindestens 1.1", st["pf"] >= 1.1, _fmt(st["pf"])),
              ("FTMO-Regelbruch in weniger als 10% der Startmonate", breach < 0.10, _fmt(breach, True))]
    passed = all(ok for _, ok, _ in checks)
    out = [f"# Spec v3: Schritt 2 ({STEP2_START} bis {end}), einmaliger Test", "",
           f"Rendite pro Jahr {_fmt(st['cagr'], True)}, Sharpe {_fmt(st['sharpe'])}, grösster Drawdown "
           f"{_fmt(st['max_dd'], True)}, {st['trades']} Trades (Kosten x1.5).", "",
           "| Kriterium | erfüllt | Wert |", "| --- | --- | --- |",
           *[f"| {n} | {'ja' if ok else 'NEIN'} | {v} |" for n, ok, v in checks], "",
           "ERGEBNIS: BESTANDEN. Nächster Schritt: 6 Monate Demo." if passed else "ERGEBNIS: DURCHGEFALLEN.", ""]
    out_path.write_text("\n".join(out), encoding="utf-8")
    print("\n".join(out))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("step", choices=["check-data", "costs", "step1", "step2"])
    ap.add_argument("--stooq-dir", type=Path, default=Path("data/daily"), help="daily CSVs (Yahoo since 21 Dec 2026)")
    ap.add_argument("--costs", type=Path, default=Path("config/costs_published_2026-12-21.csv"))
    ap.add_argument("--confirm-once", action="store_true")
    ap.add_argument("--random-repeats", type=int, default=100)
    args = ap.parse_args()
    {"check-data": check_data, "costs": show_costs, "step1": step1, "step2": step2}[args.step](args)


if __name__ == "__main__":
    main()
