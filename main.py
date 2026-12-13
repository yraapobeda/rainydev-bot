import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.types import BotCommand

from app import admin, config, user
from app.ui import emoji_fallback


def build() -> Dispatcher:
    dp = Dispatcher()
    dp.include_routers(admin.router, user.router)
    return dp


async def main() -> None:
    logging.basicConfig(level=logging.INFO)
    if not config.BOT_TOKEN:
        raise SystemExit("Нет BOT_TOKEN. Скопируй .env.example в .env и заполни.")
    if not config.ADMIN_IDS:
        logging.warning("ADMIN_IDS пуст: админка никому не доступна. Узнай ID командой /id.")
    bot = Bot(config.BOT_TOKEN, default=DefaultBotProperties(parse_mode="HTML"))
    bot.session.middleware(emoji_fallback)
    await bot.set_my_commands([BotCommand(command="start", description="Меню"),
                               BotCommand(command="paysupport", description="Помощь по оплате"),
                               BotCommand(command="terms", description="Условия")])
    await build().start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
