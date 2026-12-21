"""Multi-Site Blast & Quizlet Multi-Account Auto-Rotation runner."""

from __future__ import annotations

import subprocess
import time
from dataclasses import dataclass
from typing import Callable

from src.config import PostResult, posted_key
from src.site_plugins import SitePlugin

QUIZLET_ACCOUNT_PROFILES = [
    ("Account 1", r"C:\ChromeDebug", 9222),
    ("Account 2", r"C:\ChromeDebugQuizlet_2", 9232),
    ("Account 3", r"C:\ChromeDebugQuizlet_3", 9233),
    ("Account 4", r"C:\ChromeDebugQuizlet_4", 9234),
    ("Account 5", r"C:\ChromeDebugQuizlet_5", 9235),
]


@dataclass
class SiteBlastTarget:
    """Configuration for one website in a Multi-Site Blast run."""

    plugin: SitePlugin
    max_posts: int = 0  # 0 = all pending


def launch_profile_chrome(chrome_exe: str, profile_dir: str, port: int, start_url: str) -> None:
    """Launch Chrome with a specific user-data-dir and remote debugging port."""
    subprocess.Popen(
        [
            chrome_exe,
            f"--remote-debugging-port={port}",
            f"--user-data-dir={profile_dir}",
            start_url,
        ]
    )


def connect_or_launch_profile(
    playwright,
    chrome_exe: str | None,
    profile_dir: str,
    port: int,
    start_url: str,
    log: Callable[[str], None],
):
    """Connect to Chrome on `port` or launch it with `profile_dir`."""
    try:
        browser = playwright.chromium.connect_over_cdp(f"http://127.0.0.1:{port}", timeout=2500)
        context = browser.contexts[0] if browser.contexts else browser.new_context()
        return browser, context.new_page()
    except Exception:
        if not chrome_exe:
            raise RuntimeError("Chrome not found at standard Program Files paths.")
        log(f"  🌐 Launching Chrome ({profile_dir}) on port {port} ...")
        launch_profile_chrome(chrome_exe, profile_dir, port, start_url)
        time.sleep(3.5)
        browser = playwright.chromium.connect_over_cdp(f"http://127.0.0.1:{port}", timeout=8000)
        context = browser.contexts[0] if browser.contexts else browser.new_context()
        return browser, context.new_page()


def is_limit_error(exc: Exception) -> bool:
    """Return True if an exception looks like a daily posting / rate limit."""
    msg = str(exc).lower()
    return any(tok in msg for tok in ("limit", "maximum", "too many", "upgrade", "quota", "plus", "reached"))


def run_multi_site_blast(
    targets: list[SiteBlastTarget],
    items,
    logger,
    chrome_exe: str | None,
    base_port: int,
    delay: float,
    dry_run: bool,
    rotate_quizlet: bool,
    quizlet_per_account: int,
    stop_event,
    log: Callable[[str], None],
    on_stats: Callable[[int, int, int, int, int], None],
) -> tuple[int, int]:
    """Run posting sequentially across multiple selected websites."""
    from playwright.sync_api import sync_playwright

    total_posted = 0
    total_failed = 0

    with sync_playwright() as p:
        for site_idx, target in enumerate(targets, start=1):
            if stop_event.is_set():
                break

            plugin = target.plugin
            log(f"\n🚀 [{site_idx}/{len(targets)}] Starting {plugin.info.display_name} ...")

            try:
                posted_index = logger.load_posted_index(site_key=plugin.info.key)
            except Exception as exc:
                log(f"  ✗ Could not load Sheet history for {plugin.info.key}: {exc}")
                continue

            pending = posted_index.pending(items)
            done_count = len(items) - len(pending)
            if target.max_posts > 0:
                pending = pending[: target.max_posts]

            if not pending:
                log(f"  ✓ Nothing pending for {plugin.info.display_name} — skipping.")
                continue

            on_stats(len(items), done_count, len(pending), total_posted, total_failed)

            use_quizlet_rotation = plugin.info.key == "quizlet" and rotate_quizlet
            acc_idx = 0
            acc_posts = 0

            def _open_site_page(idx_acc: int):
                if use_quizlet_rotation:
                    label, prof_dir, acc_port = QUIZLET_ACCOUNT_PROFILES[idx_acc]
                    if idx_acc == 0:
                        acc_port = base_port
                    elif acc_port == base_port:
                        acc_port = base_port + 10 + idx_acc
                    log(f"  👤 Using Quizlet {label} ({prof_dir})")
                    _, pg = connect_or_launch_profile(
                        p, chrome_exe, prof_dir, acc_port, plugin.info.login_url, log
                    )
                else:
                    site_port = base_port + 20 + site_idx
                    _, pg = connect_or_launch_profile(
                        p, chrome_exe, plugin.info.chrome_profile_dir, site_port, plugin.info.login_url, log
                    )
                plugin.ensure_logged_in(pg, log)
                return pg

            try:
                page = _open_site_page(acc_idx)
            except Exception as exc:
                log(f"  ✗ Skipping {plugin.info.display_name}: {exc}")
                total_failed += len(pending)
                on_stats(len(items), done_count, len(pending), total_posted, total_failed)
                continue

            if hasattr(plugin, "post_batch"):
                def on_batch_res(item, live_url: str, status: str) -> None:
                    nonlocal total_posted, total_failed
                    if "FAIL" in status or not live_url:
                        total_failed += 1
                    else:
                        total_posted += 1
                    if not dry_run and live_url:
                        try:
                            logger.append_result(
                                PostResult(
                                    site_key=plugin.info.key,
                                    tab_id=posted_key(item),
                                    tab_name=item.tab_name,
                                    title=item.title,
                                    live_url=live_url,
                                    status=status,
                                )
                            )
                        except Exception as exc:
                            log(f"  [!] Sheet save failed: {exc}")
                    on_stats(len(items), done_count, len(pending), total_posted, total_failed)

                plugin.post_batch(
                    page=page,
                    items=pending,
                    dry_run=dry_run,
                    delay=delay,
                    stop_event=stop_event,
                    log=log,
                    on_result=on_batch_res,
                )
                continue

            for idx, item in enumerate(pending, start=1):
                if stop_event.is_set():
                    log("⏹ Stopped by user.")
                    break

                if use_quizlet_rotation and acc_posts >= quizlet_per_account:
                    if acc_idx + 1 < len(QUIZLET_ACCOUNT_PROFILES):
                        acc_idx += 1
                        acc_posts = 0
                        log(f"  🔄 Reached {quizlet_per_account} posts — rotating to Quizlet {QUIZLET_ACCOUNT_PROFILES[acc_idx][0]} ...")
                        try:
                            page = _open_site_page(acc_idx)
                        except Exception as exc:
                            log(f"  ✗ Could not switch Quizlet account: {exc}")
                            break
                    else:
                        log(f"  ⚠️ All {len(QUIZLET_ACCOUNT_PROFILES)} Quizlet accounts reached daily limit — moving to next site.")
                        break

                log(f"  [{idx}/{len(pending)}] {item.title[:65]}")
                try:
                    live_url = plugin.post_one(page, item, dry_run=dry_run, log=log)
                    status = "DRY_RUN" if dry_run else "POSTED"
                    total_posted += 1
                    acc_posts += 1
                    log(f"    ✓ {status} -> {live_url}")
                except Exception as exc:
                    if use_quizlet_rotation and is_limit_error(exc) and acc_idx + 1 < len(QUIZLET_ACCOUNT_PROFILES):
                        acc_idx += 1
                        acc_posts = 0
                        log(f"  🔄 Quizlet limit hit ({exc}) — rotating to {QUIZLET_ACCOUNT_PROFILES[acc_idx][0]} ...")
                        try:
                            page = _open_site_page(acc_idx)
                            live_url = plugin.post_one(page, item, dry_run=dry_run, log=log)
                            status = "DRY_RUN" if dry_run else "POSTED"
                            total_posted += 1
                            acc_posts += 1
                            log(f"    ✓ {status} -> {live_url}")
                        except Exception as exc2:
                            live_url = ""
                            status = f"FAILED: {exc2}"
                            total_failed += 1
                            log(f"    ✗ FAILED after rotation: {exc2}")
                    else:
                        live_url = ""
                        status = f"FAILED: {exc}"
                        total_failed += 1
                        log(f"    ✗ FAILED: {exc}")

                if not dry_run and live_url:
                    try:
                        logger.append_result(
                            PostResult(
                                site_key=plugin.info.key,
                                tab_id=posted_key(item),
                                tab_name=item.tab_name,
                                title=item.title,
                                live_url=live_url,
                                status=status,
                            )
                        )
                        log("    ✓ URL saved to Sheet (IST)")
                    except Exception as exc:
                        log(f"    [!] Sheet save failed: {exc}")

                on_stats(len(items), done_count, len(pending), total_posted, total_failed)

                if idx < len(pending) and delay > 0 and not dry_run:
                    for _ in range(int(delay * 2)):
                        if stop_event.is_set():
                            break
                        time.sleep(0.5)

    return total_posted, total_failed

