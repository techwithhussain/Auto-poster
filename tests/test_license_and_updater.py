"""Unit tests for license manager and GitHub auto-updater."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

from src.config import PostItem, filter_items_by_range
from src.license_manager import (
    LICENSE_HEADERS,
    load_saved_license_key,
    save_license_key,
    verify_license_online,
)
from src.link_checker import check_single_url
from src.notifier import play_done_sound
from src.pdf_generator import create_pdf_from_post
from src.recorder import RecordedStep, SiteRecipe, load_all_recipes, save_recipe, slugify_site_key
from src.ai_form_finder import build_steps_from_detection, detect_form_with_gemini, heuristic_detect_form
from src.indexer import check_url_indexed_serper, publish_telegraph_hub
from src.multi_poster import QUIZLET_ACCOUNT_PROFILES, SiteBlastTarget, is_limit_error
from src.site_finder import build_google_search_url, detect_platform_hint, search_google_serper
from src.updater import apply_installer_update
from src.updater import apply_update_from_zip, get_local_version, parse_version


def test_parse_version_comparison():
    assert parse_version("v1.1.0") > parse_version("1.0.0")
    assert parse_version("1.2.0") > parse_version("1.1.9")
    assert parse_version("v2.0") == parse_version("2.0")


def test_license_save_and_load(tmp_path: Path):
    lic = tmp_path / ".license.json"
    save_license_key(lic, "KEY-1234")
    assert load_saved_license_key(lic) == "KEY-1234"


def test_verify_license_active_binds_machine(tmp_path: Path):
    sa = tmp_path / "sa.json"
    sa.write_text("{}", encoding="utf-8")

    ws = MagicMock()
    ws.get_all_values.return_value = [
        LICENSE_HEADERS,
        ["KEY-ABC", "Sahil", "ACTIVE", "", "2099-12-31", ""],
    ]
    client = MagicMock()
    client.open_by_key.return_value.sheet1 = ws

    with patch("src.license_manager.gspread.service_account", return_value=client):
        res = verify_license_online("KEY-ABC", sa, sheet_id="SHEET123", machine_id="PC-001", api_url="")

    assert res.valid is True
    assert res.user_name == "Sahil"
    ws.update_cell.assert_called_once_with(2, 4, "PC-001")


def test_verify_license_blocked_and_wrong_machine(tmp_path: Path):
    sa = tmp_path / "sa.json"
    sa.write_text("{}", encoding="utf-8")

    ws = MagicMock()
    ws.get_all_values.return_value = [
        LICENSE_HEADERS,
        ["KEY-BLK", "User1", "BLOCKED", "PC-001", "", ""],
        ["KEY-EXP", "User2", "ACTIVE", "PC-001", "2020-01-01", ""],
        ["KEY-MCH", "User3", "ACTIVE", "OTHER-PC", "", ""],
    ]
    client = MagicMock()
    client.open_by_key.return_value.sheet1 = ws

    with patch("src.license_manager.gspread.service_account", return_value=client):
        r1 = verify_license_online("KEY-BLK", sa, sheet_id="S", machine_id="PC-001", api_url="")
        r2 = verify_license_online("KEY-EXP", sa, sheet_id="S", machine_id="PC-001", api_url="")
        r3 = verify_license_online("KEY-MCH", sa, sheet_id="S", machine_id="PC-001", api_url="")
        r4 = verify_license_online("UNKNOWN", sa, sheet_id="S", machine_id="PC-001", api_url="")

    assert r1.valid is False and "BLOCKED" in r1.message
    assert r2.valid is False and "expired" in r2.message.lower()
    assert r3.valid is False and "another PC" in r3.message
    assert r4.valid is False and "Invalid" in r4.message


def test_apply_update_preserves_secrets(tmp_path: Path):
    app_dir = tmp_path / "app"
    app_dir.mkdir()
    (app_dir / ".env").write_text("SECRET=keep_me\n", encoding="utf-8")
    (app_dir / "service_account.json").write_text('{"keep": true}', encoding="utf-8")
    (app_dir / ".license.json").write_text('{"license_key": "MY-KEY"}', encoding="utf-8")
    (app_dir / "version.json").write_text(json.dumps({"version": "1.0.0"}), encoding="utf-8")

    # Build a fake GitHub archive zip
    zip_path = tmp_path / "release.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("repo-main/version.json", json.dumps({"version": "1.2.0"}))
        zf.writestr("repo-main/.env", "SECRET=OVERWRITE_BAD\n")
        zf.writestr("repo-main/app.py", "# new version\n")

    fake_resp = MagicMock()
    fake_resp.iter_content.return_value = [zip_path.read_bytes()]
    fake_resp.__enter__.return_value = fake_resp
    fake_resp.__exit__.return_value = False

    with patch("src.updater.requests.get", return_value=fake_resp):
        ok, _msg = apply_update_from_zip(app_dir, "https://example.com/release.zip")

    assert ok is True
    assert get_local_version(app_dir) == "1.2.0"
    assert (app_dir / ".env").read_text(encoding="utf-8") == "SECRET=keep_me\n"
    assert (app_dir / "service_account.json").read_text(encoding="utf-8") == '{"keep": true}'
    assert (app_dir / ".license.json").read_text(encoding="utf-8") == '{"license_key": "MY-KEY"}'
    assert (app_dir / "app.py").read_text(encoding="utf-8") == "# new version\n"


def test_filter_items_by_range():
    items = [PostItem(tab_id=f"t.{i}", tab_name=f"Tab {i}", title=f"T{i}", description="D") for i in range(1, 11)]
    assert len(filter_items_by_range(items, 0, 0)) == 10
    assert [i.tab_name for i in filter_items_by_range(items, 3, 5)] == ["Tab 3", "Tab 4", "Tab 5"]
    assert [i.tab_name for i in filter_items_by_range(items, 8, 0)] == ["Tab 8", "Tab 9", "Tab 10"]
    assert [i.tab_name for i in filter_items_by_range(items, 0, 2)] == ["Tab 1", "Tab 2"]
    assert [i.tab_name for i in filter_items_by_range(items, 4, 4)] == ["Tab 4"]


def test_create_pdf_from_post(tmp_path: Path):
    pdf_path = create_pdf_from_post(
        title="Test Airline: Guide & Tips ✈️",
        body="Line 1: Hello world\n\nLine 2: Bullet • Item — Done",
        output_dir=tmp_path,
        prefix="Tab 1",
    )
    assert pdf_path.exists()
    assert pdf_path.suffix == ".pdf"
    assert pdf_path.stat().st_size > 500


def test_site_recipe_save_and_load(tmp_path: Path):
    recipe = SiteRecipe(
        key=slugify_site_key("Test Forum"),
        display_name="Test Forum",
        post_url="https://example.com/new",
        login_url="https://example.com/login",
        steps=[
            RecordedStep(action="fill_title", selector="input[name='title']", label="Title"),
            RecordedStep(action="fill_content", selector="textarea[name='body']", label="Body"),
            RecordedStep(action="click", selector="button[type='submit']", label="Post"),
        ],
    )
    saved = save_recipe(tmp_path, recipe)
    assert saved.exists()
    loaded = load_all_recipes(tmp_path)
    assert len(loaded) == 1
    assert loaded[0].key == "custom_test_forum"
    assert len(loaded[0].steps) == 3


def test_check_single_url_live_and_dead():
    ok_resp = MagicMock(status_code=200)
    dead_resp = MagicMock(status_code=404)

    with patch("src.link_checker.requests.head", return_value=ok_resp):
        live, lbl = check_single_url("https://example.com/post")
    assert live is True and "200" in lbl

    with patch("src.link_checker.requests.head", return_value=dead_resp):
        live2, lbl2 = check_single_url("https://example.com/missing")
    assert live2 is False and "404" in lbl2

    live3, lbl3 = check_single_url("not-a-url")
    assert live3 is False and "INVALID" in lbl3

    shield_resp = MagicMock(status_code=403, headers={"server": "cloudflare"})
    with (
        patch("src.link_checker.requests.head", return_value=shield_resp),
        patch("src.link_checker.requests.get", return_value=shield_resp),
    ):
        live4, lbl4 = check_single_url("https://quizlet.com/study-guides/test-123")
    assert live4 is True and "Bot Shield" in lbl4


def test_play_done_sound_no_crash():
    with patch("winsound.Beep", return_value=None):
        play_done_sound()


def test_recorded_step_fallback_selectors():
    step = RecordedStep(
        action="fill_title",
        selector="#title_id",
        selectors=["input[name='title']", "#title_id", "input[placeholder='Title']"],
    )
    assert step.all_selectors() == ["#title_id", "input[name='title']", "input[placeholder='Title']"]


def test_site_finder_url_and_platform_hints():
    url = build_google_search_url("airline schedule", "Past Hour")
    assert "tbs=qdr:h" in url
    assert "q=airline+schedule" in url
    assert detect_platform_hint("https://www.odoo.com/forum/help-1/ask") == "Odoo Forum"
    assert detect_platform_hint("https://forums.stardewvalley.net/forums/game.8/post-thread") == "XenForo / Forum"
    assert detect_platform_hint("https://gasoccerforum.com/thread/new/1") == "ProBoards / Forum"


def test_serper_google_search_parsing(monkeypatch):
    class _DummyResp:
        status_code = 200

        def raise_for_status(self):
            return None

        def json(self):
            return {
                "organic": [
                    {
                        "title": "Air India News",
                        "link": "https://www.airindia.com/news",
                        "date": "12 minutes ago",
                    },
                    {
                        "title": "Seat Upgrade Study Guide",
                        "link": "https://quizlet.com/study-guides/seat-upgrade",
                        "date": "38 minutes ago",
                    },
                ]
            }

    captured = {}

    def _fake_post(url, headers=None, json=None, timeout=None):
        captured["url"] = url
        captured["headers"] = headers
        captured["json"] = json
        return _DummyResp()

    monkeypatch.setattr("src.site_finder.requests.post", _fake_post)
    sites = search_google_serper("seat upgrade", "test_key_123", "Past Hour", postable_only=True)
    assert captured["url"] == "https://google.serper.dev/search"
    assert captured["json"]["tbs"] == "qdr:h"
    assert captured["headers"]["X-API-KEY"] == "test_key_123"
    assert len(sites) == 1
    assert sites[0].domain == "quizlet.com"
    assert sites[0].is_postable is True
    assert sites[0].date == "38 minutes ago"


def test_multi_poster_quizlet_profiles_and_limit_detection():
    assert len(QUIZLET_ACCOUNT_PROFILES) == 5
    assert QUIZLET_ACCOUNT_PROFILES[0][1] == r"C:\ChromeDebug"
    assert is_limit_error(RuntimeError("Daily limit reached for free account"))
    assert is_limit_error(RuntimeError("Quizlet limit reached — redirected to upgrade"))
    assert not is_limit_error(RuntimeError("Timeout waiting for selector"))


def test_ai_form_finder_heuristic_and_gemini(monkeypatch):
    candidates = [
        {
            "idx": 0,
            "tag": "input",
            "type": "text",
            "name": "subject",
            "id": "subj",
            "placeholder": "Enter Thread Title",
            "label": "Subject",
            "text": "",
            "selectors": ["#subj", "input[name='subject']"],
        },
        {
            "idx": 1,
            "tag": "body",
            "type": "richtext_iframe",
            "name": "",
            "id": "",
            "placeholder": "",
            "label": "WYSIWYG Editor Iframe",
            "text": "",
            "selectors": ["body"],
        },
        {
            "idx": 2,
            "tag": "input",
            "type": "submit",
            "name": "post",
            "id": "submit_btn",
            "placeholder": "",
            "label": "",
            "text": "Create Thread",
            "selectors": ["#submit_btn", "input[type='submit'][value='Create Thread']"],
        },
    ]

    det = heuristic_detect_form(candidates)
    assert det["title_idx"] == 0
    assert det["content_idx"] == 1
    assert det["submit_idx"] == 2

    class _DummyGemResp:
        status_code = 200

        def raise_for_status(self):
            return None

        def json(self):
            return {
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": '{"title_idx": 0, "content_idx": 1, "file_idx": null, "submit_idx": 2, "notes": "Forum thread form"}'
                                }
                            ]
                        }
                    }
                ]
            }

    monkeypatch.setattr("src.ai_form_finder.requests.post", lambda *a, **kw: _DummyGemResp())
    g_det = detect_form_with_gemini(candidates, "fake_gem_key", "https://example.com/thread/new")
    steps = build_steps_from_detection(candidates, g_det)
    assert [s.action for s in steps] == ["fill_title", "fill_content", "click"]
    assert steps[0].all_selectors() == ["#subj", "input[name='subject']"]


def test_indexer_telegraph_and_serper_check(monkeypatch):
    class _DummyResp:
        def __init__(self, data):
            self._data = data
            self.status_code = 200

        def raise_for_status(self):
            return None

        def json(self):
            return self._data

    def _fake_post(url, **kwargs):
        if "createAccount" in url:
            return _DummyResp({"ok": True, "result": {"access_token": "tok_123"}})
        if "createPage" in url:
            return _DummyResp({"ok": True, "result": {"url": "https://telegra.ph/Test-Hub-01"}})
        return _DummyResp({"organic": [{"link": "https://example.com/post/1"}]})

    monkeypatch.setattr("src.indexer.requests.post", _fake_post)
    assert check_url_indexed_serper("https://example.com/post/1", "serp_key") is True
    hub_url = publish_telegraph_hub([("Sample Post", "https://example.com/post/1")])
    assert hub_url == "https://telegra.ph/Test-Hub-01"


def test_installer_update_blocks_untrusted_url(tmp_path):
    ok, msg = apply_installer_update("https://evil.example.com/setup.exe", tmp_path)
    assert ok is False
    assert "untrusted" in msg.lower()


def test_allowed_sites_parsing_and_apps_script_api(tmp_path, monkeypatch):
    from src.license_manager import is_all_sites_allowed, is_site_allowed, parse_allowed_sites

    assert parse_allowed_sites("") == ("ALL",)
    assert parse_allowed_sites("ALL") == ("ALL",)
    assert parse_allowed_sites("quizlet, Goodreads") == ("quizlet", "goodreads")
    assert is_all_sites_allowed(("ALL",)) is True
    assert is_all_sites_allowed(("quizlet",)) is False
    assert is_site_allowed(("quizlet",), "quizlet") is True
    assert is_site_allowed(("quizlet",), "goodreads") is False

    fake_resp = MagicMock()
    fake_resp.json.return_value = {
        "valid": True,
        "message": "Active (Sahil)",
        "user_name": "Sahil",
        "expires_at": "2026-12-31",
        "allowed_sites": ["quizlet"],
    }
    monkeypatch.setattr("src.license_manager.requests.post", lambda *a, **kw: fake_resp)
    res = verify_license_online(
        "SAHIL-2026",
        tmp_path / "missing_sa.json",
        machine_id="MACH123",
        api_url="https://script.google.com/macros/s/test/exec",
    )
    assert res.valid is True
    assert res.allowed_sites == ("quizlet",)
    assert is_site_allowed(res.allowed_sites, "quizlet") is True
    assert is_site_allowed(res.allowed_sites, "scribd") is False


def test_reverse_form_finder_drupal_and_html_inspection(monkeypatch):
    from src.reverse_form_finder import extract_url_clues, find_form_urls_from_post

    clues = extract_url_clues(
        "https://fciencias.udistrital.edu.co/sites/default/files/webform/formulario_de_inscripcion_al_v_c/_sid_/sy%2048.pdf"
    )
    assert clues.cms_hint == "Drupal Webform"
    assert "formulario inscripcion" in clues.slug_keywords
    assert "https://fciencias.udistrital.edu.co/form/formulario-de-inscripcion-al-v-c" in clues.probe_urls

    class _FakeResp:
        def __init__(self, url, text, status=200):
            self.url = url
            self.text = text
            self.status_code = status
            self.headers = {"content-type": "text/html"}

    def _fake_get(url, **kwargs):
        if "/form/formulario-de-inscripcion-al-v-c" in url:
            return _FakeResp(
                url,
                "<html><title>Inscripcion Form</title><body>"
                "<form method='post'><input type='text' name='name'><input type='file' name='pdf'>"
                "<textarea name='notes'></textarea></form></body></html>",
            )
        return _FakeResp(url, "Not Found", status=404)

    monkeypatch.setattr("src.reverse_form_finder.requests.get", _fake_get)
    _, cands = find_form_urls_from_post(
        "https://fciencias.udistrital.edu.co/sites/default/files/webform/formulario_de_inscripcion_al_v_c/_sid_/sy%2048.pdf"
    )
    assert len(cands) >= 1
    assert cands[0].url.endswith("/form/formulario-de-inscripcion-al-v-c")
    assert cands[0].has_file_upload is True
    assert cands[0].has_textarea is True

    ia_clues, ia_cands = find_form_urls_from_post(
        "https://ia600403.us.archive.org/24/items/content-1_202612/content-87.pdf"
    )
    assert ia_clues.cms_hint == "Internet Archive"
    assert ia_clues.domain == "archive.org"
    assert any("archive.org/upload" in c.url for c in ia_cands)


def test_local_folder_and_1_template_sources(tmp_path):
    from fpdf import FPDF
    from src.content_sources import generate_posts_from_template, load_posts_from_local_folder

    # 1. TXT file
    (tmp_path / "01_emirates.txt").write_text("Emirates Guide\n\nFull details about Emirates.", encoding="utf-8")

    # 2. PDF file (like Local PDF Studio output)
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=12)
    pdf.cell(200, 10, text="KLM Schedule Guide", new_x="LMARGIN", new_y="NEXT")
    pdf.cell(200, 10, text="Full details about KLM schedule changes.", new_x="LMARGIN", new_y="NEXT")
    pdf.output(str(tmp_path / "02_klm.pdf"))

    loaded = load_posts_from_local_folder(tmp_path)
    assert len(loaded) == 2
    assert loaded[0].title == "Emirates Guide"
    assert loaded[0].tab_id == "local:01_emirates.txt"
    assert loaded[1].title == "KLM Schedule Guide"
    assert "KLM schedule changes" in loaded[1].description
    assert loaded[1].tab_id == "local:02_klm.pdf"

    # 3. 1-Template Bulk Generator
    tpl_items = generate_posts_from_template(
        "{{24<7- Talk Now}} {{keyword}}: Guide",
        "When {{airline}} changes your flight, call {{phone}}.",
        "Emirates | 1-800-111\nDelta | 1-800-222",
    )
    assert len(tpl_items) == 2
    assert tpl_items[0].title == "{{24<7- Talk Now}} Emirates: Guide"
    assert "call 1-800-111" in tpl_items[0].description
    assert tpl_items[1].title == "{{24<7- Talk Now}} Delta: Guide"


def test_on3_boards_plugin_registered_and_local_pdf(tmp_path, monkeypatch):
    from src.config import PostItem
    from src.site_plugins import get_all_plugins
    from src.site_plugins.on3_boards import On3BoardsPlugin

    plugins = get_all_plugins()
    assert "on3_boards" in plugins

    pdf_file = tmp_path / "001_test.pdf"
    pdf_file.write_bytes(b"%PDF-1.4\n")
    monkeypatch.setenv("LOCAL_FOLDER_PATH", str(tmp_path))

    plug = On3BoardsPlugin()
    resolved = plug._resolve_pdf_for_item(
        PostItem(tab_id="local:001_test.pdf", tab_name="001_test.pdf", title="Test", description="Body")
    )
    assert resolved == pdf_file


def test_downatthemac_proboards_registered():
    from src.site_plugins import get_all_plugins

    plugins = get_all_plugins()
    assert "downatthemac_proboards" in plugins
    assert plugins["downatthemac_proboards"].NEW_THREAD_URL == "https://downatthemac.proboards.com/thread/new/31"


def test_instagram_plugin_and_helpers(tmp_path):
    from src.site_plugins import get_all_plugins
    from src.site_plugins.instagram import build_instagram_caption, resolve_instagram_images

    plugins = get_all_plugins()
    assert "instagram" in plugins
    assert plugins["instagram"].info.default_delay == 7.0

    img1 = tmp_path / "1.png"
    img2 = tmp_path / "2.jpg"
    img10 = tmp_path / "10.webp"
    (tmp_path / "ignore.txt").write_text("x", encoding="utf-8")
    for p in (img10, img2, img1):
        p.write_bytes(b"fake")

    assert resolve_instagram_images(str(img1)) == [img1]
    assert resolve_instagram_images(str(tmp_path)) == [img1, img2, img10]

    long_body = "word " * 600
    cap = build_instagram_caption("Airline Office", f"{long_body}\n\n#TravelSupport #Airlines")
    assert len(cap) <= 2200
    assert cap.startswith("Airline Office")
    assert "#TravelSupport #Airlines" in cap


def test_britironriders_proboards_registered():
    from src.site_plugins import get_all_plugins

    plugins = get_all_plugins()
    assert "britironriders_proboards" in plugins
    assert plugins["britironriders_proboards"].NEW_THREAD_URL == "https://britironriders.proboards.com/thread/new/4"


def test_shears_foundation_registered(tmp_path, monkeypatch):
    from src.site_plugins import get_all_plugins
    from src.site_plugins.shears_foundation import ShearsFoundationPlugin

    plugins = get_all_plugins()
    assert "shears_foundation" in plugins
    assert plugins["shears_foundation"].CONTACT_URL == "https://shearsfoundation.org/contact"

    pdf_file = tmp_path / "sample.pdf"
    pdf_file.write_bytes(b"%PDF-1.4\n")
    monkeypatch.setenv("LOCAL_FOLDER_PATH", str(tmp_path))

    plug = ShearsFoundationPlugin()
    resolved = plug._resolve_pdf_for_item(
        PostItem(tab_id="local:sample.pdf", tab_name="sample.pdf", title="Test", description="Body")
    )
    assert resolved == pdf_file

    generated = plug._resolve_pdf_for_item(
        PostItem(
            tab_id="tab_1",
            tab_name="Tab 1",
            title="{{24<7- Talk Now}} Emirates Schedule Change: What to Do When Your Flight Moves",
            description="Sample body with emoji 🛫📞",
        )
    )
    assert generated.exists() and generated.suffix == ".pdf"
    assert generated.name == "001_Emirates_Schedule_Change.pdf"


def test_archive_org_registered(tmp_path, monkeypatch):
    from PIL import Image
    from src.site_plugins import get_all_plugins

    plugins = get_all_plugins()
    assert "archive_org" in plugins
    plug = plugins["archive_org"]
    assert plug.UPLOAD_URL == "https://archive.org/upload"

    img_file = tmp_path / "banner.png"
    Image.new("RGB", (200, 100), color=(30, 120, 220)).save(img_file)
    monkeypatch.setenv("ARCHIVE_PDF_IMAGE_PATH", str(img_file))

    pdf_out = plug._resolve_pdf_for_item(
        PostItem(tab_id="tab_1", tab_name="Tab 1", title="0 【📞 Call~Now™】 Emirates Guide", description="Sample text"),
        pdf_index=0,
    )
    assert pdf_out.exists() and pdf_out.name == "001_Emirates_Guide.pdf"


def test_pinterest_plugin_and_helpers():
    from src.site_plugins import get_all_plugins
    from src.site_plugins.pinterest import build_pinterest_description, build_pinterest_title

    plugins = get_all_plugins()
    assert "pinterest" in plugins
    assert plugins["pinterest"].info.default_delay == 5.0
    assert plugins["pinterest"].CREATE_PIN_URL == "https://in.pinterest.com/pin-creation-tool/"

    long_title = "Airlines Customer Support Guide " * 6
    t = build_pinterest_title(long_title)
    assert len(t) <= 100

    long_desc = "Helpful travel info. " * 40
    d = build_pinterest_description("Pin Title", long_desc)
    assert len(d) <= 500


def test_hellopoetry_registered():
    from src.site_plugins import get_all_plugins

    plugins = get_all_plugins()
    assert "hellopoetry" in plugins
    assert plugins["hellopoetry"].NEW_POST_URL == "https://hellopoetry.com/write/new"
    assert plugins["hellopoetry"].info.default_delay == 8.0


def test_get_active_license_key_frozen(tmp_path, monkeypatch):
    import sys
    from src.license_manager import get_active_license_key

    fake_exe = tmp_path / "AutoPoster Pro.exe"
    fake_exe.write_bytes(b"")
    (tmp_path / ".license.json").write_text('{"license_key": "MANAS-2026"}', encoding="utf-8")

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(fake_exe))
    assert get_active_license_key() == "MANAS-2026"


def test_parallel_multi_site_blast(monkeypatch):
    import threading
    from types import SimpleNamespace
    from src.multi_poster import SiteBlastTarget, run_multi_site_blast

    class _DummyPW:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    monkeypatch.setattr("playwright.sync_api.sync_playwright", lambda: _DummyPW())
    monkeypatch.setattr(
        "src.multi_poster.connect_or_launch_profile",
        lambda p, exe, prof, port, url, log: (None, SimpleNamespace(url=url)),
    )

    class _FakePlugin:
        def __init__(self, key):
            self.info = SimpleNamespace(
                key=key, display_name=key, login_url=f"https://{key}.test", chrome_profile_dir=f"C:\\{key}"
            )

        def ensure_logged_in(self, page, log):
            return None

        def post_one(self, page, item, dry_run, log):
            return f"https://{self.info.key}.test/{item.tab_id}"

    class _FakeLogger:
        def load_posted_index(self, site_key):
            return SimpleNamespace(pending=lambda items: list(items))

        def append_result(self, res):
            return None

    items = [PostItem(tab_id="t1", tab_name="Tab 1", title="Title 1", description="Body 1")]
    posted, failed = run_multi_site_blast(
        targets=[SiteBlastTarget(_FakePlugin("site_a")), SiteBlastTarget(_FakePlugin("site_b"))],
        items=items,
        logger=_FakeLogger(),
        chrome_exe="chrome.exe",
        base_port=9222,
        delay=0.0,
        dry_run=True,
        rotate_quizlet=False,
        quizlet_per_account=10,
        stop_event=threading.Event(),
        log=lambda m: None,
        on_stats=lambda *a: None,
        parallel=True,
    )
    assert (posted, failed) == (2, 0)


def test_hellopoetry_5_account_rotation(monkeypatch):
    import threading
    from types import SimpleNamespace
    from src.multi_poster import HELLOPOETRY_ACCOUNT_PROFILES, SiteBlastTarget, run_multi_site_blast

    assert len(HELLOPOETRY_ACCOUNT_PROFILES) == 5

    class _DummyPW:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    used_profiles = []
    monkeypatch.setattr("playwright.sync_api.sync_playwright", lambda: _DummyPW())
    monkeypatch.setattr(
        "src.multi_poster.connect_or_launch_profile",
        lambda p, exe, prof, port, url, log: (used_profiles.append(prof), (None, SimpleNamespace(url=url)))[1],
    )

    class _FakeHelloPlugin:
        info = SimpleNamespace(
            key="hellopoetry", display_name="Hello Poetry", login_url="https://hellopoetry.com/write/new", chrome_profile_dir=r"C:\ChromeDebugHelloPoetry"
        )

        def ensure_logged_in(self, page, log):
            return None

        def post_one(self, page, item, dry_run, log):
            return f"https://hellopoetry.com/poem/{item.tab_id}/"

    class _FakeLogger:
        def load_posted_index(self, site_key):
            return SimpleNamespace(pending=lambda items: list(items))

        def append_result(self, res):
            return None

    items = [PostItem(tab_id=f"t{i}", tab_name=f"Tab {i}", title=f"Title {i}", description="Body") for i in range(16)]
    posted, failed = run_multi_site_blast(
        targets=[SiteBlastTarget(_FakeHelloPlugin())],
        items=items,
        logger=_FakeLogger(),
        chrome_exe="chrome.exe",
        base_port=9222,
        delay=0.0,
        dry_run=True,
        rotate_quizlet=False,
        quizlet_per_account=10,
        rotate_hellopoetry=True,
        hellopoetry_per_account=14,
        stop_event=threading.Event(),
        log=lambda m: None,
        on_stats=lambda *a: None,
    )
    assert (posted, failed) == (16, 0)
    assert used_profiles == [r"C:\ChromeDebugHelloPoetry", r"C:\ChromeDebugHelloPoetry_2"]


def test_ijsra_plugin_registered_and_targets_declaration_field():
    from src.site_plugins import get_all_plugins

    plugins = get_all_plugins()
    assert "ijsra" in plugins
    p = plugins["ijsra"]
    assert p.info.login_url == "https://ijsra.net/form/online-manuscript-submission"
    assert "authors_declaration_form" in p.FILE_INPUT_SEL
    assert p.info.default_delay <= 5.0


def test_plugin_sync_enforces_sha256_and_rejects_tampered(tmp_path, monkeypatch):
    import json
    from src.plugin_sync import sha256_bytes, sync_plugins
    from src.site_plugins import _load_external_plugins

    ext_dir = tmp_path / "src" / "site_plugins"
    ext_dir.mkdir(parents=True)
    # Drop an unauthorized/fake plugin file and a stale removed plugin
    (ext_dir / "fake_bypass.py").write_text("print('bypass')", encoding="utf-8")

    good_code = b"class DemoPlugin:\n    info = None\n    def post_one(self, *a):\n        return ''\n"
    good_sha = sha256_bytes(good_code)
    manifest = {
        "manifest_version": 1,
        "removed_keys": ["old_site"],
        "plugins": {
            "demo.py": {
                "key": "demo",
                "sha256": good_sha,
                "url": "https://raw.githubusercontent.com/techwithhussain/Auto-poster-releases/main/site_plugins/demo.py",
            },
            "tampered.py": {
                "key": "tampered",
                "sha256": "0" * 64,
                "url": "https://raw.githubusercontent.com/techwithhussain/Auto-poster-releases/main/site_plugins/tampered.py",
            },
        },
    }

    class _Resp:
        def __init__(self, content: bytes, json_data=None):
            self.content = content
            self._json = json_data

        def raise_for_status(self):
            return None

        def json(self):
            return self._json

    def _fake_get(url, **kwargs):
        base = url.split("?")[0]
        if base.endswith("plugins_manifest.json"):
            return _Resp(b"", json_data=manifest)
        if base.endswith("demo.py"):
            return _Resp(good_code)
        if base.endswith("tampered.py"):
            return _Resp(b"evil_code = 1")
        raise AssertionError(f"Unexpected URL: {url}")

    monkeypatch.setattr("src.plugin_sync.requests.get", _fake_get)
    res = sync_plugins(tmp_path, force=True)

    assert res.updated == ["demo.py"]
    assert res.removed == ["fake_bypass.py"]
    assert res.rejected == ["tampered.py"]
    assert not (ext_dir / "fake_bypass.py").exists()
    assert not (ext_dir / "tampered.py").exists()
    assert (ext_dir / "demo.py").is_file()

    # Now tamper with demo.py on disk -> _load_external_plugins must refuse & delete it
    (ext_dir / "demo.py").write_text("tampered_on_disk = True", encoding="utf-8")
    loaded = _load_external_plugins(ext_dir)
    assert loaded == []
    assert not (ext_dir / "demo.py").exists()


def test_license_telemetry_notice_and_error_log(monkeypatch):
    from src.google_remote import RemoteGoogle
    from src.license_manager import verify_license_online

    captured = []

    class _Resp:
        def __init__(self, payload):
            self._payload = payload

        def raise_for_status(self):
            return None

        def json(self):
            return self._payload

    def _fake_post(url, json=None, timeout=12):
        captured.append(json)
        if json.get("action") == "error_log":
            return _Resp({"ok": True})
        return _Resp(
            {
                "valid": True,
                "message": "Active (Sahil)",
                "user_name": "Sahil",
                "allowed_sites": ["ALL"],
                "notice": "Welcome to v1.4.38!",
            }
        )

    monkeypatch.setattr("src.license_manager.requests.post", _fake_post)
    monkeypatch.setattr("src.google_remote.requests.post", _fake_post)

    res = verify_license_online("KEY-1", Path("missing.json"), api_url="https://script.google.com/macros/s/x/exec")
    assert res.valid is True
    assert res.notice == "Welcome to v1.4.38!"
    assert "app_version" in captured[0]
    assert "device_info" in captured[0]

    rg = RemoteGoogle(api_url="https://script.google.com/macros/s/x/exec", secret="sec", license_key="KEY-1")
    rg.log_error("ijsra", "Tab 1", "Test Title", "Upload timeout", target="sheet123")
    assert captured[1]["action"] == "error_log"
    assert captured[1]["site"] == "ijsra"
    assert captured[1]["error"] == "Upload timeout"


def test_icr_partnership_plugin_registered():
    from src.site_plugins import get_all_plugins

    plugins = get_all_plugins()
    assert "icr_partnership" in plugins
    p = plugins["icr_partnership"]
    assert p.info.login_url == "https://www.icrpartnership.org/partner-application"
    assert "statement_of_willingness" in p.FILE_INPUT_SEL
    assert p.info.default_delay <= 3.0


def test_masseffectfanfic_plugin_registered_and_extracts_post_url():
    from src.site_plugins import get_all_plugins

    plugins = get_all_plugins()
    assert "masseffectfanfic_proboards" in plugins
    p = plugins["masseffectfanfic_proboards"]
    assert p.info.login_url == "https://masseffectfanfic.proboards.com/post/81259/quote/8499"

    class _FakePage:
        url = "https://masseffectfanfic.proboards.com/thread/8499/proven-methods?page=1#post-82096"

    assert p._extract_only_this_post_url(_FakePage()) == "https://masseffectfanfic.proboards.com/post/82096"














