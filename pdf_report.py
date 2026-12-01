"""
pdf_report.py — HTML → real PDF file, and send it to Telegram (2026-09-30).

Renderers tried in order: headless Chrome/Chromium/Edge (macOS paths), weasyprint,
wkhtmltopdf. If none exists the HTML file itself is sent (opens in any browser →
Print → Save as PDF) so you never get silence.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import urllib.request
import uuid
from pathlib import Path

OUT = Path(__file__).parent / "reports"
_CHROMES = ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Chromium.app/Contents/MacOS/Chromium",
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
            "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
            "google-chrome", "chromium", "chromium-browser", "chrome"]


def render(html: str, name: str) -> Path:
    """Writes reports/<name>.pdf (or .html if no renderer works). Returns the path."""
    OUT.mkdir(exist_ok=True)
    safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in name)
    h = OUT / f"{safe}.html"
    h.write_text(html, encoding="utf-8")
    pdf = OUT / f"{safe}.pdf"
    if pdf.exists():
        pdf.unlink()
    for c in _CHROMES:
        exe = c if os.path.isabs(c) else shutil.which(c)
        if exe and os.path.exists(exe):
            try:
                with tempfile.TemporaryDirectory() as prof:
                    subprocess.run([exe, "--headless=new", "--disable-gpu", f"--user-data-dir={prof}",
                                    "--no-pdf-header-footer", f"--print-to-pdf={pdf}", h.as_uri()],
                                   timeout=90, capture_output=True)
                if pdf.exists() and pdf.stat().st_size > 1000:
                    return pdf
            except Exception as e:
                print(f"[pdf_report] {c} failed: {e!r}")
    try:
        from weasyprint import HTML
        HTML(string=html).write_pdf(str(pdf))
        if pdf.exists():
            return pdf
    except Exception:
        pass
    wk = shutil.which("wkhtmltopdf")
    if wk:
        try:
            subprocess.run([wk, "--quiet", str(h), str(pdf)], timeout=90, capture_output=True)
            if pdf.exists() and pdf.stat().st_size > 1000:
                return pdf
        except Exception:
            pass
    return h


def _ctx_bot() -> str:
    try:
        import telegram_listener
        return getattr(telegram_listener._ctx, "bot", "top5")
    except Exception:
        return "top5"


def send_file(path: Path, caption: str = "", bot: str | None = None) -> bool:
    import telegram_bridge
    bot = bot or _ctx_bot()
    token, chat_id = telegram_bridge._cfg(bot)
    if not (token and chat_id):
        return False
    boundary = uuid.uuid4().hex
    mime = "application/pdf" if path.suffix == ".pdf" else "text/html"
    parts = []
    for k, v in (("chat_id", chat_id), ("caption", caption[:1000])):
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    parts.append((f'--{boundary}\r\nContent-Disposition: form-data; name="document"; filename="{path.name}"\r\n'
                  f'Content-Type: {mime}\r\n\r\n').encode() + path.read_bytes() + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendDocument", data=b"".join(parts), method="POST",
                                 headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status == 200
    except Exception as e:
        print(f"[pdf_report] send failed: {e!r}")
        return False


def send_html_as_pdf(html: str, name: str, caption: str = "") -> bool:
    p = render(html, name)
    ok = send_file(p, caption)
    if ok and p.suffix != ".pdf":
        import telegram_bridge
        telegram_bridge.send(_ctx_bot(), "ℹ️ No PDF renderer found on this Mac, so I sent the HTML file — open it and "
                                     "press Print → Save as PDF. (Install Google Chrome to get real PDFs automatically.)")
    return ok
