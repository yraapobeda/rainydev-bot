"""Минимальный клиент Platega: создать платёж и проверить статус."""
import httpx

from app import config


def enabled() -> bool:
    return bool(config.PLATEGA_MERCHANT_ID and config.PLATEGA_SECRET)


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(base_url=config.PLATEGA_URL, timeout=15, headers={
        "X-MerchantId": config.PLATEGA_MERCHANT_ID, "X-Secret": config.PLATEGA_SECRET})


async def create(amount: int, order_id: str, description: str, return_url: str) -> tuple[str, str]:
    async with _client() as client:
        response = await client.post("/v2/transaction/process", json={
            "paymentDetails": {"amount": amount, "currency": "RUB"}, "description": description,
            "return": return_url, "failedUrl": return_url, "payload": order_id})
        response.raise_for_status()
        data = response.json()
    return data["transactionId"], data.get("url") or data["redirect"]


async def status(transaction_id: str) -> dict:
    async with _client() as client:
        response = await client.get(f"/transaction/{transaction_id}")
        response.raise_for_status()
        return response.json()
