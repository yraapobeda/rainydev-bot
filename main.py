import asyncio
import logging

import uvicorn
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.types import BotCommand

from app import admin, config, user
from app.ui import emoji_fallback
from web.server import create_app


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
    me = await bot.get_me()
    dp = build()
    server = uvicorn.Server(uvicorn.Config(create_app(bot, me.username), host=config.WEB_HOST,
                                           port=config.WEB_PORT, access_log=False))
    # бот и сайт в одном процессе: у них общая база, и они не затирают записи друг друга
    polling = asyncio.create_task(dp.start_polling(bot, handle_signals=False, close_bot_session=False))
    polling.add_done_callback(lambda _: setattr(server, "should_exit", True))
    try:
        await server.serve()
    finally:
        if not polling.done():
            await dp.stop_polling()
        await polling
        await bot.session.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass  # остановили через Ctrl+C
