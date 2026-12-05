"""Lightweight Windows sound notification helpers."""

from __future__ import annotations

import threading
import time

_SOUND_LOCK = threading.Lock()
_LAST_ALERT_TS = 0.0
_LAST_ERROR_TS = 0.0
_COOLDOWN_SEC = 1.5


def _run_async(fn) -> None:
    threading.Thread(target=fn, daemon=True).start()


def play_done_sound() -> None:
    """Play a pleasant completion chime on Windows (no-op if unavailable)."""

    def _play() -> None:
        try:
            import winsound

            winsound.MessageBeep(winsound.MB_OK)
            winsound.Beep(880, 140)
            winsound.Beep(1175, 220)
        except Exception:
            pass

    _run_async(_play)


def play_alert_sound() -> None:
    """Play a loud attention alert on Windows when manual action (e.g. CAPTCHA / Press & Hold) is needed."""
    global _LAST_ALERT_TS
    now = time.monotonic()
    with _SOUND_LOCK:
        if now - _LAST_ALERT_TS < _COOLDOWN_SEC:
            return
        _LAST_ALERT_TS = now

    def _play() -> None:
        try:
            import winsound

            winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
            winsound.Beep(980, 180)
            winsound.Beep(780, 180)
            winsound.Beep(980, 220)
        except Exception:
            pass

    _run_async(_play)


def play_error_sound() -> None:
    """Play a distinct error alert tone on Windows when a post or step fails."""
    global _LAST_ERROR_TS
    now = time.monotonic()
    with _SOUND_LOCK:
        if now - _LAST_ERROR_TS < _COOLDOWN_SEC:
            return
        _LAST_ERROR_TS = now

    def _play() -> None:
        try:
            import winsound

            winsound.MessageBeep(winsound.MB_ICONHAND)
            winsound.Beep(440, 200)
            winsound.Beep(330, 280)
        except Exception:
            pass

    _run_async(_play)
