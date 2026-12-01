"""
translate.py — live translation of AI-generated text for the 中文 toggle.

Added 2026-09-25 with the full English/Chinese UI. UI labels are translated
from the hand-written i18n_zh.json dictionary (instant, no cost). But a lot
of what XANTHUM shows is generated text — debate arguments, signal-card
reasons, executor rationale, report sections — which can't be in a static
dictionary. That text goes through here: batched, translated by the same
LLM stack as everything else (llm_util), and cached forever by content
hash in translate_cache.json, so each unique sentence is only ever paid
for once.

Numbers, tickers, prices and percentages must survive untouched — a
translated ticker is a wrong ticker — and the prompt says so explicitly.
Never raises: anything that fails to translate comes back as the original.
"""
from __future__ import annotations

import hashlib
import json
import threading
from pathlib import Path

ROOT = Path(__file__).parent
CACHE_FILE = ROOT / "translate_cache.json"
_LOCK = threading.Lock()
_mem: dict | None = None

PROMPT = (
    "Translate every string in the JSON array into natural, professional Simplified Chinese as used "
    "by mainland-China / Malaysian-Chinese retail investors (美联储, 加息, 支撑位, 阻力位, 止损, 盈亏比, 多头, 空头). "
    "Keep EXACTLY as written: ticker symbols (NVDA, 1155.KL), numbers, prices, percentages, dates, $ and RM "
    "amounts, and any text inside backticks. Keep line breaks and list markers. Do not add or drop content, "
    "do not summarize. Return ONLY a JSON array of translated strings, same length and same order as the input."
)


def _key(text: str, lang: str) -> str:
    return hashlib.sha1(f"{lang}\x00{text}".encode()).hexdigest()


def _load() -> dict:
    global _mem
    if _mem is None:
        try:
            _mem = json.loads(CACHE_FILE.read_text()) if CACHE_FILE.exists() else {}
        except Exception:
            _mem = {}
    return _mem


def _save() -> None:
    try:
        CACHE_FILE.write_text(json.dumps(_mem or {}, ensure_ascii=False))
    except Exception:
        pass


def _parse(text: str | None) -> list:
    import re
    if not text:
        return []
    m = re.search(r"\[.*\]", text, re.S)
    if not m:
        return []
    try:
        arr = json.loads(m.group(0))
        return arr if isinstance(arr, list) else []
    except Exception:
        return []


def translate(texts: list[str], lang: str = "zh") -> list[str]:
    if lang != "zh" or not texts:
        return list(texts or [])
    import concurrent.futures as cf
    import llm_util

    texts = [str(t or "") for t in texts][:200]
    with _LOCK:
        cache = _load()
        missing = list(dict.fromkeys(t for t in texts if t.strip() and _key(t, lang) not in cache))

    # Chunk by size so each call stays fast and its JSON can't get truncated.
    chunks, cur, size = [], [], 0
    for t in missing:
        t = t[:4000]
        if cur and size + len(t) > 2500:
            chunks.append(cur)
            cur, size = [], 0
        cur.append(t)
        size += len(t)
    if cur:
        chunks.append(cur)

    def run(chunk):
        out, _ = llm_util.complete(PROMPT, "Translate.", json.dumps(chunk, ensure_ascii=False),
                                   lang="en", max_tokens=3000, timeout=30, data_label="STRINGS")
        arr = _parse(out)
        return chunk, arr if len(arr) == len(chunk) else []

    results = []
    if chunks:
        with cf.ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(run, chunks))
    with _LOCK:
        cache = _load()
        for chunk, arr in results:
            for src, dst in zip(chunk, arr):
                if isinstance(dst, str) and dst.strip():
                    cache[_key(src, lang)] = dst
        if results:
            _save()
        return [cache.get(_key(t, lang), t) for t in texts]
