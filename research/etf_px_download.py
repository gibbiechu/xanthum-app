"""Download daily OHLCV for a fixed list of liquid, UNLEVERAGED US ETFs (2026-10-18) → backtest_data_etf/etf_px.pkl.
List fixed before testing: broad index, sectors, industries/themes, countries, bonds, commodities. No leveraged/inverse ETFs."""
from pathlib import Path
import pandas as pd, yfinance as yf
ROOT = Path(__file__).resolve().parent.parent
ETFS = ("SPY QQQ IWM DIA RSP MDY "                                      # broad
        "XLK XLF XLE XLV XLI XLY XLP XLU XLB XLRE XLC "                   # sectors
        "SMH SOXX IGV CIBR SKYY XBI IBB KRE KBE XHB ITB XRT XOP OIH XME GDX GDXJ SIL ITA JETS IYT TAN ICLN URA LIT ARKK BOTZ PAVE COPX "
        "EEM EFA FXI KWEB EWJ EWZ EWT EWY INDA EWG EWU EWW EWC EWA VNM EWS EWH "  # countries
        "TLT IEF SHY HYG LQD TIP EMB "                                     # bonds
        "GLD SLV USO UNG DBA DBC CPER").split()
if __name__ == "__main__":
    d = yf.download(ETFS, start="2015-06-01", auto_adjust=True, progress=False, threads=8, group_by="ticker")
    px = {t: d[t].dropna(how="all") for t in ETFS if t in d.columns.get_level_values(0)}
    out = ROOT / "backtest_data_etf"; out.mkdir(exist_ok=True)
    pd.to_pickle(px, out / "etf_px.pkl")
    print(len(px), "ETFs", {t: len(v) for t, v in list(px.items())[:5]})
