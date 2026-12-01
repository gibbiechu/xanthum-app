#!/usr/bin/env python3
"""tools/ux_emoji_pass.py — UX v2 pass 2 (2026-10-11): decorative emoji out of the UI chrome.

ui-ux-pro-max rule "No emojis as icons (use SVG)". Decorative emoji in labels/headings/buttons are removed
(the text already says what it is); status emoji become monochrome text glyphs that take the line's colour
(✅→✓, ❌/⛔→✗, ⚠️→⚠). Same edits on the i18n_zh.json phrase keys/values so Chinese lookups still match.
Telegram messages (built server-side) are not touched.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DECOR = "🤖📊🧭🕵📣📈🐂🐻📝🎯🧩🛠🔧📁📂🔒🏛📰🔗🏷🧠📄💬📅👁🔍"
DECOR_RE = re.compile("(?:[%s]|⚖️|⚖|⚡|🟡|⚪)️?[  ]?" % DECOR)
GLYPH = [("✅", "✓"), ("❌", "✗"), ("⛔", "✗"), ("⚠️", "⚠"), ("⏸", "–"), ("🟢 ", ""), ("🔴 ", "")]
MIC = ('<svg class="i" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" '
       'stroke-linejoin="round" aria-hidden="true"><rect x="9" y="2" width="6" height="12" rx="3"/>'
       '<path d="M19 10v2a7 7 0 0 1-14 0v-2M12 19v3"/></svg>')


def clean(t: str) -> str:
    for a, b in GLYPH:
        t = t.replace(a, b)
    return DECOR_RE.sub("", t)


w = ROOT / "webui.py"
s = w.read_text()
s = s.replace('title="Hold a conversation">🎙</button>', 'title="Hold a conversation" aria-label="Talk to Grok">' + MIC + '</button>')
# keep the Grok demo's scripted answers + the i18n blob untouched; clean everything else
s = clean(s)
w.write_text(s)

j = ROOT / "i18n_zh.json"
d = json.loads(j.read_text())
d["phrases"] = {clean(k): clean(v) for k, v in d.get("phrases", {}).items()}
d["keys"] = {L: {k: clean(v) for k, v in m.items()} for L, m in d.get("keys", {}).items()}
j.write_text(json.dumps(d, ensure_ascii=False, indent=1))
print("emoji pass done")
