from html import escape

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, LabeledPrice, Message, PreCheckoutQuery

from . import config
from .db import db
from .ui import STATUS, btn, e, kb

router = Router()


class Client(StatesGroup):
    task = State()
    message = State()


def menu():
    return kb(btn("Услуги", "catalog", "catalog"), btn("Мои заказы", "my", "orders"),
              btn("Поддержка", "help", "help"))


async def notify_admins(bot: Bot, text: str, markup=None) -> None:
    for admin in config.ADMIN_IDS:
        try:
            await bot.send_message(admin, text, reply_markup=markup)
        except Exception:  # админ мог не нажать /start
            pass


async def send_invoice(bot: Bot, order: dict) -> None:
    await bot.send_invoice(
        chat_id=order["user_id"], title=order["title"][:32],
        description=f"Заказ №{order['id']}", payload=str(order["id"]),
        currency="XTR", provider_token="",
        prices=[LabeledPrice(label=order["title"][:32], amount=order["price"])])


@router.message(CommandStart(deep_link=True, magic=F.args.regexp(r"^buy_\d+$")))
async def start_from_site(message: Message, command: CommandObject, state: FSMContext):
    """Переход с сайта: сразу показываем нужную услугу."""
    await state.clear()
    db.add_user(message.from_user.id)
    service = db.service(int(command.args[4:]))
    if not service or not service["active"]:
        return await message.answer("Этой услуги уже нет.", reply_markup=menu())
    price = f"{'' if service['file_id'] else 'от '}{service['price']} {e('star')}"
    await message.answer(
        f"<b>{escape(service['title'])}</b>\n{escape(service['desc'])}\n\nЦена: {price}",
        reply_markup=kb(btn("Купить" if service["file_id"] else "Заказать", f"buy:{service['id']}", "ok"),
                        btn("Все услуги", "catalog", "catalog")))


@router.message(CommandStart())
async def start(message: Message, state: FSMContext):
    await state.clear()
    db.add_user(message.from_user.id)
    await message.answer(f"{e('logo')} <b>RainyDev</b>\nПлагины, боты и сайты на заказ.", reply_markup=menu())


@router.message(Command("cancel"))
async def cancel(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("Отменил.", reply_markup=menu())


@router.message(Command("id"))
async def my_id(message: Message):
    await message.answer(f"Твой ID: <code>{message.from_user.id}</code>")


@router.message(Command("paysupport", "help"))
async def paysupport(message: Message):
    await message.answer(f"{e('help')} Вопросы по оплате и заказам: откройте «Мои заказы», "
                         "выберите заказ и нажмите «Написать».", reply_markup=menu())


@router.message(Command("terms"))
async def terms(message: Message):
    await message.answer("Оплата в Telegram Stars. Заказная работа начинается после оплаты, "
                         "срок согласуется в чате заказа. Если работа не выполнена, звёзды возвращаются. "
                         "Баги в нашем коде исправляем бесплатно, новые функции оплачиваются отдельно.")


@router.callback_query(F.data == "menu")
async def to_menu(call: CallbackQuery, state: FSMContext):
    await state.clear()
    await call.message.edit_text(f"{e('logo')} <b>RainyDev</b>", reply_markup=menu())
    await call.answer()


@router.callback_query(F.data == "help")
async def help_button(call: CallbackQuery):
    await paysupport(call.message)
    await call.answer()


@router.callback_query(F.data == "catalog")
async def catalog(call: CallbackQuery):
    rows = [btn(f"{s['title']} · {'' if s['file_id'] else 'от '}{s['price']} ⭐", f"srv:{s['id']}")
            for s in db.services(only_active=True)]
    await call.message.edit_text(f"{e('catalog')} <b>Услуги</b>", reply_markup=kb(*rows, btn("Назад", "menu", "back")))
    await call.answer()


@router.callback_query(F.data.startswith("srv:"))
async def service_card(call: CallbackQuery):
    service = db.service(int(call.data.split(":")[1]))
    if not service or not service["active"]:
        return await call.answer("Услуга больше недоступна", show_alert=True)
    ready = bool(service["file_id"])
    price = f"{service['price']} {e('star')}" if ready else f"от {service['price']} {e('star')}"
    await call.message.edit_text(
        f"<b>{escape(service['title'])}</b>\n{escape(service['desc'])}\n\nЦена: {price}",
        reply_markup=kb(btn("Купить" if ready else "Заказать", f"buy:{service['id']}", "ok"),
                        btn("Назад", "catalog", "back")))
    await call.answer()


@router.callback_query(F.data.startswith("buy:"))
async def buy(call: CallbackQuery, state: FSMContext, bot: Bot):
    service = db.service(int(call.data.split(":")[1]))
    if not service or not service["active"]:
        return await call.answer("Услуга больше недоступна", show_alert=True)
    if service["file_id"]:  # готовый товар: сразу счёт
        order = db.add_order(call.from_user.id, call.from_user.username or "", service, "", "awaiting_payment")
        await send_invoice(bot, order)
    else:
        await state.set_state(Client.task)
        await state.update_data(service_id=service["id"])
        await call.message.answer(f"{e('edit')} Опишите задачу одним сообщением "
                                  "(для плагина укажите ядро и версию). Отмена: /cancel")
    await call.answer()


@router.message(Client.task, F.text)
async def got_task(message: Message, state: FSMContext, bot: Bot):
    service = db.service((await state.get_data())["service_id"])
    await state.clear()
    if not service:
        return await message.answer("Услуга больше недоступна.", reply_markup=menu())
    user = message.from_user
    order = db.add_order(user.id, user.username or "", service, message.text[:2000], "review")
    await message.answer(f"{e('wait')} Заказ №{order['id']} принят. Назову цену и пришлю счёт.", reply_markup=menu())
    await notify_admins(bot, f"{e('send')} Новый заказ №{order['id']}: {escape(order['title'])}",
                        kb(btn("Открыть", f"a:order:{order['id']}", "orders")))


@router.callback_query(F.data == "my")
async def my_orders(call: CallbackQuery):
    rows = [btn(f"№{o['id']} {o['title']}", f"my:{o['id']}", STATUS[o['status']][0])
            for o in db.orders(call.from_user.id)[:15]]
    text = f"{e('orders')} <b>Мои заказы</b>" + ("" if rows else "\nПока пусто.")
    await call.message.edit_text(text, reply_markup=kb(*rows, btn("Назад", "menu", "back")))
    await call.answer()


def own_order(call: CallbackQuery) -> dict | None:
    order = db.order(int(call.data.split(":")[1]))
    return order if order and order["user_id"] == call.from_user.id else None


@router.callback_query(F.data.startswith("my:"))
async def my_order(call: CallbackQuery):
    order = own_order(call)
    if not order:
        return await call.answer("Заказ не найден", show_alert=True)
    key, status = STATUS[order["status"]]
    rows = []
    if order["status"] == "awaiting_payment":
        rows.append(btn("Оплатить", f"pay:{order['id']}", "star"))
    if order["status"] == "done" and order["file_id"]:
        rows.append(btn("Скачать файл", f"dl:{order['id']}", "file"))
    rows += [btn("Написать", f"msg:{order['id']}", "send"), btn("Назад", "my", "back")]
    await call.message.edit_text(
        f"<b>Заказ №{order['id']}</b>: {escape(order['title'])}\n{e(key)} {status}\n"
        f"Цена: {order['price']} {e('star')}\n\n{escape(order['task'])}", reply_markup=kb(*rows))
    await call.answer()


@router.callback_query(F.data.startswith("pay:"))
async def pay(call: CallbackQuery, bot: Bot):
    order = own_order(call)
    if not order or order["status"] != "awaiting_payment":
        return await call.answer("Этот заказ нельзя оплатить", show_alert=True)
    await send_invoice(bot, order)
    await call.answer()


@router.callback_query(F.data.startswith("dl:"))
async def download(call: CallbackQuery):
    order = own_order(call)
    if not order or order["status"] != "done" or not order["file_id"]:
        return await call.answer("Файл недоступен", show_alert=True)
    await call.message.answer_document(order["file_id"])
    await call.answer()


@router.callback_query(F.data.startswith("msg:"))
async def ask_message(call: CallbackQuery, state: FSMContext):
    order = own_order(call)
    if not order:
        return await call.answer("Заказ не найден", show_alert=True)
    await state.set_state(Client.message)
    await state.update_data(order_id=order["id"])
    await call.message.answer(f"{e('send')} Напишите сообщение по заказу №{order['id']}. Отмена: /cancel")
    await call.answer()


@router.message(Client.message, F.text)
async def got_message(message: Message, state: FSMContext, bot: Bot):
    oid = (await state.get_data())["order_id"]
    await state.clear()
    await notify_admins(bot, f"{e('help')} Сообщение по заказу №{oid}:\n{escape(message.text[:3000])}",
                        kb(btn("Открыть заказ", f"a:order:{oid}", "orders")))
    await message.answer(f"{e('ok')} Отправил.", reply_markup=menu())


@router.pre_checkout_query()
async def pre_checkout(query: PreCheckoutQuery):
    order = db.order(int(query.invoice_payload))
    ok = bool(order and order["status"] == "awaiting_payment" and order["user_id"] == query.from_user.id
              and query.currency == "XTR" and query.total_amount == order["price"])
    await query.answer(ok=ok, error_message=None if ok else "Счёт устарел, откройте заказ заново.")


@router.message(F.successful_payment)
async def paid(message: Message, bot: Bot):
    payment = message.successful_payment
    order = db.order(int(payment.invoice_payload))
    charge = payment.telegram_payment_charge_id
    if order and order["charge_id"] == charge:
        return  # повтор того же апдейта
    if not order or order["status"] != "awaiting_payment":  # двойная оплата
        await bot.refund_star_payment(message.from_user.id, charge)
        return await message.answer("Этот заказ уже закрыт, звёзды вернул.")
    order["charge_id"] = charge
    order["status"] = "done" if order["file_id"] else "paid"
    db.save()
    await notify_admins(bot, f"{e('star')} Оплата {order['price']} за заказ №{order['id']}",
                        kb(btn("Открыть", f"a:order:{order['id']}", "orders")))
    await message.answer(f"{e('ok')} Оплата получена, заказ №{order['id']}.", reply_markup=menu())
    if order["file_id"]:
        await message.answer_document(order["file_id"])
