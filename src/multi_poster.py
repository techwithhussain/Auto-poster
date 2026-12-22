"""Multi-Site Blast & Quizlet Multi-Account Auto-Rotation runner."""

from __future__ import annotations

import subprocess
import threading
import time
from contextlib import nullcontext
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

HELLOPOETRY_ACCOUNT_PROFILES = [
    ("Account 1", r"C:\ChromeDebugHelloPoetry", 9222),
    ("Account 2", r"C:\ChromeDebugHelloPoetry_2", 9242),
    ("Account 3", r"C:\ChromeDebugHelloPoetry_3", 9243),
    ("Account 4", r"C:\ChromeDebugHelloPoetry_4", 9244),
    ("Account 5", r"C:\ChromeDebugHelloPoetry_5", 9245),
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


def _run_single_target(
    p,
    site_idx: int,
    total_sites: int,
    target: SiteBlastTarget,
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
    record_result: Callable[[int, int, int, int, int], None],
    io_lock: threading.Lock | None = None,
    rotate_hellopoetry: bool = True,
    hellopoetry_per_account: int = 14,
) -> tuple[int, int]:
    """Run posting for a single SiteBlastTarget using an active Playwright instance `p`."""
    plugin = target.plugin
    tag = f"[{plugin.info.display_name}]"
    log(f"\n🚀 [{site_idx}/{total_sites}] Starting {plugin.info.display_name} ...")
    guard = io_lock if io_lock is not None else nullcontext()

    try:
        with guard:
            posted_index = logger.load_posted_index(site_key=plugin.info.key)
    except Exception as exc:
        log(f"  ✗ {tag} Could not load Sheet history: {exc}")
        return 0, 0

    pending = posted_index.pending(items)
    done_count = len(items) - len(pending)
    if target.max_posts > 0:
        pending = pending[: target.max_posts]

    if not pending:
        log(f"  ✓ {tag} Nothing pending — skipping.")
        return 0, 0

    record_result(len(items), done_count, len(pending), 0, 0)

    rotation_map = {}
    if rotate_quizlet:
        rotation_map["quizlet"] = (QUIZLET_ACCOUNT_PROFILES, quizlet_per_account, "Quizlet")
    if rotate_hellopoetry:
        rotation_map["hellopoetry"] = (HELLOPOETRY_ACCOUNT_PROFILES, hellopoetry_per_account, "Hello Poetry")

    rot_cfg = rotation_map.get(plugin.info.key)
    use_rotation = rot_cfg is not None
    rot_profiles, rot_limit, rot_name = rot_cfg if rot_cfg else ([], 0, "")
    acc_idx = 0
    acc_posts = 0
    site_posted = 0
    site_failed = 0

    def _open_site_page(idx_acc: int):
        if use_rotation:
            label, prof_dir, acc_port = rot_profiles[idx_acc]
            if idx_acc == 0:
                acc_port = base_port
            elif acc_port == base_port:
                acc_port = base_port + 10 + idx_acc
            log(f"  👤 {tag} Using {rot_name} {label} ({prof_dir})")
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
        record_result(len(items), done_count, len(pending), 0, len(pending))
        return 0, len(pending)

    if hasattr(plugin, "post_batch"):
        def on_batch_res(item, live_url: str, status: str) -> None:
            nonlocal site_posted, site_failed
            dp, df = (0, 1) if ("FAIL" in status or not live_url) else (1, 0)
            site_posted += dp
            site_failed += df
            if not dry_run and live_url:
                try:
                    with guard:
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
                    log(f"  [!] {tag} Sheet save failed: {exc}")
            record_result(len(items), done_count, len(pending), dp, df)

        plugin.post_batch(
            page=page,
            items=pending,
            dry_run=dry_run,
            delay=delay,
            stop_event=stop_event,
            log=log,
            on_result=on_batch_res,
        )
        return site_posted, site_failed

    for idx, item in enumerate(pending, start=1):
        if stop_event.is_set():
            log("⏹ Stopped by user.")
            break

        if use_rotation and acc_posts >= rot_limit:
            if acc_idx + 1 < len(rot_profiles):
                acc_idx += 1
                acc_posts = 0
                log(f"  🔄 {tag} Reached {rot_limit} posts — rotating to {rot_name} {rot_profiles[acc_idx][0]} ...")
                try:
                    page = _open_site_page(acc_idx)
                except Exception as exc:
                    log(f"  ✗ {tag} Could not switch {rot_name} account: {exc}")
                    break
            else:
                log(f"  ⚠️ {tag} All {len(rot_profiles)} {rot_name} accounts reached daily limit.")
                break

        log(f"  [{idx}/{len(pending)}] {tag} {item.title[:65]}")
        live_url = ""
        status = ""
        dp, df = 0, 0
        try:
            live_url = plugin.post_one(page, item, dry_run=dry_run, log=log)
            status = "DRY_RUN" if dry_run else "POSTED"
            site_posted += 1
            dp = 1
            acc_posts += 1
            log(f"    ✓ {tag} {status} -> {live_url}")
        except Exception as exc:
            if use_rotation and is_limit_error(exc) and acc_idx + 1 < len(rot_profiles):
                acc_idx += 1
                acc_posts = 0
                log(f"  🔄 {tag} {rot_name} limit hit ({exc}) — rotating to {rot_profiles[acc_idx][0]} ...")
                try:
                    page = _open_site_page(acc_idx)
                    live_url = plugin.post_one(page, item, dry_run=dry_run, log=log)
                    status = "DRY_RUN" if dry_run else "POSTED"
                    site_posted += 1
                    dp = 1
                    acc_posts += 1
                    log(f"    ✓ {tag} {status} -> {live_url}")
                except Exception as exc2:
                    live_url = ""
                    status = f"FAILED: {exc2}"
                    site_failed += 1
                    df = 1
                    log(f"    ✗ {tag} FAILED after rotation: {exc2}")
            else:
                live_url = ""
                status = f"FAILED: {exc}"
                site_failed += 1
                df = 1
                log(f"    ✗ {tag} FAILED: {exc}")

        if not dry_run and live_url:
            try:
                with guard:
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
                log(f"    ✓ {tag} URL saved to Sheet (IST)")
            except Exception as exc:
                log(f"    [!] {tag} Sheet save failed: {exc}")

        record_result(len(items), done_count, len(pending), dp, df)

        if idx < len(pending) and delay > 0 and not dry_run:
            for _ in range(int(delay * 2)):
                if stop_event.is_set():
                    break
                time.sleep(0.5)

    return site_posted, site_failed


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
    parallel: bool = False,
    rotate_hellopoetry: bool = True,
    hellopoetry_per_account: int = 14,
) -> tuple[int, int]:
    """Run posting across multiple selected websites (sequentially or in parallel)."""
    from playwright.sync_api import sync_playwright

    stats_lock = threading.Lock()
    io_lock = threading.Lock()
    total_posted = 0
    total_failed = 0

    def record_result(tot: int, dn: int, pend: int, dp: int, df: int) -> None:
        nonlocal total_posted, total_failed
        with stats_lock:
            total_posted += dp
            total_failed += df
            on_stats(tot, dn, pend, total_posted, total_failed)

    if parallel and len(targets) > 1:
        log(f"⚡ Parallel Mode: Launching {len(targets)} websites simultaneously ...")
        threads: list[threading.Thread] = []

        def _worker(idx: int, tgt: SiteBlastTarget) -> None:
            with sync_playwright() as p:
                _run_single_target(
                    p=p,
                    site_idx=idx,
                    total_sites=len(targets),
                    target=tgt,
                    items=items,
                    logger=logger,
                    chrome_exe=chrome_exe,
                    base_port=base_port,
                    delay=delay,
                    dry_run=dry_run,
                    rotate_quizlet=rotate_quizlet,
                    quizlet_per_account=quizlet_per_account,
                    stop_event=stop_event,
                    log=log,
                    record_result=record_result,
                    io_lock=io_lock,
                    rotate_hellopoetry=rotate_hellopoetry,
                    hellopoetry_per_account=hellopoetry_per_account,
                )

        for site_idx, target in enumerate(targets, start=1):
            if stop_event.is_set():
                break
            t = threading.Thread(target=_worker, args=(site_idx, target), daemon=True)
            threads.append(t)
            t.start()
            time.sleep(0.4)

        for t in threads:
            t.join()

        return total_posted, total_failed

    with sync_playwright() as p:
        for site_idx, target in enumerate(targets, start=1):
            if stop_event.is_set():
                break
            _run_single_target(
                p=p,
                site_idx=site_idx,
                total_sites=len(targets),
                target=target,
                items=items,
                logger=logger,
                chrome_exe=chrome_exe,
                base_port=base_port,
                delay=delay,
                dry_run=dry_run,
                rotate_quizlet=rotate_quizlet,
                quizlet_per_account=quizlet_per_account,
                stop_event=stop_event,
                log=log,
                record_result=record_result,
                io_lock=io_lock,
                rotate_hellopoetry=rotate_hellopoetry,
                hellopoetry_per_account=hellopoetry_per_account,
            )

    return total_posted, total_failed

