import logging
import os
import subprocess
import time
from typing import Optional

from config import (
    VPN_RESTART_PAUSE_SEC,
    VPN_SERVICE_NAME,
    VPN_START_GRACE_SEC,
    VPN_STOP_GRACE_SEC,
    VPN_TEST_URLS,
    VPN_USE_SUDO,
    VPN_VERIFY_TOTAL_TIMEOUT_SEC,
)

# Optional (backward compatible with older config.py)
try:
    from config import VPN_SWITCH_WAIT_SEC  # type: ignore
except Exception:  # pragma: no cover
    VPN_SWITCH_WAIT_SEC = float(os.getenv("MARKET_AI_VPN_SWITCH_WAIT_SEC", "0") or 0)

logger = logging.getLogger(__name__)


class VPNManager:
    """Controls a systemd VPN service (e.g., xvpn.service).

    Designed for Iran/filtered networks:
    - Adds a pause between STOP and START
    - Optionally verifies connectivity after START
    """

    def __init__(self, service_name: Optional[str] = None, use_sudo: Optional[bool] = None):
        self.service_name = (service_name or VPN_SERVICE_NAME).strip()
        self.use_sudo = VPN_USE_SUDO if use_sudo is None else bool(use_sudo)
        self._last_stop_ts = 0.0

    def _run(self, args, check: bool = False, capture: bool = True):
        if self.use_sudo:
            cmd = ["sudo", "-n"] + list(args)
        else:
            cmd = list(args)

        try:
            return subprocess.run(
                cmd,
                check=check,
                stdout=subprocess.PIPE if capture else None,
                stderr=subprocess.PIPE if capture else None,
                text=True,
            )
        except FileNotFoundError:
            # sudo missing or systemctl missing
            raise RuntimeError(f"Command not found: {cmd[0]}")

    def is_active(self) -> bool:
        r = self._run(["systemctl", "is-active", self.service_name], check=False)
        return (r.returncode == 0) and (r.stdout.strip() == "active")

    def stop(self) -> None:
        if not self.is_active():
            logger.info("VPN already stopped (%s)", self.service_name)
            return

        logger.info("Stopping VPN service: %s", self.service_name)
        r = self._run(["systemctl", "stop", self.service_name], check=False)
        if r.returncode != 0:
            logger.warning("VPN stop failed (%s): %s", self.service_name, (r.stderr or r.stdout or "").strip())

        # give routes a moment to settle
        if VPN_STOP_GRACE_SEC > 0:
            time.sleep(VPN_STOP_GRACE_SEC)

        self._last_stop_ts = time.monotonic()

    def start(self) -> None:
        if self.is_active():
            logger.info("VPN already active (%s)", self.service_name)
            return

        # IMPORTANT: pause between off -> on to avoid flaky reconnect
        now = time.monotonic()
        since_stop = now - self._last_stop_ts
        pause = 0.0
        if since_stop < 60:
            pause = max(float(VPN_SWITCH_WAIT_SEC or 0), float(VPN_RESTART_PAUSE_SEC or 0))
        if pause > 0:
            logger.info("Waiting %.1fs before starting VPN (safety pause)", pause)
            time.sleep(pause)

        logger.info("Starting VPN service: %s", self.service_name)
        r = self._run(["systemctl", "start", self.service_name], check=False)
        if r.returncode != 0:
            raise RuntimeError(f"VPN start failed ({self.service_name}): {(r.stderr or r.stdout or '').strip()}")

        if VPN_START_GRACE_SEC > 0:
            time.sleep(VPN_START_GRACE_SEC)

    def restart(self) -> None:
        logger.info("Restarting VPN service: %s", self.service_name)
        r = self._run(["systemctl", "restart", self.service_name], check=False)
        if r.returncode != 0:
            raise RuntimeError(f"VPN restart failed ({self.service_name}): {(r.stderr or r.stdout or '').strip()}")

        if VPN_RESTART_PAUSE_SEC > 0:
            time.sleep(VPN_RESTART_PAUSE_SEC)

        if VPN_START_GRACE_SEC > 0:
            time.sleep(VPN_START_GRACE_SEC)

    def verify_connectivity(
        self,
        total_timeout_sec: Optional[float] = None,
        per_url_timeout_sec: float = 8.0,
        sleep_between_rounds_sec: float = 2.0,
    ) -> bool:
        """Try a list of known URLs; returns True if any succeeds.

        Parameters are intentionally flexible for Iran/filtered networks.
        """
        # Use curl because it behaves nicely on CLI and gives clear exit code.
        total = float(VPN_VERIFY_TOTAL_TIMEOUT_SEC or 0) if total_timeout_sec is None else float(total_timeout_sec)
        total = max(0.0, total)
        start = time.monotonic()
        while (time.monotonic() - start) < total:
            for url in VPN_TEST_URLS:
                url = url.strip()
                if not url:
                    continue
                try:
                    r = subprocess.run(
                        ["curl", "-fsS", "-m", str(float(per_url_timeout_sec)), url],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                    if r.returncode == 0:
                        logger.info("VPN connectivity OK via %s", url)
                        return True
                except Exception:
                    pass
            time.sleep(max(0.0, float(sleep_between_rounds_sec)))

        logger.warning("VPN connectivity check failed (timeout)")
        return False

    def ensure(
        self,
        desired_on: bool,
        verify: bool = True,
        # The following kwargs exist because runner.py passes them in "mode 2".
        reason: Optional[str] = None,
        restart: bool = False,
        timeout_sec: Optional[float] = None,
        per_url_timeout_sec: float = 8.0,
        **_ignored,
    ) -> bool:
        """Ensure VPN is ON or OFF.

        Returns:
            True if VPN is active (and verified when verify=True), else False.

        Notes:
            - Accepts extra kwargs for backward/forward compatibility.
            - If restart=True and desired_on=True, forces a restart even if active.
        """
        if reason:
            logger.info("VPN ensure requested | desired_on=%s restart=%s reason=%s", desired_on, restart, reason)

        if desired_on:
            if restart:
                self.restart()
            elif not self.is_active():
                self.start()

            if verify:
                return self.verify_connectivity(
                    total_timeout_sec=timeout_sec,
                    per_url_timeout_sec=per_url_timeout_sec,
                )
            return self.is_active()

    def ensure_vpn(self, on: bool = True, **kwargs):
        """Backward-compatible alias used by some modules.

        Older code calls vpn.ensure_vpn(on=True/False, ...).
        We delegate to ensure(desired_on=on, ...).
        """
        return self.ensure(desired_on=bool(on), **kwargs)

        # desired_on == False
        if self.is_active():
            self.stop()
        return not self.is_active()


# Backward compatible alias
VpnManager = VPNManager
