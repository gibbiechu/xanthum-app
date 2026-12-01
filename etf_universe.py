"""etf_universe.py — the fixed list of 77 liquid, UNLEVERAGED US ETFs used by the 2026-10-18 ETF tests
(research/etf_setup_test_20261018.py) and the live ETF lanes (us_edge "etf_dip", buy_zone 200-day ETF zones,
run.tested_setup_check). Leveraged / inverse ETFs are deliberately excluded (decay distorts any swing rule)."""
ETFS = ("SPY QQQ IWM DIA RSP MDY "
        "XLK XLF XLE XLV XLI XLY XLP XLU XLB XLRE XLC "
        "SMH SOXX IGV CIBR SKYY XBI IBB KRE KBE XHB ITB XRT XOP OIH XME GDX GDXJ SIL ITA JETS IYT TAN ICLN URA LIT ARKK BOTZ PAVE COPX "
        "EEM EFA FXI KWEB EWJ EWZ EWT EWY INDA EWG EWU EWW EWC EWA VNM EWS EWH "
        "TLT IEF SHY HYG LQD TIP EMB "
        "GLD SLV USO UNG DBA DBC CPER").split()
_SET = set(ETFS)


def is_etf(ticker: str) -> bool:
    return str(ticker or "").upper() in _SET
