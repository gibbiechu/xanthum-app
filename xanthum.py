#!/usr/bin/env python3
"""xanthum.py — start / stop all three XANTHUM terminals (US 8777, Malaysia 8778, Hong Kong 8779).

2026-10-11: replaces the work start_all.sh / stop_all.sh did in bash. macOS XProtect started killing that shell
script ("Malicious Script Blocked", "Killing container due to rules engine deny") — its pattern of
`launchctl unload` + `pkill -9` + `lsof | xargs kill -9` + `nohup … &` looks like malware persistence to the new
rules, and the kill took the three servers down with it. This launcher does the same job without any of that:
no launchctl, no pkill, no kill -9 sweeps, no nohup — it stops only the PIDs it started itself (pid files) and keeps
the servers as its own children in the foreground.

    .venv/bin/python xanthum.py          # start all three, show the US log, Ctrl+C stops everything
    .venv/bin/python xanthum.py stop     # stop all three
"""
from __future__ import annotations

import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MARKETS = [("US", "us", 8777), ("MY", "my", 8778), ("HK", "hk", 8779)]
NOISE = ("HTTP Error 404", "possibly delisted", "Failed download")


def _pidfile(d: str) -> Path:
    return ROOT / "markets" / d / "server.pid"


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _port_up(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=1):
            return True
    except OSError:
        return False


def stop() -> None:
    for name, d, port in MARKETS:
        pf = _pidfile(d)
        try:
            pid = int(pf.read_text().strip())
        except Exception:
            print(f"  {name}: no pid file (not started by this launcher)")
            continue
        if _alive(pid):
            os.kill(pid, signal.SIGTERM)
            for _ in range(20):
                if not _alive(pid):
                    break
                time.sleep(0.25)
            if _alive(pid):
                os.kill(pid, signal.SIGKILL)
            print(f"  {name} stopped (pid {pid})")
        else:
            print(f"  {name} was not running")
        pf.unlink(missing_ok=True)


def start() -> None:
    print("=== Stopping anything this launcher started before ===")
    stop()
    for _, _, port in MARKETS:
        if _port_up(port):
            print(f"  ⚠ port {port} is still in use by another program — close the old XANTHUM window first "
                  f"(or restart the Mac once), then run this again.")
            return
    print("=== Syncing market folders (never overwrites your data) ===")
    sys.path.insert(0, str(ROOT))
    import setup_markets
    for name, _, _ in MARKETS:
        setup_markets.build(name)
    py = sys.executable
    procs = []
    for name, d, port in MARKETS:
        folder = ROOT / "markets" / d
        log = open(folder / "xanthum_server.log", "w")
        p = subprocess.Popen([py, "-u", "run_instance.py"], cwd=folder, stdout=log, stderr=subprocess.STDOUT,
                             start_new_session=False)
        _pidfile(d).write_text(str(p.pid))
        procs.append((name, port, p))
        print(f"=== Started XANTHUM {name} (port {port}, pid {p.pid}) ===")
    # 2026-10-12: keep the Mac awake while XANTHUM runs (the 07:00 scan can't fire on a sleeping Mac).
    # caffeinate is Apple's own tool; -i = no idle sleep, -s = no system sleep on mains power, -w = stop with us.
    import shutil
    if shutil.which("caffeinate"):
        subprocess.Popen(["caffeinate", "-is", "-w", str(os.getpid())], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        print("=== Mac will stay awake while XANTHUM runs (caffeinate) ===")
    for _ in range(60):
        if all(_port_up(port) for _, port, _ in procs):
            break
        time.sleep(1)
    print("")
    for name, port, p in procs:
        print(f"  {name}: {'UP' if _port_up(port) else 'not answering yet'}")
    print("\nOpen ONE page: http://localhost:8777   (Market filter in the left sidebar: US / Malaysia / Hong Kong)")
    print("Showing the US log. Press Ctrl+C to stop all three.\n")

    def _bye(*_a):
        print("\nStopping all three…")
        for name, _, p in procs:
            if p.poll() is None:
                p.terminate()
        for name, _, p in procs:
            try:
                p.wait(timeout=8)
            except Exception:
                p.kill()
        for _, d, _ in MARKETS:
            _pidfile(d).unlink(missing_ok=True)
        print("Done.")
        sys.exit(0)

    signal.signal(signal.SIGINT, _bye)
    signal.signal(signal.SIGTERM, _bye)
    us_log = ROOT / "markets" / "us" / "xanthum_server.log"
    with open(us_log) as f:
        while True:
            line = f.readline()
            if line:
                if not any(n in line for n in NOISE):
                    sys.stdout.write(line)
                    sys.stdout.flush()
                continue
            for name, port, p in procs:
                if p.poll() is not None and not getattr(p, "_reported", False):
                    p._reported = True
                    print(f"\n!!! XANTHUM {name} exited (code {p.returncode}) — see markets/{name.lower() if name != 'US' else 'us'}/xanthum_server.log")
            time.sleep(0.5)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "stop":
        print("Stopping XANTHUM…")
        stop()
    else:
        start()
