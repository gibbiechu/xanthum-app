"""tg_file.py — every Telegram alert as ONE standard XANTHUM file (2026-10-20, owner: "instead of messages, all switch to a
file with the XANTHUM logo — standardised, very professional, clean, simple").

build(bot, text) -> Path   renders the alert text into a one-column A5 PDF:
    black header band with the XANTHUM mark + desk name (Morning Scan / Insider / Macro / …), title, market + time line,
    body (section headings, bullets, $TICKERS bold), plain footer with the disclaimer and page number.
caption(bot, text) -> str  short caption for the Telegram message that carries the file (title + first fact).
Emojis are removed (they don't print cleanly); the words around them stay. Content is never changed or summarised —
the file shows exactly what the alert said. Used by telegram_bridge.send for alerts (not for replies to the owner's own
questions). TELEGRAM_FILES=0 → plain text messages again."""
from __future__ import annotations

import os
import re
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "telegram_files"
DESK = {"top5": "Morning Scan", "news": "News Desk", "levels": "Holdings Watch", "intel": "Voices & Prediction",
        "research": "Research", "bursa": "Bursa Desk", "insider": "Insider Desk", "macro": "Macro Desk", "paper": "Paper Desk"}

_EMOJI = re.compile("[\U0001F000-\U0001FAFF☀-⛿✀-➿⬀-⯿️‍⃣⌀-⏿]")
_FONT = None
# boilerplate lines that never go into a file (owner 2026-10-20: "fully remove")
_NOISE = re.compile(r"^(Reply 'details|Full PDF report|.*Export this Morning Scan|Rotation is context|Auto-corrected by the signal audit|"
                    r"Analysis only — not financial advice\.?$)", re.I)


def _font():
    global _FONT
    if _FONT:
        return _FONT
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    for reg, bold in (("/System/Library/Fonts/Supplemental/Arial.ttf", "/System/Library/Fonts/Supplemental/Arial Bold.ttf"),
                      ("/System/Library/Fonts/Supplemental/Arial Unicode.ttf", None),
                      ("/Library/Fonts/Arial Unicode.ttf", None),
                      ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")):
        if Path(reg).exists():
            try:
                pdfmetrics.registerFont(TTFont("XR", reg))
                pdfmetrics.registerFont(TTFont("XB", bold if bold and Path(bold).exists() else reg))
                pdfmetrics.registerFontFamily("XR", normal="XR", bold="XB", italic="XR", boldItalic="XB")
                _FONT = ("XR", "XB")
                return _FONT
            except Exception:
                continue
    _FONT = ("Helvetica", "Helvetica-Bold")
    return _FONT


def _logo() -> Path | None:
    """White mark cropped out of logo.png (cached)."""
    dst = OUT / "_mark.png"
    if dst.exists():
        return dst
    try:
        from PIL import Image
        src = next(p for p in (ROOT / "logo.png", ROOT / "xanthum logo.png") if p.exists())
        im = Image.open(src).convert("RGB")
        g = im.convert("L").point(lambda v: 255 if v > 128 else 0)
        box = g.getbbox()
        if box:
            pad = 18
            im = im.crop((max(0, box[0] - pad), max(0, box[1] - pad), min(im.width, box[2] + pad), min(im.height, box[3] + pad)))
        OUT.mkdir(exist_ok=True)
        im.save(dst)
        return dst
    except Exception:
        return None


def _clean(s: str) -> str:
    s = _EMOJI.sub("", s or "")
    s = re.sub(r"[ \t]{2,}", " ", s)
    return s.strip()


def _strip_label(text: str) -> tuple[str, str]:
    m = re.match(r"^\[([^\]]*)\]\s*", text or "")
    return (m.group(1), text[m.end():]) if m else ("", text or "")


def _title(text: str) -> str:
    _, body = _strip_label(text)
    for ln in body.splitlines():
        t = _clean(ln).strip(" —-:")
        if t:
            return t[:110]
    return "Update"


def caption(bot: str, text: str) -> str:
    label, body = _strip_label(text)
    lines = [_clean(l) for l in body.splitlines() if _clean(l)]
    head = lines[0] if lines else "Update"
    second = next((l for l in lines[1:] if len(l) > 3), "")
    label = _clean(label)
    cap = f"XANTHUM · {DESK.get(bot, bot.title())}{' · ' + label if label else ''}\n{head}"
    if second:
        cap += f"\n{second[:180]}"
    return cap[:1000]


def _esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _rich(s: str) -> str:
    s = _esc(s)
    s = re.sub(r"(\$[A-Z]{1,5}(?:\.[A-Z]{1,2})?)\b", r"<b>\1</b>", s)
    # 2026-10-30: long links (Google News redirect URLs) printed as 4 lines of gibberish → short "Read on <site>" link
    s = re.sub(r"(https?://([^/\s]+)\S*)",
               lambda m: f'<link href="{m.group(1)}" color="#2563eb">Read on {m.group(2).replace("www.", "")} ↗</link>', s)
    return s


def build(bot: str, text: str) -> Path:
    from reportlab.lib.pagesizes import A5
    from reportlab.lib.units import mm
    from reportlab.lib import colors
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import BaseDocTemplate, Frame, PageTemplate, Paragraph, Spacer
    R, B = _font()
    OUT.mkdir(exist_ok=True)
    label, body = _strip_label(text)
    desk = DESK.get(bot, bot.title())
    title = _title(text)
    now = datetime.now()
    when = now.strftime("%d %b %Y · %H:%M") + " MYT"
    W, H = A5
    mark = _logo()

    def deco(c, doc):
        c.saveState()
        c.setFillColor(colors.HexColor("#0a0a0a"))
        c.rect(0, H - 22 * mm, W, 22 * mm, stroke=0, fill=1)
        x = 12 * mm
        if mark:
            c.drawImage(str(mark), x, H - 17.5 * mm, width=13 * mm, height=13 * mm, preserveAspectRatio=True, mask="auto")
            x += 16 * mm
        c.setFillColor(colors.white)
        c.setFont(B, 12.5)
        c.drawString(x, H - 10.5 * mm, "XANTHUM")
        c.setFont(R, 8)
        c.setFillColor(colors.HexColor("#a3a3a3"))
        c.drawString(x, H - 15 * mm, desk.upper())
        c.drawRightString(W - 12 * mm, H - 10.5 * mm, _clean(label or "").upper())
        c.drawRightString(W - 12 * mm, H - 15 * mm, when)
        c.setStrokeColor(colors.HexColor("#e5e5e5"))
        c.setLineWidth(0.4)
        c.line(12 * mm, 13 * mm, W - 12 * mm, 13 * mm)
        c.setFont(R, 6.5)
        c.setFillColor(colors.HexColor("#8a8a8a"))
        c.drawString(12 * mm, 9 * mm, "Analysis only — not financial advice. Prices may be delayed. Paper results are simulated.")
        c.drawRightString(W - 12 * mm, 9 * mm, f"XANTHUM · {doc.page}")
        c.restoreState()

    # 2026-11-10 redesign (owner: "professional, clean, accurate, straightforward"): a brief, not a text dump —
    # title, an AT A GLANCE box with the calls, then LABEL | value rows split by hairlines, bullets under their row.
    from reportlab.platypus import Table, TableStyle
    INK, MUT, LINE = colors.HexColor("#0a0a0a"), colors.HexColor("#6b7280"), colors.HexColor("#e5e7eb")
    GRN, RED, AMB = colors.HexColor("#15803d"), colors.HexColor("#b91c1c"), colors.HexColor("#92400e")
    fw = W - 24 * mm
    st_title = ParagraphStyle("t", fontName=B, fontSize=14, leading=18, textColor=INK, spaceAfter=2)
    st_meta = ParagraphStyle("m", fontName=R, fontSize=7.5, leading=10, textColor=MUT, spaceAfter=7)
    st_h = ParagraphStyle("h", fontName=B, fontSize=7.6, leading=10, textColor=MUT, spaceBefore=8, spaceAfter=3)
    st_p = ParagraphStyle("p", fontName=R, fontSize=8.8, leading=12.4, textColor=colors.HexColor("#1f2937"), spaceAfter=2.5)
    st_b = ParagraphStyle("b", parent=st_p, leftIndent=9, bulletIndent=1)
    st_k = ParagraphStyle("k", fontName=B, fontSize=6.9, leading=9.4, textColor=MUT)
    st_v = ParagraphStyle("v", parent=st_p, spaceAfter=0)
    st_gk = ParagraphStyle("gk", fontName=B, fontSize=6.6, leading=9, textColor=MUT)
    KV = re.compile(r"^([A-Z][A-Z0-9 &/'()\-,]{2,52}?\??)\s*[:—]\s+(.+)$")
    KV2 = re.compile(r"^([A-Z][A-Z0-9 &/'()\-,]{2,52}\?)\s+(.+)$")
    GLANCE = ("WORTH BUYING", "BOTTOM LINE", "VERDICT", "DIRECTION", "WHAT TO DO", "DOES IT CHANGE", "BIG ENOUGH", "CALL", "ACTION")

    def tone(v):
        u = v.upper()
        if re.search(r"\b(AVOID|SELL|TRIM|LEAN DOWN|DOWN|NO BUY|DON'T|DO NOT)\b", u[:40]):
            return RED
        if re.search(r"\b(BUY|DIP-BUY|LEAN UP|ADD|YES)\b", u[:40]):
            return GRN
        if re.search(r"\b(WAIT|HOLD|WATCH|UNCLEAR|PROBABLY|NO)\b", u[:40]):
            return AMB
        return INK

    def kv_row(k, v):
        t = Table([[Paragraph(_esc(k), st_k), Paragraph(_rich(v), st_v)]], colWidths=[27 * mm, fw - 27 * mm])
        t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                               ("RIGHTPADDING", (0, 0), (-1, -1), 4), ("TOPPADDING", (0, 0), (-1, -1), 4.5),
                               ("BOTTOMPADDING", (0, 0), (-1, -1), 4.5), ("LINEABOVE", (0, 0), (-1, 0), 0.4, LINE)]))
        return t

    rows, glance, first_done = [], [], False
    for ln in body.splitlines():
        t = _clean(ln)
        if t and _NOISE.search(t):
            continue
        if not t:
            continue
        if not first_done and t.strip(" —-:")[:110] == title:
            first_done = True
            continue
        if re.match(r"^[•\-–·*]\s+", t):
            rows.append(Paragraph(_rich(re.sub(r"^[•\-–·*]\s+", "", t)), st_b, bulletText="•"))
            continue
        if re.match(r"^\(.{10,}\)$", t):                       # bracketed fine print → small grey line
            rows.append(Paragraph(_rich(t.strip("()")), ParagraphStyle("f", parent=st_p, fontSize=7.4, leading=10, textColor=MUT)))
            continue
        t2 = re.sub(r"^([A-Z][A-Z0-9 &/'\-]{2,40})\s*\([^)]{3,40}\)\s*:", r"\1:", t)      # LABEL (fine print): value
        m = KV.match(t2) or KV2.match(t2)
        if not m:
            m3 = re.match(r"^([A-Z][A-Za-z0-9 '&/\-]{2,30}):\s+(.{3,})$", t2)      # "Engine verdict: TRIM", "What to do: …"
            if m3 and len(m3.group(1).split()) <= 4 and not m3.group(1).lower().startswith(("http", "note that")):
                m = re.match(r"^(.+?)\x00(.+)$", m3.group(1).upper() + "\x00" + m3.group(2), re.S)
        if m and len(m.group(1)) <= 52:
            k, v = m.group(1).strip(), m.group(2).strip()
            k = re.sub(r"\s*\((lean|may be)[^)]*\)", "", k, flags=re.I)
            if any(g in k for g in GLANCE) and len(glance) < 4:
                head = re.split(r"\s+[—–]\s+|\. ", v, 1)[0][:64]
                glance.append((k.rstrip("?"), head))
            rows.append(kv_row(k, v))
        elif re.match(r"^[A-Z0-9.\-]{1,10} · (LONG|SHORT|NO TRADE|BUY|WATCH)", t) or re.match(r"^[A-Z][A-Z &/'-]{3,40} — ", t) \
                or (t.endswith(":") and len(t) < 90) or (len(t) < 60 and t.upper() == t and re.search(r"[A-Z]{3}", t)):
            rows.append(Paragraph(_esc(t.rstrip(":").upper()), st_h))
        else:
            rows.append(Paragraph(_rich(t), st_p))
    story = [Paragraph(_rich(title), st_title), Paragraph(f"{_esc(desk)} · {_esc(when)}", st_meta)]
    if glance:
        cells = [[Paragraph(_esc(k), st_gk) for k, _ in glance],
                 [Paragraph(f'<font color="{tone(v).hexval().replace("0x", "#")}"><b>{_esc(v)}</b></font>',
                            ParagraphStyle("gv", fontName=B, fontSize=9.4, leading=12)) for _, v in glance]]
        g = Table(cells, colWidths=[fw / len(glance)] * len(glance))
        g.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f6f7f9")), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                               ("LEFTPADDING", (0, 0), (-1, -1), 7), ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                               ("TOPPADDING", (0, 0), (-1, 0), 7), ("BOTTOMPADDING", (0, 0), (-1, 0), 1),
                               ("TOPPADDING", (0, 1), (-1, 1), 1), ("BOTTOMPADDING", (0, 1), (-1, 1), 8),
                               ("LINEBEFORE", (1, 0), (-1, -1), 0.4, LINE), ("BOX", (0, 0), (-1, -1), 0.4, LINE)]))
        story += [g, Spacer(1, 8)]
    story += rows
    tick = None if bot in ("top5", "macro") else re.search(r"\$([A-Z]{1,5})\b", body)
    fname = f"XANTHUM_{desk.replace(' ', '').replace('&', '')}_{now:%Y%m%d-%H%M%S}{'_' + tick.group(1) if tick else ''}.pdf"
    path = OUT / fname
    doc = BaseDocTemplate(str(path), pagesize=A5, leftMargin=12 * mm, rightMargin=12 * mm, topMargin=28 * mm, bottomMargin=17 * mm,
                          title=f"XANTHUM — {title}", author="XANTHUM")
    doc.addPageTemplates([PageTemplate(id="p", frames=[Frame(12 * mm, 17 * mm, W - 24 * mm, H - 45 * mm, id="f", leftPadding=0,
                                                               rightPadding=0, topPadding=0, bottomPadding=0)], onPage=deco)])
    doc.build(story)
    _prune()
    return path


def _prune(keep_days: int = 14) -> None:
    try:
        cut = datetime.now().timestamp() - keep_days * 86400
        for p in OUT.glob("XANTHUM_*.pdf"):
            if p.stat().st_mtime < cut:
                p.unlink()
    except Exception:
        pass


def enabled() -> bool:
    return os.environ.get("TELEGRAM_FILES", "0") != "0"   # 2026-11-10 owner: no files — direct text + the app; =1 restores


# ───────────────────────── Morning Scan file (2026-10-20 owner: "simple, less words; market brain as a mind map; entry /
# stop / T1 highlighted in colour; remove 'where the money is going', the rotation note, the audit line, 'details' and
# 'export PDF' lines") ─────────────────────────
_GOOD, _WARN, _BAD, _NEU = "#16a34a", "#d97706", "#dc2626", "#64748b"
_TAG_COL = {"trend": {"BULL": _GOOD, "PULLBACK": _WARN, "BEAR": _BAD},
            "vix": {"CALM": _GOOD, "NORMAL": _GOOD, "FEAR": _WARN, "PANIC": _BAD},
            "rates": {"RATES UP": _WARN, "RATES DOWN": _GOOD},
            "credit": {"credit ok": _GOOD},
            "breadth": {"NARROW": _WARN, "BROAD": _GOOD}}
_TAG_NAME = {"trend": "Trend", "vix": "Fear (VIX)", "rates": "Rates", "oil": "Oil", "credit": "Credit", "breadth": "Breadth"}


def _tag_colour(key: str, val: str) -> str:
    v = str(val or "")
    if key == "oil":
        return _BAD if "spike" in v.lower() or "up" in v.lower() else _NEU
    if key == "credit":
        return _GOOD if "ok" in v.lower() else _BAD
    return _TAG_COL.get(key, {}).get(v, _NEU)


class _MindMap:
    """Market Brain as a small mind map: stance in the middle, one bubble per market reading around it."""

    def __new__(cls, brain: dict, live: dict | None, width: float):
        from reportlab.platypus import Flowable

        class MM(Flowable):
            def __init__(self):
                super().__init__()
                self.w, self.h = width, 66 * 2.83465

            def wrap(self, aw, ah):
                return self.w, self.h

            def draw(self):
                from reportlab.lib import colors
                R, B = _font()
                c = self.canv
                tags = (brain or {}).get("tags") or {}
                stance = ((brain or {}).get("stance") or {}).get("label") or tags.get("trend") or "MARKET"
                cx, cy = self.w / 2, self.h / 2
                nodes = [(k, tags[k]) for k in ("trend", "vix", "rates", "oil", "credit", "breadth") if tags.get(k)]
                fut = None
                try:
                    q = (live or {}).get("quotes") or {}
                    ch = [q[k]["chg_pct"] for k in ("ES=F", "NQ=F") if q.get(k) and not q[k].get("stale") and q[k].get("chg_pct") is not None]
                    if ch:
                        fut = sum(ch) / len(ch)
                except Exception:
                    fut = None
                if fut is not None:
                    nodes.append(("now", f"futures {fut:+.1f}%"))
                import math
                n = max(1, len(nodes))
                rx, ry = self.w * 0.36, self.h * 0.36
                pos = []
                for i, (k, v) in enumerate(nodes):
                    a = math.pi / 2 - 2 * math.pi * i / n
                    pos.append((cx + rx * math.cos(a), cy + ry * math.sin(a), k, v))
                c.setLineWidth(0.8)
                for x, y, k, v in pos:
                    c.setStrokeColor(colors.HexColor("#d4d4d4"))
                    c.line(cx, cy, x, y)
                # centre
                sc = {"PULLBACK": _WARN, "BEAR TREND": _BAD, "BEAR+FEAR": _BAD, "CALM BULL": _GOOD, "NARROW BULL": _GOOD}.get(stance, "#0a0a0a")
                c.setFillColor(colors.HexColor(sc))
                c.roundRect(cx - 34, cy - 13, 68, 26, 13, stroke=0, fill=1)
                c.setFillColor(colors.white)
                c.setFont(B, 9.5)
                c.drawCentredString(cx, cy - 3.3, stance[:14])
                for x, y, k, v in pos:
                    col = _GOOD if (k == "now" and fut is not None and fut >= 0) else _BAD if k == "now" else _tag_colour(k, v)
                    label = "Right now" if k == "now" else _TAG_NAME.get(k, k)
                    val = str(v)
                    if k == "rates":
                        val = val.replace("RATES ", "")
                    w = max(54, 6 + 4.6 * max(len(label), len(val)))
                    c.setFillColor(colors.white)
                    c.setStrokeColor(colors.HexColor(col))
                    c.setLineWidth(1.1)
                    c.roundRect(x - w / 2, y - 11, w, 22, 6, stroke=1, fill=1)
                    c.setFillColor(colors.HexColor("#737373"))
                    c.setFont(R, 6.2)
                    c.drawCentredString(x, y + 3, label.upper())
                    c.setFillColor(colors.HexColor(col))
                    c.setFont(B, 8)
                    c.drawCentredString(x, y - 6.5, val[:20])

        return MM()


def _money(v, cur="$"):
    try:
        v = float(v)
    except Exception:
        return "—"
    return f"{cur}{v:,.4f}" if v < 1 else f"{cur}{v:,.2f}"


def _first_sentence(s: str, n: int = 110) -> str:
    s = _clean(re.sub(r"\s+", " ", s or ""))
    s = re.split(r"(?<=[.!?])\s", s)[0]
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


_SETUP_NAME = {"power": "POWER setup", "shock": "SHOCK day", "leader_dip": "LEADER DIP", "etf_dip": "ETF DIP",
               "breakout_volume": "Breakout on volume", "vrev": "V-REVERSAL", "small": "SMALL SHOCK", "rsl": "RS LEADER"}


def _card_why(c: dict) -> str:
    bits = []
    s = c.get("setup")
    if s:
        bits.append(_SETUP_NAME.get(s, s))
    elif "BREAKOUT" in (c.get("reason") or "")[:40].upper():
        bits.append("Breakout on volume")
    t = (c.get("trend") or {}).get("label")
    m = (c.get("momentum") or {}).get("label")
    if t:
        bits.append(t)
    if m:
        bits.append(m.lower() if bits else m)
    ch = c.get("chain") or {}
    if ch.get("verdict") and ch.get("verdict") != "NO STORY":
        bits.append(f"story: {ch['verdict'].lower()}")
    return " · ".join(bits)


def _card_watch(c: dict) -> str:
    rf = c.get("risk_flags") or []
    if rf:
        x = rf[0] if isinstance(rf[0], str) else (rf[0].get("text") or rf[0].get("flag") or "")
        if x:
            return _first_sentence(x.split(" (")[0], 80)
    pb = c.get("peer_bear_line") or ""
    m = re.search(r"(?:RECOVERY|TRAP)\s*—\s*\w+:\s*(.+)", pb)
    if m:
        return _first_sentence(m.group(1).split(" (")[0], 80)
    mo = (c.get("momentum") or {}).get("label") or ""
    if mo.lower().startswith("overbought"):
        return "Overbought — a short pullback is a real risk."
    return ""


def build_scan(result: dict, source: str = "auto", cur: str = "$", label: str = "", min_conv: int = 5, live: dict | None = None) -> Path:
    from reportlab.lib.pagesizes import A5
    from reportlab.lib.units import mm
    from reportlab.lib import colors
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import BaseDocTemplate, Frame, PageTemplate, Paragraph, Spacer, Table, TableStyle, KeepTogether
    R, B = _font()
    OUT.mkdir(exist_ok=True)
    now = datetime.now()
    when = now.strftime("%d %b %Y · %H:%M") + " MYT"
    W, H = A5
    cards = [c for c in (result.get("cards") or []) if (c.get("conviction") or 0) >= min_conv][:6]
    brain = result.get("brain") or {}

    ink = colors.HexColor("#0a0a0a")
    st_title = ParagraphStyle("t", fontName=B, fontSize=14, leading=17, textColor=ink)
    st_meta = ParagraphStyle("m", fontName=R, fontSize=7.5, leading=10, textColor=colors.HexColor("#737373"), spaceAfter=6)
    st_sec = ParagraphStyle("s", fontName=B, fontSize=8, leading=10, textColor=colors.HexColor("#737373"), spaceBefore=8, spaceAfter=4)
    st_p = ParagraphStyle("p", fontName=R, fontSize=8.4, leading=11.5, textColor=colors.HexColor("#262626"))
    st_small = ParagraphStyle("sm", fontName=R, fontSize=7.6, leading=10, textColor=colors.HexColor("#525252"))
    fw = W - 24 * mm
    story = [Paragraph(f"Morning Scan — {len(cards)} pick{'s' if len(cards) != 1 else ''}", st_title),
             Paragraph(f"{'You ran it' if source == 'manual' else 'Automatic'} · {when}", st_meta)]

    # ── market brain mind map + 2 lines: do / avoid ──
    if brain:
        story.append(Paragraph("MARKET BRAIN", st_sec))
        story.append(_flow(brain, live, fw))
        rows =((brain.get("playbook") or {}).get("rows") or [])
        fav = [r["label"].split(" (")[0] for r in rows if str(r.get("verdict", "")).startswith("FAVOURED")]
        avoid = [r["label"].split(" (")[0] for r in rows if "NO " in str(r.get("verdict", "")).upper()]
        plan = ((brain.get("stance") or {}).get("plan") or "")
        if plan:
            story.append(Paragraph(_esc(_first_sentence(plan, 120)), st_small))
        tbl = []
        if fav:
            tbl.append([Paragraph(f'<font color="{_GOOD}"><b>DO</b></font>', st_p), Paragraph(_esc(", ".join(fav)), st_p)])
        if avoid:
            tbl.append([Paragraph(f'<font color="{_BAD}"><b>AVOID</b></font>', st_p), Paragraph(_esc(", ".join(avoid)), st_p)])
        if tbl:
            t = Table(tbl, colWidths=[16 * mm, fw - 16 * mm])
            t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                                   ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 1)]))
            story += [Spacer(1, 3), t]

    # ── picks ──
    story.append(Paragraph("TODAY'S PICKS", st_sec))
    if not cards:
        story.append(Paragraph("No setup cleared the bar today — a skipped day is a valid call.", st_p))
    tile_col = {"ENTRY": "#2563eb", "STOP": _BAD, "T1": _GOOD, "T2": _GOOD, "R:R": "#525252"}
    for c in cards:
        sig = c.get("signal") or ""
        sc = _GOOD if sig == "LONG" else _BAD
        head = Table([[Paragraph(f'<b><font size="13">{_esc(c.get("ticker") or "")}</font></b>  '
                                 f'<font size="7.5" color="#737373">{_esc((c.get("name") or "")[:34])}</font>', st_p),
                       Paragraph(f'<para alignment="right"><font color="{sc}"><b>{_esc(sig)}</b></font>  '
                                 f'<b>{c.get("conviction")}</b><font color="#737373">/10</font></para>', st_p)]],
                     colWidths=[fw * 0.68, fw * 0.32])
        head.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                                  ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("BOTTOMPADDING", (0, 0), (-1, -1), 2)]))
        tiles = _tiles(c.get("price"), c.get("stop"), c.get("target_1"), c.get("target_2"), c.get("rr_t1"), cur, fw, st_p)
        block = [head, tiles]
        why, watch = _card_why(c), _card_watch(c)
        if why:
            block.append(Paragraph(f'<font color="#737373">Why</font>  {_esc(why)}', st_small))
        if watch:
            block.append(Paragraph(f'<font color="{_WARN}">Watch</font>  {_esc(watch)}', st_small))
        block.append(Spacer(1, 7))
        story.append(KeepTogether(block))

    # ── short extras: names only ──
    extras = []
    fm = result.get("forming") or []
    if fm:
        extras.append(("Setting up (not yet)", ", ".join(f["ticker"] for f in fm[:6])))
    ib = result.get("insider_buys") or []
    vo = result.get("voices") or {}
    if ib or vo.get("buy_calls") or vo.get("buy_list"):
        extras.append(("Insider / followed buys", "see the second file"))
    lc = result.get("long_cards") or []
    if lc:
        extras.append(("Long-term ideas", ", ".join(f"{x['ticker']} {x['conviction']}/10" for x in lc[:5])))
    if extras:
        story.append(Paragraph("ALSO ON THE RADAR", st_sec))
        t = Table([[Paragraph(f'<font color="#737373">{_esc(k)}</font>', st_small), Paragraph(_esc(v), st_small)] for k, v in extras],
                  colWidths=[34 * mm, fw - 34 * mm])
        t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                               ("TOPPADDING", (0, 0), (-1, -1), 1.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5)]))
        story.append(t)

    return _render(story, "MORNING SCAN", "MorningScan", label, when, now)


def _render(story, desk: str, fname: str, label: str, when: str, now) -> Path:
    from reportlab.lib.pagesizes import A5
    from reportlab.lib.units import mm
    from reportlab.lib import colors
    from reportlab.platypus import BaseDocTemplate, Frame, PageTemplate
    R, B = _font()
    OUT.mkdir(exist_ok=True)
    W, H = A5
    mark = _logo()
    fw = W - 24 * mm

    def deco(c, doc):
        c.saveState()
        c.setFillColor(colors.HexColor("#0a0a0a"))
        c.rect(0, H - 22 * mm, W, 22 * mm, stroke=0, fill=1)
        x = 12 * mm
        if mark:
            c.drawImage(str(mark), x, H - 17.5 * mm, width=13 * mm, height=13 * mm, preserveAspectRatio=True, mask="auto")
            x += 16 * mm
        c.setFillColor(colors.white); c.setFont(B, 13); c.drawString(x, H - 10.5 * mm, "XANTHUM")
        c.setFont(R, 8); c.setFillColor(colors.HexColor("#a3a3a3")); c.drawString(x, H - 15 * mm, desk)
        c.drawRightString(W - 12 * mm, H - 10.5 * mm, _clean(label).upper())
        c.drawRightString(W - 12 * mm, H - 15 * mm, when)
        c.setStrokeColor(colors.HexColor("#e5e5e5")); c.setLineWidth(0.4); c.line(12 * mm, 13 * mm, W - 12 * mm, 13 * mm)
        c.setFont(R, 6.5); c.setFillColor(colors.HexColor("#8a8a8a"))
        c.drawString(12 * mm, 9 * mm, "Analysis only — not financial advice. Prices may be delayed.")
        c.drawRightString(W - 12 * mm, 9 * mm, f"XANTHUM · {doc.page}")
        c.restoreState()

    path = OUT / f"XANTHUM_{fname}_{now:%Y%m%d-%H%M%S}.pdf"
    doc = BaseDocTemplate(str(path), pagesize=A5, leftMargin=12 * mm, rightMargin=12 * mm, topMargin=28 * mm, bottomMargin=17 * mm,
                          title=f"XANTHUM — {desk.title()}", author="XANTHUM")
    doc.addPageTemplates([PageTemplate(id="p", frames=[Frame(12 * mm, 17 * mm, fw, H - 45 * mm, id="f", leftPadding=0,
                                                               rightPadding=0, topPadding=0, bottomPadding=0)], onPage=deco)])
    doc.build(story)
    _prune()
    return path


def _tiles(entry, stop, t1, t2, rr, cur, fw, st_p):
    from reportlab.lib import colors
    from reportlab.platypus import Paragraph, Table, TableStyle
    tile_col = {"ENTRY": "#2563eb", "STOP": _BAD, "T1": _GOOD, "T2": _GOOD, "R:R": "#525252"}
    vals = [("ENTRY", _money(entry, cur)), ("STOP", _money(stop, cur)), ("T1", _money(t1, cur)),
            ("T2", _money(t2, cur)), ("R:R", str(rr or "—"))]
    tiles = Table([[Paragraph(f'<font size="6" color="#737373">{k}</font><br/><font size="9.5" color="{tile_col[k]}"><b>{_esc(v)}</b></font>', st_p)
                    for k, v in vals]], colWidths=[fw / 5] * 5)
    tiles.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#e5e5e5")),
                               ("LINEBEFORE", (1, 0), (-1, 0), 0.5, colors.HexColor("#e5e5e5")),
                               ("BACKGROUND", (0, 0), (0, 0), colors.HexColor("#eff6ff")),
                               ("BACKGROUND", (1, 0), (1, 0), colors.HexColor("#fef2f2")),
                               ("BACKGROUND", (2, 0), (3, 0), colors.HexColor("#f0fdf4")),
                               ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                               ("LEFTPADDING", (0, 0), (-1, -1), 5)]))
    return tiles


# matter → effect → what to do (plain words). key = (tag, value)
_CHAIN = {
    ("trend", "BULL"): ("Market in an uptrend", "Buyers in control; dips get bought", "Follow trend setups"),
    ("trend", "PULLBACK"): ("Market dipping inside an uptrend", "Short-term selling; long trend intact", "Buy dips in leaders only"),
    ("trend", "BEAR"): ("Market below its 200-day line", "Rallies fail; rebounds are sharp", "Small size; tested dips only"),
    ("vix", "CALM"): ("Fear gauge low", "Quiet moves; little cushion for bad news", "Normal size"),
    ("vix", "NORMAL"): ("Fear gauge normal", "Ordinary daily swings", "Normal size"),
    ("vix", "FEAR"): ("Fear gauge high", "Bigger swings both ways", "Fewer shares per trade"),
    ("vix", "PANIC"): ("Fear gauge extreme", "Violent swings; sharp rebounds follow", "Tiny size; dip setups"),
    ("rates", "RATES UP"): ("Bond yields rising", "Growth and tech valuations squeezed", "Prefer profitable leaders"),
    ("rates", "RATES DOWN"): ("Bond yields falling", "Borrowing eases; growth stocks helped", "Tech and growth ok"),
    ("breadth", "NARROW"): ("Only a few stocks leading", "Index hides weakness underneath", "Stay with leaders; skip laggards"),
    ("breadth", "BROAD"): ("Most stocks rising", "Rally is healthy", "More setups are safe"),
}


def _flow(brain: dict, live: dict | None, fw: float):
    """Market Brain as a cause → effect → action flow chart (owner 2026-10-20: 'matter — effect — what')."""
    from reportlab.lib import colors
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import Paragraph, Table, TableStyle
    R, B = _font()
    tags = (brain or {}).get("tags") or {}
    st = ParagraphStyle("fl", fontName=R, fontSize=7.2, leading=9, textColor=colors.HexColor("#262626"))
    sth = ParagraphStyle("fh", fontName=B, fontSize=6.2, leading=8, textColor=colors.HexColor("#737373"))
    rows = []
    for k in ("trend", "vix", "rates", "breadth"):
        v = tags.get(k)
        ch = _CHAIN.get((k, str(v)))
        if ch:
            rows.append((_tag_colour(k, v), f"{ch[0]} <b>({_esc(str(v).replace('RATES ', '').title())})</b>", ch[1], ch[2]))
    oil = str(tags.get("oil") or "")
    if "spike" in oil.lower() or "up" in oil.lower():
        rows.append((_BAD, "Oil jumping", "Costs and inflation worries rise", "Energy firm; airlines and consumer weaker"))
    if tags.get("credit") and "ok" not in str(tags["credit"]).lower():
        rows.append((_BAD, "Credit stress showing", "Lenders getting cautious", "Avoid weak balance sheets"))
    try:
        q = (live or {}).get("quotes") or {}
        ch = [q[k]["chg_pct"] for k in ("ES=F", "NQ=F") if q.get(k) and not q[k].get("stale") and q[k].get("chg_pct") is not None]
        if ch:
            f = sum(ch) / len(ch)
            if f >= 0.3:
                rows.append((_GOOD, f"Futures up {f:+.1f}% overnight", "Market set to open higher", "Entries easier; don't chase gaps"))
            elif f <= -0.3:
                rows.append((_BAD, f"Futures down {f:+.1f}% overnight", "Market set to open lower", "Wait for the open; protect stops"))
            else:
                rows.append((_NEU, f"Futures flat ({f:+.1f}%)", "No overnight push either way", "Trade the plan"))
    except Exception:
        pass
    if not rows:
        return Paragraph("Market Brain has no reading yet.", st)
    data = [[Paragraph("MATTER", sth), "", Paragraph("EFFECT", sth), "", Paragraph("WHAT TO DO", sth)]]
    style = [("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
             ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
             ("LEFTPADDING", (1, 0), (1, -1), 0), ("RIGHTPADDING", (1, 0), (1, -1), 0),
             ("LEFTPADDING", (3, 0), (3, -1), 0), ("RIGHTPADDING", (3, 0), (3, -1), 0)]
    arrow = ParagraphStyle("ar", fontName=B, fontSize=10, leading=11, textColor=colors.HexColor("#a3a3a3"), alignment=1)
    heights = [None]
    for n_, (col, m, e, w) in enumerate(rows):
        if n_:
            data.append(["", "", "", "", ""])      # thin white gap between flow rows
            heights.append(4)
        data.append([Paragraph(m, st), Paragraph("→", arrow), Paragraph(_esc(e), st), Paragraph("→", arrow), Paragraph(_esc(w), st)])
        heights.append(None)
        i = len(data) - 1
        style += [("BOX", (0, i), (0, i), 1.0, colors.HexColor(col)),
                  ("BACKGROUND", (2, i), (2, i), colors.HexColor("#f5f5f5")),
                  ("BOX", (2, i), (2, i), 0.4, colors.HexColor("#e5e5e5")),
                  ("BACKGROUND", (4, i), (4, i), colors.HexColor("#eff6ff")),
                  ("BOX", (4, i), (4, i), 0.4, colors.HexColor("#bfdbfe"))]
    aw = 9
    bw = (fw - 2 * aw) / 3
    t = Table(data, colWidths=[bw, aw, bw, aw, bw], rowHeights=heights)
    t.setStyle(TableStyle(style))
    return t


def build_follow(result: dict, source: str = "auto", cur: str = "$", label: str = "", max_names: int = 8) -> Path | None:
    """Second file: insider buying + buy calls from people you follow, as cards with ENTRY / STOP / T1 / T2.
    Levels: voices_watch._levels (stop = max(-10%, 2.5×ATR), T1 = 2R, T2 = 4R). Returns None when there is nothing to show."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A5
    from reportlab.lib.units import mm
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import Paragraph, Spacer, Table, TableStyle, KeepTogether
    R, B = _font()
    now = datetime.now()
    when = now.strftime("%d %b %Y · %H:%M") + " MYT"
    W, _H = A5
    fw = W - 24 * mm
    names: dict[str, dict] = {}

    def slot(tk):
        return names.setdefault(str(tk).upper().replace("$", ""), {"insider": "", "people": [], "why": "", "zone": None, "stop": None})

    for x in result.get("insider_buys") or []:
        if x.get("ticker"):
            s = slot(x["ticker"]); s["insider"] = x.get("why") or "insiders buying"
    vo = result.get("voices") or {}
    for cl in vo.get("buy_calls") or []:
        avoid = set(re.findall(r"[A-Z]{1,5}", " ".join(re.findall(r"avoid(?:ing)?\s+((?:[A-Z]{1,5}(?:,\s*|\s+and\s+|\b))+)", cl.get("why") or ""))))
        for tk in cl.get("tickers") or []:
            if str(tk).upper() in avoid:           # "recommends avoiding META" is not a buy call
                continue
            s = slot(tk)
            if cl.get("person") and cl["person"] not in s["people"]:
                s["people"].append(cl["person"])
            s["why"] = s["why"] or (cl.get("why") or "")
    for b in vo.get("buy_list") or []:
        if b.get("symbol"):
            s = slot(b["symbol"]); s["zone"] = b.get("buy_zone"); s["stop"] = b.get("stop")
            for p in b.get("people") or []:
                if p not in s["people"]:
                    s["people"].append(p)
            s["why"] = s["why"] or (b.get("why") or "")
    if not names:
        return None
    order = sorted(names, key=lambda k: -(bool(names[k]["insider"]) + bool(names[k]["people"])))[:max_names]
    try:
        import voices_watch
    except Exception:
        voices_watch = None
    ink = colors.HexColor("#0a0a0a")
    st_title = ParagraphStyle("t", fontName=B, fontSize=14, leading=17, textColor=ink)
    st_meta = ParagraphStyle("m", fontName=R, fontSize=7.5, leading=10, textColor=colors.HexColor("#737373"), spaceAfter=6)
    st_p = ParagraphStyle("p", fontName=R, fontSize=8.4, leading=11.5, textColor=colors.HexColor("#262626"))
    st_small = ParagraphStyle("sm", fontName=R, fontSize=7.6, leading=10, textColor=colors.HexColor("#525252"))
    story = [Paragraph(f"Insider &amp; followed buys — {len(order)} name{'s' if len(order) != 1 else ''}", st_title),
             Paragraph(f"{'You ran it' if source == 'manual' else 'Automatic'} · {when}", st_meta)]
    for tk in order:
        n = names[tk]
        lv = None
        if voices_watch:
            try:
                lv = voices_watch._levels(tk)
            except Exception:
                lv = None
        if lv:
            entry, stop, t1, t2, rr = lv["price"], lv["stop"], lv["t1"], lv["t2"], "2.0"
        else:
            entry, stop, t1, t2, rr = None, n.get("stop"), None, None, None
        tag = "INSIDER + FOLLOWED" if (n["insider"] and n["people"]) else "INSIDER BUY" if n["insider"] else "BUY CALL"
        head = Table([[Paragraph(f'<b><font size="13">{_esc(tk)}</font></b>', st_p),
                       Paragraph(f'<para alignment="right"><font color="{_GOOD}"><b>{tag}</b></font></para>', st_p)]],
                     colWidths=[fw * 0.5, fw * 0.5])
        head.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                                  ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("BOTTOMPADDING", (0, 0), (-1, -1), 2)]))
        block = [head, _tiles(entry, stop, t1, t2, rr, cur, fw, st_p)]
        if n["insider"]:
            block.append(Paragraph(f'<font color="#737373">Insiders</font>  {_esc(_first_sentence(n["insider"], 110))}', st_small))
        if n["people"]:
            block.append(Paragraph(f'<font color="#737373">Called by</font>  {_esc(", ".join(n["people"][:3]))}'
                                   + (f' — {_esc(_first_sentence(n["why"], 80))}' if n["why"] else ""), st_small))
        if n["zone"]:
            block.append(Paragraph(f'<font color="{_WARN}">Buy zone</font>  {_esc(str(n["zone"]))}', st_small))
        if not lv:
            block.append(Paragraph(f'<font color="{_WARN}">Watch</font>  live price not available — levels shown only if known.', st_small))
        block.append(Spacer(1, 7))
        story.append(KeepTogether(block))
    story.append(Paragraph("Candidates, not confirmed setups. Stop = 10% or 2.5× ATR, T1 = 2× risk, T2 = 4× risk.", st_small))
    return _render(story, "INSIDER & FOLLOWED BUYS", "FollowedBuys", label, when, now)


def follow_caption(result: dict) -> str:
    vo = result.get("voices") or {}
    tk = []
    for x in result.get("insider_buys") or []:
        tk.append(x.get("ticker"))
    for cl in vo.get("buy_calls") or []:
        tk += list(cl.get("tickers") or [])
    for b in vo.get("buy_list") or []:
        tk.append(b.get("symbol"))
    seen = [t for i, t in enumerate(tk) if t and t not in tk[:i]]
    return ("XANTHUM · Insider & followed buys\n" + ", ".join(seen[:8]))[:1000]


def scan_caption(result: dict, min_conv: int = 5) -> str:
    cards = [c for c in (result.get("cards") or []) if (c.get("conviction") or 0) >= min_conv][:6]
    st = (((result.get("brain") or {}).get("stance") or {}).get("label")) or ""
    picks = ", ".join(f"{c['ticker']} {c.get('conviction')}/10" for c in cards) or "no pick today"
    return f"XANTHUM · Morning Scan\nMarket: {st}\nPicks: {picks}"[:1000]
