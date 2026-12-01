# NFT Gift Tracker

Бот следит за новыми улучшенными NFT-подарками Telegram и пишет в канал
модель, владельца и ссылку на подарок. Лимит: до 500 сообщений в час.

## Переменные окружения
- `BOT_TOKEN` — токен бота от @BotFather (бот должен быть админом канала)
- `TARGET_CHAT` — `@канал` или числовой id (`-100...`)
- `COLLECTIONS` — необязательно, названия через запятую (по умолчанию `PlushPepe,DurovsCap,HeartLocket,LolPop`)
- `DEBUG` — `1`, чтобы выводить в логи результат разбора страниц

## Запуск на Render
- Тип: Web Service
- Build Command: `pip install -r requirements.txt`
- Start Command: `python nft_tracker_noapi.py`
