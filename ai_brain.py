#!/usr/bin/env python3
"""
ai_brain.py — "Bring your own AI" for the XANTHUM analyst agent (2026-10-18).

The agent (grok_analyst.py: tools, journal, grading, notebook, desk walk) stays XANTHUM's own. Only the BRAIN is
swappable: the user picks a provider and pastes their own API key, and the same tool loop runs on it.

Providers
  grok      xAI Responses API (native x_search + web_search) — the original path, kept in grok_analyst.run_agent
  claude    Anthropic Messages API, native tool use (+ Anthropic web search tool when available)
  openai    OpenAI chat.completions with tools
  gemini    Google Gemini via its OpenAI-compatible endpoint
  deepseek  DeepSeek (OpenAI-compatible)
  qwen      Alibaba Qwen / DashScope (OpenAI-compatible; the key the scan already uses)

Choice: ai_brain.json {"provider": ...} in this terminal, or AI_BRAIN in .env. Keys live in this terminal's .env.
Every brain is journaled and graded the same way (grok_journal.json carries a "brain" field), so the Track Record
can compare brains on real calls. Paper only; no tool can touch a broker.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

import requests

ROOT = Path(__file__).parent
CHOICE = ROOT / "ai_brain.json"
ENV_FILE = ROOT / ".env"

PROVIDERS = {
    "grok": {"label": "Grok (xAI)", "key_env": "XAI_API_KEY", "model_env": "GROK_ANALYST_MODEL", "default_model": "grok-4.5",
             "kind": "xai", "get_key": "https://console.x.ai",
             "good": "Live X/Twitter search built in — sees Voices and chatter first", "watch": "Bolder; leans on the fact guard"},
    "claude": {"label": "Claude (Anthropic)", "key_env": "ANTHROPIC_API_KEY", "model_env": "CLAUDE_ANALYST_MODEL",
               "default_model": "claude-sonnet-5-5", "kind": "anthropic", "get_key": "https://console.anthropic.com",
               "good": "Careful reasoning and tool use; says when it isn't sure", "watch": "No live X/Twitter data"},
    "openai": {"label": "GPT (OpenAI)", "key_env": "OPENAI_API_KEY", "model_env": "OPENAI_ANALYST_MODEL", "default_model": "gpt-5",
               "kind": "oai", "base_url": "https://api.openai.com/v1", "get_key": "https://platform.openai.com/api-keys",
               "good": "Familiar, solid tool use", "watch": "Mid-priced; no live X data"},
    "gemini": {"label": "Gemini (Google)", "key_env": "GEMINI_API_KEY", "model_env": "GEMINI_ANALYST_MODEL",
               "default_model": "gemini-2.5-pro", "kind": "oai",
               "base_url": "https://generativelanguage.googleapis.com/v1beta/openai", "get_key": "https://aistudio.google.com/apikey",
               "good": "Cheap, long memory", "watch": "Less tested with XANTHUM's tools"},
    "deepseek": {"label": "DeepSeek", "key_env": "DEEPSEEK_API_KEY", "model_env": "DEEPSEEK_ANALYST_MODEL",
                 "default_model": "deepseek-chat", "kind": "oai", "base_url": "https://api.deepseek.com",
                 "get_key": "https://platform.deepseek.com", "good": "Very cheap", "watch": "Less tested with XANTHUM's tools"},
    "qwen": {"label": "Qwen (Alibaba)", "key_env": "DASHSCOPE_API_KEY", "model_env": "QWEN_ANALYST_MODEL",
             "default_model": "qwen3.7-plus", "kind": "oai", "base_url": "https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
             "get_key": "https://dashscope.console.aliyun.com", "good": "Cheapest; already runs the scan debate",
             "watch": "Weaker judgement, sometimes slow"},
}


def current() -> str:
    try:
        p = json.loads(CHOICE.read_text()).get("provider")
    except Exception:
        p = None
    p = p or os.environ.get("AI_BRAIN") or "grok"
    return p if p in PROVIDERS else "grok"


def key_for(provider: str | None = None) -> str:
    return os.environ.get(PROVIDERS[provider or current()]["key_env"], "").strip()


def model_for(provider: str | None = None) -> str:
    spec = PROVIDERS[provider or current()]
    return os.environ.get(spec["model_env"]) or spec["default_model"]


def label(provider: str | None = None) -> str:
    return PROVIDERS[provider or current()]["label"]


def select(provider: str) -> dict:
    if provider not in PROVIDERS:
        return {"ok": False, "error": f"unknown provider {provider}"}
    CHOICE.write_text(json.dumps({"provider": provider}))
    return {"ok": True, "provider": provider}


def save_key(provider: str, key: str) -> dict:
    """Write the key into THIS terminal's .env (local file on the owner's Mac) and the running process."""
    if provider not in PROVIDERS:
        return {"ok": False, "error": f"unknown provider {provider}"}
    key = (key or "").strip()
    if not key or len(key) < 10 or re.search(r"\s", key):
        return {"ok": False, "error": "that doesn't look like an API key"}
    name = PROVIDERS[provider]["key_env"]
    lines = ENV_FILE.read_text().splitlines() if ENV_FILE.exists() else []
    lines = [l for l in lines if not l.startswith(name + "=")] + [f"{name}={key}"]
    tmp = ENV_FILE.with_suffix(".tmp")
    tmp.write_text("\n".join(lines) + "\n")
    os.replace(tmp, ENV_FILE)
    os.environ[name] = key
    return {"ok": True, "provider": provider}


def status() -> dict:
    cur = current()
    return {"current": cur, "agent_on": os.environ.get("GROK_ANALYST", "0") != "0",
            "providers": [{"id": k, "label": v["label"], "model": model_for(k), "has_key": bool(key_for(k)), "good": v["good"],
                           "watch": v["watch"], "get_key": v["get_key"], "selected": k == cur} for k, v in PROVIDERS.items()]}


# --------------------------------------------------------------------------- tool loops (non-xAI brains)
def _oai_tools(specs: list[dict]) -> list[dict]:
    return [{"type": "function", "function": {"name": s["name"], "description": s["description"], "parameters": s["parameters"]}}
            for s in specs]


def _run_oai(provider: str, system: str, prompt: str, specs: list[dict], tools: dict, steps: int, post=None) -> tuple[str, list]:
    spec = PROVIDERS[provider]
    url = spec["base_url"].rstrip("/") + "/chat/completions"
    msgs = [{"role": "system", "content": system}, {"role": "user", "content": prompt}]
    trace, last = [], ""
    for _ in range(steps):
        body = {"model": model_for(provider), "messages": msgs}
        if specs:
            body["tools"] = _oai_tools(specs)
        if post:
            data = post(body)
        else:
            r = requests.post(url, json=body, timeout=180, headers={"Authorization": f"Bearer {key_for(provider)}"})
            if r.status_code >= 400:
                raise RuntimeError(f"{spec['label']} {r.status_code}: {r.text[:300]}")
            data = r.json()
        msg = (data.get("choices") or [{}])[0].get("message") or {}
        last = msg.get("content") or last
        calls = msg.get("tool_calls") or []
        if not calls:
            return (msg.get("content") or "").strip(), trace
        msgs.append({"role": "assistant", "content": msg.get("content") or "", "tool_calls": calls})
        for c in calls:
            fn = (c.get("function") or {})
            name = fn.get("name")
            try:
                args = json.loads(fn.get("arguments") or "{}")
                res = tools[name](**args) if name in tools else {"error": f"unknown tool {name}"}
            except Exception as e:
                res = {"error": f"{type(e).__name__}: {e}"}
            trace.append({"tool": name, "args": fn.get("arguments"), "result": str(res)[:300]})
            msgs.append({"role": "tool", "tool_call_id": c.get("id"), "content": json.dumps(res, default=str)[:12000]})
    return (last or "") + "\n(stopped: tool-step limit)", trace


def _run_anthropic(system: str, prompt: str, specs: list[dict], tools: dict, steps: int, post=None) -> tuple[str, list]:
    atools = [{"name": s["name"], "description": s["description"], "input_schema": s["parameters"]} for s in specs]
    web = os.environ.get("CLAUDE_WEB_SEARCH", "1") == "1" and bool(specs)
    msgs = [{"role": "user", "content": prompt}]
    trace, last = [], ""
    for _ in range(steps):
        body = {"model": model_for("claude"), "max_tokens": 4096, "system": system, "messages": msgs}
        if atools or web:
            body["tools"] = atools + ([{"type": "web_search_20250305", "name": "web_search", "max_uses": 5}] if web else [])
        if post:
            data = post(body)
        else:
            r = requests.post("https://api.anthropic.com/v1/messages", json=body, timeout=180,
                              headers={"x-api-key": key_for("claude"), "anthropic-version": "2023-06-01",
                                       "content-type": "application/json"})
            if r.status_code == 400 and web and "web_search" in r.text:
                web = False                                   # account/model without the web tool → run without it
                continue
            if r.status_code >= 400:
                raise RuntimeError(f"Claude {r.status_code}: {r.text[:300]}")
            data = r.json()
        content = data.get("content") or []
        text = "".join(b.get("text", "") for b in content if b.get("type") == "text").strip()
        last = text or last
        uses = [b for b in content if b.get("type") == "tool_use"]
        if not uses:
            return text, trace
        msgs.append({"role": "assistant", "content": content})
        results = []
        for u in uses:
            name = u.get("name")
            try:
                res = tools[name](**(u.get("input") or {})) if name in tools else {"error": f"unknown tool {name}"}
            except Exception as e:
                res = {"error": f"{type(e).__name__}: {e}"}
            trace.append({"tool": name, "args": json.dumps(u.get("input")), "result": str(res)[:300]})
            results.append({"type": "tool_result", "tool_use_id": u.get("id"), "content": json.dumps(res, default=str)[:12000]})
        msgs.append({"role": "user", "content": results})
    return (last or "") + "\n(stopped: tool-step limit)", trace


def run(system: str, prompt: str, specs: list[dict], tools: dict, steps: int, provider: str | None = None,
        post=None) -> tuple[str, list]:
    """Tool loop for every brain except Grok (grok_analyst.run_agent keeps the xAI Responses path)."""
    p = provider or current()
    if PROVIDERS[p]["kind"] == "anthropic":
        return _run_anthropic(system, prompt, specs, tools, steps, post=post)
    return _run_oai(p, system, prompt, specs, tools, steps, post=post)


def test(provider: str | None = None) -> dict:
    """One tiny call (no tools) to prove the key + model work."""
    p = provider or current()
    if not key_for(p):
        return {"ok": False, "error": f"no key for {label(p)}"}
    try:
        if PROVIDERS[p]["kind"] == "xai":
            r = requests.post("https://api.x.ai/v1/chat/completions", timeout=60,
                              headers={"Authorization": f"Bearer {key_for(p)}"},
                              json={"model": model_for(p), "messages": [{"role": "user", "content": "Reply with the word OK."}]})
            ok = r.status_code < 400
            txt = r.json()["choices"][0]["message"]["content"] if ok else r.text[:200]
        else:
            txt, _ = run("You are a test.", "Reply with the word OK.", [], {}, 1, provider=p)
            ok = True
        return {"ok": ok, "provider": p, "model": model_for(p), "reply": str(txt)[:120]}
    except Exception as e:
        return {"ok": False, "provider": p, "error": str(e)[:300]}
