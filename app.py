"""AutoPoster Pro — Professional Desktop Application."""

from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
import time
import tkinter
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
from src.config import (
    PostItem,
    PostResult,
    extract_google_doc_id,
    extract_google_sheet_info,
    filter_items_by_range,
    posted_key,
)
from src.content_sources import load_posts_from_local_folder
from src.google_docs_reader import load_google_doc_posts
from src.google_remote import report_post_error_async
from src.google_sheets_writer import open_sheet_logger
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
    HELLOPOETRY_ACCOUNT_PROFILES,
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
from src.plugin_sync import sync_plugins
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


# ── Colourful theme (light, dark) pairs ──
FONT = "Segoe UI"
C_BG = ("#f3f4fb", "#0e1120")
C_CARD = ("#ffffff", "#171b2f")
C_FIELD = ("#f5f6fb", "#10142a")
C_BORDER = ("#e2e5f1", "#262b45")
C_HOVER = ("#e8eaf6", "#222844")
C_TEXT = ("#1b1e2e", "#e8eaf6")
C_MUTED = ("#6b7090", "#8f94b8")
C_HEADER = ("#6d28d9", "#4c1d95")

# Solid colour: (base, hover)
PALETTE = {
    "blue": ("#2563eb", "#1d4ed8"),
    "violet": ("#7c3aed", "#6d28d9"),
    "magenta": ("#db2777", "#be185d"),
    "aqua": ("#0891b2", "#0e7490"),
    "green": ("#16a34a", "#15803d"),
    "red": ("#dc2626", "#b91c1c"),
    "amber": ("#d97706", "#b45309"),
    "orange": ("#ea580c", "#c2410c"),
}

# Soft tint: (background, foreground), each a (light, dark) pair
TINTS = {
    "blue": (("#dbeafe", "#172554"), ("#1d4ed8", "#93c5fd")),
    "violet": (("#ede9fe", "#2e1065"), ("#6d28d9", "#c4b5fd")),
    "magenta": (("#fce7f3", "#500724"), ("#be185d", "#f9a8d4")),
    "aqua": (("#cffafe", "#083344"), ("#0e7490", "#67e8f9")),
    "green": (("#dcfce7", "#052e16"), ("#15803d", "#86efac")),
    "red": (("#fee2e2", "#450a0a"), ("#b91c1c", "#fca5a5")),
    "amber": (("#fef3c7", "#451a03"), ("#b45309", "#fcd34d")),
    "orange": (("#ffedd5", "#431407"), ("#c2410c", "#fdba74")),
}

LOG_TAG_COLORS = {
    "time": ("#9ca3af", "#5b6082"),
    "text": ("#1b1e2e", "#d6d9ee"),
    "ok": ("#15803d", "#4ade80"),
    "err": ("#b91c1c", "#f87171"),
    "warn": ("#b45309", "#fbbf24"),
    "info": ("#1d4ed8", "#93c5fd"),
}


class NavItem(ctk.CTkFrame):
    """Sidebar entry: coloured icon tile + label; collapses to icon-only on narrow windows."""

    def __init__(self, master, glyph: str, text: str, color: str, command, active: bool = False) -> None:
        super().__init__(master, fg_color=TINTS["violet"][0] if active else "transparent", corner_radius=10)
        self._command = command
        self._enabled = True
        self._text = text
        tint, fg = TINTS[color]
        self._icon = ctk.CTkLabel(
            self, text=glyph, width=30, height=30, corner_radius=8,
            fg_color=PALETTE[color][0] if active else tint,
            text_color="#ffffff" if active else fg,
            font=ctk.CTkFont(family=FONT, size=15, weight="bold"),
        )
        self._icon.pack(side="left", padx=(6, 8), pady=4)
        self._label = ctk.CTkLabel(
            self, text=text, anchor="w", text_color=C_TEXT,
            font=ctk.CTkFont(family=FONT, size=13, weight="bold" if active else "normal"),
        )
        self._label.pack(side="left", fill="x", expand=True)
        self._active = active
        cursor = "hand2" if command else "arrow"
        tkinter.Frame.configure(self, cursor=cursor)
        for w in (self._icon, self._label):
            w.configure(cursor=cursor)
        for w in (self, self._icon, self._label):
            w.bind("<Button-1>", self._on_click)
            w.bind("<Enter>", self._on_enter)
            w.bind("<Leave>", self._on_leave)

    def _on_click(self, _event=None) -> None:
        if self._enabled and self._command:
            self._command()

    def _on_enter(self, _event=None) -> None:
        if self._enabled and not self._active and self._command:
            super().configure(fg_color=C_HOVER)

    def _on_leave(self, _event=None) -> None:
        if not self._active:
            super().configure(fg_color="transparent")

    def set_compact(self, compact: bool) -> None:
        if compact:
            self._label.pack_forget()
            self._icon.pack_configure(padx=(9, 9))
        else:
            self._icon.pack_configure(padx=(6, 8))
            self._label.pack(side="left", fill="x", expand=True)

    def configure(self, require_redraw: bool = False, **kwargs) -> None:  # type: ignore[override]
        state = kwargs.pop("state", None)
        if state is not None:
            self._enabled = state != "disabled"
            self._label.configure(text_color=C_TEXT if self._enabled else C_MUTED)
            self._icon.configure(cursor="hand2" if self._enabled and self._command else "arrow")
        if kwargs:
            super().configure(require_redraw=require_redraw, **kwargs)


class AutoPosterApp(ctk.CTk):
    """Main Desktop GUI for AutoPoster Pro."""

    def __init__(self) -> None:
        super().__init__()
        load_dotenv(ENV_PATH)
        self.app_version = f"v{get_local_version(ROOT)}"

        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")

        self.title(f"AutoPoster Pro {self.app_version} — Multi-Site Content Automation")
        self.geometry("1180x780")
        self.minsize(760, 600)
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
        self.after(2500, self._check_update_on_startup)
        self.after(30000, self._periodic_license_check)

    def _build_ui(self) -> None:
        self.configure(fg_color=C_BG)
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(1, weight=1)

        self._compact_nav: bool | None = None
        self._layout_job: str | None = None
        self._log_lines: list[tuple[str, str, str]] = []
        self._log_filter = "All"

        # ── 1. Header (purple band) ──
        header = ctk.CTkFrame(self, corner_radius=0, fg_color=C_HEADER, height=58)
        header.grid(row=0, column=0, columnspan=2, sticky="ew")
        header.grid_columnconfigure(1, weight=1)

        self.logo_img = None
        if LOGO_PNG.exists():
            try:
                from PIL import Image

                pil_img = Image.open(LOGO_PNG)
                self.logo_img = ctk.CTkImage(light_image=pil_img, dark_image=pil_img, size=(30, 30))
            except Exception:
                self.logo_img = None

        brand = ctk.CTkFrame(header, fg_color="transparent")
        brand.grid(row=0, column=0, padx=(16, 8), pady=10, sticky="w")
        ctk.CTkLabel(
            brand,
            text="  AutoPoster Pro" if self.logo_img else "🚀 AutoPoster Pro",
            image=self.logo_img,
            compound="left",
            text_color="#ffffff",
            font=ctk.CTkFont(family=FONT, size=19, weight="bold"),
        ).pack(side="left")
        ctk.CTkLabel(
            brand,
            text=f" {self.app_version} ",
            fg_color=("#ede9fe", "#2e1065"),
            text_color=("#5b21b6", "#ddd6fe"),
            corner_radius=10,
            font=ctk.CTkFont(family=FONT, size=11, weight="bold"),
        ).pack(side="left", padx=(10, 0))

        self.sec_badge = ctk.CTkLabel(
            header,
            text="Checking security...",
            fg_color=("#7c3aed", "#4c1d95"),
            corner_radius=12,
            text_color="#e9d5ff",
            font=ctk.CTkFont(family=FONT, size=12, weight="bold"),
        )
        self.sec_badge.grid(row=0, column=1, padx=8, pady=12, sticky="e", ipadx=8)

        self.update_btn = ctk.CTkButton(
            header,
            text="Check Update",
            width=112,
            height=30,
            corner_radius=8,
            fg_color=("#7c3aed", "#6d28d9"),
            hover_color=("#8b5cf6", "#7c3aed"),
            font=ctk.CTkFont(family=FONT, size=12, weight="bold"),
            command=self._check_update_clicked,
        )
        self.update_btn.grid(row=0, column=2, padx=4, pady=12, sticky="e")

        self.theme_switch = ctk.CTkSegmentedButton(
            header,
            values=["Dark", "Light"],
            command=self._on_theme_changed,
            width=110,
            height=30,
            fg_color=("#5b21b6", "#3b0764"),
            selected_color=("#a78bfa", "#7c3aed"),
            selected_hover_color=("#8b5cf6", "#6d28d9"),
            unselected_color=("#5b21b6", "#3b0764"),
            unselected_hover_color=("#6d28d9", "#4c1d95"),
            text_color="#ffffff",
            font=ctk.CTkFont(family=FONT, size=12, weight="bold"),
        )
        self.theme_switch.set("Dark")
        self.theme_switch.grid(row=0, column=3, padx=(4, 16), pady=12, sticky="e")

        # ── 2. Sidebar ──
        self.sidebar = ctk.CTkFrame(self, corner_radius=0, fg_color=C_CARD, border_width=0, width=200)
        self.sidebar.grid(row=1, column=0, sticky="nsw")
        self.sidebar.grid_propagate(False)
        self.sidebar.grid_columnconfigure(0, weight=1)

        self._nav_sections: list[ctk.CTkLabel] = []
        self._nav_items: list[NavItem] = []
        nav_row = 0

        def section(text: str) -> None:
            nonlocal nav_row
            lbl = ctk.CTkLabel(
                self.sidebar,
                text=text.upper(),
                anchor="w",
                text_color=C_MUTED,
                font=ctk.CTkFont(family=FONT, size=10, weight="bold"),
            )
            lbl.full_text = text.upper()  # type: ignore[attr-defined]
            lbl.grid(row=nav_row, column=0, padx=18, pady=(14 if nav_row else 12, 2), sticky="ew")
            self._nav_sections.append(lbl)
            nav_row += 1

        def item(glyph: str, text: str, color: str, command, active: bool = False) -> NavItem:
            nonlocal nav_row
            nav = NavItem(self.sidebar, glyph, text, color, command, active=active)
            nav.grid(row=nav_row, column=0, padx=8, pady=1, sticky="ew")
            self._nav_items.append(nav)
            nav_row += 1
            return nav

        section("Posting")
        item("▶", "Single site", "violet", None, active=True)
        self.multi_btn = item("⧉", "Multi-site blast", "magenta", self._open_multi_blast_dialog)
        self.verify_btn = item("✓", "Verify links", "aqua", self._verify_links_clicked)
        section("Tools")
        self.find_sites_btn = item("⌕", "Find sites (1h)", "blue", self._open_find_sites_dialog)
        self.find_form_btn = item("☰", "Find form", "orange", self._open_reverse_form_dialog)
        self.teach_btn = item("+", "Teach website", "green", self._open_teach_dialog)
        self.index_btn = item("⚡", "Index boost (soon)", "amber", None)
        self.index_btn.configure(state="disabled")

        self.sidebar.grid_rowconfigure(nav_row, weight=1)
        self._nav_footer = ctk.CTkLabel(
            self.sidebar,
            text=f"AutoPoster Pro {self.app_version}",
            text_color=C_MUTED,
            font=ctk.CTkFont(family=FONT, size=11),
        )
        self._nav_footer.grid(row=nav_row + 1, column=0, padx=12, pady=12, sticky="s")

        # ── 3. Main area ──
        # Layout: settings cards live in a scrollable panel so nothing is ever cut off;
        # the status panel (tiles + buttons) and the log sit beside it on wide windows
        # and below it on narrow ones (see _apply_responsive_layout).
        main = ctk.CTkFrame(self, corner_radius=0, fg_color="transparent")
        main.grid(row=1, column=1, sticky="nsew", padx=(14, 16), pady=(12, 14))
        self.main_area = main
        self._wide_layout: bool | None = None

        settings = ctk.CTkScrollableFrame(
            main, fg_color="transparent", corner_radius=0, height=430,
            scrollbar_button_color=C_BORDER, scrollbar_button_hover_color=C_MUTED,
        )
        settings.grid_columnconfigure(0, weight=1)
        self._settings_panel = settings
        status = ctk.CTkFrame(main, fg_color="transparent")
        status.grid_columnconfigure(0, weight=1)
        self._status_panel = status

        # Card 1 — Website
        card1, body1 = self._make_card(settings, 0, "1", "Website", "blue")
        body1.grid_columnconfigure(0, weight=1)
        display_names = list(self.plugin_names.keys())
        self.site_var = ctk.StringVar(value=display_names[0] if display_names else "")
        self.site_menu = ctk.CTkOptionMenu(
            body1,
            values=display_names,
            variable=self.site_var,
            command=self._on_site_changed,
            height=36,
            corner_radius=8,
            fg_color=C_FIELD,
            button_color=PALETTE["blue"][0],
            button_hover_color=PALETTE["blue"][1],
            text_color=C_TEXT,
            dropdown_font=ctk.CTkFont(family=FONT, size=13),
            font=ctk.CTkFont(family=FONT, size=13),
        )
        self.chrome_btn = self._solid_button(body1, "🌐  Launch Chrome", "blue", self._launch_chrome, width=150)
        self.del_custom_btn = self._soft_button(body1, "Delete custom", "red", self._delete_custom_site, width=120)
        self._card1_body = body1

        # Card 2 — Content
        card2, body2 = self._make_card(settings, 1, "2", "Content", "violet")
        body2.grid_columnconfigure(1, weight=1)
        head2 = card2.header_right  # type: ignore[attr-defined]

        self.source_mode_var = ctk.StringVar(value="Google Doc")
        src_row = ctk.CTkFrame(head2, fg_color="transparent")
        src_row.pack(side="right")
        self.source_seg = ctk.CTkSegmentedButton(
            src_row,
            values=["Google Doc", "Local Folder"],
            variable=self.source_mode_var,
            command=self._on_source_changed,
            height=28,
            selected_color=PALETTE["violet"][0],
            selected_hover_color=PALETTE["violet"][1],
            font=ctk.CTkFont(family=FONT, size=12, weight="bold"),
        )
        self.source_action_btn = self._soft_button(src_row, "📁 Browse folder", "aqua", self._on_source_action, width=130)
        self.source_seg.pack(side="right")
        self.local_folder_var = ctk.StringVar(value=os.getenv("LOCAL_FOLDER_PATH", ""))

        self.doc_lbl = ctk.CTkLabel(
            body2, text="Google Doc URL / ID:", anchor="w", text_color=C_MUTED,
            font=ctk.CTkFont(family=FONT, size=12, weight="bold"),
        )
        self.doc_lbl.grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 3))
        self.doc_var = ctk.StringVar(value=os.getenv("GOOGLE_DOC_ID", ""))
        self.doc_entry = self._entry(body2, self.doc_var, "Paste full Google Doc URL or ID")
        self.doc_entry.grid(row=1, column=0, columnspan=2, sticky="ew", padx=(0, 8))
        self._solid_button(body2, "Test access", "violet", self._test_access, width=118).grid(row=1, column=2, sticky="e")

        ctk.CTkLabel(
            body2, text="Google Sheet URL / ID (live URLs):", anchor="w", text_color=C_MUTED,
            font=ctk.CTkFont(family=FONT, size=12, weight="bold"),
        ).grid(row=2, column=0, columnspan=3, sticky="w", pady=(10, 3))
        self.sheet_var = ctk.StringVar(value=os.getenv("GOOGLE_SHEET_ID", ""))
        self.sheet_entry = self._entry(body2, self.sheet_var, "Paste full Google Sheet URL or ID")
        self.sheet_entry.grid(row=3, column=0, columnspan=2, sticky="ew", padx=(0, 8))
        self._soft_button(body2, "📊 Open sheet", "green", self._open_sheet, width=118).grid(row=3, column=2, sticky="e")

        self.ig_media_lbl = ctk.CTkLabel(
            body2, text="Instagram Image / Folder:", anchor="w", text_color=C_MUTED,
            font=ctk.CTkFont(family=FONT, size=12, weight="bold"),
        )
        self.ig_media_var = ctk.StringVar(value=os.getenv("INSTAGRAM_MEDIA_PATH", ""))
        self.ig_media_entry = self._entry(body2, self.ig_media_var, "Select 1 flyer image (.jpg/.png) or folder of images")
        self.ig_media_btns = ctk.CTkFrame(body2, fg_color="transparent")
        self._soft_button(self.ig_media_btns, "🖼 Image", "blue", self._pick_ig_image, width=62).pack(side="left", padx=(0, 4))
        self._soft_button(self.ig_media_btns, "📁 Folder", "aqua", self._pick_ig_folder, width=66).pack(side="left")
        default_plugin = self._current_plugin()
        self._update_instagram_media_visibility(default_plugin.info.key)

        # Card 3 — Options (reflows on resize)
        card3, body3 = self._make_card(settings, 2, "3", "Options", "amber")
        self._solid_button(card3.header_right, "💾 Save", "aqua", self._save_settings, width=84, height=28).pack(  # type: ignore[attr-defined]
            side="right"
        )
        self.delay_var = ctk.StringVar(value=str(int(default_plugin.info.default_delay)))
        self.from_tab_var = ctk.StringVar(value="0")
        self.to_tab_var = ctk.StringVar(value="0")
        self.port_var = ctk.StringVar(value="9222")
        self.auto_retry_var = ctk.BooleanVar(value=False)
        self.verify_after_var = ctk.BooleanVar(value=False)
        self.sound_var = ctk.BooleanVar(value=True)
        self.dry_run_var = ctk.BooleanVar(value=False)

        self._option_widgets = [
            self._option_field(body3, "Delay (s)", self.delay_var, "orange"),
            self._option_field(body3, "From tab", self.from_tab_var, "blue"),
            self._option_field(body3, "To (0=all)", self.to_tab_var, "blue"),
            self._option_field(body3, "Port", self.port_var, "aqua"),
            self._option_switch(body3, "Auto-retry", self.auto_retry_var, "violet"),
            self._option_switch(body3, "Verify after", self.verify_after_var, "aqua"),
            self._option_switch(body3, "Sound", self.sound_var, "magenta"),
            self._option_switch(body3, "Dry-run", self.dry_run_var, "amber"),
        ]
        self._options_body = body3
        self._options_cols = 0

        # Stat tiles
        stats = ctk.CTkFrame(status, fg_color="transparent")
        stats.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        self._stats_frame = stats
        self._stat_values: dict[str, ctk.CTkLabel] = {}
        self._stat_tiles: list[ctk.CTkFrame] = []
        for name, color in (("Total", "blue"), ("Done", "violet"), ("Pending", "amber"), ("Posted", "green"), ("Failed", "red")):
            tint, fg = TINTS[color]
            tile = ctk.CTkFrame(stats, fg_color=tint, corner_radius=12)
            ctk.CTkLabel(
                tile, text=name.upper(), text_color=fg, anchor="w", height=20,
                font=ctk.CTkFont(family=FONT, size=11, weight="bold"),
            ).pack(side="left", padx=(12, 4), pady=8)
            val = ctk.CTkLabel(
                tile, text="-" if name in ("Total", "Done", "Pending") else "0", text_color=fg, anchor="e", height=28,
                font=ctk.CTkFont(family=FONT, size=20, weight="bold"),
            )
            val.pack(side="right", padx=(4, 12), pady=6)
            self._stat_values[name] = val
            self._stat_tiles.append(tile)
        self._stats_cols = 0

        # Actions + progress
        actions = ctk.CTkFrame(status, fg_color="transparent")
        actions.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        actions.grid_columnconfigure(2, weight=1)
        self.start_btn = self._solid_button(actions, "▶  Start posting", "green", self._start_posting, width=170, height=42)
        self.start_btn.grid(row=0, column=0, padx=(0, 8), sticky="w")
        self.stop_btn = self._solid_button(actions, "■  Stop", "red", self._stop_posting, width=100, height=42)
        self.stop_btn.configure(state="disabled")
        self.stop_btn.grid(row=0, column=1, sticky="w")
        self.progress_lbl = ctk.CTkLabel(
            actions, text="Ready", text_color=C_MUTED, anchor="e",
            font=ctk.CTkFont(family=FONT, size=12, weight="bold"),
        )
        self.progress_lbl.grid(row=0, column=2, sticky="e")
        self.progress_bar = ctk.CTkProgressBar(
            actions, height=10, corner_radius=5,
            fg_color=C_FIELD, progress_color=PALETTE["green"][0],
        )
        self.progress_bar.set(0)
        self.progress_bar.grid(row=1, column=0, columnspan=3, sticky="ew", pady=(10, 0))

        # Activity log
        log_card = ctk.CTkFrame(main, fg_color=C_CARD, corner_radius=14, border_width=1, border_color=C_BORDER)
        self._log_card = log_card
        log_card.grid_columnconfigure(0, weight=1)
        log_card.grid_rowconfigure(1, weight=1)
        ctk.CTkLabel(
            log_card, text="▣  Activity log", text_color=PALETTE["violet"][0], anchor="w",
            font=ctk.CTkFont(family=FONT, size=14, weight="bold"),
        ).grid(row=0, column=0, padx=14, pady=(10, 4), sticky="w")
        log_tools = ctk.CTkFrame(log_card, fg_color="transparent")
        log_tools.grid(row=0, column=1, padx=14, pady=(10, 4), sticky="e")
        self.log_filter_seg = ctk.CTkSegmentedButton(
            log_tools,
            values=["All", "Errors"],
            command=self._on_log_filter,
            height=26,
            selected_color=PALETTE["violet"][0],
            selected_hover_color=PALETTE["violet"][1],
            font=ctk.CTkFont(family=FONT, size=12, weight="bold"),
        )
        self.log_filter_seg.set("All")
        self.log_filter_seg.pack(side="left", padx=(0, 8))
        self._soft_button(log_tools, "🗑 Clear", "red", self._clear_log, width=78, height=26).pack(side="left")

        self.log_box = ctk.CTkTextbox(
            log_card,
            font=ctk.CTkFont(family="Consolas", size=12),
            wrap="word",
            state="disabled",
            fg_color=C_FIELD,
            text_color=C_TEXT,
            corner_radius=10,
        )
        self.log_box.grid(row=1, column=0, columnspan=2, padx=12, pady=(4, 12), sticky="nsew")
        self._apply_log_tag_colors()

        self.bind("<Configure>", self._on_window_resize, add="+")
        self.after(50, self._apply_responsive_layout)

    # ── UI building helpers ──
    def _make_card(self, parent, row: int, number: str, title: str, color: str):
        accent = PALETTE[color][0]
        card = ctk.CTkFrame(parent, fg_color=C_CARD, corner_radius=14, border_width=1, border_color=C_BORDER)
        card.grid(row=row, column=0, sticky="ew", pady=(0, 10))
        card.grid_columnconfigure(0, weight=1)
        head = ctk.CTkFrame(card, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", padx=14, pady=(10, 6))
        ctk.CTkLabel(
            head, text=number, width=24, height=24, corner_radius=12, fg_color=accent,
            text_color="#ffffff", font=ctk.CTkFont(family=FONT, size=12, weight="bold"),
        ).pack(side="left")
        ctk.CTkLabel(
            head, text=f"  {title}", text_color=C_TEXT,
            font=ctk.CTkFont(family=FONT, size=14, weight="bold"),
        ).pack(side="left")
        right = ctk.CTkFrame(head, fg_color="transparent", height=28)
        right.pack(side="right", fill="x", expand=True)
        card.header_right = right  # type: ignore[attr-defined]
        body = ctk.CTkFrame(card, fg_color="transparent")
        body.grid(row=1, column=0, sticky="ew", padx=14, pady=(0, 12))
        # Thin coloured accent strip on the left edge of the card
        ctk.CTkFrame(card, width=4, corner_radius=2, fg_color=accent).place(x=3, rely=0.18, relheight=0.64)
        return card, body

    def _solid_button(self, parent, text: str, color: str, command, width: int = 120, height: int = 36):
        base, hover = PALETTE[color]
        return ctk.CTkButton(
            parent, text=text, width=width, height=height, corner_radius=8,
            fg_color=base, hover_color=hover, text_color="#ffffff",
            text_color_disabled=("#e5e7eb", "#9ca3af"),
            font=ctk.CTkFont(family=FONT, size=13, weight="bold"), command=command,
        )

    def _soft_button(self, parent, text: str, color: str, command, width: int = 120, height: int = 36):
        tint, fg = TINTS[color]
        return ctk.CTkButton(
            parent, text=text, width=width, height=height, corner_radius=8,
            fg_color=tint, hover_color=C_HOVER, text_color=fg,
            font=ctk.CTkFont(family=FONT, size=12, weight="bold"), command=command,
        )

    def _entry(self, parent, var, placeholder: str):
        return ctk.CTkEntry(
            parent, textvariable=var, placeholder_text=placeholder, height=36, corner_radius=8,
            fg_color=C_FIELD, border_color=C_BORDER, text_color=C_TEXT,
            font=ctk.CTkFont(family=FONT, size=13),
        )

    def _option_field(self, parent, label: str, var, color: str):
        tint, fg = TINTS[color]
        box = ctk.CTkFrame(parent, fg_color=tint, corner_radius=10)
        box.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            box, text=label, text_color=fg, anchor="w",
            font=ctk.CTkFont(family=FONT, size=12, weight="bold"),
        ).grid(row=0, column=0, padx=(10, 4), pady=6, sticky="w")
        ctk.CTkEntry(
            box, textvariable=var, width=50, height=28, corner_radius=6, justify="center",
            fg_color=C_CARD, border_color=C_BORDER, text_color=C_TEXT,
            font=ctk.CTkFont(family=FONT, size=13, weight="bold"),
        ).grid(row=0, column=1, padx=(0, 6), pady=5, sticky="e")
        return box

    def _option_switch(self, parent, label: str, var, color: str):
        tint, fg = TINTS[color]
        box = ctk.CTkFrame(parent, fg_color=tint, corner_radius=10)
        ctk.CTkSwitch(
            box, text=label, variable=var, onvalue=True, offvalue=False,
            progress_color=PALETTE[color][0], text_color=fg, switch_width=36, switch_height=18,
            font=ctk.CTkFont(family=FONT, size=12, weight="bold"),
        ).pack(fill="x", padx=10, pady=8)
        return box

    # ── Responsive layout ──
    def _on_window_resize(self, event) -> None:
        if event.widget is not self:
            return
        if self._layout_job:
            self.after_cancel(self._layout_job)
        self._layout_job = self.after(60, self._apply_responsive_layout)

    def _apply_responsive_layout(self) -> None:
        self._layout_job = None
        try:
            scale = float(self._get_window_scaling())
        except Exception:
            scale = 1.0
        # Work in logical (DPI-independent) pixels so 125%/150% Windows scaling behaves the same
        width = self.winfo_width() / max(scale, 0.5)
        if width <= 1:
            return

        compact = width < 1080
        self.sec_badge.grid() if width >= 900 else self.sec_badge.grid_remove()
        if compact != self._compact_nav:
            self._compact_nav = compact
            self.sidebar.configure(width=64 if compact else 200)
            for nav in self._nav_items:
                nav.set_compact(compact)
            for lbl in self._nav_sections:
                lbl.configure(text="•" if compact else lbl.full_text)  # type: ignore[attr-defined]
                lbl.grid_configure(padx=4 if compact else 18)
            if compact:
                self._nav_footer.grid_remove()
            else:
                self._nav_footer.grid()

        main_w = max(320, width - (64 if compact else 200) - 30)

        # Wide: settings | (tiles + buttons + log)   Narrow: settings / tiles + buttons / log
        wide = main_w >= 1150
        if wide != self._wide_layout:
            self._wide_layout = wide
            main = self.main_area
            for w in (self._settings_panel, self._status_panel, self._log_card):
                w.grid_forget()
            for i in range(3):
                main.grid_rowconfigure(i, weight=0, minsize=0)
                main.grid_columnconfigure(i, weight=0, uniform="")
            if wide:
                main.grid_columnconfigure(0, weight=1, uniform="half")
                main.grid_columnconfigure(1, weight=1, uniform="half")
                main.grid_rowconfigure(1, weight=1)
                self._settings_panel.grid(row=0, column=0, rowspan=2, sticky="nsew", padx=(0, 12))
                self._status_panel.grid(row=0, column=1, sticky="ew")
                self._log_card.grid(row=1, column=1, sticky="nsew")
            else:
                main.grid_columnconfigure(0, weight=1)
                main.grid_rowconfigure(0, weight=3, minsize=150)
                main.grid_rowconfigure(2, weight=1, minsize=170)
                self._settings_panel.grid(row=0, column=0, sticky="nsew", pady=(0, 10))
                self._status_panel.grid(row=1, column=0, sticky="ew")
                self._log_card.grid(row=2, column=0, sticky="nsew")
        settings_w = (main_w - 12) / 2 if wide else main_w
        status_w = settings_w

        # Website card: put buttons under the dropdown on narrow windows
        body1 = self._card1_body
        for w in (self.site_menu, self.chrome_btn, self.del_custom_btn):
            w.grid_forget()
        if settings_w >= 540:
            self.site_menu.grid(row=0, column=0, sticky="ew", padx=(0, 8))
            self.chrome_btn.grid(row=0, column=1, padx=(0, 8))
            self.del_custom_btn.grid(row=0, column=2)
        else:
            self.site_menu.grid(row=0, column=0, columnspan=3, sticky="ew", pady=(0, 8))
            self.chrome_btn.grid(row=1, column=0, sticky="w")
            self.del_custom_btn.grid(row=1, column=1, sticky="w", padx=(8, 0))
        body1.grid_columnconfigure(0, weight=1)

        # Options: 8 / 4 / 2 per row
        cols = 8 if settings_w >= 1300 else 4 if settings_w >= 560 else 2
        if cols != self._options_cols:
            self._options_cols = cols
            body = self._options_body
            for c in range(8):
                body.grid_columnconfigure(c, weight=0, uniform="")
            for c in range(cols):
                body.grid_columnconfigure(c, weight=1, uniform="opt")
            for idx, w in enumerate(self._option_widgets):
                w.grid_forget()
                w.grid(row=idx // cols, column=idx % cols, padx=3, pady=3, sticky="ew")

        # Stat tiles: 5 or 3 per row
        scols = 5 if status_w >= 520 else 3
        if scols != self._stats_cols:
            self._stats_cols = scols
            for c in range(5):
                self._stats_frame.grid_columnconfigure(c, weight=0, uniform="")
            for c in range(scols):
                self._stats_frame.grid_columnconfigure(c, weight=1, uniform="stat")
            for idx, tile in enumerate(self._stat_tiles):
                tile.grid_forget()
                tile.grid(row=idx // scols, column=idx % scols, padx=4, pady=4, sticky="ew")

    def _on_theme_changed(self, value: str) -> None:
        ctk.set_appearance_mode(value.lower())
        self.after(50, self._apply_log_tag_colors)

    # ── Log helpers ──
    def _apply_log_tag_colors(self) -> None:
        dark = ctk.get_appearance_mode().lower() == "dark"
        idx = 1 if dark else 0
        for tag, pair in LOG_TAG_COLORS.items():
            self.log_box.tag_config(tag, foreground=pair[idx])

    @staticmethod
    def _classify_log(text: str) -> str:
        low = text.lower()
        stripped = text.strip()
        if stripped.startswith("✗") or "failed" in low or "error" in low:
            return "err"
        if any(tok in low for tok in ("captcha", "⚠", "not logged in", "🔐", "bot challenge", "limit", "waiting")):
            return "warn"
        if stripped.startswith(("✓", "🆕", "🔑")) or "posted" in low or "-> http" in low:
            return "ok"
        if stripped.startswith(("[", "🚀", "🔄", "👤", "🌐")):
            return "info"
        return "text"

    def _render_log_line(self, stamp: str, text: str, tag: str) -> None:
        self.log_box.insert("end", f"{stamp}  ", "time")
        self.log_box.insert("end", text + "\n", tag)

    def _on_log_filter(self, value: str) -> None:
        self._log_filter = value
        self.log_box.configure(state="normal")
        self.log_box.delete("1.0", "end")
        for stamp, text, tag in self._log_lines:
            if value == "All" or tag in ("err", "warn"):
                self._render_log_line(stamp, text, tag)
        self.log_box.see("end")
        self.log_box.configure(state="disabled")

    def _update_stats(self, total, done, pending, posted, failed) -> None:
        for name, val in (("Total", total), ("Done", done), ("Pending", pending), ("Posted", posted), ("Failed", failed)):
            self._stat_values[name].configure(text=str(val))
        if isinstance(pending, int) and pending > 0:
            finished = posted + failed
            frac = min(1.0, finished / pending)
            self.progress_bar.set(frac)
            self.progress_lbl.configure(text=f"{finished} of {pending} processed  ·  {int(frac * 100)}%")
        else:
            self.progress_lbl.configure(text="Nothing pending" if pending == 0 else "Ready")

    # ── Helpers ──
    def _current_plugin(self):
        key = self.plugin_names[self.site_var.get()]
        return self.plugins[key]

    def _media_env_key(self, site_key: str | None = None) -> str:
        key = site_key or self._current_plugin().info.key
        if key == "archive_org":
            return "ARCHIVE_PDF_IMAGE_PATH"
        if key == "pinterest":
            return "PINTEREST_MEDIA_PATH"
        return "INSTAGRAM_MEDIA_PATH"

    def _update_instagram_media_visibility(self, site_key: str | None = None) -> None:
        key = site_key or self._current_plugin().info.key
        if key in ("instagram", "archive_org", "pinterest"):
            if key == "archive_org":
                self.ig_media_lbl.configure(text="Archive.org PDF Image (Optional — 1 Image or Folder):")
                self.ig_media_var.set(os.getenv("ARCHIVE_PDF_IMAGE_PATH", ""))
            elif key == "pinterest":
                self.ig_media_lbl.configure(text="Pinterest Pin Image / Folder:")
                self.ig_media_var.set(os.getenv("PINTEREST_MEDIA_PATH", ""))
            else:
                self.ig_media_lbl.configure(text="Instagram Image / Folder:")
                self.ig_media_var.set(os.getenv("INSTAGRAM_MEDIA_PATH", ""))
            self.ig_media_lbl.grid(row=4, column=0, columnspan=3, sticky="w", pady=(10, 3))
            self.ig_media_entry.grid(row=5, column=0, columnspan=2, sticky="ew", padx=(0, 8))
            self.ig_media_btns.grid(row=5, column=2, sticky="e")
        else:
            self.ig_media_lbl.grid_remove()
            self.ig_media_entry.grid_remove()
            self.ig_media_btns.grid_remove()

    def _set_ig_media_path(self, chosen: str) -> None:
        self.ig_media_var.set(chosen)
        env_key = self._media_env_key()
        os.environ[env_key] = chosen
        try:
            set_key(str(ENV_PATH), env_key, chosen)
        except Exception:
            pass

    def _pick_ig_image(self) -> None:
        chosen = filedialog.askopenfilename(
            title="Select Banner / Flyer Image",
            filetypes=[("Image files", "*.jpg *.jpeg *.png *.webp"), ("All files", "*.*")],
        )
        if chosen:
            self._set_ig_media_path(chosen)
            self._append_log(f"✓ Selected Image: {chosen}")

    def _pick_ig_folder(self) -> None:
        chosen = filedialog.askdirectory(title="Select Folder of Images")
        if chosen:
            self._set_ig_media_path(chosen)
            self._append_log(f"✓ Selected Image Folder: {chosen}")

    def _on_site_changed(self, _value: str) -> None:
        plugin = self._current_plugin()
        self.delay_var.set(str(int(plugin.info.default_delay)))
        self._update_instagram_media_visibility(plugin.info.key)
        self._append_log(f"Selected site: {plugin.info.display_name} ({plugin.info.notes})")

    def _check_security_status(self) -> None:
        ok, msg = verify_service_account(SA_PATH)
        if ok:
            self.sec_badge.configure(text=f"🔒 {msg}", text_color="#4ade80")
        else:
            self.sec_badge.configure(text=f"⚠️ {msg}", text_color="#f87171")

    def _append_log(self, text: str) -> None:
        stamp = time.strftime("%H:%M:%S")
        tag = self._classify_log(text)
        self._log_lines.append((stamp, text, tag))
        if len(self._log_lines) > 5000:
            self._log_lines = self._log_lines[-4000:]
        if self._log_filter == "All" or tag in ("err", "warn"):
            self.log_box.configure(state="normal")
            self._render_log_line(stamp, text, tag)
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
        self._log_lines.clear()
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
                    self._update_stats(total, done, pending, posted, failed)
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
                        notice = str(getattr(res, "notice", "") or "").strip()
                        if notice and notice != getattr(self, "_last_notice_shown", ""):
                            self._last_notice_shown = notice
                            self._append_log(f"📢 Admin Notice: {notice}")
                            self._show_admin_notice_popup(notice)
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

    def _show_admin_notice_popup(self, notice: str) -> None:
        dlg = ctk.CTkToplevel(self)
        dlg.title("Notice from Admin")
        dlg.geometry("430x210")
        dlg.resizable(False, False)
        dlg.transient(self)
        ctk.CTkLabel(
            dlg,
            text="📢 Announcement",
            font=ctk.CTkFont(size=16, weight="bold"),
        ).pack(pady=(16, 8))
        ctk.CTkLabel(
            dlg,
            text=notice,
            wraplength=390,
            justify="center",
            font=ctk.CTkFont(size=13),
        ).pack(padx=18, pady=6)
        ctk.CTkButton(dlg, text="OK", width=110, command=dlg.destroy).pack(pady=(12, 16))

    def _apply_plugin_sync_result(self, sync_res) -> None:
        if sync_res.rejected:
            self._append_log(f"⚠ Rejected unverified plugin(s): {', '.join(sync_res.rejected)}")
        if sync_res.changed:
            self._reload_plugins()
            parts: list[str] = []
            if sync_res.updated:
                parts.append(f"{len(sync_res.updated)} updated")
            if sync_res.removed:
                parts.append(f"{len(sync_res.removed)} removed")
            if parts:
                self._append_log(f"⚡ Instant plugin sync: {', '.join(parts)} (ready to use!)")

    def _check_update_clicked(self) -> None:
        self.update_btn.configure(state="disabled", text="Checking...")

        def worker() -> None:
            sync_res = sync_plugins(ROOT)
            info = check_for_updates(ROOT)

            def on_ui() -> None:
                self._apply_plugin_sync_result(sync_res)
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

    def _check_update_on_startup(self) -> None:
        """On launch, silently sync plugins and check for app updates."""

        def worker() -> None:
            sync_res = sync_plugins(ROOT)
            info = check_for_updates(ROOT)

            def on_ui() -> None:
                self._apply_plugin_sync_result(sync_res)
                if info.available:
                    self._append_log(
                        f"🆕 Update available: v{info.current_version} -> v{info.latest_version}"
                    )
                    self._show_update_dialog(info, force=getattr(info, "force_update", False))

            self.after(0, on_ui)

        threading.Thread(target=worker, daemon=True).start()

    def _show_update_dialog(self, info, force: bool = False) -> None:
        dlg = ctk.CTkToplevel(self)
        dlg.title("Update Required" if force else "Update Available")
        dlg.geometry("460x280" if force else "460x260")
        dlg.resizable(False, False)
        dlg.transient(self)
        dlg.grab_set()
        if force:
            # A required update cannot be dismissed: disable the window's close (X) button.
            dlg.protocol("WM_DELETE_WINDOW", lambda: None)

        ctk.CTkLabel(
            dlg,
            text=f"New Version Available: v{info.latest_version}",
            font=ctk.CTkFont(size=17, weight="bold"),
        ).pack(pady=(18, 6))

        if force:
            ctk.CTkLabel(
                dlg,
                text="This update is required. Please update to continue using AutoPoster Pro.",
                wraplength=400,
                justify="center",
                text_color="#f59e0b",
            ).pack(pady=(0, 2))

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
                frozen = getattr(sys, "frozen", False)
                if frozen and getattr(info, "installer_url", ""):
                    ok, msg = apply_installer_update(
                        info.installer_url, ROOT, expected_sha256=getattr(info, "installer_sha256", "")
                    )
                else:
                    ok, msg = apply_update_from_zip(
                        ROOT, info.download_url, expected_sha256=getattr(info, "zip_sha256", "")
                    )
                    if ok and frozen:
                        # The installed .exe has app.py (the UI) built in; a zip only refreshes
                        # the external site plugins. Say so instead of silently "updating".
                        msg = (
                            "Site plugins updated. App screen changes need the new Setup installer — "
                            "ask your admin for the latest AutoPosterPro_Setup.exe."
                        )
                        self.after(0, lambda: self._append_log(f"⚠️ {msg}"))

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
            "select_option": "Select Dropdown",
            "check": "Check Box",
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
        ctk.CTkEntry(top, textvariable=url_var, placeholder_text="https://example.com/new-post").grid(
            row=1, column=1, padx=10, pady=6, sticky="ew"
        )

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
            ig_media = self.ig_media_var.get().strip()
            if ig_media:
                self._set_ig_media_path(ig_media)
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
            return load_google_doc_posts(source_ref, SA_PATH)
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
                logger = open_sheet_logger(sheet_id, SA_PATH)
                pending = logger.load_posted_index(site_key=plugin.info.key).pending(items)
                done_here = len(items) - len(pending)
                self._emit("stats", (len(items), done_here, len(pending), 0, 0))
                self._emit(
                    "log",
                    f"✓ Access OK! Found {len(items)} item(s) ({mode}) | {done_here} already done on {plugin.info.key} | {len(pending)} pending.",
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

        hp_btns = ctk.CTkFrame(q_box, fg_color="transparent")
        hp_btns.pack(fill="x", padx=10, pady=(2, 6))
        ctk.CTkLabel(hp_btns, text="HelloPoetry (14/acc):").pack(side="left", padx=(0, 8))
        for label, prof_dir, acc_port in HELLOPOETRY_ACCOUNT_PROFILES:
            ctk.CTkButton(
                hp_btns,
                text=label,
                width=82,
                fg_color="#334155",
                command=lambda pd=prof_dir, pt=acc_port, lb=label: (
                    launch_profile_chrome(find_chrome_exe(), pd, pt, "https://hellopoetry.com/login")
                    if find_chrome_exe()
                    else None,
                    self._append_log(f"✓ Opened Hello Poetry {lb} ({pd}, port {pt}) — sign in once!"),
                ),
            ).pack(side="left", padx=3)

        parallel_var = ctk.BooleanVar(value=True)
        ctk.CTkCheckBox(
            q_box,
            text="⚡ Run Selected Websites Simultaneously (Parallel Mode)",
            variable=parallel_var,
        ).pack(anchor="w", padx=10, pady=(4, 8))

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
            self._start_multi_blast(selected, rotate_var.get(), parallel_var.get())

        btn_row = ctk.CTkFrame(dlg, fg_color="transparent")
        btn_row.pack(fill="x", padx=16, pady=(4, 12))
        ctk.CTkButton(
            btn_row,
            text="Start Multi-Site Blast",
            fg_color="#15803d",
            hover_color="#166534",
            height=38,
            command=on_start,
        ).pack(side="left", padx=4)
        ctk.CTkButton(btn_row, text="Cancel", fg_color="#475569", height=38, command=dlg.destroy).pack(
            side="right", padx=4
        )

    def _start_multi_blast(self, targets: list[SiteBlastTarget], rotate_quizlet: bool, parallel: bool = False) -> None:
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
                logger = open_sheet_logger(sheet_id, SA_PATH)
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
                    parallel=parallel,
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
        if plugin.info.key in ("instagram", "pinterest"):
            from src.site_plugins.instagram import resolve_instagram_images

            ig_media = self.ig_media_var.get().strip()
            self._set_ig_media_path(ig_media)
            try:
                resolve_instagram_images(ig_media)
            except Exception as exc:
                self._append_log(f"✗ {exc}")
                return
        elif plugin.info.key == "archive_org":
            self._set_ig_media_path(self.ig_media_var.get().strip())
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

                logger = open_sheet_logger(sheet_id, SA_PATH)
                pending = logger.load_posted_index(site_key=plugin.info.key).pending(items)
                total_tabs = len(items)
                done_tabs = total_tabs - len(pending)
                pending_count = len(pending)
                self._emit("stats", (total_tabs, done_tabs, pending_count, 0, 0))
                log(f"Found {total_tabs} tabs | {done_tabs} already done | {pending_count} pending")

                if not pending:
                    self._emit("done", "✓ All done! Nothing pending to post.")
                    return

                if plugin.info.key in ("quizlet", "hellopoetry") and not dry_run:
                    per_acc = 14 if plugin.info.key == "hellopoetry" else 10
                    if pending_count > per_acc:
                        log(f"🔄 {plugin.info.display_name} Multi-Account Auto-Rotation enabled ({per_acc} posts per account)")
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
                            rotate_hellopoetry=True,
                            hellopoetry_per_account=14,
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
                                if not dry_run:
                                    failed_items.append(item)
                            else:
                                posted_count += 1
                            result = PostResult(
                                site_key=plugin.info.key,
                                tab_id=posted_key(item),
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
                                report_post_error_async(plugin.info.key, item.tab_name, item.title, str(exc), target=sheet_id)

                            result = PostResult(
                                site_key=plugin.info.key,
                                tab_id=posted_key(item),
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
                                    tab_id=posted_key(item),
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

