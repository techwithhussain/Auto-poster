"""Modular site plugin registry for AutoPoster Pro.

To add a new website in the future:
  1. Create a new file in `src/site_plugins/<site_name>.py` implementing `SitePlugin`.
  2. Import and register it in `PLUGINS` below.
The Desktop App will automatically list it in the website dropdown.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Protocol

from src.config import PostItem


@dataclass(frozen=True)
class SiteInfo:
    """Metadata describing a supported posting website."""

    key: str
    display_name: str
    login_url: str
    chrome_profile_dir: str
    default_delay: float = 15.0
    notes: str = ""


class SitePlugin(Protocol):
    """Interface every website plugin must implement."""

    info: SiteInfo

    def ensure_logged_in(self, page, log: Callable[[str], None]) -> None:
        """Verify or perform login in the active browser page."""
        ...

    def post_one(
        self,
        page,
        item: PostItem,
        dry_run: bool,
        log: Callable[[str], None],
    ) -> str:
        """Post a single item and return the live URL (or DRY_RUN://...)."""
        ...


def get_all_plugins() -> dict[str, SitePlugin]:
    """Return all registered site plugins keyed by `info.key`."""
    from src.site_plugins.gasoccerforum import GaSoccerForumPlugin
    from src.site_plugins.odoo_getting_started import OdooGettingStartedPlugin
    from src.site_plugins.quizlet import QuizletPlugin
    from src.site_plugins.stardewvalley import StardewValleyForumPlugin

    plugins: list[SitePlugin] = [
        OdooGettingStartedPlugin(),
        QuizletPlugin(),
        GaSoccerForumPlugin(),
        StardewValleyForumPlugin(),
    ]
    return {p.info.key: p for p in plugins}

