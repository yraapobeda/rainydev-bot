"""JSON-хранилище. Все методы синхронные, поэтому внутри одного процесса гонок нет."""
import json
import os
import time
from pathlib import Path

from . import config

DEFAULT_SERVICES = [
    ("Плагин на заказ", "Плагин под ваш сервер Purpur/Paper: команды, меню, награды, ивенты.", 400),
    ("Telegram-бот", "Бот под задачу: продажи, подписки, админка.", 1500),
    ("Сайт", "Простой сайт или магазин.", 2000),
]


class DB:
    def __init__(self, path: str):
        self.path = Path(path)
        if self.path.exists():
            self.data = json.loads(self.path.read_text(encoding="utf-8"))
        else:
            self.data = {"seq": 0, "services": {}, "orders": {}, "users": {}, "emoji": {}, "custom_emoji": True}
            for title, desc, price in DEFAULT_SERVICES:
                self.add_service(title, desc, price)

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)

    def _next(self) -> int:
        self.data["seq"] += 1
        return self.data["seq"]

    def add_user(self, user_id: int) -> None:
        if str(user_id) not in self.data["users"]:
            self.data["users"][str(user_id)] = int(time.time())
            self.save()

    def add_service(self, title: str, desc: str, price: int) -> dict:
        service = {"id": self._next(), "title": title, "desc": desc, "price": price,
                   "active": True, "file_id": None}
        self.data["services"][str(service["id"])] = service
        self.save()
        return service

    def service(self, sid: int) -> dict | None:
        return self.data["services"].get(str(sid))

    def services(self, only_active: bool = False) -> list[dict]:
        return [s for s in self.data["services"].values() if s["active"] or not only_active]

    def delete_service(self, sid: int) -> None:
        self.data["services"].pop(str(sid), None)
        self.save()

    def add_order(self, user_id: int, username: str, service: dict, task: str, status: str) -> dict:
        order = {"id": self._next(), "user_id": user_id, "username": username,
                 "service_id": service["id"], "title": service["title"], "task": task,
                 "price": service["price"], "status": status, "charge_id": None,
                 "file_id": service["file_id"], "created": int(time.time())}
        self.data["orders"][str(order["id"])] = order
        self.save()
        return order

    def order(self, oid: int) -> dict | None:
        return self.data["orders"].get(str(oid))

    def orders(self, user_id: int | None = None) -> list[dict]:
        found = [o for o in self.data["orders"].values() if user_id is None or o["user_id"] == user_id]
        return sorted(found, key=lambda o: o["id"], reverse=True)

    def stats(self) -> dict:
        orders = self.data["orders"].values()
        paid = [o for o in orders if o["status"] in ("paid", "done")]
        return {"users": len(self.data["users"]), "orders": len(orders),
                "paid": len(paid), "stars": sum(o["price"] for o in paid),
                "review": sum(o["status"] == "review" for o in orders)}


db = DB(config.DB_PATH)
