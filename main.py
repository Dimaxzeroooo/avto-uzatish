"""Papkadagi guruhlar va ularning a'zolari yozgan xabarlarni log guruhiga uzatib, "ok" deb javob beradi.

Render'dagi sozlamalar (Environment):
  TELEGRAM_API_ID, TELEGRAM_API_HASH, TELEGRAM_SESSION_STRING (shu dastur uchun YANGI kalit)
  FOLDER_NAME   - Telegram papkasi nomi
  LOG_CHAT_ID   - xabarlar uzatiladigan guruh raqami

Ogohlantirish (00:00-23:59, ya'ni kechayu kunduz), faqat papkadagi guruhlar uchun:
  1) yangi xabardan keyin 3 daqiqa ichida kimdir "ok" yozishi kerak;
  2) birinchi "ok" dan keyin 8 daqiqa ichida support yoki logbook akkaunti Done / Fixed / Tayyor yoki tayyor shablon (Cycle Reset:, Last Delivery: ...) yozishi kerak.
Bajarilmasa, CALL_ACCOUNTS dagilarga ko'tarmaguncha yoki o'chirmaguncha qo'ng'iroq qilinadi.
  SUPPORT_ACCOUNTS - javob yozishi kerak bo'lgan akkauntlar, vergul bilan: @support,@logbook
  CALL_ACCOUNTS    - qo'ng'iroq qilinadiganlar, vergul bilan

To'xtatish: Telegramda "Saved Messages" (Saqlangan xabarlar) ga /stop, davom ettirish: /start
"""
import asyncio
import hashlib
import logging
import os
import random
import re
import time

from telethon import TelegramClient, events, utils
from telethon.tl import types
from telethon.sessions import StringSession
from telethon.tl.functions.messages import GetDhConfigRequest, GetDialogFiltersRequest
from telethon.tl.functions.phone import DiscardCallRequest, RequestCallRequest

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
log = logging.getLogger("avto")

FOLDER = os.environ["FOLDER_NAME"].strip()
LOG_CHAT = int(os.environ["LOG_CHAT_ID"])
SUPPORT = [x.strip() for x in os.environ["SUPPORT_ACCOUNTS"].split(",") if x.strip()]
CALLEES = [x.strip() for x in os.environ["CALL_ACCOUNTS"].split(",") if x.strip()]
OK_LIMIT = 3 * 60
TASK_LIMIT = 8 * 60
client = TelegramClient(
    StringSession(os.environ["TELEGRAM_SESSION_STRING"]),
    int(os.environ["TELEGRAM_API_ID"]),
    os.environ["TELEGRAM_API_HASH"],
    flood_sleep_threshold=600,  # Telegram kutishni so'rasa, kutadi
    device_model="Avto uzatish",
)

groups, members, state = set(), set(), {"on": True, "me": None, "warned_at": 0.0}
support, pending, forwarded, auto_ok = set(), {}, {}, set()
call_lock, call_updates = asyncio.Lock(), asyncio.Queue()


def is_ok(text):
    return (text or "").strip().lower().rstrip(".!") in {"ok", "ок", "okay"}


# Faqat shu matnlar vazifani "bajarildi" qiladi
DONE_WORD = re.compile(r"^\W*(done|fixed|tayyor|called)\b", re.IGNORECASE)
DONE_LABEL = re.compile(
    r"\b(cycle reset|cycle location|shift reset|last delivery|delivery location|last pick ?up|pick ?up location)\s*:",
    re.IGNORECASE)


def is_done(text):
    text = text or ""
    return bool(DONE_LABEL.search(text) or (DONE_WORD.match(text) and "?" not in text))


def in_window():
    return True  # 00:00-23:59, kechayu kunduz


class Cycle:
    """Bitta guruhdagi bitta topshiriq: "ok" kutish, keyin bajarilganini kutish."""

    def __init__(self, chat_id):
        self.ok = asyncio.Event()
        self.task = asyncio.create_task(alert(chat_id, self.ok))


def resolved(chat_id):
    cycle = pending.pop(chat_id, None)
    if cycle:
        cycle.task.cancel()


async def ring(user):
    """Bir marta qo'ng'iroq qiladi. Ko'tarsa yoki o'chirsa True."""
    dh = await client(GetDhConfigRequest(version=0, random_length=256))
    secret = int.from_bytes(os.urandom(256), "big")
    g_a = pow(dh.g, secret, int.from_bytes(dh.p, "big")).to_bytes(256, "big")
    protocol = types.PhoneCallProtocol(
        min_layer=92, max_layer=92, udp_p2p=True, udp_reflector=True, library_versions=["2.4.4"]
    )
    call = (await client(RequestCallRequest(
        user_id=user, g_a_hash=hashlib.sha256(g_a).digest(),
        protocol=protocol, random_id=random.randrange(1, 2**31 - 1),
    ))).phone_call
    warned = False
    try:
        end = time.monotonic() + 45
        while True:
            update = await asyncio.wait_for(call_updates.get(), max(0.1, end - time.monotonic()))
            if update.id != call.id:
                continue
            if isinstance(update, types.PhoneCallAccepted):
                warned = True
                break
            if isinstance(update, types.PhoneCallDiscarded):
                return isinstance(update.reason, (
                    types.PhoneCallDiscardReasonBusy, types.PhoneCallDiscardReasonHangup))
    except asyncio.TimeoutError:
        pass
    finally:
        reason = types.PhoneCallDiscardReasonHangup() if warned else types.PhoneCallDiscardReasonMissed()
        try:
            await client(DiscardCallRequest(
                peer=types.InputPhoneCall(id=call.id, access_hash=call.access_hash),
                duration=0, reason=reason, connection_id=0))
        except Exception as e:
            log.info("Qo'ng'iroq allaqachon tugagan: %s", e)
    return warned


async def alert(chat_id, ok):
    try:
        await asyncio.wait_for(ok.wait(), OK_LIMIT)
        await asyncio.sleep(TASK_LIMIT)
        problem = '"ok" dan keyin 8 daqiqada javob yo\'q'
    except asyncio.TimeoutError:
        problem = '3 daqiqada "ok" yozilmadi'
    due = time.monotonic()
    async with call_lock:
        # Shu vaqtdan keyin ogohlantirilgan bo'lsa, qayta qo'ng'iroq shart emas
        if state["warned_at"] < due and state["on"] and in_window():
            chat = await client.get_entity(chat_id)
            await client.send_message(
                LOG_CHAT, f"{problem}: {utils.get_display_name(chat)}", parse_mode=None)
            waiting = list(CALLEES)
            while waiting and state["on"] and in_window():
                for name in list(waiting):
                    try:
                        user = await client.get_input_entity(name)
                        if await ring(user):
                            waiting.remove(name)
                    except Exception as e:
                        log.warning("Qo'ng'iroq bo'lmadi (%s): %s", name, e)
                        await client.send_message(LOG_CHAT, f"Qo'ng'iroq bo'lmadi: {name} ({e})", parse_mode=None)
                        waiting.remove(name)
                    await asyncio.sleep(30)
            if not waiting:
                state["warned_at"] = time.monotonic()
    pending.pop(chat_id, None)


@client.on(events.Raw(types.UpdatePhoneCall))
async def on_call(update):
    call_updates.put_nowait(update.phone_call)


@client.on(events.NewMessage())
async def on_answer(event):
    """Birinchi "ok" 8 daqiqani boshlaydi; support yoki logbookning "bajarildi" matni yopadi."""
    if (event.chat_id, event.id) in auto_ok:
        return
    watcher = event.out or event.sender_id in support
    chat_id = forwarded.get(event.reply_to_msg_id) if event.chat_id == LOG_CHAT else event.chat_id
    cycle = pending.get(chat_id)
    if not cycle:
        return
    if not cycle.ok.is_set() and is_ok(event.raw_text):
        cycle.ok.set()
    elif watcher and is_done(event.raw_text):
        resolved(chat_id)  # ikkinchi "ok" va boshqa matnlar taymerga ta'sir qilmaydi


async def refresh():
    """Papkadagi guruhlar va a'zolar ro'yxatini yangilaydi."""
    await client.get_dialogs()
    result = await client(GetDialogFiltersRequest())
    for f in getattr(result, "filters", result):
        title = getattr(f, "title", "")
        if getattr(title, "text", title) != FOLDER:
            continue
        ids = {utils.get_peer_id(p) for p in list(f.include_peers) + list(f.pinned_peers)}
        ids -= {utils.get_peer_id(p) for p in f.exclude_peers}
        ids.discard(LOG_CHAT)
        people, team = set(), set()
        for chat_id in ids:
            try:
                async for user in client.iter_participants(chat_id):
                    if not user.bot and not user.is_self:
                        people.add(user.id)
            except Exception as e:
                log.warning("A'zolar o'qilmadi (%s): %s", chat_id, e)
        # Log guruhidagi hamkasblarning lichkasi uzatilmaydi
        async for user in client.iter_participants(LOG_CHAT):
            team.add(user.id)
        groups.clear()
        groups.update(ids)
        members.clear()
        members.update(people - team)
        log.info("Guruhlar: %d, lichkasi kuzatiladigan a'zolar: %d", len(groups), len(members))
        return
    log.error("Papka topilmadi: %s", FOLDER)


async def wanted(event):
    if not state["on"]:
        return False
    if event.is_private:
        if event.chat_id not in members:
            return False
    elif event.chat_id not in groups:
        return False
    sender = await event.get_sender()
    return not getattr(sender, "bot", False)


async def handle(event, messages):
    # Avval uzatamiz: yuboruvchi o'chirib ulgurmasin
    try:
        for copy in await client.forward_messages(LOG_CHAT, messages):
            if copy:
                forwarded[copy.id] = event.chat_id
    except Exception as e:
        log.warning("Uzatilmadi (%s): %s", event.chat_id, e)
        text = "\n".join(m.raw_text for m in messages if m.raw_text) or "[fayl yoki rasm]"
        chat = await event.get_chat()
        await client.send_message(
            LOG_CHAT, f"Uzatib bo'lmadi. {utils.get_display_name(chat)}:\n{text}", parse_mode=None
        )
    # Support/logbook javobiga ham, "ok" ga ham "ok" qaytarilmaydi
    if event.sender_id in support or any(is_ok(m.raw_text) for m in messages):
        return
    chat_id = event.chat_id
    if chat_id in groups and in_window() and chat_id not in pending:
        pending[chat_id] = Cycle(chat_id)
    sent = await messages[0].reply("ok")
    auto_ok.add((chat_id, sent.id))
    if chat_id in pending:
        pending[chat_id].ok.set()  # dasturning "ok" i 8 daqiqani boshlaydi


@client.on(events.NewMessage(incoming=True))
async def on_message(event):
    if event.grouped_id or event.action or not await wanted(event):
        return
    await handle(event, [event.message])


@client.on(events.Album())
async def on_album(event):
    if event.messages[0].out or not await wanted(event):
        return
    await handle(event, event.messages)


@client.on(events.NewMessage(outgoing=True, pattern=r"^/(stop|start)$"))
async def on_switch(event):
    if event.chat_id != state["me"]:
        return
    state["on"] = event.pattern_match.group(1) == "start"
    await event.reply("Yoqildi" if state["on"] else "To'xtatildi")


async def web(reader, writer):
    """Render va uyg'otuvchi xizmat uchun oddiy javob."""
    await reader.read(1024)
    status = b"200 OK" if client.is_connected() else b"503 Service Unavailable"
    writer.write(b"HTTP/1.1 " + status + b"\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok")
    await writer.drain()
    writer.close()


async def refresh_loop():
    while True:
        await asyncio.sleep(1800)
        try:
            await refresh()
        except Exception as e:
            log.warning("Ro'yxat yangilanmadi: %s", e)


async def main():
    await asyncio.start_server(web, "0.0.0.0", int(os.environ.get("PORT", 10000)))
    await client.connect()
    if not await client.is_user_authorized():
        raise SystemExit("Kalit yaroqsiz: Colab'da yangisini yasang.")
    state["me"] = (await client.get_me()).id
    await client.get_dialogs()
    for name in SUPPORT:
        support.add(await client.get_peer_id(name))
    for name in list(CALLEES):
        if await client.get_peer_id(name) == state["me"]:
            log.warning("%s - bu o'zingizning akkauntingiz, unga qo'ng'iroq qilib bo'lmaydi", name)
            CALLEES.remove(name)
    await refresh()
    task = asyncio.create_task(refresh_loop())
    await client.run_until_disconnected()
    task.cancel()


if __name__ == "__main__":
    client.loop.run_until_complete(main())
