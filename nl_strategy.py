"""
nl_strategy.py — "describe a strategy in plain English, get real Python code
and a real backtest" for the Strategy Lab. This is the one genuinely
separable piece of OmniPhi's "Phi agent" pitch (natural-language strategy
authoring) — code generation + backtest, nothing placed anywhere, matching
`strategies.py`'s existing signal interface so it drops into the same
backtest engine every hand-written strategy in this project uses.

Uses the free Gemini key (same one chat_bot.py already uses) — a good fit
since this is a handful of on-demand calls, not the deep multi-round debate
that needs Claude/DeepSeek.

SECURITY: the LLM's output is Python source that gets exec()'d. This is
inherently risky if not sandboxed, so:
  - a static denylist rejects any code containing import, dunders, exec/eval,
    file/network/process primitives, or attribute access that could reach
    them, BEFORE it's ever executed
  - exec() runs with a stripped-down __builtins__ (no import, open, exec,
    eval, __import__, input, compile) and no other globals
  - the executed function only ever receives `bars` (a plain list of dicts)
    and must return (signals, params, description) — same contract every
    hand-written strategy uses — validated after the call, not trusted blind
  - never gets anywhere near order placement; this only ever feeds
    backtest.backtest(), which is itself a passive, historical-data-only
    function
"""
from __future__ import annotations

import re

import chat_bot

_DENYLIST = re.compile(
    r"\b(import|exec|eval|open|compile|input|globals|locals|vars|getattr|setattr|delattr|"
    r"__import__|__builtins__|__class__|__bases__|__subclasses__|__globals__|__code__|"
    r"os\.|sys\.|subprocess|socket|shutil|pathlib|requests\.|urllib|threading|multiprocessing)\b"
)

SAFE_BUILTINS = {
    "len": len, "range": range, "abs": abs, "min": min, "max": max, "sum": sum,
    "round": round, "enumerate": enumerate, "list": list, "dict": dict, "tuple": tuple,
    "float": float, "int": int, "str": str, "bool": bool, "zip": zip, "sorted": sorted,
    "reversed": reversed, "True": True, "False": False, "None": None,
}

SYSTEM = """You are a Python code generator for a trading strategy backtester. The user describes
a trading idea in plain English. You write ONE Python function matching this EXACT contract:

def strat_custom(bars, **kw):
    # bars: list of dicts, oldest to newest, each {"t": "YYYY-MM-DD", "o": float, "h": float,
    #       "l": float, "c": float, "v": float}  (open, high, low, close, volume)
    # Return a tuple: (signals, params, description)
    #   signals: a list, SAME LENGTH as bars, of int in {-1, 0, 1} per bar
    #            (+1 = long entry signal, -1 = short entry signal, 0 = no action)
    #   params: a dict of any parameters you used (can be {})
    #   description: a short string explaining the logic in one sentence
    ...
    return signals, params, description

Rules:
- ONLY plain Python — no imports, no external libraries, no file/network/system access.
  You may only use: arithmetic, comparisons, loops, list/dict literals, and these builtins:
  len, range, abs, min, max, sum, round, enumerate, list, dict, tuple, float, int, str, bool,
  zip, sorted, reversed.
- Compute any indicator you need manually inside the function (e.g. a simple moving average is
  just a loop averaging the last N closes) — do not assume any indicator library exists.
- signals[i] should only be set based on bars[0..i] (no lookahead into future bars).
- Respond with ONLY the function code (from "def strat_custom" to the final return), no markdown
  fences, no explanation text before or after.
"""


def _extract_code(text: str) -> str:
    text = text.strip()
    text = re.sub(r"^```(?:python)?\s*", "", text)
    text = re.sub(r"```\s*$", "", text)
    m = re.search(r"def\s+strat_custom\s*\(.*", text, re.S)
    return (m.group(0) if m else text).strip()


def generate(description: str) -> dict:
    """Asks the LLM for strategy code. Returns {"code": str} or {"error": str}.
    Does NOT execute it — that's a separate step (run_generated) so the caller
    can show the code to the user before/alongside running it, same
    transparency principle as everything else in this project."""
    if not chat_bot.gemini_available():
        return {"error": "Set GEMINI_API_KEY in .env to use the strategy builder (same free key chat uses)."}
    try:
        contents = [
            {"role": "user", "parts": [{"text": SYSTEM}]},
            {"role": "model", "parts": [{"text": "def strat_custom(bars, **kw):\n    return [0]*len(bars), {}, 'placeholder'"}]},
            {"role": "user", "parts": [{"text": f"Strategy idea: {description}"}]},
        ]
        raw = chat_bot._ask(contents)
        code = _extract_code(raw)
        if not code.startswith("def strat_custom"):
            return {"error": "Model didn't return a recognizable strategy function. Try rephrasing."}
        if _DENYLIST.search(code):
            return {"error": "Generated code used a disallowed construct (import/exec/file/network access) "
                              "and was rejected before running. Try a simpler description."}
        return {"code": code}
    except Exception as e:
        return {"error": f"Strategy generation failed: {e}"}


def run_generated(code: str, bars: list[dict]) -> dict:
    """Executes previously-generated code in a locked-down namespace and runs
    it on real bars. Never raises — always returns a dict with either
    "signals"/"params"/"description" or "error"."""
    if _DENYLIST.search(code):
        return {"error": "Code contains a disallowed construct — refusing to run."}
    if not code.strip().startswith("def strat_custom"):
        return {"error": "Expected a function starting with 'def strat_custom'."}

    ns: dict = {"__builtins__": SAFE_BUILTINS}
    try:
        exec(compile(code, "<nl_strategy>", "exec"), ns)  # noqa: S102 — sandboxed builtins, denylisted source
    except Exception as e:
        return {"error": f"Generated code failed to compile/define: {e}"}

    fn = ns.get("strat_custom")
    if not callable(fn):
        return {"error": "Generated code didn't define strat_custom()."}

    try:
        result = fn(bars)
    except Exception as e:
        return {"error": f"Generated strategy raised an error when run: {e}"}

    if not (isinstance(result, tuple) and len(result) == 3):
        return {"error": "Generated strategy must return (signals, params, description)."}
    signals, params, description = result
    if not isinstance(signals, list) or len(signals) != len(bars):
        return {"error": f"signals must be a list the same length as bars ({len(bars)}), "
                         f"got {type(signals).__name__} length {len(signals) if isinstance(signals, list) else '?'}."}
    if any(s not in (-1, 0, 1) for s in signals):
        return {"error": "signals must only contain -1, 0, or 1."}

    return {"signals": signals, "params": params if isinstance(params, dict) else {},
            "description": str(description)[:400]}


def build_and_backtest(description: str, bars: list[dict], **bt_kwargs) -> dict:
    """Convenience: generate code, run it, backtest it. Returns the generated
    code alongside the results either way, so a failure is still visible/
    debuggable, not just a silent error."""
    gen = generate(description)
    if gen.get("error"):
        return gen
    code = gen["code"]

    ran = run_generated(code, bars)
    if ran.get("error"):
        return {"error": ran["error"], "code": code}

    import backtest as bt
    res = bt.backtest(bars, ran["signals"], **bt_kwargs)
    if res.get("error"):
        return {"error": res["error"], "code": code}

    res.update({"code": code, "description": ran["description"], "params": ran["params"],
               "signals": ran["signals"], "strategy": "Custom (AI-generated)"})
    return res
