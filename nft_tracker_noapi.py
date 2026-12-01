"""
Трекер улучшенных NFT-подарков БЕЗ api_id/api_hash и без сессии.
Читает публичные страницы t.me/nft/<Название>-<номер>, шлёт через бота.
Переменные окружения: BOT_TOKEN, TARGET_CHAT, (необязательно) COLLECTIONS
"""
import asyncio
import html
import os
import re
import time
from collections import deque

import aiohttp
from aiohttp import web

BOT_TOKEN = os.environ["BOT_TOKEN"]
TARGET = os.environ["TARGET_CHAT"]  # @канал или числовой id (-100...)
PORT = int(os.getenv("PORT", "10000"))
DEBUG = os.getenv("DEBUG") == "1"

COLLECTIONS = [c.strip() for c in os.getenv(
    "COLLECTIONS", "PlushPepe,DurovsCap,HeartLocket,LolPop").split(",")]

MAX_PER_HOUR = 500
POLL_INTERVAL = 10
REQUEST_DELAY = 0.5

HEADERS = {"User-Agent": "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 Chrome/120 Mobile Safari/537.36"}


class HourlyLimiter:
    def __init__(self, limit):
        self.limit = limit
        self.sent = deque()

    async def wait(self):
        while True:
            now = time.time()
            while self.sent and now - self.sent[0] > 3600:
                self.sent.popleft()
            if len(self.sent) < self.limit:
                self.sent.append(now)
                return
            await asyncio.sleep(max(1, self.sent[0] + 3600 - now))


limiter = HourlyLimiter(MAX_PER_HOUR)


def strip_tags(s):
    return html.unescape(re.sub(r"<[^>]+>", "", s)).strip()


def parse_page(page, number):
    """Возвращает (model, owner) или None, если такого подарка ещё нет."""
    title_m = re.search(r'<meta property="og:title" content="([^"]*)"', page)
    title = html.unescape(title_m.group(1)) if title_m else ""
    is_gift = ("tgme_gift" in page) or bool(re.search(r"#\d+", title))
    if not is_gift:
        return None

    def row(name):
        m = re.search(rf"<th[^>]*>\s*{name}\s*</th>\s*<td[^>]*>(.*?)</td>", page, re.S | re.I)
        return m.group(1) if m else None

    model_raw = row("Model")
    model = strip_tags(model_raw) if model_raw else None
    if not model:
        d = re.search(r'<meta property="og:description" content="([^"]*)"', page)
        if d:
            m = re.search(r"Model:\s*([^\n\r]+)", html.unescape(d.group(1)))
            if m:
                model = m.group(1).strip()
    model = re.sub(r"\s*\d+(\.\d+)?%\s*$", "", model or "?")

    owner_raw = row("Owner")
    owner = "скрыт"
    if owner_raw:
        link = re.search(r'href="https?://t\.me/([A-Za-z0-9_]{4,})"', owner_raw)
        if link:
            owner = f"@{link.group(1)}"
        elif strip_tags(owner_raw):
            owner = strip_tags(owner_raw)
    return model, owner


async def fetch_gift(session, name, number):
    slug = f"{name}-{number}"
    while True:
        async with session.get(f"https://t.me/nft/{slug}", headers=HEADERS) as r:
            if r.status == 429:
                await asyncio.sleep(int(r.headers.get("Retry-After", "30")))
                continue
            if r.status != 200:
                return None
            page = await r.text()
        if DEBUG:
            print(slug, "->", parse_page(page, number), flush=True)
        return parse_page(page, number)


async def find_current_max(session, name):
    hi = 1
    while await fetch_gift(session, name, hi):
        hi *= 2
        await asyncio.sleep(REQUEST_DELAY)
    lo = hi // 2
    while lo + 1 < hi:
        mid = (lo + hi) // 2
        if await fetch_gift(session, name, mid):
            lo = mid
        else:
            hi = mid
        await asyncio.sleep(REQUEST_DELAY)
    return lo


async def send(session, name, number, model, owner):
    slug = f"{name}-{number}"
    text = (f"🎁 Улучшен подарок\nМодель: {model}\n"
            f"Владелец: {owner}\nhttps://t.me/nft/{slug}")
    await limiter.wait()
    while True:
        async with session.post(
            f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
            json={"chat_id": TARGET, "text": text},
        ) as r:
            data = await r.json()
        if data.get("ok"):
            return
        if data.get("error_code") == 429:
            await asyncio.sleep(data["parameters"]["retry_after"] + 1)
            continue
        print("Ошибка отправки:", data, flush=True)
        return


async def tracker():
    async with aiohttp.ClientSession() as session:
        state = {}
        while True:
            for name in COLLECTIONS:
                # Определяем текущий последний номер. Если страницы не читаются
                # (результат 0), ничего не отправляем и пробуем позже,
                # чтобы не засыпать чат старыми подарками.
                if name not in state:
                    last = await find_current_max(session, name)
                    if last == 0:
                        print(f"{name}: страницы не читаются, пропуск", flush=True)
                        continue
                    state[name] = last
                    print(f"{name}: старт с #{last} (старые не отправляем)", flush=True)
                    continue
                while True:
                    n = state[name] + 1
                    info = await fetch_gift(session, name, n)
                    await asyncio.sleep(REQUEST_DELAY)
                    if info is None:
                        break
                    await send(session, name, n, *info)
                    state[name] = n
            await asyncio.sleep(POLL_INTERVAL)


async def health(_):
    return web.Response(text="ok")


async def debug_page(request):
    slug = request.query.get("slug", "PlushPepe-1")
    async with aiohttp.ClientSession() as session:
        async with session.get(f"https://t.me/nft/{slug}", headers=HEADERS) as r:
            body = await r.text()
            head = f"status={r.status} final_url={r.url} len={len(body)}\n\n"
    num = re.search(r"-(\d+)$", slug)
    parsed = parse_page(body, num.group(1) if num else "0")
    i = body.find("</svg>")
    shown = body[i + 6:] if i != -1 else body[-5000:]
    text = head + f"parsed={parsed}\n\n" + shown[:6000]
    return web.Response(text=text, content_type="text/plain")


async def main():
    app = web.Application()
    app.router.add_get("/", health)
    app.router.add_get("/debug", debug_page)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", PORT).start()
    await tracker()


if __name__ == "__main__":
    asyncio.run(main())
