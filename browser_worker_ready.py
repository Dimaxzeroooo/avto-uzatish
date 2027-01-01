import asyncio
from playwright.async_api import async_playwright

# 1. WEB APP URL MANZILINI SHU YERGA YOZING
WEBAPP_URL = "URL_MANZILNI_SHU_YERGA_QOYING"

# 2. WEB APP TUGMALARI NOMLARINI SHU YERGA YOZING
BUTTONS = {
    "A": "A tugmasining haqiqiy nomi",
    "B": "B tugmasining haqiqiy nomi",
    "C": "C tugmasining haqiqiy nomi",
    "D": "D tugmasining haqiqiy nomi",
}


async def list_buttons(page):
    print("\n========== WEB APP TUGMALARI ==========")
    elements = page.locator(
        'button, [role="button"], input[type="button"], '
        'input[type="submit"], a[role="button"]'
    )
    count = await elements.count()
    found = 0

    for i in range(count):
        item = elements.nth(i)
        try:
            if not await item.is_visible():
                continue
            text = (await item.inner_text()).strip()
            aria = await item.get_attribute("aria-label")
            title = await item.get_attribute("title")
            value = await item.get_attribute("value")
            name = text or value or aria or title or "(nomi aniqlanmadi)"
            print({
                "index": i,
                "name": name,
                "aria-label": aria,
                "title": title,
                "value": value,
            })
            found += 1
        except Exception as error:
            print(f"{i}-elementni o'qib bo'lmadi: {error}")

    if found == 0:
        print("Ko'rinadigan tugma topilmadi.")
    print(f"Jami aniqlangan tugmalar: {found}")
    print("======================================\n")


async def main():
    if not WEBAPP_URL or WEBAPP_URL == "URL_MANZILNI_SHU_YERGA_QOYING":
        raise ValueError("Avval WEBAPP_URL qatoriga Web App manzilini kiriting.")

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()

        print("Web App ochilmoqda...")
        await page.goto(
            WEBAPP_URL,
            wait_until="domcontentloaded",
            timeout=60000,
        )
        await page.wait_for_timeout(4000)

        print("Sahifa sarlavhasi:", await page.title())
        print("Ochilgan manzil:", page.url)

        # XAVFSIZ BIRINCHI SINOV: faqat tugmalarni aniqlaydi, bosmaydi.
        await list_buttons(page)

        print("BUTTONS bo'limida yozilgan nomlar:")
        for key, name in BUTTONS.items():
            print(f"{key}: {name}")

        print("\nSinov tugadi. Hech qanday tugma bosilmadi.")
        await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
