"""Прогон сценариев через настоящий диспетчер, Telegram подменён."""
import asyncio
import datetime as dt
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.update(ADMIN_IDS="1", DB_PATH=os.path.join(tempfile.mkdtemp(), "db.json"))

from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.base import BaseSession
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import Chat, Message, Update

from app.db import DB, db
from app.ui import emoji_fallback
from main import build

calls = []
reject_custom = False


class Fake(BaseSession):
    async def make_request(self, bot, method, timeout=None):
        if reject_custom and "tg-emoji" in (getattr(method, "text", "") or ""):
            raise TelegramBadRequest(method=method, message="custom emoji not allowed")
        calls.append(method)
        if type(method).__name__.startswith(("Send", "Edit", "Copy")):
            return Message(message_id=1, date=dt.datetime.now(), chat=Chat(id=1, type="private"))
        return True

    async def close(self):
        pass

    async def stream_content(self, *a, **k):
        yield b""


bot = Bot("1:test", session=Fake(), default=DefaultBotProperties(parse_mode="HTML"))
bot.session.middleware(emoji_fallback)
dp = build()
counter = 0


def message(uid, **extra):
    return {"message_id": 1, "date": 1, "chat": {"id": uid, "type": "private"},
            "from": {"id": uid, "is_bot": False, "first_name": "u"}, **extra}


async def feed(**payload):
    global counter
    counter += 1
    calls.clear()
    await dp.feed_update(bot, Update.model_validate({"update_id": counter, **payload}, context={"bot": bot}))


async def say(uid, text, **extra):
    if text.startswith("/"):
        extra["entities"] = [{"type": "bot_command", "offset": 0, "length": len(text)}]
    await feed(message=message(uid, text=text, **extra))


async def tap(uid, data):
    await feed(callback_query={"id": "c", "chat_instance": "x", "data": data, "message": message(uid, text="m"),
                               "from": {"id": uid, "is_bot": False, "first_name": "u"}})


async def pre(uid, oid, amount):
    await feed(pre_checkout_query={"id": "p", "currency": "XTR", "total_amount": amount, "invoice_payload": str(oid),
                                   "from": {"id": uid, "is_bot": False, "first_name": "u"}})
    return calls[0].ok


async def pay(uid, oid, amount, charge):
    await feed(message=message(uid, successful_payment={
        "currency": "XTR", "total_amount": amount, "invoice_payload": str(oid),
        "telegram_payment_charge_id": charge, "provider_payment_charge_id": "x"}))


def names():
    return [type(c).__name__ for c in calls]


async def main():
    global reject_custom
    service = db.services()[0]
    await say(2, "/start")
    assert names() == ["SendMessage"]
    await tap(2, f"buy:{service['id']}")
    await say(2, "нужен <плагин> & меню")
    order = db.orders()[0]
    assert order["status"] == "review"

    await tap(2, f"a:price:{order['id']}")          # чужой не попадает в админку
    await say(2, "5")
    assert order["status"] == "review" and order["price"] == service["price"]

    await tap(1, f"a:price:{order['id']}")
    await say(1, "500")
    assert order["status"] == "awaiting_payment" and "SendInvoice" in names()

    assert await pre(2, order["id"], 500)
    assert not await pre(2, order["id"], 1)
    assert not await pre(3, order["id"], 500)
    await tap(3, f"my:{order['id']}")               # чужой заказ не открыть
    assert names() == ["AnswerCallbackQuery"]

    await pay(2, order["id"], 500, "ch1")
    assert order["status"] == "paid"
    await pay(2, order["id"], 500, "ch1")           # повтор апдейта
    assert "RefundStarPayment" not in names()
    await pay(2, order["id"], 500, "ch2")           # двойная оплата
    assert "RefundStarPayment" in names() and order["charge_id"] == "ch1"

    await tap(1, f"a:deliver:{order['id']}")
    await feed(message=message(1, document={"file_id": "f1", "file_unique_id": "u"}))
    assert order["status"] == "done" and order["file_id"] == "f1"
    await tap(1, f"a:refund_yes:{order['id']}")
    assert order["status"] == "refunded" and "RefundStarPayment" in names()
    await tap(2, f"dl:{order['id']}")               # после возврата файл закрыт
    assert names() == ["AnswerCallbackQuery"]

    await tap(1, f"a:sfile:{service['id']}")        # готовый товар
    await feed(message=message(1, document={"file_id": "f2", "file_unique_id": "u"}))
    await tap(2, f"buy:{service['id']}")
    ready = db.orders()[0]
    await pay(2, ready["id"], ready["price"], "ch3")
    assert ready["status"] == "done" and "SendDocument" in names()

    await tap(1, "a:set:logo")
    await say(1, "🌧", entities=[{"type": "custom_emoji", "offset": 0, "length": 2, "custom_emoji_id": "777"}])
    assert db.data["emoji"]["logo"] == "777"
    await say(2, "/start")
    assert "tg-emoji" in calls[0].text
    reject_custom = True                            # без Premium бот не должен молчать
    await say(2, "/start")
    assert calls and "tg-emoji" not in calls[0].text
    reject_custom = False

    for data in ("menu", "catalog", f"srv:{service['id']}", "my", f"my:{ready['id']}", "help"):
        await tap(2, data)
        assert calls, data
    for data in ("a:panel", "a:orders", f"a:order:{order['id']}", "a:services", f"a:srv:{service['id']}",
                 f"a:toggle:{service['id']}", "a:emoji", "a:etoggle", f"a:del:{service['id']}"):
        await tap(1, data)
        assert calls, data
    await tap(1, "a:broadcast")
    await say(1, "привет всем")
    assert "CopyMessage" in names()
    await tap(1, "a:new")
    await say(1, "Название\nОписание\n100")
    assert db.services()[-1]["price"] == 100
    assert DB(os.environ["DB_PATH"]).data == db.data  # всё сохранилось на диск
    print("OK: все сценарии прошли")


asyncio.run(main())
