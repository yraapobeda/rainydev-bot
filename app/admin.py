import asyncio
from html import escape

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from . import config
from .db import db
from .ui import EMOJI, STATUS, btn, e, kb
from .user import send_invoice

router = Router()
router.message.filter(F.from_user.id.in_(config.ADMIN_IDS))
router.callback_query.filter(F.from_user.id.in_(config.ADMIN_IDS))


class Admin(StatesGroup):
    price = State()
    reply = State()
    deliver = State()
    new_service = State()
    service_price = State()
    service_file = State()
    service_rub = State()
    emoji = State()
    broadcast = State()


def panel():
    return kb(btn("Заказы", "a:orders", "orders"), btn("Услуги", "a:services", "catalog"),
              btn("Кастом эмодзи", "a:emoji", "logo"), btn("Рассылка", "a:broadcast", "send"),
              btn("Продажи сайта", "a:web", "stats"))


def panel_text() -> str:
    s = db.stats()
    return (f"{e('admin')} <b>Админка</b>\n{e('stats')} Клиентов: {s['users']}\n"
            f"Заказов: {s['orders']} (на оценке: {s['review']})\n"
            f"Оплачено: {s['paid']} на {s['stars']} {e('star')}")


@router.message(Command("cancel"))
@router.message(Command("admin"))
async def admin(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(panel_text(), reply_markup=panel())


@router.callback_query(F.data == "a:panel")
async def admin_panel(call: CallbackQuery, state: FSMContext):
    await state.clear()
    await call.message.edit_text(panel_text(), reply_markup=panel())
    await call.answer()


@router.callback_query(F.data == "a:orders")
async def orders(call: CallbackQuery):
    rows = [btn(f"№{o['id']} {o['title']}", f"a:order:{o['id']}", STATUS[o['status']][0])
            for o in db.orders()[:20]]
    await call.message.edit_text(f"{e('orders')} Последние заказы", reply_markup=kb(*rows, btn("Назад", "a:panel", "back")))
    await call.answer()


@router.callback_query(F.data.startswith("a:order:"))
async def order_card(call: CallbackQuery):
    order = db.order(int(call.data.split(":")[2]))
    if not order:
        return await call.answer("Нет такого заказа", show_alert=True)
    oid, status = order["id"], order["status"]
    key, name = STATUS[status]
    rows = []
    if status in ("review", "awaiting_payment"):
        rows += [btn("Назначить цену", f"a:price:{oid}", "star"), btn("Отклонить", f"a:reject:{oid}", "no")]
    if status == "paid":
        rows.append(btn("Сдать файлом", f"a:deliver:{oid}", "file"))
        rows.append(btn("Отметить готовым", f"a:done:{oid}", "ok"))
    if status in ("paid", "done"):
        rows.append(btn("Вернуть звёзды", f"a:refund:{oid}", "back"))
    rows += [btn("Написать клиенту", f"a:reply:{oid}", "send"), btn("Назад", "a:orders", "back")]
    who = f"@{escape(order['username'])}" if order["username"] else "без юзернейма"
    await call.message.answer(
        f"<b>Заказ №{oid}</b>: {escape(order['title'])}\n{e(key)} {name}\n"
        f"Клиент: {who} (<code>{order['user_id']}</code>)\nЦена: {order['price']} {e('star')}\n\n"
        f"{escape(order['task'])}", reply_markup=kb(*rows))
    await call.answer()


async def ask(call: CallbackQuery, state: FSMContext, step: State, text: str):
    parts = call.data.split(":")
    await state.set_state(step)
    await state.update_data(target=int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else None)
    await call.message.answer(f"{text}\nОтмена: /cancel")
    await call.answer()


async def target_order(state: FSMContext) -> dict | None:
    return db.order((await state.get_data())["target"])


@router.callback_query(F.data.startswith("a:price:"))
async def price(call: CallbackQuery, state: FSMContext):
    await ask(call, state, Admin.price, "Цена в звёздах (целое число):")


@router.message(Admin.price, F.text.regexp(r"^[1-9]\d{0,4}$"))
async def got_price(message: Message, state: FSMContext, bot: Bot):
    order = await target_order(state)
    await state.clear()
    if not order or order["status"] not in ("review", "awaiting_payment"):
        return await message.answer("Заказ уже нельзя переоценить.")
    order["price"], order["status"] = int(message.text), "awaiting_payment"
    db.save()
    await send_invoice(bot, order)
    await message.answer(f"{e('ok')} Счёт отправлен.")


@router.callback_query(F.data.startswith("a:reject:"))
async def reject(call: CallbackQuery, bot: Bot):
    order = db.order(int(call.data.split(":")[2]))
    if not order or order["status"] not in ("review", "awaiting_payment"):
        return await call.answer("Уже нельзя", show_alert=True)
    order["status"] = "rejected"
    db.save()
    await bot.send_message(order["user_id"], f"{e('no')} Заказ №{order['id']} отклонён.")
    await call.answer("Отклонён")


@router.callback_query(F.data.startswith("a:done:"))
async def done(call: CallbackQuery, bot: Bot):
    order = db.order(int(call.data.split(":")[2]))
    if not order or order["status"] != "paid":
        return await call.answer("Уже нельзя", show_alert=True)
    order["status"] = "done"
    db.save()
    await bot.send_message(order["user_id"], f"{e('ok')} Заказ №{order['id']} готов.")
    await call.answer("Готово")


@router.callback_query(F.data.startswith("a:refund:"))
async def refund_confirm(call: CallbackQuery):
    oid = int(call.data.split(":")[2])
    await call.message.answer(f"Точно вернуть звёзды за заказ №{oid}?",
                              reply_markup=kb(btn("Да, вернуть", f"a:refund_yes:{oid}", "ok")))
    await call.answer()


@router.callback_query(F.data.startswith("a:refund_yes:"))
async def refund(call: CallbackQuery, bot: Bot):
    order = db.order(int(call.data.split(":")[2]))
    if not order or order["status"] not in ("paid", "done"):
        return await call.answer("Возврат невозможен", show_alert=True)
    await bot.refund_star_payment(order["user_id"], order["charge_id"])
    order["status"] = "refunded"
    db.save()
    await bot.send_message(order["user_id"], f"{e('back')} Звёзды за заказ №{order['id']} возвращены.")
    await call.answer("Вернул")


@router.callback_query(F.data.startswith("a:deliver:"))
async def deliver(call: CallbackQuery, state: FSMContext):
    await ask(call, state, Admin.deliver, "Пришли файл (.jar, .zip) документом:")


@router.message(Admin.deliver, F.document)
async def got_delivery(message: Message, state: FSMContext, bot: Bot):
    order = await target_order(state)
    await state.clear()
    if not order or order["status"] != "paid":
        return await message.answer("Этот заказ не в работе.")
    await bot.send_document(order["user_id"], message.document.file_id, caption=f"Заказ №{order['id']} готов")
    order["file_id"], order["status"] = message.document.file_id, "done"
    db.save()
    await message.answer(f"{e('ok')} Отправил клиенту.")


@router.callback_query(F.data.startswith("a:reply:"))
async def reply(call: CallbackQuery, state: FSMContext):
    await ask(call, state, Admin.reply, "Текст клиенту:")


@router.message(Admin.reply, F.text)
async def got_reply(message: Message, state: FSMContext, bot: Bot):
    order = await target_order(state)
    await state.clear()
    if not order:
        return
    await bot.send_message(order["user_id"], f"{e('help')} По заказу №{order['id']}:\n{escape(message.text[:3000])}",
                           reply_markup=kb(btn("Ответить", f"msg:{order['id']}", "send")))
    await message.answer(f"{e('ok')} Отправил.")


# --- услуги ---

@router.callback_query(F.data == "a:services")
async def services(call: CallbackQuery):
    rows = [btn(f"{s['title']} · {s['price']} ⭐", f"a:srv:{s['id']}", "ok" if s["active"] else "no")
            for s in db.services()]
    await call.message.edit_text("Услуги", reply_markup=kb(
        *rows, btn("Добавить", "a:new", "add"), btn("Назад", "a:panel", "back")))
    await call.answer()


@router.callback_query(F.data.startswith("a:srv:"))
async def service_admin(call: CallbackQuery):
    service = db.service(int(call.data.split(":")[2]))
    if not service:
        return await call.answer("Нет такой услуги", show_alert=True)
    sid = service["id"]
    kind = "готовый файл, выдаётся сразу" if service["file_id"] else "на заказ"
    rows = [btn("Скрыть" if service["active"] else "Показать", f"a:toggle:{sid}", "edit"),
            btn("Цена", f"a:sprice:{sid}", "star"), btn("Прикрепить файл", f"a:sfile:{sid}", "file"),
            btn(f"Цена ₽ на сайте: {service.get('price_rub') or 'нет'}", f"a:rub:{sid}", "edit")]
    if service["file_id"]:
        rows.append(btn("Убрать файл", f"a:nofile:{sid}", "no"))
    rows += [btn("Удалить", f"a:del:{sid}", "no"), btn("Назад", "a:services", "back")]
    await call.message.edit_text(
        f"<b>{escape(service['title'])}</b>\n{escape(service['desc'])}\n\n{service['price']} {e('star')}, {kind}",
        reply_markup=kb(*rows))
    await call.answer()


@router.callback_query(F.data.startswith(("a:toggle:", "a:nofile:", "a:del:")))
async def service_action(call: CallbackQuery):
    _, action, sid = call.data.split(":")
    service = db.service(int(sid))
    if not service:
        return await call.answer("Нет такой услуги", show_alert=True)
    if action == "toggle":
        service["active"] = not service["active"]
        db.save()
    elif action == "nofile":
        service["file_id"] = None
        db.save()
    else:
        db.delete_service(int(sid))
    await services(call)


@router.callback_query(F.data == "a:new")
async def new_service(call: CallbackQuery, state: FSMContext):
    await ask(call, state, Admin.new_service, "Три строки: название, описание, цена в звёздах.")


@router.message(Admin.new_service, F.text)
async def got_service(message: Message, state: FSMContext):
    lines = [x.strip() for x in message.text.split("\n") if x.strip()]
    if len(lines) < 3 or not lines[-1].isdigit() or not 0 < int(lines[-1]) <= 99999:
        return await message.answer("Не понял. Название, описание, цена: каждое с новой строки.")
    await state.clear()
    db.add_service(lines[0][:32], "\n".join(lines[1:-1])[:1000], int(lines[-1]))
    await message.answer(f"{e('ok')} Добавил.", reply_markup=panel())


@router.callback_query(F.data.startswith("a:sprice:"))
async def service_price(call: CallbackQuery, state: FSMContext):
    await ask(call, state, Admin.service_price, "Новая цена в звёздах:")


@router.message(Admin.service_price, F.text.regexp(r"^[1-9]\d{0,4}$"))
async def got_service_price(message: Message, state: FSMContext):
    service = db.service((await state.get_data())["target"])
    await state.clear()
    if service:
        service["price"] = int(message.text)
        db.save()
        await message.answer(f"{e('ok')} Сохранил.", reply_markup=panel())


@router.callback_query(F.data.startswith("a:sfile:"))
async def service_file(call: CallbackQuery, state: FSMContext):
    await ask(call, state, Admin.service_file, "Пришли файл документом. Услуга станет готовым товаром.")


@router.message(Admin.service_file, F.document)
async def got_service_file(message: Message, state: FSMContext):
    service = db.service((await state.get_data())["target"])
    await state.clear()
    if service:
        service["file_id"] = message.document.file_id
        service["file_name"] = message.document.file_name
        service["file_size"] = message.document.file_size or 0
        db.save()
        await message.answer(f"{e('ok')} Прикрепил.", reply_markup=panel())


@router.callback_query(F.data.startswith("a:rub:"))
async def service_rub(call: CallbackQuery, state: FSMContext):
    await ask(call, state, Admin.service_rub, "Цена в рублях для сайта (0, чтобы убрать):")


@router.message(Admin.service_rub, F.text.regexp(r"^\d{1,6}$"))
async def got_service_rub(message: Message, state: FSMContext):
    service = db.service((await state.get_data())["target"])
    await state.clear()
    if service:
        service["price_rub"] = int(message.text) or None
        db.save()
        big = service.get("file_size", 0) > 20 * 1024 * 1024
        note = f"\nФайл больше 20 МБ: положи копию в data/files/{service['id']}/, иначе кнопки ₽ не будет." if big else ""
        await message.answer(f"{e('ok')} Сохранил.{note}", reply_markup=panel())


@router.callback_query(F.data == "a:web")
async def web_sales(call: CallbackQuery):
    orders = [o for o in db.data.get("web_orders", {}).values() if o["status"] == "paid"]
    lines = [f"№{o['number']} {escape(o['title'])}: {o['amount']} ₽" for o in orders[-20:]]
    total = sum(o["amount"] for o in orders)
    await call.message.edit_text("\n".join([f"Продажи с сайта: {len(orders)} на {total} ₽", *lines]),
                                 reply_markup=kb(btn("Назад", "a:panel", "back")))
    await call.answer()


# --- кастом эмодзи ---

def emoji_menu():
    buttons = [btn(key, f"a:set:{key}", key) for key in EMOJI]
    rows = [buttons[i:i + 3] for i in range(0, len(buttons), 3)]
    state = "включены" if db.data["custom_emoji"] else "выключены"
    return kb(*rows, btn(f"Сейчас {state}", "a:etoggle"), btn("Назад", "a:panel", "back"))


@router.callback_query(F.data == "a:emoji")
async def emoji(call: CallbackQuery):
    await call.message.edit_text("Выбери, какой эмодзи заменить:", reply_markup=emoji_menu())
    await call.answer()


@router.callback_query(F.data == "a:etoggle")
async def emoji_toggle(call: CallbackQuery):
    db.data["custom_emoji"] = not db.data["custom_emoji"]
    db.save()
    await emoji(call)


@router.callback_query(F.data.startswith("a:set:"))
async def emoji_set(call: CallbackQuery, state: FSMContext):
    key = call.data.split(":")[2]
    await ask(call, state, Admin.emoji, f"Пришли кастомный эмодзи для «{key}» {EMOJI[key]}")
    await state.update_data(key=key)


@router.message(Admin.emoji, F.text)
async def got_emoji(message: Message, state: FSMContext):
    found = [x.custom_emoji_id for x in message.entities or [] if x.type == "custom_emoji"]
    if not found:
        return await message.answer("Это обычный эмодзи. Нужен из премиум-набора. Отмена: /cancel")
    key = (await state.get_data())["key"]
    await state.clear()
    db.data["emoji"][key] = found[0]
    db.save()
    await message.answer(f"{e(key)} Сохранил.", reply_markup=emoji_menu())


# --- рассылка ---

@router.callback_query(F.data == "a:broadcast")
async def broadcast(call: CallbackQuery, state: FSMContext):
    await ask(call, state, Admin.broadcast, "Пришли сообщение, разошлю всем, кто нажимал /start.")


@router.message(Admin.broadcast)
async def got_broadcast(message: Message, state: FSMContext):
    await state.clear()
    sent = 0
    for user_id in list(db.data["users"]):
        try:
            await message.copy_to(int(user_id))
            sent += 1
        except Exception:
            pass
        await asyncio.sleep(0.05)  # лимиты Telegram
    await message.answer(f"Отправлено: {sent}")
