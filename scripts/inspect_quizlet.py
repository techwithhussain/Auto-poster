"""
Inspect Quizlet study guide form via CDP.
Run AFTER manually logging in to Quizlet in Chrome.

Usage:
    python scripts\inspect_quizlet.py
"""
import json, sys, time
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from playwright.sync_api import sync_playwright

CDP_URL = "http://127.0.0.1:9222"
TARGET_URL = "https://quizlet.com/study-guides/upload"

with sync_playwright() as p:
    try:
        browser = p.chromium.connect_over_cdp(CDP_URL, timeout=5000)
    except Exception as e:
        print(f"CDP connect failed: {e}")
        print("Make sure Chrome is running with --remote-debugging-port=9222")
        sys.exit(1)

    context = browser.contexts[0] if browser.contexts else browser.new_context()
    page = context.new_page()

    print(f"Navigating to {TARGET_URL} ...")
    page.goto(TARGET_URL, wait_until="domcontentloaded", timeout=30000)
    time.sleep(3)

    print(f"Current URL: {page.url}")

    # Check login status
    if "login" in page.url.lower() or "sign" in page.url.lower():
        print("NOT LOGGED IN — please log in to Quizlet first in Chrome")
        browser.close()
        sys.exit(1)

    print("Logged in! Inspecting form...\n")

    # Screenshot
    shot = ROOT / "screenshots" / "quizlet_form.png"
    shot.parent.mkdir(exist_ok=True)
    page.screenshot(path=str(shot), full_page=True)
    print(f"Screenshot: {shot}\n")

    # Find all inputs
    inputs = page.evaluate("""() => {
        const results = [];
        // Inputs
        document.querySelectorAll('input, textarea').forEach(el => {
            results.push({
                tag: el.tagName,
                type: el.type || '',
                name: el.name || '',
                id: el.id || '',
                placeholder: el.placeholder || '',
                className: el.className.substring(0, 60),
                visible: el.offsetParent !== null
            });
        });
        // Contenteditable
        document.querySelectorAll('[contenteditable]').forEach(el => {
            results.push({
                tag: el.tagName,
                type: 'contenteditable',
                name: el.getAttribute('name') || '',
                id: el.id || '',
                placeholder: el.getAttribute('placeholder') || el.getAttribute('aria-placeholder') || '',
                className: el.className.substring(0, 60),
                visible: el.offsetParent !== null
            });
        });
        // Buttons
        document.querySelectorAll('button').forEach(el => {
            results.push({
                tag: 'BUTTON',
                type: el.type || '',
                name: el.textContent.trim().substring(0, 40),
                id: el.id || '',
                placeholder: '',
                className: el.className.substring(0, 60),
                visible: el.offsetParent !== null
            });
        });
        return results;
    }""")

    print("=== FORM ELEMENTS ===")
    for el in inputs:
        if el.get('visible'):
            print(f"  {el['tag']:12s} | type={el['type']:15s} | name={el['name']:20s} | id={el['id']:20s} | placeholder={el['placeholder'][:30]}")

    browser.close()
    print("\nDone! Check screenshots/quizlet_form.png")

