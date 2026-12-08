"""Tickerlisten für den Screener.

S&P 500 und Nasdaq 100 werden bei jedem Lauf frisch von Wikipedia geladen.
Schweiz und Europa sind fest hinterlegt (Yahoo-Finance-Kürzel).
"""

from io import StringIO

import pandas as pd
import requests

HEADERS = {"User-Agent": "Mozilla/5.0 (growth-screener; GitHub Actions)"}


def _wiki_tables(url):
    html = requests.get(url, headers=HEADERS, timeout=30).text
    return pd.read_html(StringIO(html))


def _yahoo(symbol):
    # Wikipedia schreibt BRK.B, Yahoo erwartet BRK-B
    return str(symbol).strip().replace(".", "-")


def _ticker_column(url, min_rows):
    """Sucht in allen Tabellen der Seite eine Spalte «Ticker»/«Symbol» mit genug Zeilen."""
    for t in _wiki_tables(url):
        if len(t) < min_rows:
            continue
        cols = [" ".join(map(str, c)) if isinstance(c, tuple) else str(c) for c in t.columns]
        for i, name in enumerate(cols):
            low = name.lower()
            if "ticker" in low or "symbol" in low:
                values = t.iloc[:, i].dropna().astype(str)
                return [_yahoo(s) for s in values if 0 < len(s) <= 6]
    return []


def sp500():
    return _ticker_column("https://en.wikipedia.org/wiki/List_of_S%26P_500_companies", 400)


def nasdaq100():
    return _ticker_column("https://en.wikipedia.org/wiki/Nasdaq-100", 90)


SWITZERLAND = [s + ".SW" for s in """
NESN NOVN ROG UBSG ZURN ABBN CFR SIKA HOLN LONN ALC GIVN PGHN SREN SCMN LOGN
KNIN GEBN SLHN SOON STMN SGSN
ADEN BALN BARN BAER CLN EMSN GALD HELN VACN SCHP SPSN TEMN SUN FHZN LISN LISP
SDZ BKW AMS BCVN DOKA IFCN BUCN SFSN GF SIGN MOVE YPSN COTN BEAN TECN DAE
INRN ALLN VONN ARYN SQN ZEHN KARN ACLN BANB SRAIL DESN BCHN VZN MEDX
""".split()]

EUROPE = (
    [s + ".DE" for s in """SAP SIE ALV DTE MBG BMW BAS BAYN MUV2 IFX ADS DB1 DBK RWE EOAN
        VOW3 DHL HEN3 MRK RHM ENR MTX SY1 HNR1 BEI CBK P911 ZAL VNA SHL QIA CON HEI""".split()]
    + [s + ".PA" for s in """MC OR RMS TTE SAN AIR SU AI BNP CS DG EL KER SAF RI BN CAP DSY
        ENGI ACA GLE ORA SGO VIE HO ML PUB LR STMPA BVI TEP""".split()]
    + [s + ".AS" for s in """ASML PRX INGA ADYEN HEIA AD PHIA WKL ASM BESI UMG MT RAND NN
        ABN KPN""".split()]
    + [s + ".L" for s in """AZN SHEL HSBA ULVR BP GSK RIO REL DGE BATS LSEG NG BARC LLOY RR
        CPG EXPN GLEN AAL PRU HLN BA TSCO VOD NWG AHT III STAN IHG SGE ADM SMIN HLMA
        AUTO RMV ITRK""".split()]
    + [s + ".MC" for s in "ITX IBE SAN BBVA AMS FER CABK TEF REP AENA".split()]
    + [s + ".MI" for s in "ENEL ISP UCG ENI RACE STLAM G PRY MONC MB TRN".split()]
    + [s + ".CO" for s in """NOVO-B DSV MAERSK-B ORSTED VWS CARL-B GMAB COLO-B PNDORA
        NSIS-B""".split()]
    + [s + ".ST" for s in """ATCO-A INVE-B VOLV-B ERIC-B ASSA-B SAND HEXA-B EVO SEB-A
        SHB-A EQT ESSITY-B EPI-A NIBE-B ADDT-B LIFCO-B""".split()]
    + [s + ".OL" for s in "EQNR DNB NHY TEL MOWI YAR KOG".split()]
    + [s + ".HE" for s in "NOKIA NDA-FI KNEBV SAMPO UPM NESTE WRT1V".split()]
    + [s + ".BR" for s in "ABI UCB KBC ARGX".split()]
)


def all_tickers():
    """Gibt {ticker: [indizes]} zurück."""
    groups = {"S&P 500": [], "Nasdaq 100": [], "Schweiz": SWITZERLAND, "Europa": EUROPE}
    try:
        groups["S&P 500"] = sp500()
    except Exception as exc:  # noqa: BLE001
        print("S&P 500 konnte nicht geladen werden:", exc)
    try:
        groups["Nasdaq 100"] = nasdaq100()
    except Exception as exc:  # noqa: BLE001
        print("Nasdaq 100 konnte nicht geladen werden:", exc)

    result = {}
    for name, tickers in groups.items():
        print(f"{name}: {len(tickers)} Ticker")
        for t in tickers:
            result.setdefault(t, [])
            if name not in result[t]:
                result[t].append(name)
    return result
