"""Xray / SOCKS proxy helpers.

This project can use a local Xray SOCKS inbound (default 127.0.0.1:10808).
We *avoid* starting/stopping Xray from the app because systemd permissions vary.
Instead, we detect whether Xray is reachable, and http_client decides whether to
use the proxy based on PROXY_MODE.
"""

from __future__ import annotations

import os
import socket
import subprocess
import time

XRAY_SERVICE = os.environ.get("MARKET_AI_XRAY_SERVICE", "xray.service")
XRAY_HOST = os.environ.get("MARKET_AI_XRAY_HOST", "127.0.0.1")
XRAY_PORT = int(os.environ.get("MARKET_AI_XRAY_PORT", "10808"))


def _port_open(host: str, port: int, timeout: float = 0.4) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def is_xray_active() -> bool:
    """Return True if Xray looks usable.

    We check both:
    - systemd state (if available)
    - TCP connectivity to the SOCKS inbound
    """
    ok_port = _port_open(XRAY_HOST, XRAY_PORT)
    try:
        r = subprocess.run(
            ["systemctl", "is-active", XRAY_SERVICE],
            capture_output=True,
            text=True,
            timeout=1.0,
        )
        ok_systemd = r.stdout.strip() == "active"
    except Exception:
        ok_systemd = False

    # Prefer the actual port check (what we really need for SOCKS)
    return ok_port or ok_systemd


# Backward compatible name (older code)
def is_active() -> bool:
    return is_xray_active()


def stop() -> bool:
    """Best-effort stop. Returns True if command was invoked successfully."""
    try:
        subprocess.run(["systemctl", "stop", XRAY_SERVICE], check=False)
        time.sleep(0.5)
        return True
    except Exception:
        return False


def start() -> bool:
    """Best-effort start. Returns True if command was invoked successfully."""
    try:
        subprocess.run(["systemctl", "start", XRAY_SERVICE], check=False)
        time.sleep(0.5)
        return True
    except Exception:
        return False
