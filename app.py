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

import customtkinter as ctk
from dotenv import load_dotenv

ROOT = Path(__file__).parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.config import PostResult, extract_google_doc_id, extract_google_sheet_info, filter_items_by_range
from src.google_docs_reader import load_posts_from_google_doc
from src.google_sheets_writer import SheetLogger
from src.license_manager import (
    clear_saved_license_key,
    get_license_sheet_id,
    get_machine_id,
    load_saved_license_key,
    save_license_key,
    verify_license_online,
)
from src.security import update_env_doc_and_sheet, verify_service_account
from src.site_plugins import get_all_plugins
from src.updater import apply_update_from_zip, check_for_updates, get_local_version, restart_app

ENV_PATH = ROOT / ".env"
SA_PATH = ROOT / "service_account.json"
LICENSE_FILE = ROOT / ".license.json"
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

        self._build_ui()
        self._check_security_status()
        self.after(120, self._poll_queue)
        self.after(200, self._enforce_license_on_startup)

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
        self.site_menu = ctk.CTkOptionMenu(
            cfg,
            values=display_names,
            variable=self.site_var,
            command=self._on_site_changed,
            width=280,
        )
        self.site_menu.grid(row=0, column=1, padx=6, pady=(14, 6), sticky="w")

        # Google Doc URL / ID
        ctk.CTkLabel(cfg, text="Google Doc URL / ID:", font=ctk.CTkFont(weight="bold")).grid(
            row=1, column=0, padx=(16, 10), pady=6, sticky="w"
        )
        self.doc_var = ctk.StringVar(value=os.getenv("GOOGLE_DOC_ID", ""))
        self.doc_entry = ctk.CTkEntry(
            cfg,
            textvariable=self.doc_var,
            placeholder_text="Paste full Google Doc URL or ID",
        )
        self.doc_entry.grid(row=1, column=1, padx=6, pady=6, sticky="ew")

        ctk.CTkButton(cfg, text="Test Access", width=115, command=self._test_access).grid(
            row=1, column=2, padx=(6, 16), pady=6
        )

        # Google Sheet URL / ID
        ctk.CTkLabel(cfg, text="Google Sheet URL / ID:", font=ctk.CTkFont(weight="bold")).grid(
            row=2, column=0, padx=(16, 10), pady=6, sticky="w"
        )
        self.sheet_var = ctk.StringVar(value=os.getenv("GOOGLE_SHEET_ID", ""))
        self.sheet_entry = ctk.CTkEntry(
            cfg,
            textvariable=self.sheet_var,
            placeholder_text="Paste full Google Sheet URL or ID",
        )
        self.sheet_entry.grid(row=2, column=1, padx=6, pady=6, sticky="ew")

        ctk.CTkButton(cfg, text="Open Sheet", width=115, fg_color="#334155", command=self._open_sheet).grid(
            row=2, column=2, padx=(6, 16), pady=6
        )

        # Options Row
        opts = ctk.CTkFrame(cfg, fg_color="transparent")
        opts.grid(row=3, column=0, columnspan=3, padx=16, pady=(6, 14), sticky="ew")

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
        ctk.CTkCheckBox(opts, text="Auto-Retry Failed", variable=self.auto_retry_var).pack(side="left", padx=(0, 12))

        self.dry_run_var = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(opts, text="Dry-Run", variable=self.dry_run_var).pack(side="left", padx=(0, 10))

        ctk.CTkButton(opts, text="Save .env", width=95, fg_color="#0f766e", command=self._save_settings).pack(
            side="right"
        )

        # ── 3. Actions & Progress Card ──
        ctrl = ctk.CTkFrame(self, corner_radius=10)
        ctrl.grid(row=2, column=0, padx=16, pady=6, sticky="ew")
        ctrl.grid_columnconfigure(3, weight=1)

        self.chrome_btn = ctk.CTkButton(
            ctrl,
            text="1. Launch Chrome",
            fg_color="#1d4ed8",
            hover_color="#1e40af",
            width=150,
            height=38,
            command=self._launch_chrome,
        )
        self.chrome_btn.grid(row=0, column=0, padx=(16, 8), pady=12)

        self.start_btn = ctk.CTkButton(
            ctrl,
            text="2. Start Posting",
            fg_color="#15803d",
            hover_color="#166534",
            width=150,
            height=38,
            command=self._start_posting,
        )
        self.start_btn.grid(row=0, column=1, padx=8, pady=12)

        self.stop_btn = ctk.CTkButton(
            ctrl,
            text="Stop",
            fg_color="#b91c1c",
            hover_color="#991b1b",
            width=100,
            height=38,
            state="disabled",
            command=self._stop_posting,
        )
        self.stop_btn.grid(row=0, column=2, padx=8, pady=12)

        self.stats_lbl = ctk.CTkLabel(
            ctrl,
            text="Total: -  |  Done: -  |  Pending: -  |  Posted: 0  |  Failed: 0",
            font=ctk.CTkFont(size=13, weight="bold"),
        )
        self.stats_lbl.grid(row=0, column=3, padx=(12, 16), pady=12, sticky="e")

        self.progress_bar = ctk.CTkProgressBar(ctrl, height=12)
        self.progress_bar.set(0)
        self.progress_bar.grid(row=1, column=0, columnspan=4, padx=16, pady=(0, 12), sticky="ew")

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
        except queue.Empty:
            pass
        self.after(120, self._poll_queue)

    def _set_running_ui(self, running: bool) -> None:
        state = "disabled" if running else "normal"
        self.start_btn.configure(state=state)
        self.site_menu.configure(state=state)
        self.stop_btn.configure(state="normal" if running else "disabled")

    # ── License & Updater ──
    def _enforce_license_on_startup(self) -> None:
        sheet_id = get_license_sheet_id()
        if not sheet_id:
            self.license_verified = True
            self._append_log("🔑 License Mode: Dev Mode (Set LICENSE_SHEET_ID in .env to enable License Lock)")
            return

        saved_key = load_saved_license_key(LICENSE_FILE)
        if saved_key:
            res = verify_license_online(saved_key, SA_PATH, sheet_id=sheet_id)
            if res.valid:
                self.license_verified = True
                self.sec_badge.configure(text=f"🔑 Licensed: {res.user_name}", text_color="#4ade80")
                self._append_log(f"✓ License verified: {res.message}")
                return
            clear_saved_license_key(LICENSE_FILE)
            self._show_license_dialog(initial_error=res.message)
        else:
            self._show_license_dialog(initial_error="")

    def _show_license_dialog(self, initial_error: str = "") -> None:
        self.withdraw()
        dlg = ctk.CTkToplevel(self)
        dlg.title("AutoPoster Pro — License Activation")
        w, h = 460, 270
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
            font=ctk.CTkFont(size=12),
        )
        status_lbl.pack(pady=6)

        def activate() -> None:
            key = key_var.get().strip()
            status_lbl.configure(text="Verifying license...", text_color="#94a3b8")
            dlg.update_idletasks()
            res = verify_license_online(key, SA_PATH)
            if res.valid:
                save_license_key(LICENSE_FILE, key)
                self.license_verified = True
                self.sec_badge.configure(text=f"🔑 Licensed: {res.user_name}", text_color="#4ade80")
                self._append_log(f"✓ License activated: {res.message}")
                dlg.destroy()
                self.deiconify()
                self.lift()
            else:
                status_lbl.configure(text=res.message, text_color="#f87171")

        key_entry.bind("<Return>", lambda _e: activate())
        ctk.CTkButton(dlg, text="Activate License", width=180, command=activate).pack(pady=(8, 14))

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

    def _test_access(self) -> None:
        def worker() -> None:
            try:
                plugin = self._current_plugin()
                doc_id = extract_google_doc_id(self.doc_var.get().strip())
                sheet_id, _ = extract_google_sheet_info(self.sheet_var.get().strip())
                self._emit("log", "Checking Google Doc & Sheet access ...")
                items = load_posts_from_google_doc(doc_id, SA_PATH)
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
                    f"✓ Access OK! Found {len(items)} tabs | {len(posted_ids)} already done on {plugin.info.key} | {len(pending)} pending.",
                )
            except Exception as exc:
                self._emit("log", f"✗ Access check failed: {exc}")

        threading.Thread(target=worker, daemon=True).start()

    def _stop_posting(self) -> None:
        self.stop_event.set()
        self.stop_btn.configure(state="disabled")
        self._append_log("⏹ Stop requested — finishing current step safely ...")

    def _start_posting(self) -> None:
        if self.worker_thread and self.worker_thread.is_alive():
            return

        ok, msg = verify_service_account(SA_PATH)
        if not ok:
            self._append_log(f"✗ {msg}")
            return

        try:
            doc_id, sheet_id = update_env_doc_and_sheet(ENV_PATH, self.doc_var.get(), self.sheet_var.get())
            self.doc_var.set(doc_id)
            self.sheet_var.set(sheet_id)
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
        plugin = self._current_plugin()
        self.stop_event.clear()
        self.progress_bar.set(0)
        self._set_running_ui(True)

        def worker() -> None:
            posted_count = 0
            failed_count = 0
            try:
                log = lambda m: self._emit("log", m)

                # Live remote kill-switch check before starting
                sheet_lic = get_license_sheet_id()
                if sheet_lic:
                    saved_key = load_saved_license_key(LICENSE_FILE)
                    res = verify_license_online(saved_key, SA_PATH, sheet_id=sheet_lic)
                    if not res.valid:
                        self._emit("done", f"🔒 License Blocked/Invalid: {res.message}")
                        return

                log(f"=== Starting {plugin.info.display_name} ({'DRY-RUN' if dry_run else 'LIVE'}) ===")
                items = load_posts_from_google_doc(doc_id, SA_PATH)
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

                self._emit("done", f"=== Finished: ✓ {posted_count} posted, ✗ {failed_count} failed ===")
            except Exception as exc:
                self._emit("done", f"✗ Fatal error: {exc}")

        self.worker_thread = threading.Thread(target=worker, daemon=True)
        self.worker_thread.start()


if __name__ == "__main__":
    app = AutoPosterApp()
    app.mainloop()

