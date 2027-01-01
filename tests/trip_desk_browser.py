"""No API, user account or real tour is needed for these offline forms."""

import shutil
from pathlib import Path

from playwright.sync_api import sync_playwright

root = Path(__file__).resolve().parents[1] / "public"
with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=shutil.which("chromium"))
    page = browser.new_page(viewport={"width": 360, "height": 700})
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.set_content('<html lang="ru"><body><main></main></body></html>')
    for css in ("site.css", "trip-desk.css"):
        page.add_style_tag(path=root / css)
    page.add_script_tag(path=root / "trip-desk.js")
    if (root / "trip-office.js").exists():
        page.add_script_tag(path=root / "trip-office.js")
    page.evaluate("""() => {
        document.querySelector('main').innerHTML=TripDesk.panel()+TripDesk.panel(true);
        TripDesk.bind(); TripDesk.bind(true);
    }""")
    page.context.set_offline(True)
    for desk in ("#trip-desk", "#office-desk"):
        box = page.locator(desk)
        box.locator("summary").first.click()
        select = box.locator("select").first
        for key in select.locator("option").evaluate_all("opts=>opts.map(o=>o.value)"):
            select.select_option(key)
            box.locator("button[type=submit]").click()
            assert box.locator(".sheet-output p").count(), (
                key,
                box.locator(".sheet-output").inner_text(),
                box.locator("input:invalid").count(),
            )
            assert page.evaluate("document.body.scrollWidth<=innerWidth"), key
            if key == "packing":
                box.locator('[name="stuff-weight"]').first.fill("")
                box.locator("button[type=submit]").click()
                assert "перевес" not in box.locator(".sheet-output").inner_text()
            if key == "sky":
                box.get_by_text("Ночной свет").click()
                assert "night-desk" in box.get_attribute("class")
            if key == "festival":
                assert "night-desk" in box.get_attribute("class")
                page.evaluate(
                    "() => { window.print=()=>window.sheet=document.querySelector('.trip-print').textContent }"
                )
                box.get_by_text("Печатать памятку").click()
                assert "сцена А" in page.evaluate("window.sheet")
    browser.close()
    assert not errors, errors
