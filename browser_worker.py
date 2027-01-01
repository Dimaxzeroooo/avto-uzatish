import asyncio
import os
from playwright.async_api import async_playwright

WEBAPP_URL = os.getenv("WEBAPP_URL", "").strip()

# Tugma nomlarini shu yerga yozasiz.
# Misollarni Web App'dagi haqiqiy tugma nomlari bilan almashtiring.
BUTTONS = {
    "A": "A tugmasining haqiqiy nomi",
    "B": "B tugmasining haqiqiy nomi",
    "C": "C tugmasining haqiqiy nomi",
}


async def list_buttons(page):
    print("\n===== WEB APP TUGMALARI =====")

    buttons = page.get_by_role("button")
    count = await buttons.count()

    for i in range(count):
        item = buttons.nth(i)
        if await item.is_visible():
            name = (await item.inner_text()).strip()
            aria = await item.get_attribute("aria-label")
            title = await item.get_attribute("title")
            print({
                "index": i,
                "name": name,
                "aria-label": aria,
                "title": title,
            })

    print("===== TUGMALAR TUGADI =====\n")


async def click_button(page, button_name, index=0):
    locator = page.get_by_role("button", name=button_name, exact=True)
    count = await locator.count()

    if count == 0:
        raise RuntimeError(f"Tugma topilmadi: {button_name}")
    if index < 0 or index >= count:
        raise RuntimeError(f"{button_name}: bunday tartib raqamli tugma yo'q")

    target = locator.nth(index)
    if not await target.is_visible():
        raise RuntimeError("Tugma ekranda ko'rinmayapti")
    if not await target.is_enabled():
        raise RuntimeError("Tugma hozir faol emas")

    await target.click(timeout=10000)
    await page.wait_for_timeout(1500)
    print(f"Tugma bosildi: {button_name}")
    return True


async def main():
    if not WEBAPP_URL:
        raise RuntimeError("WEBAPP_URL Render Environment'da sozlanmagan")

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()

        print("Web App ochilmoqda...")
        await page.goto(
            WEBAPP_URL,
            wait_until="domcontentloaded",
            timeout=60000,
        )
        await page.wait_for_timeout(3000)

        # Avval faqat tugmalar ro'yxatini chiqaradi, hech narsani bosmaydi.
        await list_buttons(page)

        target = os.getenv("TARGET_BUTTON", "").strip()
        index = int(os.getenv("TARGET_INDEX", "0"))
        confirm = os.getenv("CONFIRM_CLICK", "false").lower()

        # Tugma faqat aniq ruxsat berilgandagina bosiladi.
        if target and confirm == "true":
            await click_button(page, target, index)
        else:
            print("Sinov rejimi: hech qanday tugma bosilmadi.")

        await page.screenshot(path="webapp_test.png", full_page=True)
        await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
