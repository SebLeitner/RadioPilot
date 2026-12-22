"""Optional end-to-end test against a fresh demo instance."""
from playwright.sync_api import sync_playwright
with sync_playwright() as pw:
    browser=pw.chromium.launch(channel="msedge")
    page=browser.new_page(viewport={"width":1366,"height":768})
    page.set_default_timeout(6000)
    errors=[]
    page.on("pageerror",lambda e: errors.append(str(e)))
    page.goto("http://127.0.0.1:18766/")
    page.wait_for_selector(".radio")
    for w,h in [(1366,768),(1024,700),(390,844)]:
        page.set_viewport_size(dict(width=w,height=h))
        assert page.evaluate("document.body.scrollWidth <= innerWidth+1")
        page.screenshot(path=f"panel-{w}.png",full_page=True)
    page.click('[data-cmd="quick:2:122800000"]')
    page.wait_for_selector('[aria-label="COM2 ACTIVE 122.800"]')
    page.click('[data-cmd="pad:squawk"]')
    for digit in "0421":
        page.click(f'[data-cmd="key:{digit}"]')
    page.click('[data-cmd="enter"]')
    page.wait_for_selector('[aria-label="Squawk 0421"]')
    assert not errors,errors
    browser.close()
