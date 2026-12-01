"""
llm_util.py — one shared "write this up" LLM call, language-aware.

Added 2026-09-25 alongside the Scenario tab, Notable Voices, and the EN/中文
toggle. Every newer feature that needs a single grounded write-up (not a
multi-agent debate) goes through complete() here instead of each file
re-implementing the same provider fallback that deep_dive.py does inline.

Provider order matches deep_dive.py exactly: the configured cheap
OpenAI-compatible provider first (Qwen/DeepSeek via LLM_PROVIDER), then
Anthropic as the fallback. Returns (text, provider_used) or (None, None) —
never raises.

lang: "en" (default) or "zh". For "zh" a hard instruction is appended to
the system prompt so the model answers in Simplified Chinese while keeping
tickers, numbers, and percentages exactly as given (a translated ticker is
a wrong ticker).
"""
from __future__ import annotations

LANG_INSTRUCTIONS = {
    "en": "",
    "zh": ("\n\nLANGUAGE: Write your ENTIRE answer in Simplified Chinese (简体中文). "
           "Keep every ticker symbol, number, percentage, and date exactly as given — "
           "never translate or round a ticker or a figure. Use standard mainland-China "
           "finance terms (e.g. 美联储, 加息, 降息, 板块, 大盘)."),
}


def normalize_lang(lang: str | None) -> str:
    lang = (lang or "en").strip().lower()
    return "zh" if lang.startswith("zh") or lang == "cn" else "en"


def complete(system_prompt: str, question: str, context_json: str,
             lang: str | None = "en", max_tokens: int = 1400, timeout: int = 75,
             data_label: str = "DATA BUNDLE", fast: bool = False) -> tuple[str | None, str | None]:
    import ask_xanthum

    sp = system_prompt + LANG_INSTRUCTIONS.get(normalize_lang(lang), "")
    provider = ask_xanthum._provider()
    if provider in ask_xanthum._OAI_COMPAT:
        text = ask_xanthum._call_oai_compat(
            provider, question, context_json, system_prompt=sp,
            max_tokens=max_tokens, timeout=timeout, data_label=data_label, fast=fast)
        if text:
            return text, provider
    text = ask_xanthum._call_anthropic(
        question, context_json, system_prompt=sp,
        max_tokens=max_tokens, timeout=timeout, data_label=data_label)
    if text:
        return text, "anthropic"
    return None, None


# 2026-12-01: drop boilerplate sentences an AI adds anyway (owner: "no AI slop").
import re as _re
_SLOP = _re.compile(r"(careful investor|investors? should|wait for (the )?facts|not (the )?noise|noise,? not|remains to be seen|"
                    r"only time will tell|keep an eye on|it is important to|it's important to|not headlines|"
                    r"not a tested win rate|not financial advice|do your own research|stay tuned)", _re.I)


def deslop(text) -> str:
    """remove whole sentences that are generic AI filler; keeps facts."""
    if not text:
        return text or ""
    parts = _re.split(r"(?<=[.!?])\s+", str(text).strip())
    keep = [p for p in parts if not _SLOP.search(p)]
    return " ".join(keep).strip()
