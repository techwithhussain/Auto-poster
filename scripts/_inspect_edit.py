from playwright.sync_api import sync_playwright
import time

STUDY_GUIDE_URL = "https://quizlet.com/study-guides/lufthansa-schedule-changes-eu-261-refunds-rebooking-compensa-8032f994-9c76-4357-9e4d-4232caeac822"

with sync_playwright() as p:
    browser = p.chromium.connect_over_cdp("http://127.0.0.1:9222", timeout=5000)
    ctx = browser.contexts[0]
    page = ctx.new_page()
    page.goto(STUDY_GUIDE_URL, wait_until="domcontentloaded", timeout=30000)
    time.sleep(3)
    print("URL:", page.url)

    # Find Edit button
    result = page.evaluate("""() => {
        const items = [];
        document.querySelectorAll("button, a").forEach(el => {
            const t = el.textContent.trim();
            if (t) items.push({tag: el.tagName, text: t.substring(0,30), href: el.href || "", class: el.className.substring(0,40)});
        });
        return items.filter(i => ["edit","done","save","write","create"].some(k => i.text.toLowerCase().includes(k)));
    }""")
    print("=== EDIT-RELATED BUTTONS ===")
    for r in result:
        print(r)

    # Click Edit if found
    try:
        edit = page.locator("button:has-text('Edit'), a:has-text('Edit')").first
        if edit.is_visible():
            print("\nEdit button found! Clicking...")
            edit.click()
            time.sleep(3)
            print("URL after click:", page.url)
            page.screenshot(path="f:/automation/screenshots/quizlet_after_edit_click.png", full_page=True)
            
            # Find contenteditable
            ce = page.evaluate("""() => {
                const els = [];
                document.querySelectorAll("[contenteditable]").forEach(el => {
                    els.push({tag:el.tagName, ce:el.getAttribute("contenteditable"), class:el.className.substring(0,50), visible: el.offsetParent!==null});
                });
                return els;
            }""")
            print("Contenteditable elements:")
            for c in ce:
                print(c)
        else:
            print("Edit button NOT visible")
            page.screenshot(path="f:/automation/screenshots/quizlet_view_page.png", full_page=True)
    except Exception as e:
        print(f"Error: {e}")

    browser.close()

