from playwright.sync_api import sync_playwright
import time

with sync_playwright() as p:
    browser = p.chromium.connect_over_cdp("http://127.0.0.1:9222", timeout=5000)
    ctx = browser.contexts[0]
    page = ctx.new_page()
    page.goto("https://quizlet.com/study-guides/upload", wait_until="domcontentloaded", timeout=30000)
    time.sleep(5)
    print("URL:", page.url)
    result = page.evaluate("""() => {
        const els = [];
        document.querySelectorAll("textarea, [contenteditable], input").forEach(el => {
            els.push({
                tag: el.tagName,
                ph: el.placeholder || el.getAttribute("aria-placeholder") || "",
                visible: el.offsetParent !== null,
                id: el.id || "",
                type: el.type || el.getAttribute("contenteditable") || ""
            });
        });
        return els;
    }""")
    for r in result:
        if r.get("visible"):
            print(r)
    page.screenshot(path="f:/automation/screenshots/quizlet_upload_now.png", full_page=True)
    print("Screenshot saved")
    browser.close()

