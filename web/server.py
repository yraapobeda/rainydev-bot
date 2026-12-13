import hmac
import logging
import secrets
import time
from pathlib import Path

from aiogram import Bot
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app import config
from app.db import db

from . import platega

BASE = Path(__file__).parent
TG_LIMIT = 20 * 1024 * 1024  # больше бот скачать из Telegram не может
templates = Jinja2Templates(directory=BASE / "templates")


def local_file(service_id: int) -> Path | None:
    folder = Path(config.FILES_DIR) / str(service_id)
    return next((p for p in sorted(folder.glob("*")) if p.is_file()), None) if folder.is_dir() else None


def rub_available(service: dict) -> bool:
    """Берём рубли, только если точно сможем отдать файл."""
    if not (platega.enabled() and service.get("price_rub") and service["file_id"]):
        return False
    return bool(local_file(service["id"])) or 0 < service.get("file_size", 0) <= TG_LIMIT


def size_label(size: int) -> str:
    if not size:
        return ""
    return f"{size / 1048576:.1f} МБ" if size >= 1048576 else f"{max(1, size // 1024)} КБ"


def create_app(bot: Bot, bot_username: str) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.mount("/static", StaticFiles(directory=BASE / "static"), name="static")
    hits: dict[str, list[float]] = {}
    checked: dict[str, float] = {}

    def page(request: Request, name: str, **context) -> Response:
        response = templates.TemplateResponse(request, name, {
            "bot": bot_username, "size_label": size_label, "rub_available": rub_available, **context})
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        return response

    def public_service(service_id: int) -> dict:
        service = db.service(service_id)
        if not service or not service["active"]:
            raise HTTPException(404)
        return service

    def web_order(token: str) -> dict:
        order = db.data.setdefault("web_orders", {}).get(token)
        if not order:
            raise HTTPException(404)
        return order

    async def sync(token: str) -> None:
        """Статус берём только из API Platega, телу колбэка не верим."""
        order = web_order(token)
        remote = await platega.status(order["transaction_id"])
        details = remote.get("paymentDetails") or {}
        state = remote.get("status")
        if state == "CONFIRMED" and order["status"] == "pending":
            if float(details.get("amount", 0)) < order["amount"] or details.get("currency") != "RUB":
                logging.error("Platega: сумма не совпала по заказу %s", order["number"])
                return
            order["status"] = "paid"
            db.save()
            for admin in config.ADMIN_IDS:
                try:
                    await bot.send_message(admin, f"Продажа с сайта №{order['number']}: {order['amount']} ₽")
                except Exception:
                    logging.warning("Не смог уведомить админа %s", admin)
        elif state in ("CANCELED", "EXPIRED", "FAILED") and order["status"] == "pending":
            order["status"] = "canceled"
            db.save()
        elif state == "CHARGEBACKED" and order["status"] == "paid":
            order["status"] = "refunded"
            db.save()

    @app.get("/")
    async def index(request: Request):
        services = db.services(only_active=True)
        mine = [o for t in request.cookies.get("orders", "").split(",")
                if (o := db.data.get("web_orders", {}).get(t)) and o["status"] == "paid"]
        return page(request, "index.html", products=[s for s in services if s["file_id"]],
                    custom=[s for s in services if not s["file_id"]], mine=mine)

    @app.get("/p/{service_id}")
    async def product(request: Request, service_id: int):
        return page(request, "product.html", s=public_service(service_id))

    @app.post("/buy/{service_id}")
    async def buy(request: Request, service_id: int):
        service = public_service(service_id)
        if not rub_available(service):
            raise HTTPException(409, "Оплата рублями для этого товара недоступна")
        ip = request.client.host if request.client else "?"
        recent = [t for t in hits.get(ip, []) if time.time() - t < 600]
        if len(recent) >= 10:
            raise HTTPException(429, "Слишком много заказов, подождите 10 минут")
        hits[ip] = recent + [time.time()]

        token = secrets.token_urlsafe(24)
        number = db._next()
        transaction_id, pay_url = None, None
        try:
            transaction_id, pay_url = await platega.create(
                service["price_rub"], token, f"Заказ {number}: {service['title']}"[:64],
                f"{config.SITE_URL}/o/{token}")
        except Exception:
            logging.exception("Platega: не удалось создать платёж")
            raise HTTPException(502, "Платёжный сервис не ответил, попробуйте позже")
        db.data.setdefault("web_orders", {})[token] = {
            "token": token, "number": number, "service_id": service_id, "title": service["title"],
            "amount": service["price_rub"], "file_id": service["file_id"],
            "file_name": service.get("file_name") or "archive.zip",
            "transaction_id": transaction_id, "pay_url": pay_url, "status": "pending",
            "created": int(time.time())}
        db.save()
        response = RedirectResponse(pay_url, status_code=303)
        old = [t for t in request.cookies.get("orders", "").split(",") if t][-9:]
        response.set_cookie("orders", ",".join(old + [token]), max_age=365 * 86400, httponly=True,
                            samesite="lax", secure=config.SITE_URL.startswith("https"))
        return response

    @app.get("/o/{token}")
    async def order_page(request: Request, token: str):
        order = web_order(token)
        if order["status"] == "pending" and time.time() - checked.get(token, 0) > 5:
            checked[token] = time.time()
            try:
                await sync(token)
            except Exception:
                logging.exception("Platega: не удалось проверить статус")
        return page(request, "order.html", o=order)

    @app.get("/o/{token}/file")
    async def download(token: str):
        order = web_order(token)
        if order["status"] != "paid":
            raise HTTPException(403, "Заказ не оплачен")
        if path := local_file(order["service_id"]):
            return FileResponse(path, filename=path.name)
        try:
            info = await bot.get_file(order["file_id"])
            content = await bot.download_file(info.file_path)
        except Exception:
            logging.exception("Не смог скачать файл из Telegram")
            raise HTTPException(502, "Не удалось получить файл, напишите в поддержку")
        from urllib.parse import quote
        return Response(content.read(), media_type="application/octet-stream", headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(order['file_name'])}"})

    @app.post("/platega/callback")
    async def callback(request: Request):
        ok = platega.enabled() and \
            hmac.compare_digest(request.headers.get("X-MerchantId", "").encode(), config.PLATEGA_MERCHANT_ID.encode()) and \
            hmac.compare_digest(request.headers.get("X-Secret", "").encode(), config.PLATEGA_SECRET.encode())
        if not ok:
            raise HTTPException(401)
        transaction_id = (await request.json()).get("id")
        for token, order in list(db.data.get("web_orders", {}).items()):
            if order["transaction_id"] == transaction_id:
                await sync(token)  # при ошибке вернётся 500, и Platega повторит
                break
        return {"ok": True}

    @app.get("/offer")
    async def offer(request: Request):
        return page(request, "offer.html", seller=config.SELLER_NAME, inn=config.SELLER_INN,
                    contact=config.SUPPORT_CONTACT)

    return app
