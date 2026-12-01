#!/usr/bin/env python3
"""tools/ux_upgrade.py — one-shot UX v2 pass over webui.py (2026-10-11).

Design system from the ui-ux-pro-max skill ("Financial Dashboard" palette, Dark Mode (OLED) style,
Fira Sans / Fira Code, density 8). Run once; it refuses to run twice (marker check).

    python3 tools/ux_upgrade.py            # rewrites webui.py in place (backup: webui_backup_before_ux.py)
"""
from __future__ import annotations

import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
F = ROOT / "webui.py"
MARK = "/* ===== UX v2"

s = F.read_text()
if MARK in s:
    sys.exit("already upgraded (UX v2 marker present)")
shutil.copy(F, ROOT / "webui_backup_before_ux.py")

# ---------------------------------------------------------------- 1. fonts
s = s.replace(
    "@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800;900&display=swap');",
    "@import url('https://fonts.googleapis.com/css2?family=Fira+Code:wght@400;500;600;700"
    "&family=Fira+Sans:wght@400;500;600;700;800&display=swap');")
s = s.replace("font-family:'Inter',ui-sans-serif,-apple-system,'Segoe UI',sans-serif", "font-family:var(--font)")
s = s.replace("font-family:'Inter',sans-serif", "font-family:var(--font)")
s = s.replace("font-family:'JetBrains Mono',monospace", "font-family:var(--mono)")

# ---------------------------------------------------------------- 2. tokens
old_root = re.search(r":root\{--bg:#000000;.*?\n\[data-theme=\"light\"\]\{.*?--grad:linear-gradient\(135deg,var\(--cyn\),var\(--mag\)\)\}",
                     s, re.S)
assert old_root, "token block not found"
NEW_ROOT = """:root{--bg:#020617;--panel:#0B1120;--panel2:#141B2D;--line:#1E293B;--line2:#334155;--txt:#F1F5F9;--mut:#94A3B8;
--grn:#22C55E;--red:#EF4444;--amb:#F59E0B;--cyn:#60A5FA;--mag:#CBD5E1;--vio:#A78BFA;--onacc:#020617;--ring:#93C5FD;
--hover:rgba(148,163,184,.08);--sel:rgba(96,165,250,.14);--grnbg:rgba(34,197,94,.12);--redbg:rgba(239,68,68,.12);--ambbg:rgba(245,158,11,.12);
--font:'Fira Sans',ui-sans-serif,-apple-system,'Segoe UI',Roboto,sans-serif;--mono:'Fira Code',ui-monospace,'SF Mono',Menlo,monospace;
--r:8px;--r-sm:6px;--sh:0 1px 0 rgba(255,255,255,.02) inset,0 8px 24px rgba(2,6,23,.45);
--grad:linear-gradient(135deg,var(--cyn),var(--vio))}
[data-theme="light"]{--bg:#F8FAFC;--panel:#FFFFFF;--panel2:#F1F5F9;--line:#E2E8F0;--line2:#CBD5E1;--txt:#0F172A;--mut:#475569;
--grn:#15803D;--red:#B91C1C;--amb:#B45309;--cyn:#2563EB;--mag:#334155;--vio:#6D28D9;--onacc:#FFFFFF;--ring:#2563EB;
--hover:rgba(15,23,42,.05);--sel:rgba(37,99,235,.10);--grnbg:rgba(21,128,61,.10);--redbg:rgba(185,28,28,.09);--ambbg:rgba(180,83,9,.10);
--sh:0 1px 2px rgba(15,23,42,.06),0 4px 16px rgba(15,23,42,.05);
--grad:linear-gradient(135deg,var(--cyn),var(--vio))}"""
s = s.replace(old_root.group(0), NEW_ROOT)
s = s.replace('<meta name="theme-color" content="#0a0c10">', '<meta name="theme-color" content="#020617">')
# text on the accent colour was hard-coded near-black
s = s.replace("color:#0a0b09", "color:var(--onacc)")

# ---------------------------------------------------------------- 3. type scale floor (nothing below 11px)
FS = {"9px": "11px", "9.5px": "11px", "10px": "11px", "10.5px": "11.5px", "11px": "12px",
      "11.5px": "12.5px", "12px": "13px", "12.5px": "13.5px"}
s = re.sub(r"font-size:\s*(9|9\.5|10|10\.5|11|11\.5|12|12\.5)px\b",
           lambda m: "font-size:" + FS[m.group(1) + "px"], s)

# ---------------------------------------------------------------- 4. corners
s = re.sub(r"border-radius:\s*2px", "border-radius:var(--r-sm)", s)
s = re.sub(r"border-radius:\s*3px", "border-radius:var(--r-sm)", s)

# ---------------------------------------------------------------- 5. icon set (Lucide-style, MIT) + emoji chrome → SVG
ICONS = {
 "dash": '<rect x="3" y="3" width="7" height="9" rx="1"/><rect x="14" y="3" width="7" height="5" rx="1"/><rect x="14" y="12" width="7" height="9" rx="1"/><rect x="3" y="16" width="7" height="5" rx="1"/>',
 "scan": '<path d="M3 7V5a2 2 0 0 1 2-2h2M17 3h2a2 2 0 0 1 2 2v2M21 17v2a2 2 0 0 1-2 2h-2M7 21H5a2 2 0 0 1-2-2v-2M7 12h10"/>',
 "search": '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
 "pulse": '<path d="M22 12h-4l-3 9L9 3l-3 9H2"/>',
 "radio": '<circle cx="12" cy="12" r="2"/><path d="M16.2 7.8a6 6 0 0 1 0 8.5M7.8 16.2a6 6 0 0 1 0-8.5M19.1 4.9a10 10 0 0 1 0 14.2M4.9 19.1a10 10 0 0 1 0-14.2"/>',
 "eye": '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
 "eyeoff": '<path d="M9.9 9.9a3 3 0 1 0 4.2 4.2M10.7 5.1A10 10 0 0 1 12 5c6.5 0 10 7 10 7a13 13 0 0 1-1.7 2.7M6.6 6.6A13.5 13.5 0 0 0 2 12s3.5 7 10 7a9.7 9.7 0 0 0 5.4-1.6M2 2l20 20"/>',
 "wallet": '<path d="M19 7V4a1 1 0 0 0-1-1H5a2 2 0 0 0 0 4h15a1 1 0 0 1 1 1v4h-3a2 2 0 0 0 0 4h3a1 1 0 0 0 1-1v-2"/><path d="M3 5v14a2 2 0 0 0 2 2h15a1 1 0 0 0 1-1v-4"/>',
 "history": '<path d="M3 12a9 9 0 1 0 2.6-6.4L3 8"/><path d="M3 3v5h5M12 7v5l3 2"/>',
 "trend": '<path d="m22 7-8.5 8.5-5-5L2 17"/><path d="M16 7h6v6"/>',
 "flask": '<path d="M10 2v7.5L4.4 19.2A1.8 1.8 0 0 0 6 22h12a1.8 1.8 0 0 0 1.6-2.8L14 9.5V2M8.5 2h7M7 16h10"/>',
 "bot": '<rect x="3" y="10" width="18" height="11" rx="2"/><circle cx="12" cy="5" r="2"/><path d="M12 7v3M8.5 15.5h.01M15.5 15.5h.01"/>',
 "spark": '<path d="M12 3l1.9 5.8L20 11l-6.1 2.2L12 19l-1.9-5.8L4 11l6.1-2.2z"/><path d="M19 3v4M21 5h-4"/>',
 "file": '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6M16 13H8M16 17H8"/>',
 "folder": '<path d="M4 20h16a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.9a2 2 0 0 1-1.7-.9l-.8-1.2A2 2 0 0 0 7.9 3H4a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2z"/>',
 "cal": '<rect x="3" y="4" width="18" height="18" rx="2"/><path d="M16 2v4M8 2v4M3 10h18"/>',
 "mic": '<rect x="9" y="2" width="6" height="12" rx="3"/><path d="M19 10v2a7 7 0 0 1-14 0v-2M12 19v3"/>',
 "msg": '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>',
 "send": '<path d="m22 2-7 20-4-9-9-4z"/><path d="M22 2 11 13"/>',
 "scale": '<path d="M12 3v18M7 21h10M3 7h18M6 7l-3 8a4 4 0 0 0 6 0zM18 7l-3 8a4 4 0 0 0 6 0z"/>',
 "x": '<path d="M18 6 6 18M6 6l12 12"/>',
 "plus": '<path d="M12 5v14M5 12h14"/>',
 "moon": '<path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9z"/>',
 "sun": '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>',
}


def svg(name: str, cls: str = "i") -> str:
    return (f'<svg class="{cls}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" '
            f'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{ICONS[name]}</svg>')


NAV = {"dash": "dash", "scan": "scan", "research": "search", "pulse": "pulse", "voices": "radio",
       "bursawatch": "eye", "paper": "wallet", "history": "history", "perf": "trend", "strategy": "flask",
       "chatbots": "bot", "fund": "spark"}
for page, ic in NAV.items():
    pat = re.compile(r'(<div class="navtab(?: on)?" data-page="%s"[^>]*>)' % page)
    s, n = pat.subn(lambda m: m.group(1).replace('<div class="navtab', '<div role="button" tabindex="0" class="navtab') + svg(ic, "ni"), s, count=1)
    assert n == 1, page
s = s.replace(svg("spark", "ni") + "🧠 Grok", svg("spark", "ni") + "Grok")

REPL = [
    ('<button class="themeBtn" id="themeBtn" style="flex:1;margin-right:0">☾ Dark</button>',
     '<button class="themeBtn" id="themeBtn" style="flex:1;margin-right:0">Dark</button>'),
    ("btn.textContent=t==='dark'?'☾ Dark':'☀ Light';",
     "btn.innerHTML=(t==='dark'?__IC.moon+'Dark':__IC.sun+'Light');"),
    ('>📄 Deep Dive Report<', '>' + svg("file") + 'Deep Dive Report<'),
    ('>📂 Open Case File<', '>' + svg("folder") + 'Open Case File<'),
    ('>📅 <span id="ptCalLabel">', '>' + svg("cal") + '<span id="ptCalLabel">'),
    ('>📅 <span id="histCalLabel">', '>' + svg("cal") + '<span id="histCalLabel">'),
    ('>🔍 Run watch scan<', '>' + svg("search") + 'Run watch scan<'),
    ('<button id="chatFab">💬</button>', '<button id="chatFab" aria-label="Open XANTHUM chat">' + svg("msg") + '</button>'),
    ('<button id="chatSend">➤</button>', '<button id="chatSend" aria-label="Send">' + svg("send") + '</button>'),
    ('style="cursor:pointer">🕘</span>', 'style="cursor:pointer" role="button" tabindex="0">' + svg("history") + '</span>'),
    ('style="cursor:pointer">＋</span>', 'style="cursor:pointer" role="button" tabindex="0">' + svg("plus") + '</span>'),
    ('<span id="chatClose" title="Close">✕</span>', '<span id="chatClose" title="Close" role="button" tabindex="0">' + svg("x") + '</span>'),
    ('>🥊 Run Bull/Bear Debate<', '>' + svg("scale") + 'Run Bull/Bear Debate<'),
    ('title="Hide / show">👁</button>', 'title="Hide / show">' + svg("eye") + '</button>'),
    ("b.textContent=on?'🙈':'👁';", "b.innerHTML=on?__IC.eyeoff:__IC.eye;"),
]
for a, b in REPL:
    c = s.count(a)
    assert c >= 1, a
    s = s.replace(a, b)

# ---------------------------------------------------------------- 6. market switcher → segmented control with classes
old_mk = s[s.index("b.innerHTML='<div style=\"font-size:"):s.index("b.querySelectorAll('.mkBtn')")]
new_mk = ("b.innerHTML='<div class=\"mkLbl\">Market</div><div class=\"mkSeg\" role=\"tablist\" aria-label=\"Market\">'+MK.map(([k,f,l])=>\n"
          "      `<button class=\"mkBtn${k===mk?' on':''}\" role=\"tab\" aria-selected=\"${k===mk}\" data-mk=\"${k}\" title=\"${l}\">"
          "<b>${k}</b><span>${l}</span></button>`).join('')+'</div>';\n    ")
s = s.replace(old_mk, new_mk)
s = s.replace("if(b){ b.style.display='block'; b.style.padding='4px'; b.style.textAlign='left';",
              "if(b){ b.style.display='block'; b.className='mkBox';")

# ---------------------------------------------------------------- 7. the v2 component layer (wins by order)
CSS = MARK + r""" (2026-10-11, ui-ux-pro-max: Financial Dashboard palette · Dark Mode OLED · Fira Sans/Code · density 8) ===== */
html{-webkit-text-size-adjust:100%;color-scheme:dark}
[data-theme="light"]{color-scheme:light}
body{font-family:var(--font);font-size:14px;line-height:1.5;-webkit-font-smoothing:antialiased;font-feature-settings:"tnum" 1}
::selection{background:var(--sel)}
::-webkit-scrollbar-thumb{background:var(--line2);border-radius:8px}
:focus{outline:none}
:focus-visible{outline:2px solid var(--ring)!important;outline-offset:2px;border-radius:var(--r-sm)}
button,[role="button"],[data-page],.chip,.tk,.sugitem,.blrow,.scnlive,.bdRow,.calday,.calpreset,summary,select,label[for]{cursor:pointer}
.i,.ni{width:16px;height:16px;flex:none;display:inline-block;vertical-align:-3px}
.btn .i,.calbtn .i,.themeBtn .i{margin-right:7px}
/* numbers: monospace-tabular so columns of prices line up */
.big,.clock,.ptk,.lv b,.scnkpi .v,.scnread .t,.execbig,td,.kv b,.mono{font-variant-numeric:tabular-nums}
.big,.clock,.scnkpi .v,.lv b{font-family:var(--mono);letter-spacing:-.02em}
.big{font-size:30px;font-weight:600}
/* shell */
.sidebar{background:var(--panel);border-right:1px solid var(--line);width:232px;padding:18px 12px;gap:18px}
.topbar{background:color-mix(in srgb,var(--bg) 88%,transparent);border-bottom:1px solid var(--line);padding:10px 24px;min-height:52px}
[data-theme="light"] .topbar{background:color-mix(in srgb,var(--bg) 90%,transparent)}
.wrap{padding:4px 28px 80px}
.clock{font-size:13px;font-weight:500;color:var(--mut)}
.navtabs{gap:2px}
.navgrp{font-size:11px;letter-spacing:.12em;opacity:1;color:var(--mut);padding:16px 12px 6px;font-weight:600}
.navtab{display:flex;align-items:center;gap:10px;padding:8px 12px;min-height:36px;border-radius:var(--r-sm);border-left:0;
  font-size:13.5px;font-weight:500;color:var(--mut);transition:background-color .15s,color .15s;position:relative}
.navtab .ni{opacity:.85}
.navtab:hover{background:var(--hover);color:var(--txt)}
.navtab.on{background:var(--sel);color:var(--txt);font-weight:600}
.navtab.on::before{content:'';position:absolute;left:-12px;top:8px;bottom:8px;width:3px;border-radius:0 3px 3px 0;background:var(--cyn)}
.navtab.on .ni{color:var(--cyn);opacity:1}
.mkBox{border:0!important;padding:0!important;margin-bottom:10px}
.mkLbl{font-size:11px;letter-spacing:.12em;text-transform:uppercase;color:var(--mut);font-weight:600;margin:0 4px 6px}
.mkSeg{display:grid;grid-template-columns:repeat(3,1fr);gap:2px;background:var(--panel2);border:1px solid var(--line);border-radius:var(--r);padding:3px}
.mkBtn{display:flex;flex-direction:column;align-items:center;gap:0;border:0;background:transparent;color:var(--mut);
  padding:6px 2px;border-radius:var(--r-sm);font-family:inherit;transition:background-color .15s,color .15s}
.mkBtn b{font-size:13px;font-weight:700;letter-spacing:.04em}
.mkBtn span{font-size:11px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:100%}
.mkBtn:hover{color:var(--txt);background:var(--hover)}
.mkBtn.on{background:var(--cyn);color:var(--onacc)}
.themeBtn,.langBtn{display:inline-flex;align-items:center;justify-content:center;min-height:34px;border-radius:var(--r-sm);
  border:1px solid var(--line);background:transparent;color:var(--mut);font-size:12.5px;font-weight:500;transition:.15s}
.themeBtn:hover,.langBtn:hover{border-color:var(--line2);color:var(--txt)}
/* section headers */
h2{font-size:15px;font-weight:600;margin:32px 0 12px;gap:10px;letter-spacing:-.005em}
h2::after{background:var(--line)}
h2 .sub{font-size:12.5px;color:var(--mut);font-weight:400}
h3{font-size:14px;font-weight:600}
.lbl{font-size:11px;letter-spacing:.08em;font-weight:600;color:var(--mut)}
.sub{font-size:12.5px}
.kv{font-size:12.5px;gap:18px}
.empty{font-size:13px;color:var(--mut)}
.note{font-size:12px;border-radius:var(--r);border-color:var(--line)}
/* surfaces */
.panel{background:var(--panel);border:1px solid var(--line);border-radius:var(--r);padding:16px 18px;box-shadow:var(--sh)}
[data-theme="light"] .panel{border-color:var(--line)}
.pcard,.vcard,.scnread,.scnkpi,.rbox,.lv,.execcard{border-radius:var(--r);border-color:var(--line)}
.pcard{background:var(--panel);box-shadow:var(--sh);padding:16px 18px;transition:border-color .15s}
.pcard:hover{border-color:var(--line2)}
.scnlive{background:var(--panel);border-radius:var(--r);border-color:var(--line);transition:border-color .15s,transform .15s}
.scnlive:hover{border-color:var(--line2);transform:translateY(-1px)}
.rbox,.scnkpi,.lv{background:var(--panel2)}
.hero{gap:12px}.cards{gap:12px}.grid2{gap:16px}
/* controls */
.btn{display:inline-flex;align-items:center;justify-content:center;gap:0;min-height:36px;padding:8px 16px;border-radius:var(--r-sm);
  font-size:13px;font-weight:600;background:var(--cyn);border-color:var(--cyn);color:var(--onacc);
  transition:background-color .15s,border-color .15s,color .15s,filter .15s}
.btn:hover:not(:disabled){filter:brightness(1.08);box-shadow:none}
.btn:active:not(:disabled){filter:brightness(.95)}
.btn.mag,.btn.amb,.btn.vio,.btn.cyn{background:transparent;border-color:var(--line2);color:var(--txt)}
.btn.mag:hover:not(:disabled),.btn.amb:hover:not(:disabled),.btn.vio:hover:not(:disabled),.btn.cyn:hover:not(:disabled){background:var(--hover);border-color:var(--mut);color:var(--txt);filter:none}
.btn.grn{border-color:color-mix(in srgb,var(--grn) 55%,transparent);color:var(--grn);background:transparent}
.btn.grn:hover:not(:disabled){background:var(--grnbg);filter:none}
.btn.red{border-color:color-mix(in srgb,var(--red) 55%,transparent);color:var(--red);background:transparent}
.btn.red:hover:not(:disabled){background:var(--redbg);filter:none}
.btn.sm{min-height:30px;padding:5px 12px;font-size:12.5px}
.btn.sm.on{background:var(--cyn);color:var(--onacc);border-color:var(--cyn)}
.btn:disabled{opacity:.5}
input[type=text],input[type=number],input[type=search],input[type=password],input:not([type]),select,textarea{
  background:var(--panel2);border:1px solid var(--line2);color:var(--txt);border-radius:var(--r-sm);font-family:inherit;
  font-size:13px;min-height:36px;padding:7px 12px;transition:border-color .15s,box-shadow .15s}
input:focus,select:focus,textarea:focus{border-color:var(--cyn)!important;box-shadow:0 0 0 3px var(--sel)}
input::placeholder,textarea::placeholder{color:var(--mut);opacity:.8}
.calbtn{min-height:36px;border-radius:var(--r-sm);border-color:var(--line2);background:var(--panel2);font-size:13px;font-weight:500}
.calpop{border-radius:var(--r);box-shadow:0 16px 48px rgba(2,6,23,.55)}
.calday{border-radius:var(--r-sm)}
.chip{min-height:34px;border-radius:999px;border-color:var(--line2);background:transparent;font-size:13px;font-weight:500}
.chip:hover{border-color:var(--mut);background:var(--hover)}
.chip.on{background:var(--cyn);border-color:var(--cyn);color:var(--onacc)}
.mxseg{border-radius:var(--r);border-color:var(--line2);background:var(--panel2);padding:3px;gap:2px}
.mxseg button{border-radius:var(--r-sm);font-size:13px;min-height:30px;font-family:inherit;transition:.15s}
.mxseg button:hover{color:var(--txt)}
.mxseg button.on{background:var(--panel);color:var(--txt);box-shadow:0 1px 2px rgba(0,0,0,.3)}
.pill{border-radius:999px;font-size:12px;padding:4px 11px;border-color:var(--line2);background:transparent}
.pill.ok{border-color:color-mix(in srgb,var(--grn) 45%,transparent)}
.pill.warn{border-color:color-mix(in srgb,var(--amb) 45%,transparent)}
.badge{border-radius:var(--r-sm);font-size:11px;font-weight:700;letter-spacing:.05em;padding:3px 9px}
.badge.sbuy,.badge.hold_,.badge.buy{background:var(--grnbg);color:var(--grn)}
.badge.sell,.badge.trim,.badge.conflict{background:var(--ambbg);color:var(--amb)}
.badge.ssell,.badge.exitwatch{background:var(--redbg);color:var(--red)}
.badge.hold,.badge.review{background:var(--hover);color:var(--mut)}
.tk{border-radius:var(--r-sm);font-size:12px;padding:3px 8px;font-family:var(--mono);font-weight:600}
.flagbox{border-radius:var(--r-sm);background:var(--ambbg);border-color:color-mix(in srgb,var(--amb) 35%,transparent);font-size:12.5px}
/* tables */
table{font-size:13px}
th,td{padding:9px 12px;border-bottom:1px solid var(--line)}
th{font-size:11px;letter-spacing:.08em;font-weight:600;color:var(--mut);background:transparent}
tbody tr{transition:background-color .12s}
tbody tr:hover{background:var(--hover)}
td.num,th.num{text-align:right}
/* chat */
#chatFab{width:52px;height:52px;display:flex;align-items:center;justify-content:center;background:var(--cyn);border-color:var(--cyn);
  color:var(--onacc);box-shadow:0 8px 28px rgba(2,6,23,.55)}
#chatFab .i{width:22px;height:22px}
#chatFab:hover{transform:translateY(-2px);box-shadow:0 10px 32px rgba(2,6,23,.65)}
#chatPanel{border-radius:12px;box-shadow:0 24px 64px rgba(2,6,23,.6)}
#chatHead{background:var(--panel);font-size:14px}
#chatHead [role="button"],#chatClose{display:inline-flex;align-items:center;justify-content:center;width:30px;height:30px;border-radius:var(--r-sm)}
#chatHead [role="button"]:hover,#chatClose:hover{background:var(--hover)}
.cmsg{border-radius:12px;font-size:13.5px;line-height:1.55}
.cmsg.cuser{border-bottom-right-radius:4px;color:var(--onacc)}
.cmsg.cbot{border-bottom-left-radius:4px}
#chatSend{display:flex;align-items:center;justify-content:center;background:var(--cyn);color:var(--onacc);border-radius:var(--r-sm)}
.privEye{display:inline-flex;align-items:center;background:transparent;border:0;color:var(--mut);padding:2px 4px;border-radius:4px;vertical-align:middle}
.privEye:hover{color:var(--txt);background:var(--hover)}
/* progress / pipeline */
.prog{height:6px;border-radius:999px}.prog i{border-radius:999px}
.pipe-step{border-radius:0}.pipe-step:first-child{border-radius:var(--r-sm) 0 0 var(--r-sm)}.pipe-step:last-child{border-radius:0 var(--r-sm) var(--r-sm) 0}
.pipe-log{background:var(--panel2);font-size:12px}
.sug{border-radius:var(--r);box-shadow:0 16px 48px rgba(2,6,23,.55)}
/* touch + responsive */
@media (pointer:coarse){.btn,.navtab,.chip,.mkBtn,.calbtn,input,select{min-height:44px}}
@media(max-width:900px){
  .sidebar{width:100%;padding:10px 12px;gap:10px;border-right:0;border-bottom:1px solid var(--line)}
  .navtab.on::before{display:none}
  .wrap{padding:4px 14px 80px}
  .topbar{padding:8px 14px}
  .big{font-size:24px}
}
/* motion: respect the OS setting */
@media (prefers-reduced-motion:reduce){*,*::before,*::after{animation-duration:.001ms!important;animation-iteration-count:1!important;transition-duration:.001ms!important;scroll-behavior:auto!important}}
"""
first_style_end = s.index("</style></head><body>")
s = s[:first_style_end] + CSS + s[first_style_end:]

# ---------------------------------------------------------------- 8. JS: icon table + keyboard access for div-buttons
icon_js = "const __IC=" + "{" + ",".join(f"{k}:'{svg(k)}'" for k in ("moon", "sun", "eye", "eyeoff")) + "};\n"
anchor = "(function(){\n  const saved=localStorage.getItem('xanthum_theme')||'dark';"
assert anchor in s
s = s.replace(anchor, icon_js + anchor, 1)
KEY_JS = """
// 2026-10-11 UX v2: anything that behaves like a button (nav tabs, chips, clickable rows) works from the keyboard too.
document.addEventListener('keydown',e=>{
  if(e.key!=='Enter' && e.key!==' ') return;
  const el=e.target.closest && e.target.closest('[role="button"],.chip,.bdRow,.scnlive,.blrow');
  if(!el || el.matches('button,a,input,select,textarea')) return;
  e.preventDefault(); el.click();
});
"""
anchor2 = "// 2026-10-03: keyboard shortcut — press \"/\" anywhere"
assert anchor2 in s
s = s.replace(anchor2, KEY_JS.strip() + "\n\n" + anchor2, 1)

F.write_text(s)
print("UX v2 applied:", F)
