import asyncio
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
tmp = tempfile.mkdtemp()
os.environ.update(ADMIN_IDS="1", DB_PATH=f"{tmp}/db.json", FILES_DIR=f"{tmp}/files",
                  PLATEGA_MERCHANT_ID="m", PLATEGA_SECRET="s", SITE_URL="http://testserver")

import io

from fastapi.testclient import TestClient

from app.db import db
from web import platega
from web.server import create_app

remote = {"status": "PENDING", "paymentDetails": {"amount": 100, "currency": "RUB"}}


async def fake_create(*args):
    return "tx1", "https://pay.example/tx1"


async def fake_status(tx):
    return remote


platega.create, platega.status = fake_create, fake_status


class FakeBot:
    async def send_message(self, *a, **k): pass
    async def get_file(self, file_id): return type("F", (), {"file_path": "x"})
    async def download_file(self, path): return io.BytesIO(b"ARCHIVE")


service = db.add_service("Сборка <script>", "Описание", 50)
service.update(file_id="f", file_name="сборка.zip", file_size=1000, price_rub=100)
client = TestClient(create_app(FakeBot(), "rainybot"))

html = client.get("/").text
assert "&lt;script&gt;" in html and "<script>Сборка" not in html
assert "100 ₽" in client.get(f"/p/{service['id']}").text
assert client.get("/offer").status_code == 200
r = client.post(f"/buy/{service['id']}", follow_redirects=False)
assert r.status_code == 303 and r.headers["location"] == "https://pay.example/tx1"
token = next(iter(db.data["web_orders"]))
assert client.get(f"/o/{token}/file").status_code == 403          # не оплачено
assert client.post("/platega/callback", json={"id": "tx1", "status": "CONFIRMED"}).status_code == 401
headers = {"X-MerchantId": "m", "X-Secret": "s"}
client.post("/platega/callback", json={"id": "tx1", "status": "CONFIRMED"}, headers=headers)
assert db.data["web_orders"][token]["status"] == "pending"        # API говорит PENDING
remote.update(status="CONFIRMED", paymentDetails={"amount": 1, "currency": "RUB"})
client.post("/platega/callback", json={"id": "tx1"}, headers=headers)
assert db.data["web_orders"][token]["status"] == "pending"        # сумма меньше
remote["paymentDetails"]["amount"] = 100
client.post("/platega/callback", json={"id": "tx1"}, headers=headers)
assert db.data["web_orders"][token]["status"] == "paid"
assert client.get(f"/o/{token}/file").content == b"ARCHIVE"
assert "Ваши покупки" in client.get("/").text
assert client.get("/o/wrong/file").status_code == 404
remote["status"] = "CHARGEBACKED"
client.post("/platega/callback", json={"id": "tx1"}, headers=headers)
assert client.get(f"/o/{token}/file").status_code == 403
service["file_size"] = 30 * 1024 * 1024                            # большой файл без копии
assert client.post(f"/buy/{service['id']}").status_code == 409
print("OK: сайт прошёл все сценарии")
