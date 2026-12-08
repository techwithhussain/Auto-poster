"""AutoPoster Pro — Professional Desktop Application."""

from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path
from tkinter import filedialog

import customtkinter as ctk
from dotenv import load_dotenv, set_key

if getattr(sys, "frozen", False):
    ROOT = Path(sys.executable).resolve().parent
    if str(ROOT) not in sys.path:
        sys.path.append(str(ROOT))
else:
    ROOT = Path(__file__).resolve().parent
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))

from src.ai_form_finder import (
    build_steps_from_detection,
    click_create_post_link_if_needed,
    detect_form_with_gemini,
    detect_page_captcha,
    extract_form_candidates,
    heuristic_detect_form,
)
from src.config import PostItem, PostResult, extract_google_doc_id, extract_google_sheet_info, filter_items_by_range
from src.content_sources import load_posts_from_local_folder
from src.google_docs_reader import load_posts_from_google_doc
from src.google_sheets_writer import SheetLogger
from src.indexer import boost_custom_urls, run_sheet_index_boost
from src.license_manager import (
    clear_saved_license_key,
    get_license_api_url,
    get_license_sheet_id,
    get_machine_id,
    is_all_sites_allowed,
    is_site_allowed,
    load_cached_license_info,
    load_saved_license_key,
    parse_allowed_sites,
    save_license_key,
    verify_license_online,
)
from src.link_checker import verify_sheet_links
from src.multi_poster import (
    QUIZLET_ACCOUNT_PROFILES,
    SiteBlastTarget,
    launch_profile_chrome,
    run_multi_site_blast,
)
from src.notifier import play_alert_sound, play_done_sound, play_error_sound
from src.recorder import RECORDER_INIT_JS, RecordedStep, SiteRecipe, save_recipe, slugify_site_key
from src.reverse_form_finder import find_form_urls_from_post
from src.security import update_env_doc_and_sheet, verify_service_account
from src.site_finder import (
    TIME_FILTERS,
    search_google_serper,
)
from src.site_plugins import get_all_plugins
from src.updater import apply_installer_update, apply_update_from_zip, check_for_updates, get_local_version, restart_app

ENV_PATH = ROOT / ".env"
SA_PATH = ROOT / "service_account.json"
LICENSE_FILE = ROOT / ".license.json"
CUSTOM_SITES_DIR = ROOT / "custom_sites"
LOGO_PNG = ROOT / "assets" / "logo.png"
LOGO_ICO = ROOT / "assets" / "logo.ico"
CHROME_PATHS = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
]


def find_chrome_exe() -> str | None:
    for path in CHROME_PATHS:
        if Path(path).exists():
            return path
    return None


class AutoPosterApp(ctk.CTk):
    """Main Desktop GUI for AutoPoster Pro."""

    def __init__(self) -> None:
        super().__init__()
        load_dotenv(ENV_PATH)
        self.app_version = f"v{get_local_version(ROOT)}"

        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")

        self.title(f"AutoPoster Pro {self.app_version} — Multi-Site Content Automation")
        self.geometry("980x760")
        self.minsize(880, 680)
        if LOGO_ICO.exists():
            try:
                self.iconbitmap(str(LOGO_ICO))
            except Exception:
                pass

        self.plugins = get_all_plugins()
        self.plugin_names = {p.info.display_name: key for key, p in self.plugins.items()}

        self.log_queue: queue.Queue[tuple[str, object]] = queue.Queue()
        self.stop_event = threading.Event()
        self.worker_thread: threading.Thread | None = None
        self.license_verified = False
        self.allowed_sites: tuple[str, ...] = ("ALL",)

        self._build_ui()
        self._check_security_status()
        self.after(120, self._poll_queue)
        self.after(200, self._enforce_license_on_startup)
        self.after(30000, self._periodic_license_check)

    def _build_ui(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)

        # ── 1. Header ──
        header = ctk.CTkFrame(self, corner_radius=10)
        header.grid(row=0, column=0, padx=16, pady=(14, 8), sticky="ew")
        header.grid_columnconfigure(1, weight=1)

        self.logo_img = None
        if LOGO_PNG.exists():
            try:
                from PIL import Image

                pil_img = Image.open(LOGO_PNG)
                self.logo_img = ctk.CTkImage(light_image=pil_img, dark_image=pil_img, size=(34, 34))
            except Exception:
                self.logo_img = None

        title_lbl = ctk.CTkLabel(
            header,
            text=f"  AutoPoster Pro  {self.app_version}" if self.logo_img else f"AutoPoster Pro  {self.app_version}",
            image=self.logo_img,
            compound="left",
            font=ctk.CTkFont(size=20, weight="bold"),
        )
        title_lbl.grid(row=0, column=0, padx=16, pady=10, sticky="w")

        self.sec_badge = ctk.CTkLabel(
            header,
            text="Checking security...",
            font=ctk.CTkFont(size=12),
            text_color="#94a3b8",
        )
        self.sec_badge.grid(row=0, column=1, padx=10, pady=12, sticky="e")

        self.update_btn = ctk.CTkButton(
            header,
            text="Check Update",
            width=105,
            height=28,
            fg_color="#334155",
            command=self._check_update_clicked,
        )
        self.update_btn.grid(row=0, column=2, padx=(4, 6), pady=12, sticky="e")

        self.theme_switch = ctk.CTkSegmentedButton(
            header,
            values=["Dark", "Light"],
            command=lambda val: ctk.set_appearance_mode(val.lower()),
            width=110,
        )
        self.theme_switch.set("Dark")
        self.theme_switch.grid(row=0, column=3, padx=(4, 14), pady=12, sticky="e")

        # ── 2. Configuration Card ──
        cfg = ctk.CTkFrame(self, corner_radius=10)
        cfg.grid(row=1, column=0, padx=16, pady=6, sticky="ew")
        cfg.grid_columnconfigure(1, weight=1)

        # Website Dropdown
        ctk.CTkLabel(cfg, text="Target Website:", font=ctk.CTkFont(weight="bold")).grid(
            row=0, column=0, padx=(16, 10), pady=(14, 6), sticky="w"
        )
        display_names = list(self.plugin_names.keys())
        self.site_var = ctk.StringVar(value=display_names[0] if display_names else "")
        site_row = ctk.CTkFrame(cfg, fg_color="transparent")
        site_row.grid(row=0, column=1, padx=6, pady=(14, 6), sticky="w")

        self.site_menu = ctk.CTkOptionMenu(
            site_row,
            values=display_names,
            variable=self.site_var,
            command=self._on_site_changed,
            width=250,
        )
        self.site_menu.pack(side="left", padx=(0, 6))

        self.del_custom_btn = ctk.CTkButton(
            site_row,
            text="Delete Custom",
            width=98,
            fg_color="#475569",
            hover_color="#991b1b",
            command=self._delete_custom_site,
        )
        self.del_custom_btn.pack(side="left", padx=(0, 6))

        self.find_sites_btn = ctk.CTkButton(
            site_row,
            text="Find Sites (1h)",
            width=105,
            fg_color="#0284c7",
            hover_color="#0369a1",
            command=self._open_find_sites_dialog,
        )
        self.find_sites_btn.pack(side="left", padx=(0, 6))

        self.find_form_btn = ctk.CTkButton(
            site_row,
            text="Find Form",
            width=90,
            fg_color="#0e7490",
            hover_color="#155e75",
            command=self._open_reverse_form_dialog,
        )
        self.find_form_btn.pack(side="left")

        self.teach_btn = ctk.CTkButton(
            cfg,
            text="+ Teach Website",
            width=125,
            fg_color="#7c3aed",
            hover_color="#6d28d9",
            command=self._open_teach_dialog,
        )
        self.teach_btn.grid(row=0, column=2, padx=(6, 16), pady=(14, 6))

        # Content Source Selector (Google Doc stays default & untouched)
        ctk.CTkLabel(cfg, text="Content Source:", font=ctk.CTkFont(weight="bold")).grid(
            row=1, column=0, padx=(16, 10), pady=6, sticky="w"
        )
        src_row = ctk.CTkFrame(cfg, fg_color="transparent")
        src_row.grid(row=1, column=1, columnspan=2, padx=6, pady=6, sticky="ew")

        self.source_mode_var = ctk.StringVar(value="Google Doc")
        self.source_seg = ctk.CTkSegmentedButton(
            src_row,
            values=["Google Doc", "Local Folder"],
            variable=self.source_mode_var,
            command=self._on_source_changed,
        )
        self.source_seg.pack(side="left", padx=(0, 10))

        self.source_action_btn = ctk.CTkButton(
            src_row,
            text="Browse Folder",
            width=125,
            fg_color="#0e7490",
            hover_color="#155e75",
            command=self._on_source_action,
        )
        self.local_folder_var = ctk.StringVar(value=os.getenv("LOCAL_FOLDER_PATH", ""))

        # Google Doc URL / ID (or Local Folder / 1-Template summary)
        self.doc_lbl = ctk.CTkLabel(cfg, text="Google Doc URL / ID:", font=ctk.CTkFont(weight="bold"))
        self.doc_lbl.grid(row=2, column=0, padx=(16, 10), pady=6, sticky="w")
        self.doc_var = ctk.StringVar(value=os.getenv("GOOGLE_DOC_ID", ""))
        self.doc_entry = ctk.CTkEntry(
            cfg,
            textvariable=self.doc_var,
            placeholder_text="Paste full Google Doc URL or ID",
        )
        self.doc_entry.grid(row=2, column=1, padx=6, pady=6, sticky="ew")

        ctk.CTkButton(cfg, text="Test Access", width=115, command=self._test_access).grid(
            row=2, column=2, padx=(6, 16), pady=6
        )

        # Google Sheet URL / ID
        ctk.CTkLabel(cfg, text="Google Sheet URL / ID:", font=ctk.CTkFont(weight="bold")).grid(
            row=3, column=0, padx=(16, 10), pady=6, sticky="w"
        )
        self.sheet_var = ctk.StringVar(value=os.getenv("GOOGLE_SHEET_ID", ""))
        self.sheet_entry = ctk.CTkEntry(
            cfg,
            textvariable=self.sheet_var,
            placeholder_text="Paste full Google Sheet URL or ID",
        )
        self.sheet_entry.grid(row=3, column=1, padx=6, pady=6, sticky="ew")

        ctk.CTkButton(cfg, text="Open Sheet", width=115, fg_color="#334155", command=self._open_sheet).grid(
            row=3, column=2, padx=(6, 16), pady=6
        )

        # Options Row
        opts = ctk.CTkFrame(cfg, fg_color="transparent")
        opts.grid(row=4, column=0, columnspan=3, padx=16, pady=(6, 14), sticky="ew")

        ctk.CTkLabel(opts, text="Delay (sec):").pack(side="left", padx=(0, 6))
        default_plugin = self._current_plugin()
        self.delay_var = ctk.StringVar(value=str(int(default_plugin.info.default_delay)))
        ctk.CTkEntry(opts, textvariable=self.delay_var, width=52).pack(side="left", padx=(0, 12))

        ctk.CTkLabel(opts, text="From Tab:").pack(side="left", padx=(0, 4))
        self.from_tab_var = ctk.StringVar(value="0")
        ctk.CTkEntry(opts, textvariable=self.from_tab_var, width=48).pack(side="left", padx=(0, 8))

        ctk.CTkLabel(opts, text="To:").pack(side="left", padx=(0, 4))
        self.to_tab_var = ctk.StringVar(value="0")
        ctk.CTkEntry(opts, textvariable=self.to_tab_var, width=48).pack(side="left", padx=(0, 4))
        ctk.CTkLabel(opts, text="(0=All)", text_color="#94a3b8", font=ctk.CTkFont(size=11)).pack(
            side="left", padx=(0, 12)
        )

        ctk.CTkLabel(opts, text="Port:").pack(side="left", padx=(0, 4))
        self.port_var = ctk.StringVar(value="9222")
        ctk.CTkEntry(opts, textvariable=self.port_var, width=55).pack(side="left", padx=(0, 12))

        self.auto_retry_var = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(opts, text="Auto-Retry", variable=self.auto_retry_var).pack(side="left", padx=(0, 10))

        self.verify_after_var = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(opts, text="Verify After", variable=self.verify_after_var).pack(side="left", padx=(0, 10))

        self.sound_var = ctk.BooleanVar(value=True)
        ctk.CTkCheckBox(opts, text="Sound", variable=self.sound_var).pack(side="left", padx=(0, 10))

        self.dry_run_var = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(opts, text="Dry-Run", variable=self.dry_run_var).pack(side="left", padx=(0, 8))

        ctk.CTkButton(opts, text="Save", width=85, fg_color="#0f766e", command=self._save_settings).pack(
            side="right"
        )

        # ── 3. Actions & Progress Card ──
        ctrl = ctk.CTkFrame(self, corner_radius=10)
        ctrl.grid(row=2, column=0, padx=16, pady=6, sticky="ew")
        ctrl.grid_columnconfigure(6, weight=1)

        self.chrome_btn = ctk.CTkButton(
            ctrl,
            text="1. Launch Chrome",
            fg_color="#1d4ed8",
            hover_color="#1e40af",
            width=145,
            height=38,
            command=self._launch_chrome,
        )
        self.chrome_btn.grid(row=0, column=0, padx=(16, 6), pady=12)

        self.start_btn = ctk.CTkButton(
            ctrl,
            text="2. Start Posting",
            fg_color="#15803d",
            hover_color="#166534",
            width=145,
            height=38,
            command=self._start_posting,
        )
        self.start_btn.grid(row=0, column=1, padx=6, pady=12)

        self.stop_btn = ctk.CTkButton(
            ctrl,
            text="Stop",
            fg_color="#b91c1c",
            hover_color="#991b1b",
            width=90,
            height=38,
            state="disabled",
            command=self._stop_posting,
        )
        self.stop_btn.grid(row=0, column=2, padx=6, pady=12)

        self.verify_btn = ctk.CTkButton(
            ctrl,
            text="Verify Links",
            fg_color="#0e7490",
            hover_color="#155e75",
            width=105,
            height=38,
            command=self._verify_links_clicked,
        )
        self.verify_btn.grid(row=0, column=3, padx=6, pady=12)

        self.multi_btn = ctk.CTkButton(
            ctrl,
            text="Multi-Site Blast",
            fg_color="#7c3aed",
            hover_color="#6d28d9",
            width=125,
            height=38,
            command=self._open_multi_blast_dialog,
        )
        self.multi_btn.grid(row=0, column=4, padx=6, pady=12)

        self.index_btn = ctk.CTkButton(
            ctrl,
            text="Index Boost (Soon)",
            fg_color="#475569",
            width=135,
            height=38,
            state="disabled",
        )
        self.index_btn.grid(row=0, column=5, padx=6, pady=12)

        self.stats_lbl = ctk.CTkLabel(
            ctrl,
            text="Total: -  |  Done: -  |  Pending: -  |  Posted: 0  |  Failed: 0",
            font=ctk.CTkFont(size=13, weight="bold"),
        )
        self.stats_lbl.grid(row=0, column=6, padx=(10, 16), pady=12, sticky="e")

        self.progress_bar = ctk.CTkProgressBar(ctrl, height=12)
        self.progress_bar.set(0)
        self.progress_bar.grid(row=1, column=0, columnspan=7, padx=16, pady=(0, 12), sticky="ew")

        # ── 4. Live Log Console ──
        log_frame = ctk.CTkFrame(self, corner_radius=10)
        log_frame.grid(row=3, column=0, padx=16, pady=(6, 14), sticky="nsew")
        log_frame.grid_columnconfigure(0, weight=1)
        log_frame.grid_rowconfigure(1, weight=1)

        ctk.CTkLabel(
            log_frame,
            text="Live Activity Log",
            font=ctk.CTkFont(size=13, weight="bold"),
        ).grid(row=0, column=0, padx=14, pady=(10, 4), sticky="w")

        ctk.CTkButton(
            log_frame,
            text="Clear Log",
            width=80,
            height=24,
            fg_color="#334155",
            command=self._clear_log,
        ).grid(row=0, column=1, padx=14, pady=(10, 4), sticky="e")

        self.log_box = ctk.CTkTextbox(
            log_frame,
            font=ctk.CTkFont(family="Consolas", size=12),
            wrap="word",
            state="disabled",
        )
        self.log_box.grid(row=1, column=0, columnspan=2, padx=14, pady=(4, 14), sticky="nsew")

    # ── Helpers ──
    def _current_plugin(self):
        key = self.plugin_names[self.site_var.get()]
        return self.plugins[key]

    def _on_site_changed(self, _value: str) -> None:
        plugin = self._current_plugin()
        self.delay_var.set(str(int(plugin.info.default_delay)))
        self._append_log(f"Selected site: {plugin.info.display_name} ({plugin.info.notes})")

    def _check_security_status(self) -> None:
        ok, msg = verify_service_account(SA_PATH)
        if ok:
            self.sec_badge.configure(text=f"🔒 {msg}", text_color="#4ade80")
        else:
            self.sec_badge.configure(text=f"⚠️ {msg}", text_color="#f87171")

    def _append_log(self, text: str) -> None:
        self.log_box.configure(state="normal")
        self.log_box.insert("end", text + "\n")
        self.log_box.see("end")
        self.log_box.configure(state="disabled")
        self._maybe_play_log_sound(text)

    def _maybe_play_log_sound(self, text: str) -> None:
        if not hasattr(self, "sound_var") or not self.sound_var.get():
            return
        low = text.lower()
        stripped = text.strip()
        if any(
            tok in low
            for tok in (
                "bot challenge",
                "press & hold",
                "captcha",
                "not logged in",
                "rotating to",
                "reached daily limit",
            )
        ):
            play_alert_sound()
        elif stripped.startswith(("✗", "🔒")) or "failed:" in low or "failed (" in low:
            play_error_sound()

    def _clear_log(self) -> None:
        self.log_box.configure(state="normal")
        self.log_box.delete("1.0", "end")
        self.log_box.configure(state="disabled")

    def _emit(self, kind: str, payload: object) -> None:
        self.log_queue.put((kind, payload))

    def _poll_queue(self) -> None:
        try:
            while True:
                kind, payload = self.log_queue.get_nowait()
                if kind == "log":
                    self._append_log(str(payload))
                elif kind == "stats":
                    total, done, pending, posted, failed = payload  # type: ignore[misc]
                    self.stats_lbl.configure(
                        text=f"Total: {total}  |  Done: {done}  |  Pending: {pending}  |  Posted: {posted}  |  Failed: {failed}"
                    )
                    if pending > 0:
                        self.progress_bar.set(min(1.0, (posted + failed) / pending))
                elif kind == "done":
                    self._set_running_ui(False)
                    self._append_log(str(payload))
                elif kind == "startup_lic":
                    res = payload
                    saved_key = load_saved_license_key(LICENSE_FILE)
                    if res.valid:  # type: ignore[attr-defined]
                        self.license_verified = True
                        self.allowed_sites = parse_allowed_sites(getattr(res, "allowed_sites", ("ALL",)))
                        if saved_key:
                            save_license_key(LICENSE_FILE, saved_key, res.user_name, self.allowed_sites)  # type: ignore[attr-defined]
                        self._apply_allowed_sites_ui(res.user_name)  # type: ignore[attr-defined]
                        self._append_log(f"✓ License verified: {res.message}")  # type: ignore[attr-defined]
                    else:
                        if "unreachable" in res.message.lower() and self.license_verified:  # type: ignore[attr-defined]
                            self._append_log("⚠️ Offline mode — using cached license.")
                        else:
                            self.license_verified = False
                            clear_saved_license_key(LICENSE_FILE)
                            self._show_license_dialog(initial_error=res.message)  # type: ignore[attr-defined]
        except queue.Empty:
            pass
        self.after(120, self._poll_queue)

    def _set_running_ui(self, running: bool) -> None:
        state = "disabled" if running else "normal"
        self.start_btn.configure(state=state)
        self.site_menu.configure(state=state)
        self.verify_btn.configure(state=state)
        self.multi_btn.configure(state=state)
        self.stop_btn.configure(state="normal" if running else "disabled")

    # ── License & Updater ──
    def _apply_allowed_sites_ui(self, user_name: str = "") -> None:
        all_ok = is_all_sites_allowed(self.allowed_sites)
        if user_name:
            plan_tag = "" if all_ok else f" ({', '.join(self.allowed_sites)})"
            self.sec_badge.configure(text=f"🔑 Licensed: {user_name}{plan_tag}", text_color="#4ade80")

        allowed_names = [
            p.info.display_name
            for p in self.plugins.values()
            if is_site_allowed(self.allowed_sites, p.info.key)
        ]
        if allowed_names:
            self.site_menu.configure(values=allowed_names)
            if self.site_var.get() not in allowed_names:
                self.site_var.set(allowed_names[0])
                self._on_site_changed(allowed_names[0])

        custom_state = "normal" if all_ok else "disabled"
        self.del_custom_btn.configure(state=custom_state)
        self.find_sites_btn.configure(state=custom_state)
        self.find_form_btn.configure(state=custom_state)
        self.teach_btn.configure(state=custom_state)

    def _enforce_license_on_startup(self) -> None:
        sheet_id = get_license_sheet_id()
        api_url = get_license_api_url()
        if not sheet_id and not api_url:
            self.license_verified = True
            self.allowed_sites = ("ALL",)
            self._append_log("🔑 License Mode: Dev Mode (Set LICENSE_SHEET_ID or LICENSE_API_URL in .env)")
            return

        saved_key = load_saved_license_key(LICENSE_FILE)
        if not saved_key:
            self._show_license_dialog(initial_error="")
            return

        cached = load_cached_license_info(LICENSE_FILE)
        if cached.get("user_name") and cached.get("machine_id") == get_machine_id():
            self.license_verified = True
            self.allowed_sites = parse_allowed_sites(cached.get("allowed_sites"))  # type: ignore[arg-type]
            self._apply_allowed_sites_ui(str(cached["user_name"]))
        else:
            self.sec_badge.configure(text="🔑 Verifying license...", text_color="#94a3b8")

        def _startup_worker() -> None:
            try:
                res = verify_license_online(saved_key, SA_PATH, sheet_id=sheet_id, api_url=api_url)
            except Exception as exc:
                from src.license_manager import LicenseCheckResult
                res = LicenseCheckResult(valid=False, message=f"Verification error: {exc}")
            self._emit("startup_lic", res)

        threading.Thread(target=_startup_worker, daemon=True).start()

    def _periodic_license_check(self) -> None:
        """Re-check license every 30s so remote BLOCKED/Expiry/Plan changes take effect on open apps."""
        sheet_id = get_license_sheet_id()
        api_url = get_license_api_url()
        saved_key = load_saved_license_key(LICENSE_FILE)
        if (sheet_id or api_url) and saved_key and self.license_verified:
            def _bg() -> None:
                try:
                    res = verify_license_online(saved_key, SA_PATH, sheet_id=sheet_id, api_url=api_url)
                except Exception:
                    return
                if not res.valid and "unreachable" not in res.message.lower():
                    self._emit("startup_lic", res)
                elif res.valid and res.allowed_sites != self.allowed_sites:
                    self._emit("startup_lic", res)

            threading.Thread(target=_bg, daemon=True).start()
        self.after(30000, self._periodic_license_check)

    def _show_license_dialog(self, initial_error: str = "") -> None:
        self.withdraw()
        dlg = ctk.CTkToplevel(self)
        dlg.title("AutoPoster Pro — License Activation")
        w, h = 460, 290
        sx = (dlg.winfo_screenwidth() - w) // 2
        sy = (dlg.winfo_screenheight() - h) // 2
        dlg.geometry(f"{w}x{h}+{sx}+{sy}")
        dlg.resizable(False, False)
        dlg.attributes("-topmost", True)
        dlg.lift()
        dlg.grab_set()
        if LOGO_ICO.exists():
            try:
                dlg.iconbitmap(str(LOGO_ICO))
            except Exception:
                pass

        def on_close() -> None:
            dlg.destroy()
            self.destroy()

        dlg.protocol("WM_DELETE_WINDOW", on_close)

        ctk.CTkLabel(
            dlg,
            text="Enter License Key",
            font=ctk.CTkFont(size=18, weight="bold"),
        ).pack(pady=(20, 4))

        ctk.CTkLabel(
            dlg,
            text=f"Machine ID: {get_machine_id()}",
            font=ctk.CTkFont(size=11),
            text_color="#94a3b8",
        ).pack(pady=(0, 10))

        key_var = ctk.StringVar()
        key_entry = ctk.CTkEntry(
            dlg,
            textvariable=key_var,
            placeholder_text="XXXX-XXXX-XXXX",
            width=320,
        )
        key_entry.pack(pady=6)
        key_entry.focus()

        status_lbl = ctk.CTkLabel(
            dlg,
            text=initial_error,
            text_color="#f87171",
            wraplength=410,
            font=ctk.CTkFont(size=12),
        )
        status_lbl.pack(pady=6)

        def activate() -> None:
            key = key_var.get().strip()
            if not key:
                status_lbl.configure(text="Enter a License Key first.", text_color="#f87171")
                return
            act_btn.configure(state="disabled", text="Checking...")
            status_lbl.configure(text="Verifying license...", text_color="#94a3b8")

            lic_q: queue.Queue = queue.Queue()

            def _lic_worker() -> None:
                try:
                    res = verify_license_online(key, SA_PATH)
                except Exception as exc:
                    from src.license_manager import LicenseCheckResult
                    res = LicenseCheckResult(valid=False, message=f"Verification error: {exc}")
                lic_q.put(res)

            def _poll_lic() -> None:
                if not dlg.winfo_exists():
                    return
                try:
                    res = lic_q.get_nowait()
                except queue.Empty:
                    dlg.after(80, _poll_lic)
                    return

                act_btn.configure(state="normal", text="Activate License")
                if res.valid:
                    self.allowed_sites = parse_allowed_sites(res.allowed_sites)
                    save_license_key(LICENSE_FILE, key, res.user_name, self.allowed_sites)
                    self.license_verified = True
                    self._apply_allowed_sites_ui(res.user_name)
                    self._append_log(f"✓ License activated: {res.message}")
                    dlg.destroy()
                    self.deiconify()
                    self.lift()
                else:
                    status_lbl.configure(text=res.message, text_color="#f87171")

            threading.Thread(target=_lic_worker, daemon=True).start()
            dlg.after(80, _poll_lic)

        key_entry.bind("<Return>", lambda _e: activate())
        act_btn = ctk.CTkButton(dlg, text="Activate License", width=180, command=activate)
        act_btn.pack(pady=(8, 14))

    def _check_update_clicked(self) -> None:
        self.update_btn.configure(state="disabled", text="Checking...")

        def worker() -> None:
            info = check_for_updates(ROOT)

            def on_ui() -> None:
                self.update_btn.configure(state="normal", text="Check Update")
                if info.error:
                    self._append_log(f"[Update] {info.error}")
                elif info.available:
                    self._append_log(f"🆕 Update available: v{info.current_version} -> v{info.latest_version}")
                    self._show_update_dialog(info)
                else:
                    self._append_log(f"✓ You are on the latest version (v{info.current_version}).")

            self.after(0, on_ui)

        threading.Thread(target=worker, daemon=True).start()

    def _show_update_dialog(self, info) -> None:
        dlg = ctk.CTkToplevel(self)
        dlg.title("Update Available")
        dlg.geometry("460x260")
        dlg.resizable(False, False)
        dlg.transient(self)
        dlg.grab_set()

        ctk.CTkLabel(
            dlg,
            text=f"New Version Available: v{info.latest_version}",
            font=ctk.CTkFont(size=17, weight="bold"),
        ).pack(pady=(18, 6))

        ctk.CTkLabel(
            dlg,
            text=f"Current: v{info.current_version}\n\n{info.notes or 'Bug fixes and improvements.'}",
            wraplength=400,
            justify="center",
        ).pack(pady=8)

        status_lbl = ctk.CTkLabel(dlg, text="", text_color="#94a3b8")
        status_lbl.pack(pady=4)

        def do_update() -> None:
            upd_btn.configure(state="disabled")
            status_lbl.configure(text="Downloading & installing update...")

            def run_upd() -> None:
                if getattr(sys, "frozen", False) and getattr(info, "installer_url", ""):
                    ok, msg = apply_installer_update(info.installer_url, ROOT)
                else:
                    ok, msg = apply_update_from_zip(ROOT, info.download_url)

                def done_ui() -> None:
                    if ok:
                        status_lbl.configure(text=msg, text_color="#4ade80")
                        dlg.after(1200, restart_app)
                    else:
                        status_lbl.configure(text=msg, text_color="#f87171")
                        upd_btn.configure(state="normal")

                self.after(0, done_ui)

            threading.Thread(target=run_upd, daemon=True).start()

        upd_btn = ctk.CTkButton(dlg, text="Update & Restart", fg_color="#15803d", command=do_update)
        upd_btn.pack(pady=10)

    def _reload_plugins(self, select_display_name: str | None = None) -> None:
        self.plugins = get_all_plugins()
        self.plugin_names = {p.info.display_name: key for key, p in self.plugins.items()}
        display_names = [
            p.info.display_name
            for p in self.plugins.values()
            if is_site_allowed(self.allowed_sites, p.info.key)
        ]
        self.site_menu.configure(values=display_names)
        if select_display_name and select_display_name in display_names:
            self.site_var.set(select_display_name)
            self._on_site_changed(select_display_name)
        elif display_names and self.site_var.get() not in display_names:
            self.site_var.set(display_names[0])
            self._on_site_changed(display_names[0])

    def _delete_custom_site(self) -> None:
        if not is_all_sites_allowed(self.allowed_sites):
            self._append_log("🔒 Custom website tools require the All-Sites Plan.")
            return
        plugin = self._current_plugin()
        if not plugin.info.key.startswith("custom_"):
            self._append_log("ℹ️ Built-in websites cannot be deleted (only Recorded custom websites).")
            return
        recipe_file = CUSTOM_SITES_DIR / f"{plugin.info.key}.json"
        if recipe_file.exists():
            recipe_file.unlink()
        self._reload_plugins()
        self._append_log(f"🗑️ Deleted custom website: {plugin.info.display_name}")

    def _open_teach_dialog(self, initial_name: str = "", initial_url: str = "") -> None:
        if not is_all_sites_allowed(self.allowed_sites):
            self._append_log("🔒 + Teach Website requires the All-Sites Plan.")
            return
        dlg = ctk.CTkToplevel(self)
        dlg.title("Teach New Website (Record Mode)")
        dlg.geometry("680x560")
        dlg.transient(self)
        dlg.grab_set()
        if LOGO_ICO.exists():
            try:
                dlg.iconbitmap(str(LOGO_ICO))
            except Exception:
                pass

        rec_stop = threading.Event()
        recorded_steps: list[RecordedStep] = []
        step_widgets: list[tuple[RecordedStep, ctk.StringVar, ctk.CTkFrame]] = []

        ACTION_LABELS = {
            "fill_title": "Fill Title ({{TITLE}})",
            "fill_content": "Fill Content ({{CONTENT}})",
            "upload_pdf": "Upload PDF ({{PDF}})",
            "click": "Click Button",
            "fill_text": "Fill Fixed Text",
            "remove": "Remove Step",
        }
        LABEL_TO_ACTION = {v: k for k, v in ACTION_LABELS.items()}

        top = ctk.CTkFrame(dlg)
        top.pack(fill="x", padx=14, pady=(12, 6))
        top.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(top, text="Website Name:").grid(row=0, column=0, padx=10, pady=6, sticky="w")
        name_var = ctk.StringVar(value=initial_name)
        ctk.CTkEntry(top, textvariable=name_var, placeholder_text="e.g. My New Forum").grid(
            row=0, column=1, padx=10, pady=6, sticky="ew"
        )

        ctk.CTkLabel(top, text="Post Page URL:").grid(row=1, column=0, padx=10, pady=6, sticky="w")
        url_var = ctk.StringVar(value=initial_url)
        url_row = ctk.CTkFrame(top, fg_color="transparent")
        url_row.grid(row=1, column=1, padx=10, pady=6, sticky="ew")
        url_row.grid_columnconfigure(0, weight=1)
        ctk.CTkEntry(url_row, textvariable=url_var, placeholder_text="https://example.com/new-post").grid(
            row=0, column=0, sticky="ew", padx=(0, 6)
        )
        ctk.CTkButton(
            url_row,
            text="🔎 Find Form",
            width=96,
            fg_color="#0e7490",
            hover_color="#155e75",
            command=lambda: self._open_reverse_form_dialog(
                initial_url=url_var.get().strip(),
                on_select=lambda cand: (
                    url_var.set(cand.url),
                    prefer_pdf_var.set(cand.has_file_upload),
                ),
            ),
        ).grid(row=0, column=1)

        prefer_pdf_var = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(
            top,
            text="Save PDF Attachment URL instead of Thread URL (for PDF upload sites)",
            variable=prefer_pdf_var,
        ).grid(row=2, column=0, columnspan=2, padx=10, pady=(2, 6), sticky="w")

        ctk.CTkLabel(top, text="Gemini Key (AI):").grid(row=3, column=0, padx=10, pady=(2, 8), sticky="w")
        gem_row = ctk.CTkFrame(top, fg_color="transparent")
        gem_row.grid(row=3, column=1, padx=10, pady=(2, 8), sticky="ew")
        gem_row.grid_columnconfigure(0, weight=1)
        gem_var = ctk.StringVar(value=os.getenv("GEMINI_API_KEY", ""))
        ctk.CTkEntry(
            gem_row,
            textvariable=gem_var,
            show="*",
            placeholder_text="Optional: paste free Gemini API key (or leave blank for smart local detect)",
        ).grid(row=0, column=0, sticky="ew", padx=(0, 6))

        def _save_gem_key(silent: bool = False) -> str:
            k = gem_var.get().strip()
            if k:
                os.environ["GEMINI_API_KEY"] = k
                try:
                    set_key(str(ENV_PATH), "GEMINI_API_KEY", k)
                except Exception:
                    pass
                if not silent:
                    status_lbl.configure(text="✓ Gemini API Key saved to .env!", text_color="#4ade80")
            return k

        ctk.CTkButton(gem_row, text="Save", width=50, fg_color="#334155", command=_save_gem_key).grid(
            row=0, column=1, padx=(0, 4)
        )
        ctk.CTkButton(
            gem_row,
            text="Get Free Key",
            width=88,
            fg_color="#0f766e",
            command=lambda: webbrowser.open("https://aistudio.google.com/apikey"),
        ).grid(row=0, column=2)

        status_lbl = ctk.CTkLabel(
            dlg,
            text="1) Click 'Start Recording' -> 2) Post once in Chrome -> 3) Click 'Stop & Save'",
            text_color="#94a3b8",
        )
        status_lbl.pack(pady=4)

        steps_frame = ctk.CTkScrollableFrame(dlg, label_text="Recorded Steps (Auto-deduped + Multi-Selector Fallback)")
        steps_frame.pack(fill="both", expand=True, padx=14, pady=6)

        def add_step_row(step: RecordedStep) -> None:
            # Deduplicate consecutive edits to the exact same field
            if step_widgets and step.action in ("fill_title", "fill_content", "fill_text"):
                prev_step, prev_role_var, _prev_frame = step_widgets[-1]
                if prev_step.selector == step.selector and prev_step.action == step.action:
                    prev_step.value = step.value
                    prev_step.selectors = step.selectors
                    return

            recorded_steps.append(step)
            row_f = ctk.CTkFrame(steps_frame)
            row_f.pack(fill="x", padx=4, pady=3)
            ctk.CTkLabel(row_f, text=f"{len(recorded_steps)}. {step.label}", anchor="w").pack(
                side="left", padx=8, pady=4, fill="x", expand=True
            )
            role_var = ctk.StringVar(value=ACTION_LABELS.get(step.action, "Click Button"))
            ctk.CTkOptionMenu(
                row_f,
                values=list(ACTION_LABELS.values()),
                variable=role_var,
                width=185,
            ).pack(side="right", padx=6, pady=4)
            step_widgets.append((step, role_var, row_f))

        def clear_steps() -> None:
            for _s, _rv, rf in step_widgets:
                rf.destroy()
            step_widgets.clear()
            recorded_steps.clear()

        def start_recording() -> None:
            site_name = name_var.get().strip()
            post_url = url_var.get().strip()
            if not site_name or not post_url.startswith("http"):
                status_lbl.configure(text="Enter a valid Website Name and http(s) Post Page URL.", text_color="#f87171")
                return

            rec_btn.configure(state="disabled")
            stop_rec_btn.configure(state="normal")
            status_lbl.configure(text="🔴 Recording in Chrome... Post once, then click Stop Recording.", text_color="#4ade80")
            rec_stop.clear()

            site_key = slugify_site_key(site_name)
            port = self.port_var.get().strip() or "9222"

            def rec_worker() -> None:
                try:
                    from playwright.sync_api import sync_playwright

                    with sync_playwright() as p:
                        try:
                            browser = p.chromium.connect_over_cdp(f"http://127.0.0.1:{port}", timeout=3000)
                        except Exception:
                            chrome_exe = find_chrome_exe()
                            if not chrome_exe:
                                raise RuntimeError("Chrome not found")
                            subprocess.Popen(
                                [
                                    chrome_exe,
                                    f"--remote-debugging-port={port}",
                                    rf"--user-data-dir=C:\ChromeDebug_{site_key}",
                                    post_url,
                                ]
                            )
                            time.sleep(4)
                            browser = p.chromium.connect_over_cdp(f"http://127.0.0.1:{port}", timeout=8000)

                        context = browser.contexts[0] if browser.contexts else browser.new_context()
                        page = context.new_page()

                        def on_event(payload: dict) -> None:
                            action = str(payload.get("action", "click"))
                            selector = str(payload.get("selector", ""))
                            selectors = [str(s) for s in payload.get("selectors", []) if s]
                            val = str(payload.get("value", ""))
                            label = str(payload.get("label", action))
                            if not selector:
                                return
                            if action == "fill_text":
                                low = (label + " " + selector).lower()
                                if "title" in low or "subject" in low or "heading" in low:
                                    action = "fill_title"
                                elif "textarea" in selector.lower() or len(val) > 80:
                                    action = "fill_content"
                            step = RecordedStep(
                                action=action,
                                selector=selector,
                                selectors=selectors,
                                value=val,
                                label=label,
                            )
                            dlg.after(0, lambda s=step: add_step_row(s))

                        def inject_all_frames(_frame=None) -> None:
                            for fr in page.frames:
                                try:
                                    fr.evaluate(RECORDER_INIT_JS)
                                except Exception:
                                    pass

                        page.expose_function("__apRecordEvent", on_event)
                        page.add_init_script(RECORDER_INIT_JS)
                        page.on("framenavigated", inject_all_frames)
                        page.goto(post_url, wait_until="domcontentloaded", timeout=30000)
                        inject_all_frames()

                        while not rec_stop.is_set():
                            page.wait_for_timeout(300)
                except Exception as exc:
                    dlg.after(0, lambda e=exc: status_lbl.configure(text=f"Recorder error: {e}", text_color="#f87171"))

            threading.Thread(target=rec_worker, daemon=True).start()

        def stop_recording() -> None:
            rec_stop.set()
            stop_rec_btn.configure(state="disabled")
            rec_btn.configure(state="normal")
            status_lbl.configure(text="Recording stopped. Verify step roles above, then click Save Website.", text_color="#38bdf8")

        def save_and_close() -> None:
            rec_stop.set()
            site_name = name_var.get().strip()
            post_url = url_var.get().strip()
            final_steps: list[RecordedStep] = []
            for step, role_var, _frame in step_widgets:
                mapped = LABEL_TO_ACTION.get(role_var.get(), step.action)
                if mapped == "remove":
                    continue
                final_steps.append(
                    RecordedStep(
                        action=mapped,
                        selector=step.selector,
                        selectors=step.selectors,
                        value=step.value,
                        label=step.label,
                    )
                )
            if not site_name or not post_url or not final_steps:
                status_lbl.configure(text="Record at least 1 step before saving.", text_color="#f87171")
                return

            recipe = SiteRecipe(
                key=slugify_site_key(site_name),
                display_name=site_name,
                post_url=post_url,
                login_url=post_url,
                steps=final_steps,
                prefer_pdf_url=prefer_pdf_var.get(),
            )
            save_recipe(CUSTOM_SITES_DIR, recipe)
            self._reload_plugins(select_display_name=f"{site_name} (Recorded)")
            self._append_log(f"✓ Saved new website '{site_name}' with {len(final_steps)} steps!")
            dlg.destroy()

        def ai_auto_detect() -> None:
            site_name = name_var.get().strip()
            post_url = url_var.get().strip()
            if not site_name or not post_url.startswith("http"):
                status_lbl.configure(text="Enter a valid Website Name and http(s) Post Page URL first.", text_color="#f87171")
                return

            ai_btn.configure(state="disabled")
            rec_btn.configure(state="disabled")
            gem_key = _save_gem_key(silent=True)
            mode_txt = "Gemini AI" if gem_key else "Smart Local Detect"
            status_lbl.configure(text=f"✨ Inspecting form with {mode_txt}...", text_color="#38bdf8")

            site_key = slugify_site_key(site_name)
            port = self.port_var.get().strip() or "9222"

            def ai_worker() -> None:
                try:
                    from playwright.sync_api import sync_playwright

                    with sync_playwright() as p:
                        try:
                            browser = p.chromium.connect_over_cdp(f"http://127.0.0.1:{port}", timeout=3000)
                        except Exception:
                            chrome_exe = find_chrome_exe()
                            if not chrome_exe:
                                raise RuntimeError("Chrome not found")
                            subprocess.Popen(
                                [
                                    chrome_exe,
                                    f"--remote-debugging-port={port}",
                                    rf"--user-data-dir=C:\ChromeDebug_{site_key}",
                                    post_url,
                                ]
                            )
                            time.sleep(4)
                            browser = p.chromium.connect_over_cdp(f"http://127.0.0.1:{port}", timeout=8000)

                        context = browser.contexts[0] if browser.contexts else browser.new_context()
                        target_host = post_url.split("/")[2].lower() if "//" in post_url else ""
                        existing = next(
                            (pg for ctx in browser.contexts for pg in ctx.pages if target_host and target_host in pg.url.lower()),
                            None,
                        )
                        page = existing or context.new_page()
                        if page.url.rstrip("/") != post_url.rstrip("/"):
                            page.goto(post_url, wait_until="domcontentloaded", timeout=25000)
                            time.sleep(2)

                        candidates = extract_form_candidates(page)
                        h_check = heuristic_detect_form(candidates) if candidates else {}
                        if h_check.get("title_idx") is None and h_check.get("content_idx") is None:
                            if click_create_post_link_if_needed(page):
                                time.sleep(2)
                                candidates = extract_form_candidates(page)
                                dlg.after(0, lambda u=page.url: url_var.set(u))

                        if not candidates:
                            raise RuntimeError("No visible form fields found — open the Create Post page or log in first.")

                        if gem_key:
                            detection = detect_form_with_gemini(candidates, gem_key, page.url)
                        else:
                            detection = heuristic_detect_form(candidates)

                        captcha_type = detect_page_captcha(page)
                        steps = build_steps_from_detection(
                            candidates, detection, include_file=prefer_pdf_var.get()
                        )
                        if not steps:
                            raise RuntimeError("Could not identify Title/Content/Submit fields on this page.")

                        def on_done() -> None:
                            clear_steps()
                            for st in steps:
                                add_step_row(st)
                            ai_btn.configure(state="normal")
                            rec_btn.configure(state="normal")
                            note = detection.get("notes", "")
                            cap_txt = f" | ⚠️ {captcha_type}" if captcha_type else ""
                            status_lbl.configure(
                                text=f"✨ Detected {len(steps)} fields ({mode_txt}){cap_txt} {note[:45]}",
                                text_color="#fbbf24" if captcha_type else "#4ade80",
                            )

                        dlg.after(0, on_done)
                except Exception as exc:
                    dlg.after(
                        0,
                        lambda e=exc: (
                            ai_btn.configure(state="normal"),
                            rec_btn.configure(state="normal"),
                            status_lbl.configure(text=f"✗ AI Detect error: {e}", text_color="#f87171"),
                        ),
                    )

            threading.Thread(target=ai_worker, daemon=True).start()

        btn_row = ctk.CTkFrame(dlg, fg_color="transparent")
        btn_row.pack(fill="x", padx=14, pady=(6, 12))

        rec_btn = ctk.CTkButton(btn_row, text="1. Start Recording", fg_color="#1d4ed8", command=start_recording)
        rec_btn.pack(side="left", padx=4)

        stop_rec_btn = ctk.CTkButton(
            btn_row, text="2. Stop Recording", fg_color="#b91c1c", state="disabled", command=stop_recording
        )
        stop_rec_btn.pack(side="left", padx=4)

        ai_btn = ctk.CTkButton(
            btn_row,
            text="✨ AI Auto-Detect",
            fg_color="#7c3aed",
            hover_color="#6d28d9",
            command=ai_auto_detect,
        )
        ai_btn.pack(side="left", padx=4)

        ctk.CTkButton(btn_row, text="Clear Steps", width=88, fg_color="#475569", command=clear_steps).pack(
            side="left", padx=4
        )

        ctk.CTkButton(btn_row, text="Save Website", fg_color="#15803d", command=save_and_close).pack(
            side="right", padx=6
        )

    def _open_find_sites_dialog(self) -> None:
        if not is_all_sites_allowed(self.allowed_sites):
            self._append_log("🔒 Find Sites requires the All-Sites Plan.")
            return
        dlg = ctk.CTkToplevel(self)
        dlg.title("Find Active Websites (Google Search via Serper.dev)")
        dlg.geometry("780x590")
        dlg.transient(self)
        dlg.grab_set()
        if LOGO_ICO.exists():
            try:
                dlg.iconbitmap(str(LOGO_ICO))
            except Exception:
                pass

        found_urls: list[str] = []

        top = ctk.CTkFrame(dlg)
        top.pack(fill="x", padx=14, pady=(12, 6))
        top.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(top, text="Serper Key:").grid(row=0, column=0, padx=10, pady=(8, 4), sticky="w")
        key_var = ctk.StringVar(value=os.getenv("SERPER_API_KEY", ""))
        key_entry = ctk.CTkEntry(top, textvariable=key_var, show="*", placeholder_text="Paste free API key from serper.dev (2,500 free searches)")
        key_entry.grid(row=0, column=1, padx=6, pady=(8, 4), sticky="ew")

        key_btns = ctk.CTkFrame(top, fg_color="transparent")
        key_btns.grid(row=0, column=2, padx=(6, 10), pady=(8, 4), sticky="e")

        def save_serper_key(silent: bool = False) -> str:
            k = key_var.get().strip()
            if k:
                os.environ["SERPER_API_KEY"] = k
                try:
                    set_key(str(ENV_PATH), "SERPER_API_KEY", k)
                except Exception:
                    pass
                if not silent:
                    status_lbl.configure(text="✓ Serper API Key saved to .env!", text_color="#4ade80")
            return k

        ctk.CTkButton(key_btns, text="Save", width=54, fg_color="#334155", command=save_serper_key).pack(
            side="left", padx=(0, 4)
        )
        ctk.CTkButton(
            key_btns,
            text="Get Free Key",
            width=88,
            fg_color="#0f766e",
            command=lambda: webbrowser.open("https://serper.dev/"),
        ).pack(side="left")

        ctk.CTkLabel(top, text="Keyword:").grid(row=1, column=0, padx=10, pady=6, sticky="w")
        kw_var = ctk.StringVar(value="airline schedule change")
        kw_entry = ctk.CTkEntry(top, textvariable=kw_var, placeholder_text="e.g. airline schedule change, seat upgrade")
        kw_entry.grid(row=1, column=1, padx=6, pady=6, sticky="ew")

        time_var = ctk.StringVar(value="Past Hour")
        ctk.CTkOptionMenu(
            top,
            values=list(TIME_FILTERS.keys()),
            variable=time_var,
            width=146,
            command=lambda _v: run_search(),
        ).grid(row=1, column=2, padx=(6, 10), pady=6, sticky="e")

        postable_only_var = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(
            top,
            text="Hide Airlines / Flight Trackers / News (focus on postable sites)",
            variable=postable_only_var,
        ).grid(row=2, column=0, columnspan=3, padx=10, pady=(2, 8), sticky="w")

        status_lbl = ctk.CTkLabel(
            dlg,
            text="Paste your free Serper.dev API key once, enter keyword, and click 'Search Google'.",
            text_color="#94a3b8",
        )
        status_lbl.pack(pady=4)

        res_frame = ctk.CTkScrollableFrame(dlg, label_text="Discovered Active Websites")
        res_frame.pack(fill="both", expand=True, padx=14, pady=6)

        def render_results(sites) -> None:
            for child in res_frame.winfo_children():
                child.destroy()
            found_urls.clear()
            for idx, site in enumerate(sites, start=1):
                found_urls.append(site.url)
                row_f = ctk.CTkFrame(res_frame)
                row_f.pack(fill="x", padx=4, pady=3)
                row_f.grid_columnconfigure(0, weight=1)
                badge = f"✅ Postable: {site.platform_hint}" if site.is_postable else f"ℹ️ {site.platform_hint}"
                date_part = f" ({site.date})" if site.date else ""
                title_clean = site.title.replace("\n", " ")[:48]
                url_clean = site.url[:65]
                info_txt = f"{idx}. [{badge}] {site.domain}{date_part} — {title_clean}\n    {url_clean}"
                ctk.CTkLabel(
                    row_f,
                    text=info_txt,
                    anchor="w",
                    justify="left",
                    wraplength=480,
                    text_color="#4ade80" if site.is_postable else "#e2e8f0",
                ).grid(row=0, column=0, padx=8, pady=6, sticky="ew")
                ctk.CTkButton(
                    row_f,
                    text="Open",
                    width=58,
                    fg_color="#1d4ed8",
                    command=lambda u=site.url: webbrowser.open(u),
                ).grid(row=0, column=1, padx=3, pady=6, sticky="e")
                ctk.CTkButton(
                    row_f,
                    text="Copy",
                    width=58,
                    fg_color="#334155",
                    command=lambda u=site.url: (self.clipboard_clear(), self.clipboard_append(u), status_lbl.configure(text=f"✓ Copied: {u[:60]}")),
                ).grid(row=0, column=2, padx=3, pady=6, sticky="e")
                ctk.CTkButton(
                    row_f,
                    text="Form",
                    width=54,
                    fg_color="#0e7490",
                    command=lambda s=site: self._open_reverse_form_dialog(initial_url=s.url),
                ).grid(row=0, column=3, padx=3, pady=6, sticky="e")
                ctk.CTkButton(
                    row_f,
                    text="+ Teach",
                    width=70,
                    fg_color="#7c3aed",
                    command=lambda s=site: (dlg.destroy(), self._open_teach_dialog(s.domain, s.url)),
                ).grid(row=0, column=4, padx=(3, 6), pady=6, sticky="e")

        def run_search() -> None:
            kw = kw_var.get().strip()
            api_key = save_serper_key(silent=True)
            if not api_key:
                status_lbl.configure(text="⚠️ Paste your free Serper.dev API key first (click 'Get Free Key').", text_color="#fbbf24")
                return
            if not kw:
                status_lbl.configure(text="Enter a keyword first.", text_color="#f87171")
                return

            search_btn.configure(state="disabled")
            status_lbl.configure(text="🔍 Fetching real Google results via Serper.dev...", text_color="#38bdf8")

            def worker() -> None:
                try:
                    sites = search_google_serper(
                        keyword=kw,
                        api_key=api_key,
                        time_label=time_var.get(),
                        postable_only=postable_only_var.get(),
                    )

                    def on_ui() -> None:
                        search_btn.configure(state="normal")
                        postable_cnt = sum(1 for s in sites if s.is_postable)
                        render_results(sites)
                        status_lbl.configure(
                            text=f"✓ Found {len(sites)} real Google site(s) ({postable_cnt} postable) ({time_var.get()})!",
                            text_color="#4ade80",
                        )

                    dlg.after(0, on_ui)
                except Exception as exc:
                    dlg.after(
                        0,
                        lambda e=exc: (
                            search_btn.configure(state="normal"),
                            status_lbl.configure(text=f"✗ Search error: {e}", text_color="#f87171"),
                        ),
                    )

            threading.Thread(target=worker, daemon=True).start()

        def copy_all() -> None:
            if not found_urls:
                status_lbl.configure(text="No URLs to copy yet.", text_color="#f87171")
                return
            self.clipboard_clear()
            self.clipboard_append("\n".join(found_urls))
            status_lbl.configure(text=f"✓ Copied all {len(found_urls)} URLs to clipboard!", text_color="#4ade80")

        btn_row = ctk.CTkFrame(dlg, fg_color="transparent")
        btn_row.pack(fill="x", padx=14, pady=(6, 12))

        search_btn = ctk.CTkButton(
            btn_row, text="Search Google", fg_color="#0284c7", command=run_search
        )
        search_btn.pack(side="left", padx=6)

        ctk.CTkButton(
            btn_row,
            text="🔎 Reverse Form Finder",
            fg_color="#0e7490",
            hover_color="#155e75",
            command=lambda: self._open_reverse_form_dialog(),
        ).pack(side="left", padx=6)

        ctk.CTkButton(btn_row, text="Copy All URLs", fg_color="#0f766e", command=copy_all).pack(
            side="right", padx=6
        )

    def _open_reverse_form_dialog(self, initial_url: str = "", on_select=None) -> None:
        if not is_all_sites_allowed(self.allowed_sites):
            self._append_log("🔒 Reverse Form Finder requires the All-Sites Plan.")
            return
        dlg = ctk.CTkToplevel(self)
        dlg.title("Reverse Form Finder — Find Upload / Post Form from Any Live URL")
        dlg.geometry("760x540")
        dlg.transient(self)
        dlg.grab_set()
        if LOGO_ICO.exists():
            try:
                dlg.iconbitmap(str(LOGO_ICO))
            except Exception:
                pass

        top = ctk.CTkFrame(dlg)
        top.pack(fill="x", padx=14, pady=(12, 6))
        top.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(top, text="Posted URL:", font=ctk.CTkFont(weight="bold")).grid(
            row=0, column=0, padx=10, pady=10, sticky="w"
        )
        posted_var = ctk.StringVar(value=initial_url)
        url_entry = ctk.CTkEntry(
            top,
            textvariable=posted_var,
            placeholder_text="Paste any posted PDF, article, or thread URL (e.g. https://site.com/.../file.pdf)",
        )
        url_entry.grid(row=0, column=1, padx=6, pady=10, sticky="ew")

        status_lbl = ctk.CTkLabel(
            dlg,
            text="Paste a live posted URL above and click 'Find Form URL' to discover the upload/post page.",
            text_color="#94a3b8",
        )
        status_lbl.pack(pady=4)

        res_frame = ctk.CTkScrollableFrame(dlg, label_text="Discovered Form / Upload Pages")
        res_frame.pack(fill="both", expand=True, padx=14, pady=6)

        def use_candidate(cand) -> None:
            if on_select is not None:
                on_select(cand)
                dlg.destroy()
            else:
                dlg.destroy()
                from urllib.parse import urlparse

                dom = urlparse(cand.url).netloc.replace("www.", "")
                self._open_teach_dialog(dom, cand.url)

        def render_candidates(candidates) -> None:
            for ch in res_frame.winfo_children():
                ch.destroy()
            if not candidates:
                ctk.CTkLabel(
                    res_frame,
                    text="No public form found directly. Tip: Add a free SERPER_API_KEY in Find Sites for deep Google site: search.",
                    text_color="#fbbf24",
                    wraplength=680,
                ).pack(pady=16)
                return
            for idx, cand in enumerate(candidates, start=1):
                row_f = ctk.CTkFrame(res_frame)
                row_f.pack(fill="x", padx=4, pady=3)
                row_f.grid_columnconfigure(0, weight=1)

                tags = []
                if cand.has_file_upload:
                    tags.append("📎 PDF/File Upload")
                elif cand.has_textarea:
                    tags.append("📝 Text Form")
                elif cand.has_form:
                    tags.append("✅ Form")
                if cand.requires_login:
                    tags.append("🔒 Login")
                if cand.has_captcha:
                    tags.append("⚠️ Captcha")
                tag_str = " | ".join(tags) if tags else cand.source
                info_txt = f"{idx}. [{tag_str}] ({cand.source}) — {cand.title[:55]}\n    {cand.url[:80]}"
                ctk.CTkLabel(
                    row_f,
                    text=info_txt,
                    anchor="w",
                    justify="left",
                    wraplength=520,
                    text_color="#4ade80" if (cand.has_file_upload or cand.has_form) else "#e2e8f0",
                ).grid(row=0, column=0, padx=8, pady=6, sticky="ew")
                ctk.CTkButton(
                    row_f,
                    text="Open",
                    width=58,
                    fg_color="#1d4ed8",
                    command=lambda u=cand.url: webbrowser.open(u),
                ).grid(row=0, column=1, padx=3, pady=6, sticky="e")
                ctk.CTkButton(
                    row_f,
                    text="Use Form" if on_select is not None else "+ Teach",
                    width=84,
                    fg_color="#7c3aed",
                    command=lambda c=cand: use_candidate(c),
                ).grid(row=0, column=2, padx=(3, 6), pady=6, sticky="e")

        def run_find() -> None:
            raw_u = posted_var.get().strip()
            if not raw_u:
                status_lbl.configure(text="Paste a posted URL first.", text_color="#f87171")
                return
            find_btn.configure(state="disabled")
            status_lbl.configure(text="🔎 Analyzing URL, CMS patterns, sitemap & site: search ...", text_color="#38bdf8")

            def worker() -> None:
                try:
                    serper_k = os.getenv("SERPER_API_KEY", "").strip()
                    clues, candidates = find_form_urls_from_post(raw_u, serper_api_key=serper_k)

                    def on_ui() -> None:
                        find_btn.configure(state="normal")
                        render_candidates(candidates)
                        status_lbl.configure(
                            text=f"✓ CMS: {clues.cms_hint} | Found {len(candidates)} candidate form page(s) on {clues.domain}",
                            text_color="#4ade80" if candidates else "#fbbf24",
                        )

                    dlg.after(0, on_ui)
                except Exception as exc:
                    dlg.after(
                        0,
                        lambda e=exc: (
                            find_btn.configure(state="normal"),
                            status_lbl.configure(text=f"✗ Error: {e}", text_color="#f87171"),
                        ),
                    )

            threading.Thread(target=worker, daemon=True).start()

        find_btn = ctk.CTkButton(top, text="Find Form URL", width=120, fg_color="#0284c7", command=run_find)
        find_btn.grid(row=0, column=2, padx=(6, 10), pady=10)
        url_entry.bind("<Return>", lambda _e: run_find())

        if initial_url.strip():
            dlg.after(150, run_find)

    # ── Button Actions ──
    def _save_settings(self) -> None:
        try:
            doc_id, sheet_id = update_env_doc_and_sheet(ENV_PATH, self.doc_var.get(), self.sheet_var.get())
            self.doc_var.set(doc_id)
            self.sheet_var.set(sheet_id)
            load_dotenv(ENV_PATH, override=True)
            self._append_log(f"✓ Saved .env -> Doc: {doc_id} | Sheet: {sheet_id}")
        except Exception as exc:
            self._append_log(f"✗ Could not save .env: {exc}")

    def _open_sheet(self) -> None:
        try:
            sheet_id, _ = extract_google_sheet_info(self.sheet_var.get().strip())
            webbrowser.open(f"https://docs.google.com/spreadsheets/d/{sheet_id}/edit")
        except Exception as exc:
            self._append_log(f"✗ Invalid Sheet URL/ID: {exc}")

    def _launch_chrome(self) -> None:
        chrome_exe = find_chrome_exe()
        if not chrome_exe:
            self._append_log("✗ Chrome not found at standard Program Files paths.")
            return
        plugin = self._current_plugin()
        port = self.port_var.get().strip() or "9222"
        cmd = [
            chrome_exe,
            f"--remote-debugging-port={port}",
            f"--user-data-dir={plugin.info.chrome_profile_dir}",
            plugin.info.login_url,
        ]
        try:
            subprocess.Popen(cmd)
            self._append_log(
                f"✓ Chrome launched (port {port}, profile {plugin.info.chrome_profile_dir}). "
                f"Please log in to {plugin.info.display_name} if needed."
            )
        except Exception as exc:
            self._append_log(f"✗ Failed to launch Chrome: {exc}")

    def _on_source_changed(self, mode: str) -> None:
        if mode == "Google Doc":
            self.source_action_btn.pack_forget()
            self.doc_lbl.configure(text="Google Doc URL / ID:")
            self.doc_entry.configure(
                textvariable=self.doc_var,
                state="normal",
                placeholder_text="Paste full Google Doc URL or ID",
            )
        else:
            self.source_action_btn.configure(text="Browse Folder")
            self.source_action_btn.pack(side="left")
            self.doc_lbl.configure(text="Local Folder Path:")
            self.doc_entry.configure(
                textvariable=self.local_folder_var,
                state="normal",
                placeholder_text="Select folder with .pdf, .txt, .md, or .docx files",
            )

    def _on_source_action(self) -> None:
        if self.source_mode_var.get() == "Local Folder":
            chosen = filedialog.askdirectory(title="Select Folder with .pdf / .txt / .docx Files")
            if chosen:
                self.local_folder_var.set(chosen)
                try:
                    set_key(str(ENV_PATH), "LOCAL_FOLDER_PATH", chosen)
                except Exception:
                    pass
                self._append_log(f"✓ Selected Local Folder: {chosen}")

    def _validate_source_and_sheet(self) -> tuple[str, str, str]:
        mode = self.source_mode_var.get()
        if mode == "Google Doc":
            doc_id, sheet_id = update_env_doc_and_sheet(ENV_PATH, self.doc_var.get(), self.sheet_var.get())
            self.doc_var.set(doc_id)
            self.sheet_var.set(sheet_id)
            return mode, doc_id, sheet_id

        sheet_id, _ = extract_google_sheet_info(self.sheet_var.get().strip())
        set_key(str(ENV_PATH), "GOOGLE_SHEET_ID", sheet_id)
        self.sheet_var.set(sheet_id)
        folder = self.local_folder_var.get().strip()
        if not folder:
            raise ValueError("Select a Local Folder first.")
        set_key(str(ENV_PATH), "LOCAL_FOLDER_PATH", folder)
        return mode, folder, sheet_id

    def _load_active_items(self, mode: str, source_ref: str) -> list[PostItem]:
        if mode == "Google Doc":
            return load_posts_from_google_doc(source_ref, SA_PATH)
        return load_posts_from_local_folder(source_ref)

    def _test_access(self) -> None:
        def worker() -> None:
            try:
                plugin = self._current_plugin()
                mode = self.source_mode_var.get()
                sheet_id, _ = extract_google_sheet_info(self.sheet_var.get().strip())
                if mode == "Google Doc":
                    source_ref = extract_google_doc_id(self.doc_var.get().strip())
                    self._emit("log", "Checking Google Doc & Sheet access ...")
                else:
                    source_ref = self.local_folder_var.get().strip()
                    self._emit("log", f"Checking Local Folder ({source_ref}) & Sheet access ...")

                items = self._load_active_items(mode, source_ref)
                logger = SheetLogger(sheet_id, SA_PATH)
                posted_ids, posted_titles = logger.load_posted_keys(site_key=plugin.info.key)
                pending = [
                    i
                    for i in items
                    if (i.tab_id not in posted_ids if i.tab_id else i.title.lower() not in posted_titles)
                ]
                self._emit("stats", (len(items), len(posted_ids), len(pending), 0, 0))
                self._emit(
                    "log",
                    f"✓ Access OK! Found {len(items)} item(s) ({mode}) | {len(posted_ids)} already done on {plugin.info.key} | {len(pending)} pending.",
                )
            except Exception as exc:
                self._emit("log", f"✗ Access check failed: {exc}")

        threading.Thread(target=worker, daemon=True).start()

    def _open_multi_blast_dialog(self) -> None:
        if self.worker_thread and self.worker_thread.is_alive():
            return

        dlg = ctk.CTkToplevel(self)
        dlg.title("Multi-Site Blast & Quizlet Auto-Rotation")
        dlg.geometry("720x560")
        dlg.transient(self)
        dlg.grab_set()
        if LOGO_ICO.exists():
            try:
                dlg.iconbitmap(str(LOGO_ICO))
            except Exception:
                pass

        ctk.CTkLabel(
            dlg,
            text="Select Websites to Post Together (0 Max = All Pending Tabs):",
            font=ctk.CTkFont(size=14, weight="bold"),
        ).pack(anchor="w", padx=16, pady=(12, 6))

        sites_frame = ctk.CTkScrollableFrame(dlg, height=250)
        sites_frame.pack(fill="both", expand=True, padx=16, pady=6)

        site_rows: list[tuple[ctk.BooleanVar, ctk.StringVar, object]] = []
        for plugin in self.plugins.values():
            if not is_site_allowed(self.allowed_sites, plugin.info.key):
                continue
            row = ctk.CTkFrame(sites_frame)
            row.pack(fill="x", padx=4, pady=3)
            row.grid_columnconfigure(0, weight=1)

            chk_var = ctk.BooleanVar(value=(plugin.info.key in {"quizlet", "goodreads", "monovell_proboards"}))
            ctk.CTkCheckBox(row, text=plugin.info.display_name, variable=chk_var).grid(
                row=0, column=0, padx=8, pady=6, sticky="w"
            )
            ctk.CTkLabel(row, text="Max Posts:").grid(row=0, column=1, padx=(8, 4), pady=6, sticky="e")
            max_var = ctk.StringVar(value="0")
            ctk.CTkEntry(row, textvariable=max_var, width=56).grid(row=0, column=2, padx=(0, 8), pady=6, sticky="e")
            site_rows.append((chk_var, max_var, plugin))

        # Quizlet Multi-Account Auto-Rotation section
        q_box = ctk.CTkFrame(dlg)
        q_box.pack(fill="x", padx=16, pady=8)

        rotate_var = ctk.BooleanVar(value=True)
        ctk.CTkCheckBox(
            q_box,
            text=f"Auto-Rotate Quizlet Accounts (Account 1 -> {len(QUIZLET_ACCOUNT_PROFILES)} every 10 posts / on limit)",
            variable=rotate_var,
        ).pack(anchor="w", padx=10, pady=(8, 4))

        q_btns = ctk.CTkFrame(q_box, fg_color="transparent")
        q_btns.pack(fill="x", padx=10, pady=(2, 8))
        ctk.CTkLabel(q_btns, text="1-Time Login:").pack(side="left", padx=(0, 8))

        def _launch_q_acc(prof_dir: str, port: int, label: str) -> None:
            chrome_exe = find_chrome_exe()
            if not chrome_exe:
                self._append_log("✗ Chrome not found.")
                return
            launch_profile_chrome(chrome_exe, prof_dir, port, "https://quizlet.com/login")
            self._append_log(f"✓ Opened Quizlet {label} ({prof_dir}, port {port}) — sign in once!")

        for label, prof_dir, acc_port in QUIZLET_ACCOUNT_PROFILES:
            ctk.CTkButton(
                q_btns,
                text=f"Login {label}",
                width=96,
                fg_color="#334155",
                command=lambda pd=prof_dir, pt=acc_port, lb=label: _launch_q_acc(pd, pt, lb),
            ).pack(side="left", padx=4)

        err_lbl = ctk.CTkLabel(dlg, text="", text_color="#f87171")
        err_lbl.pack(pady=2)

        def on_start() -> None:
            selected: list[SiteBlastTarget] = []
            for chk_v, max_v, plug in site_rows:
                if chk_v.get():
                    try:
                        mx = max(0, int(max_v.get().strip() or "0"))
                    except ValueError:
                        err_lbl.configure(text=f"Invalid Max Posts number for {plug.info.display_name}")
                        return
                    selected.append(SiteBlastTarget(plugin=plug, max_posts=mx))
            if not selected:
                err_lbl.configure(text="Select at least 1 website.")
                return
            dlg.destroy()
            self._start_multi_blast(selected, rotate_var.get())

        btn_row = ctk.CTkFrame(dlg, fg_color="transparent")
        btn_row.pack(fill="x", padx=16, pady=(4, 12))
        ctk.CTkButton(
            btn_row,
            text=f"Start Multi-Site Blast",
            fg_color="#15803d",
            hover_color="#166534",
            height=38,
            command=on_start,
        ).pack(side="left", padx=4)
        ctk.CTkButton(btn_row, text="Cancel", fg_color="#475569", height=38, command=dlg.destroy).pack(
            side="right", padx=4
        )

    def _start_multi_blast(self, targets: list[SiteBlastTarget], rotate_quizlet: bool) -> None:
        if self.worker_thread and self.worker_thread.is_alive():
            return
        ok, msg = verify_service_account(SA_PATH)
        if not ok:
            self._append_log(f"✗ {msg}")
            return

        try:
            src_mode, source_ref, sheet_id = self._validate_source_and_sheet()
            delay = max(0.0, float(self.delay_var.get().strip() or "15"))
            from_tab = int(self.from_tab_var.get().strip() or "0")
            to_tab = int(self.to_tab_var.get().strip() or "0")
            if from_tab < 0 or to_tab < 0 or (from_tab > 0 and to_tab > 0 and from_tab > to_tab):
                raise ValueError("Invalid Tab Range")
            port = int(self.port_var.get().strip() or "9222")
        except Exception as exc:
            self._append_log(f"✗ Invalid settings: {exc}")
            return

        dry_run = self.dry_run_var.get()
        sound_on = self.sound_var.get()
        self.stop_event.clear()
        self.progress_bar.set(0)
        self._set_running_ui(True)

        def worker() -> None:
            try:
                log = lambda m: self._emit("log", m)
                sheet_lic = get_license_sheet_id()
                api_url = get_license_api_url()
                if sheet_lic or api_url:
                    saved_key = load_saved_license_key(LICENSE_FILE)
                    res = verify_license_online(saved_key, SA_PATH, sheet_id=sheet_lic, api_url=api_url)
                    if not res.valid:
                        self._emit("done", f"🔒 License Blocked/Invalid: {res.message}")
                        return
                    for tgt in targets:
                        if not is_site_allowed(res.allowed_sites, tgt.plugin.info.key):
                            self._emit(
                                "done",
                                f"🔒 Plan Restricted: '{tgt.plugin.info.display_name}' is not included in your license.",
                            )
                            return

                names = ", ".join(t.plugin.info.display_name for t in targets)
                log(f"=== Multi-Site Blast ({'DRY-RUN' if dry_run else 'LIVE'} | {src_mode}): {names} ===")
                items = self._load_active_items(src_mode, source_ref)
                if from_tab > 0 or to_tab > 0:
                    items = filter_items_by_range(items, from_tab=from_tab, to_tab=to_tab)
                logger = SheetLogger(sheet_id, SA_PATH)
                posted, failed = run_multi_site_blast(
                    targets=targets,
                    items=items,
                    logger=logger,
                    chrome_exe=find_chrome_exe(),
                    base_port=port,
                    delay=delay,
                    dry_run=dry_run,
                    rotate_quizlet=rotate_quizlet,
                    quizlet_per_account=10,
                    stop_event=self.stop_event,
                    log=log,
                    on_stats=lambda tot, dn, pend, pst, fld: self._emit("stats", (tot, dn, pend, pst, fld)),
                )
                if sound_on:
                    play_done_sound()
                self._emit("done", f"=== Multi-Site Blast Finished: {posted} posted, {failed} failed ===")
            except Exception as exc:
                self._emit("done", f"✗ Multi-Site Blast error: {exc}")

        self.worker_thread = threading.Thread(target=worker, daemon=True)
        self.worker_thread.start()

    def _stop_posting(self) -> None:
        self.stop_event.set()
        self.stop_btn.configure(state="disabled")
        self._append_log("⏹ Stop requested — finishing current step safely ...")

    def _index_boost_clicked(self) -> None:
        if self.worker_thread and self.worker_thread.is_alive():
            return

        dlg = ctk.CTkToplevel(self)
        dlg.title("Instant Index Boost (Custom URLs or Google Sheet)")
        dlg.geometry("660x440")
        dlg.transient(self)
        dlg.grab_set()
        if LOGO_ICO.exists():
            try:
                dlg.iconbitmap(str(LOGO_ICO))
            except Exception:
                pass

        ctk.CTkLabel(
            dlg,
            text="Paste Custom URLs to Index (1 URL per line):",
            font=ctk.CTkFont(size=13, weight="bold"),
        ).pack(anchor="w", padx=16, pady=(12, 4))

        urls_box = ctk.CTkTextbox(dlg, height=220)
        urls_box.pack(fill="both", expand=True, padx=16, pady=6)

        check_idx_var = ctk.BooleanVar(value=bool(os.getenv("SERPER_API_KEY", "").strip()))
        ctk.CTkCheckBox(
            dlg,
            text="Check Google Index Status First (Serper.dev)",
            variable=check_idx_var,
        ).pack(anchor="w", padx=16, pady=4)

        err_lbl = ctk.CTkLabel(dlg, text="", text_color="#f87171")
        err_lbl.pack(pady=2)

        def _launch_boost(mode: str) -> None:
            raw_lines = urls_box.get("1.0", "end").splitlines()
            custom_list = [ln.strip() for ln in raw_lines if ln.strip().startswith(("http://", "https://"))]

            if mode == "custom" and not custom_list:
                err_lbl.configure(text="Paste at least 1 valid http(s) URL above.")
                return
            if mode == "sheet":
                ok, msg = verify_service_account(SA_PATH)
                if not ok:
                    err_lbl.configure(text=msg)
                    return
                if not self.sheet_var.get().strip():
                    err_lbl.configure(text="Paste a Google Sheet URL or ID in the main window first.")
                    return

            dlg.destroy()
            serper_key = os.getenv("SERPER_API_KEY", "").strip()
            check_first = check_idx_var.get() and bool(serper_key)
            sound_on = self.sound_var.get()
            sheet_val = self.sheet_var.get().strip()
            self.stop_event.clear()
            self._set_running_ui(True)

            def worker() -> None:
                try:
                    log = lambda m: self._emit("log", m)
                    if mode == "custom":
                        log(f"=== Custom URL Index Boost ({len(custom_list)} URLs) ===")
                        idx_cnt, boost_cnt, hub_url = boost_custom_urls(
                            urls=custom_list,
                            serper_api_key=serper_key,
                            check_index_first=check_first,
                            log=log,
                            stop_event=self.stop_event,
                        )
                    else:
                        log("=== Google Sheet Index Boost ===")
                        idx_cnt, boost_cnt, hub_url = run_sheet_index_boost(
                            sheet_url_or_id=sheet_val,
                            sa_path=SA_PATH,
                            serper_api_key=serper_key,
                            check_index_first=check_first,
                            log=log,
                            stop_event=self.stop_event,
                        )
                    if sound_on:
                        play_done_sound()
                    extra = f" | Hub: {hub_url}" if hub_url else ""
                    self._emit("done", f"=== Index Boost Done: {idx_cnt} Indexed, {boost_cnt} Boosted{extra} ===")
                except Exception as exc:
                    self._emit("done", f"✗ Index Boost failed: {exc}")

            self.worker_thread = threading.Thread(target=worker, daemon=True)
            self.worker_thread.start()

        btn_row = ctk.CTkFrame(dlg, fg_color="transparent")
        btn_row.pack(fill="x", padx=16, pady=(6, 12))
        ctk.CTkButton(
            btn_row,
            text="Boost Custom URLs",
            fg_color="#d97706",
            hover_color="#b45309",
            height=38,
            command=lambda: _launch_boost("custom"),
        ).pack(side="left", padx=4)
        ctk.CTkButton(
            btn_row,
            text="Boost Sheet URLs",
            fg_color="#0e7490",
            hover_color="#155e75",
            height=38,
            command=lambda: _launch_boost("sheet"),
        ).pack(side="left", padx=6)
        ctk.CTkButton(btn_row, text="Cancel", fg_color="#475569", height=38, command=dlg.destroy).pack(
            side="right", padx=4
        )

    def _verify_links_clicked(self) -> None:
        if self.worker_thread and self.worker_thread.is_alive():
            return
        ok, msg = verify_service_account(SA_PATH)
        if not ok:
            self._append_log(f"✗ {msg}")
            return

        sheet_val = self.sheet_var.get().strip()
        if not sheet_val:
            self._append_log("✗ Paste a Google Sheet URL or ID first.")
            return

        sound_on = self.sound_var.get()
        self.stop_event.clear()
        self._set_running_ui(True)

        def worker() -> None:
            try:
                log = lambda m: self._emit("log", m)
                live_c, dead_c = verify_sheet_links(sheet_val, SA_PATH, log=log, stop_event=self.stop_event)
                if sound_on:
                    play_done_sound()
                self._emit("done", f"=== Verify Links Done: ✓ {live_c} LIVE, ✗ {dead_c} DEAD ===")
            except Exception as exc:
                self._emit("done", f"✗ Verify Links failed: {exc}")

        self.worker_thread = threading.Thread(target=worker, daemon=True)
        self.worker_thread.start()

    def _start_posting(self) -> None:
        if self.worker_thread and self.worker_thread.is_alive():
            return

        ok, msg = verify_service_account(SA_PATH)
        if not ok:
            self._append_log(f"✗ {msg}")
            return

        try:
            src_mode, source_ref, sheet_id = self._validate_source_and_sheet()
            delay = max(0.0, float(self.delay_var.get().strip() or "15"))
            from_tab = int(self.from_tab_var.get().strip() or "0")
            to_tab = int(self.to_tab_var.get().strip() or "0")
            if from_tab < 0 or to_tab < 0 or (from_tab > 0 and to_tab > 0 and from_tab > to_tab):
                raise ValueError("Invalid Tab Range (From Tab must be <= To Tab)")
            port = int(self.port_var.get().strip() or "9222")
        except Exception as exc:
            self._append_log(f"✗ Invalid settings: {exc}")
            return

        dry_run = self.dry_run_var.get()
        auto_retry = self.auto_retry_var.get()
        verify_after = self.verify_after_var.get()
        sound_on = self.sound_var.get()
        plugin = self._current_plugin()
        self.stop_event.clear()
        self.progress_bar.set(0)
        self._set_running_ui(True)

        def worker() -> None:
            posted_count = 0
            failed_count = 0
            try:
                log = lambda m: self._emit("log", m)

                # Live remote kill-switch & plan check before starting
                sheet_lic = get_license_sheet_id()
                api_url = get_license_api_url()
                if sheet_lic or api_url:
                    saved_key = load_saved_license_key(LICENSE_FILE)
                    res = verify_license_online(saved_key, SA_PATH, sheet_id=sheet_lic, api_url=api_url)
                    if not res.valid:
                        self._emit("done", f"🔒 License Blocked/Invalid: {res.message}")
                        return
                    if not is_site_allowed(res.allowed_sites, plugin.info.key):
                        self._emit(
                            "done",
                            f"🔒 Plan Restricted: '{plugin.info.display_name}' is not included in your license.",
                        )
                        return

                log(f"=== Starting {plugin.info.display_name} ({'DRY-RUN' if dry_run else 'LIVE'} | {src_mode}) ===")
                items = self._load_active_items(src_mode, source_ref)
                if from_tab > 0 or to_tab > 0:
                    items = filter_items_by_range(items, from_tab=from_tab, to_tab=to_tab)
                    range_desc = f"{from_tab or 1} -> {to_tab or 'End'}"
                    log(f"Filtered to Tab Range: {range_desc}")

                logger = SheetLogger(sheet_id, SA_PATH)
                posted_ids, posted_titles = logger.load_posted_keys(site_key=plugin.info.key)
                pending = [
                    i
                    for i in items
                    if (i.tab_id not in posted_ids if i.tab_id else i.title.lower() not in posted_titles)
                ]
                total_tabs = len(items)
                done_tabs = len(posted_ids)
                pending_count = len(pending)
                self._emit("stats", (total_tabs, done_tabs, pending_count, 0, 0))
                log(f"Found {total_tabs} tabs | {done_tabs} already done | {pending_count} pending")

                if not pending:
                    self._emit("done", "✓ All done! Nothing pending to post.")
                    return

                if plugin.info.key == "quizlet" and not dry_run and pending_count > 10:
                    log("🔄 Quizlet Multi-Account Auto-Rotation enabled (10 posts per account)")
                    posted_count, failed_count = run_multi_site_blast(
                        targets=[SiteBlastTarget(plugin=plugin, max_posts=0)],
                        items=items,
                        logger=logger,
                        chrome_exe=find_chrome_exe(),
                        base_port=port,
                        delay=delay,
                        dry_run=False,
                        rotate_quizlet=True,
                        quizlet_per_account=10,
                        stop_event=self.stop_event,
                        log=log,
                        on_stats=lambda tot, dn, pend, pst, fld: self._emit("stats", (tot, dn, pend, pst, fld)),
                    )
                    if sound_on:
                        play_done_sound()
                    self._emit("done", f"=== Finished: ✓ {posted_count} posted, ✗ {failed_count} failed ===")
                    return

                from playwright.sync_api import sync_playwright

                with sync_playwright() as p:
                    try:
                        browser = p.chromium.connect_over_cdp(f"http://127.0.0.1:{port}", timeout=5000)
                        context = browser.contexts[0] if browser.contexts else browser.new_context()
                        page = context.new_page()
                        log(f"✓ Connected to Chrome (port {port})")
                    except Exception as exc:
                        self._emit(
                            "done",
                            f"✗ Chrome CDP connect failed ({exc}). Click '1. Launch Chrome' first!",
                        )
                        return

                    plugin.ensure_logged_in(page, log)
                    failed_items = []

                    if hasattr(plugin, "post_batch"):
                        def on_batch_result(item, live_url: str, status: str) -> None:
                            nonlocal posted_count, failed_count
                            if "FAIL" in status or not live_url:
                                failed_count += 1
                            else:
                                posted_count += 1
                            result = PostResult(
                                site_key=plugin.info.key,
                                tab_id=item.tab_id,
                                tab_name=item.tab_name,
                                title=item.title,
                                live_url=live_url,
                                status=status,
                            )
                            if not dry_run and live_url:
                                try:
                                    logger.append_result(result)
                                except Exception as exc:
                                    log(f"  [!] Sheet save failed: {exc}")
                            self._emit("stats", (total_tabs, done_tabs, pending_count, posted_count, failed_count))

                        plugin.post_batch(
                            page=page,
                            items=pending,
                            dry_run=dry_run,
                            delay=delay,
                            stop_event=self.stop_event,
                            log=log,
                            on_result=on_batch_result,
                        )
                    else:
                        for idx, item in enumerate(pending, start=1):
                            if self.stop_event.is_set():
                                log("⏹ Stopped by user.")
                                break

                            log(f"[{idx}/{pending_count}] {item.title[:70]}")
                            started = time.monotonic()
                            try:
                                live_url = plugin.post_one(page, item, dry_run=dry_run, log=log)
                                elapsed = time.monotonic() - started
                                status = "DRY_RUN" if dry_run else "POSTED"
                                posted_count += 1
                                log(f"  ✓ {status} in {elapsed:.1f}s -> {live_url}")
                            except Exception as exc:
                                elapsed = time.monotonic() - started
                                live_url = ""
                                status = f"FAILED: {exc}"
                                failed_count += 1
                                failed_items.append(item)
                                log(f"  ✗ FAILED ({elapsed:.1f}s): {exc}")

                            result = PostResult(
                                site_key=plugin.info.key,
                                tab_id=item.tab_id,
                                tab_name=item.tab_name,
                                title=item.title,
                                live_url=live_url,
                                status=status,
                            )
                            if not dry_run and live_url:
                                try:
                                    logger.append_result(result)
                                    log("  ✓ URL saved to Sheet (IST)")
                                except Exception as exc:
                                    log(f"  [!] Sheet save failed: {exc}")

                            self._emit("stats", (total_tabs, done_tabs, pending_count, posted_count, failed_count))

                            if idx < pending_count and delay > 0 and not dry_run:
                                log(f"  ⏳ Waiting {delay:.0f}s ...")
                                for _ in range(int(delay * 2)):
                                    if self.stop_event.is_set():
                                        break
                                    time.sleep(0.5)

                    # Optional Auto-Retry Failed Tabs (only if user checked Auto-Retry Failed)
                    if auto_retry and failed_items and not self.stop_event.is_set() and not dry_run:
                        log(f"\n🔄 Auto-retrying {len(failed_items)} failed tab(s) ...")
                        for r_idx, item in enumerate(failed_items, start=1):
                            if self.stop_event.is_set():
                                log("⏹ Stopped by user during retry.")
                                break
                            log(f"[Retry {r_idx}/{len(failed_items)}] {item.title[:70]}")
                            started = time.monotonic()
                            try:
                                live_url = plugin.post_one(page, item, dry_run=False, log=log)
                                elapsed = time.monotonic() - started
                                posted_count += 1
                                failed_count -= 1
                                log(f"  ✓ RETRY POSTED in {elapsed:.1f}s -> {live_url}")
                                result = PostResult(
                                    site_key=plugin.info.key,
                                    tab_id=item.tab_id,
                                    tab_name=item.tab_name,
                                    title=item.title,
                                    live_url=live_url,
                                    status="POSTED (RETRY)",
                                )
                                try:
                                    logger.append_result(result)
                                    log("  ✓ URL saved to Sheet (IST)")
                                except Exception as exc:
                                    log(f"  [!] Sheet save failed: {exc}")
                            except Exception as exc:
                                elapsed = time.monotonic() - started
                                log(f"  ✗ RETRY FAILED ({elapsed:.1f}s): {exc}")

                            self._emit("stats", (total_tabs, done_tabs, pending_count, posted_count, failed_count))
                            if r_idx < len(failed_items) and delay > 0:
                                for _ in range(int(delay * 2)):
                                    if self.stop_event.is_set():
                                        break
                                    time.sleep(0.5)

                if verify_after and not self.stop_event.is_set() and not dry_run:
                    verify_sheet_links(sheet_id, SA_PATH, log=log, stop_event=self.stop_event)

                if sound_on:
                    play_done_sound()

                self._emit("done", f"=== Finished: ✓ {posted_count} posted, ✗ {failed_count} failed ===")
            except Exception as exc:
                if sound_on:
                    play_done_sound()
                self._emit("done", f"✗ Fatal error: {exc}")

        self.worker_thread = threading.Thread(target=worker, daemon=True)
        self.worker_thread.start()


if __name__ == "__main__":
    app = AutoPosterApp()
    app.mainloop()

