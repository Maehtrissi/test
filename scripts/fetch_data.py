"""Holt Kennzahlen von Yahoo Finance und schreibt data/stocks.json.

Läuft täglich per GitHub Action. Lokal: python scripts/fetch_data.py [--limit 20]
"""

import argparse
import json
import math
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

import yfinance as yf

sys.path.insert(0, str(Path(__file__).parent))
from tickers import all_tickers  # noqa: E402

OUT = Path(__file__).resolve().parent.parent / "data" / "stocks.json"

# Preise in Unterwährungen (Pence usw.)
SUB_UNITS = {"GBp": ("GBP", 100), "GBX": ("GBP", 100), "ZAc": ("ZAR", 100), "ILA": ("ILS", 100)}


def num(value):
    """Zahl oder None (filtert NaN, Strings, Unendlich)."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def fx_rates(currencies):
    rates = {"USD": 1.0}
    for cur in currencies:
        if cur in rates:
            continue
        try:
            hist = yf.Ticker(f"{cur}USD=X").history(period="5d")
            rates[cur] = float(hist["Close"].dropna().iloc[-1])
        except Exception as exc:  # noqa: BLE001
            print("Kein Wechselkurs für", cur, exc)
    return rates


_cagr_debug = {"n": 0}


def _debug(msg):
    if _cagr_debug["n"] < 5:
        _cagr_debug["n"] += 1
        print("  CAGR-Diagnose:", msg)


def revenue_cagr(ticker):
    """Jährliches Umsatzwachstum (CAGR) über die verfügbaren Geschäftsjahre (max. 3 Jahre)."""
    try:
        stmt = ticker.income_stmt
        if stmt is None or stmt.empty:
            _debug(f"{ticker.ticker}: leere Erfolgsrechnung")
            return None, None
        row = next((r for r in ("Total Revenue", "TotalRevenue", "Operating Revenue", "OperatingRevenue")
                    if r in stmt.index), None)
        if row is None and "Gross Profit" in stmt.index and "Cost Of Revenue" in stmt.index:
            # Umsatz = Bruttogewinn + Kosten der verkauften Waren
            rev = (stmt.loc["Gross Profit"] + stmt.loc["Cost Of Revenue"]).dropna().sort_index()
        elif row is None:
            _debug(f"{ticker.ticker}: {len(stmt.index)} Zeilen, mit rev/sales: {[i for i in stmt.index if re.search('rev|sales', str(i), re.I)]}, Spalten {list(stmt.columns)[:4]}")
            return None, None
        else:
            rev = stmt.loc[row].dropna().sort_index()  # alt -> neu
        rev = rev[rev > 0]
        if len(rev) < 2:
            return None, None
        rev = rev.iloc[-4:]
        years = len(rev) - 1
        cagr = (rev.iloc[-1] / rev.iloc[0]) ** (1 / years) - 1
        return num(cagr), years
    except Exception as exc:  # noqa: BLE001
        _debug(f"{ticker.ticker}: {type(exc).__name__}: {exc}")
        return None, None


def dividend_yield(info):
    """Dividendenrendite als Anteil (0.03 = 3 %). Yahoo liefert dividendYield in Prozent."""
    trailing = num(info.get("trailingAnnualDividendYield"))
    if trailing is not None and 0 < trailing < 0.5:
        return trailing
    pct = num(info.get("dividendYield"))
    if pct is not None and 0 < pct < 50:
        return pct / 100
    return 0.0 if info.get("quoteType") == "EQUITY" else None


RETRY = "RETRY"


def fetch_one(symbol, indices):
    """Gibt die Kennzahlen zurück, None (keine Daten) oder RETRY (z. B. Yahoo-Limit)."""
    for attempt in range(3):
        try:
            t = yf.Ticker(symbol)
            info = t.info or {}
            if not info.get("quoteType") and not info.get("shortName"):
                print("Keine Daten für", symbol, "| Felder:", list(info)[:5])
                return None
            break
        except Exception as exc:  # noqa: BLE001
            if attempt == 2:
                print("Fehler bei", symbol, exc)
                return RETRY
            time.sleep(5 * (attempt + 1))

    price = num(info.get("currentPrice")) or num(info.get("regularMarketPrice"))
    currency = info.get("currency") or "USD"
    sub = SUB_UNITS.get(currency)
    price_main = price / sub[1] if (price and sub) else price
    main_currency = sub[0] if sub else currency
    shares = num(info.get("sharesOutstanding")) or num(info.get("impliedSharesOutstanding"))

    revenue = num(info.get("totalRevenue"))
    fcf = num(info.get("freeCashflow"))
    debt = num(info.get("totalDebt"))
    cash = num(info.get("totalCash"))
    ebitda = num(info.get("ebitda"))
    ma200 = num(info.get("twoHundredDayAverage"))
    target = num(info.get("targetMeanPrice"))

    cagr, cagr_years = revenue_cagr(t)

    return {
        "symbol": symbol,
        "name": info.get("shortName") or info.get("longName") or symbol,
        "indices": indices,
        "sector": info.get("sector") or "Unbekannt",
        "industry": info.get("industry") or "",
        "country": info.get("country") or "",
        "currency": main_currency,
        "price": price,
        "priceCurrency": currency,
        # Rohwerte, Umrechnung in USD unten
        "_mcapLocal": (price_main * shares) if (price_main and shares) else num(info.get("marketCap")),
        "revGrowthQ": num(info.get("revenueGrowth")),
        "revCagr": cagr,
        "revCagrYears": cagr_years,
        "epsGrowthQ": num(info.get("earningsGrowth")),
        "grossMargin": num(info.get("grossMargins")),
        "operatingMargin": num(info.get("operatingMargins")),
        "profitMargin": num(info.get("profitMargins")),
        "fcfMargin": (fcf / revenue) if (fcf is not None and revenue) else None,
        "roe": num(info.get("returnOnEquity")),
        "pe": num(info.get("trailingPE")),
        "forwardPe": num(info.get("forwardPE")),
        "peg": num(info.get("trailingPegRatio")) or num(info.get("pegRatio")),
        "evSales": num(info.get("enterpriseToRevenue")),
        "netDebtEbitda": ((debt or 0) - (cash or 0)) / ebitda if (ebitda and ebitda > 0) else None,
        "fcfPositive": (fcf > 0) if fcf is not None else None,
        "vsMa200": (price / ma200 - 1) if (price and ma200) else None,
        "perf1y": num(info.get("52WeekChange")),
        "insiders": num(info.get("heldPercentInsiders")),
        "analystUpside": (target / price - 1) if (target and price) else None,
        "recommendation": num(info.get("recommendationMean")),
        "divYield": dividend_yield(info),
        "payoutRatio": num(info.get("payoutRatio")),
        "divYield5y": (num(info.get("fiveYearAvgDividendYield")) or 0) / 100 or None,
        "beta": num(info.get("beta")),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=0, help="nur die ersten N Ticker (Test)")
    parser.add_argument("--workers", type=int, default=3)
    args = parser.parse_args()

    tickers = all_tickers()
    items = list(tickers.items())
    if args.limit:
        items = items[: args.limit]
    print(f"Lade {len(items)} Aktien ...")

    rows, failed, retry = [], [], []
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(fetch_one, sym, idx): sym for sym, idx in items}
        for i, fut in enumerate(as_completed(futures), 1):
            row, sym = fut.result(), futures[fut]
            if row == RETRY:
                retry.append(sym)
            elif row:
                rows.append(row)
            else:
                failed.append(sym)
            if i % 50 == 0:
                print(f"  {i}/{len(items)}")

    # Zweiter und dritter Durchgang: langsam und nacheinander, damit Yahoo nicht blockiert
    for round_no in (1, 2):
        if not retry:
            break
        print(f"Durchgang {round_no + 1}: {len(retry)} Aktien nach Pause erneut laden ...")
        time.sleep(90)
        still = []
        for sym in retry:
            row = fetch_one(sym, tickers[sym])
            if row == RETRY:
                still.append(sym)
            elif row:
                rows.append(row)
            else:
                failed.append(sym)
            time.sleep(1.5)
        retry = still
    failed += retry

    rates = fx_rates({r["currency"] for r in rows})
    for r in rows:
        local = r.pop("_mcapLocal")
        rate = rates.get(r["currency"])
        r["marketCapUsd"] = local * rate if (local and rate) else None

    rows.sort(key=lambda r: r["marketCapUsd"] or 0, reverse=True)

    if len(rows) < 0.5 * len(items):
        print(f"Zu wenige Daten ({len(rows)} von {len(items)}), alte Datei bleibt bestehen.")
        sys.exit(1)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "updated": datetime.now(timezone.utc).isoformat(timespec="minutes"),
        "count": len(rows),
        "failed": sorted(failed),
        "stocks": rows,
    }
    OUT.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")))
    print(f"Fertig: {len(rows)} Aktien gespeichert, {len(failed)} fehlgeschlagen.")


if __name__ == "__main__":
    main()
