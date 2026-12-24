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


def _load_external_plugins(ext_dir) -> list[SitePlugin]:
    """Load/override plugins dynamically from external `src/site_plugins/*.py` (SHA-256 verified)."""
    import importlib.util
    import inspect

    from src.plugin_sync import is_valid_external_plugin, load_local_manifest

    loaded: list[SitePlugin] = []
    if not ext_dir.exists():
        return loaded
    manifest = load_local_manifest(ext_dir)
    if not manifest:
        return loaded
    for py_file in sorted(ext_dir.glob("*.py")):
        if py_file.name in ("__init__.py", "custom_recipe.py"):
            continue
        if not is_valid_external_plugin(py_file, manifest):
            try:
                py_file.unlink()
            except Exception:
                pass
            continue
        try:
            spec = importlib.util.spec_from_file_location(f"ext_plugin_{py_file.stem}", py_file)
            if not spec or not spec.loader:
                continue
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            for _name, obj in inspect.getmembers(mod, inspect.isclass):
                if obj.__module__ == mod.__name__ and hasattr(obj, "info") and hasattr(obj, "post_one"):
                    loaded.append(obj())
        except Exception:
            continue
    return loaded


def get_all_plugins() -> dict[str, SitePlugin]:
    """Return all registered site plugins keyed by `info.key`."""
    import sys
    from pathlib import Path

    from src.recorder import load_all_recipes
    from src.site_plugins.archive_org import ArchiveOrgPlugin
    from src.site_plugins.britironriders_proboards import BritIronRidersProboardsPlugin
    from src.site_plugins.custom_recipe import RecordedSitePlugin
    from src.site_plugins.downatthemac_proboards import DownAtTheMacProboardsPlugin
    from src.site_plugins.efomp_jobs import EfompJobsPlugin
    from src.site_plugins.gasoccerforum import GaSoccerForumPlugin
    from src.site_plugins.goodreads import GoodreadsPlugin
    from src.site_plugins.hellopoetry import HelloPoetryPlugin
    from src.site_plugins.icr_partnership import IcrPartnershipPlugin
    from src.site_plugins.ijsra import IjsraPlugin
    from src.site_plugins.instagram import InstagramPlugin
    from src.site_plugins.masseffectfanfic_proboards import MassEffectFanficProboardsPlugin
    from src.site_plugins.monovell_proboards import MonovellProboardsPlugin
    from src.site_plugins.odoo_getting_started import OdooGettingStartedPlugin
    from src.site_plugins.on3_boards import On3BoardsPlugin
    from src.site_plugins.pinterest import PinterestPlugin
    from src.site_plugins.quizlet import QuizletPlugin
    from src.site_plugins.scribd import ScribdPlugin
    from src.site_plugins.shears_foundation import ShearsFoundationPlugin
    from src.site_plugins.stardewvalley import StardewValleyForumPlugin
    from src.site_plugins.ultimate_guitar import UltimateGuitarPlugin

    plugins_by_key: dict[str, SitePlugin] = {
        p.info.key: p
        for p in (
            OdooGettingStartedPlugin(),
            QuizletPlugin(),
            GaSoccerForumPlugin(),
            MonovellProboardsPlugin(),
            GoodreadsPlugin(),
            ScribdPlugin(),
            StardewValleyForumPlugin(),
            UltimateGuitarPlugin(),
            On3BoardsPlugin(),
            DownAtTheMacProboardsPlugin(),
            InstagramPlugin(),
            BritIronRidersProboardsPlugin(),
            ShearsFoundationPlugin(),
            ArchiveOrgPlugin(),
            EfompJobsPlugin(),
            PinterestPlugin(),
            HelloPoetryPlugin(),
            IjsraPlugin(),
            IcrPartnershipPlugin(),
            MassEffectFanficProboardsPlugin(),
        )
    }

    app_root = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent.parent.parent
    if getattr(sys, "frozen", False):
        ext_dir = app_root / "src" / "site_plugins"
        for ext_p in _load_external_plugins(ext_dir):
            plugins_by_key[ext_p.info.key] = ext_p
        from src.plugin_sync import load_local_manifest

        manifest = load_local_manifest(ext_dir)
        for rem_key in manifest.get("removed_keys", []):
            plugins_by_key.pop(str(rem_key), None)

    custom_dir = app_root / "custom_sites"
    for recipe in load_all_recipes(custom_dir):
        rec_p = RecordedSitePlugin(recipe)
        plugins_by_key[rec_p.info.key] = rec_p

    return plugins_by_key

