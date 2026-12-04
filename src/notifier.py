"""Lightweight Windows sound notification helpers."""

from __future__ import annotations


def play_done_sound() -> None:
    """Play a pleasant completion chime on Windows (no-op if unavailable)."""
    try:
        import winsound

        winsound.Beep(880, 140)
        winsound.Beep(1175, 220)
    except Exception:
        pass


def play_alert_sound() -> None:
    """Play an attention alert tone on Windows when manual action (e.g. CAPTCHA) is needed."""
    try:
        import winsound

        winsound.Beep(660, 180)
        winsound.Beep(520, 240)
        winsound.Beep(660, 180)
    except Exception:
        pass

