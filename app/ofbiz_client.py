"""Thin client for the OFBiz REST module (hot-deploy/rest, mounted at /rest/suprabhat).

The agent never talks to OFBiz directly: tools call this client, and this client
returns small, trimmed dicts so we do not waste LLM tokens on large payloads.

Two implementations:
- MockOfbizClient: in-memory sample data, so the bot runs without an OFBiz server.
- LiveOfbizClient: calls the real REST endpoints (RetailerApiServices.java).
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any, Protocol

import httpx


class OfbizError(Exception):
    """Raised when OFBiz returns an error. The message is safe to show the model."""


@dataclass
class OrderLine:
    product_id: str
    quantity: int


class OfbizClient(Protocol):
    async def get_retailer(self, tenant_id: str, retailer_id: str) -> dict[str, Any]: ...
    async def list_products(self, tenant_id: str, retailer_id: str) -> list[dict[str, Any]]: ...
    async def recent_orders(self, tenant_id: str, retailer_id: str, month: date) -> list[dict[str, Any]]: ...
    async def outstanding_balance(self, tenant_id: str, retailer_id: str, month: date) -> dict[str, Any]: ...
    async def place_order(
        self, tenant_id: str, retailer_id: str, lines: list[OrderLine], delivery_date: date, idempotency_key: str
    ) -> dict[str, Any]: ...


def month_param(d: date) -> str:
    """OFBiz services parse months with SimpleDateFormat("dd-MMMM-yyyy"), e.g. 01-December-2026."""
    return d.replace(day=1).strftime("%d-%B-%Y")


# --------------------------------------------------------------------------- mock

_MOCK_PRODUCTS = [
    {"product_id": "TM500", "name": "Toned Milk 500 ml", "unit_price": "27.00"},
    {"product_id": "TM1L", "name": "Toned Milk 1 L", "unit_price": "54.00"},
    {"product_id": "FCM500", "name": "Full Cream Milk 500 ml", "unit_price": "34.00"},
    {"product_id": "CURD500", "name": "Curd 500 g", "unit_price": "35.00"},
    {"product_id": "GHEE1L", "name": "Ghee 1 L", "unit_price": "650.00"},
]


@dataclass
class MockOfbizClient:
    """Sample data for demos and tests. One tenant 'demo', one retailer 'R1001'."""

    orders: dict[str, dict[str, Any]] = field(default_factory=dict)  # idempotency_key -> order
    _seq: itertools.count = field(default_factory=lambda: itertools.count(1042))

    def _check(self, tenant_id: str, retailer_id: str) -> None:
        if tenant_id != "demo" or retailer_id != "R1001":
            raise OfbizError(f"Retailer {retailer_id} not found in tenant {tenant_id}")

    async def get_retailer(self, tenant_id: str, retailer_id: str) -> dict[str, Any]:
        self._check(tenant_id, retailer_id)
        return {"retailer_id": retailer_id, "name": "Sri Lakshmi Stores", "route": "Route 7", "language": "en"}

    async def list_products(self, tenant_id: str, retailer_id: str) -> list[dict[str, Any]]:
        self._check(tenant_id, retailer_id)
        return [dict(p) for p in _MOCK_PRODUCTS]

    async def recent_orders(self, tenant_id: str, retailer_id: str, month: date) -> list[dict[str, Any]]:
        self._check(tenant_id, retailer_id)
        sample = [{"order_id": "SO-1031", "date": "2026-12-01", "total": "1350.00", "status": "Delivered"}]
        return sample + [
            {"order_id": o["order_id"], "date": o["delivery_date"], "total": o["total"], "status": o["status"]}
            for o in self.orders.values()
        ]

    async def outstanding_balance(self, tenant_id: str, retailer_id: str, month: date) -> dict[str, Any]:
        self._check(tenant_id, retailer_id)
        return {"month": month_param(month), "net_amount_due": "12450.00", "currency": "INR"}

    async def place_order(
        self, tenant_id: str, retailer_id: str, lines: list[OrderLine], delivery_date: date, idempotency_key: str
    ) -> dict[str, Any]:
        self._check(tenant_id, retailer_id)
        if idempotency_key in self.orders:  # repeated Confirm or webhook re-delivery
            return self.orders[idempotency_key]
        prices = {p["product_id"]: Decimal(p["unit_price"]) for p in _MOCK_PRODUCTS}
        unknown = [line.product_id for line in lines if line.product_id not in prices]
        if unknown:
            raise OfbizError(f"Unknown product ids: {', '.join(unknown)}")
        total = sum(prices[line.product_id] * line.quantity for line in lines)
        order = {
            "order_id": f"SO-{next(self._seq)}",
            "delivery_date": delivery_date.isoformat(),
            "total": f"{total:.2f}",
            "status": "Created",
        }
        self.orders[idempotency_key] = order
        return order


# --------------------------------------------------------------------------- live


@dataclass
class LiveOfbizClient:
    """Calls hot-deploy/rest. Uses a service account; OFBiz expects login.username /
    login.password / tenantId as query params on every call (see RetailerApiServices)."""

    base_url: str
    username: str
    password: str
    verify_tls: bool = True
    timeout: float = 20.0

    async def _get(self, path: str, tenant_id: str, **params: str) -> dict[str, Any]:
        query = {"login.username": self.username, "login.password": self.password, "tenantId": tenant_id, **params}
        async with httpx.AsyncClient(base_url=self.base_url, verify=self.verify_tls, timeout=self.timeout) as client:
            try:
                resp = await client.get(path, params=query)
            except httpx.HTTPError as exc:
                raise OfbizError(f"OFBiz is not reachable ({type(exc).__name__})") from exc
        if resp.status_code != 200:
            raise OfbizError(f"OFBiz {path} returned HTTP {resp.status_code}")
        data = resp.json()
        if isinstance(data, dict) and data.get("responseMessage") == "error":
            raise OfbizError(str(data.get("errorMessage") or "OFBiz returned an error"))
        return data

    async def get_retailer(self, tenant_id: str, retailer_id: str) -> dict[str, Any]:
        # getRetailerDetails prefixes "01-" itself, so it wants "MMMM-yyyy".
        data = await self._get("/getRetailerDetails", tenant_id, retailerId=retailer_id,
                               indentDate=date.today().strftime("%B-%Y"))
        return {"retailer_id": retailer_id, "details": _trim(data)}

    async def list_products(self, tenant_id: str, retailer_id: str) -> list[dict[str, Any]]:
        data = await self._get("/getRetailerProducts", tenant_id, retailerId=retailer_id)
        rows = data.get("productDetailsList") or []
        return [_trim(row) for row in rows[:60]]

    async def recent_orders(self, tenant_id: str, retailer_id: str, month: date) -> list[dict[str, Any]]:
        data = await self._get("/getFacilityOrders", tenant_id, facilityId=retailer_id, selectedMonth=month_param(month))
        rows = data.get("ordersResult") or []
        return [_trim(row) for row in rows[-10:]]

    async def outstanding_balance(self, tenant_id: str, retailer_id: str, month: date) -> dict[str, Any]:
        data = await self._get("/getRetailerPartyLedger", tenant_id, retailerId=retailer_id,
                               selectedMonth=month_param(month))
        return {"month": month_param(month), "net_amount_due": data.get("NetAmount"), "currency": "INR"}

    async def place_order(
        self, tenant_id: str, retailer_id: str, lines: list[OrderLine], delivery_date: date, idempotency_key: str
    ) -> dict[str, Any]:
        # TODO: wire to the shopping-cart APIs (ShoppingCartRestAPIs.java):
        #   POST /suprabhat/V2/shoppingcart/addingProductsToCart
        #   POST /suprabhat/V2/shoppingcart/createOrderAndInvoiceForCartItems
        # and make OFBiz honour idempotency_key before enabling this in production.
        raise OfbizError("Placing orders through live OFBiz is not wired yet in this sample")


def _trim(row: Any, max_fields: int = 12) -> Any:
    """Keep only scalar fields (and at most max_fields) so tool results stay small."""
    if not isinstance(row, dict):
        return row
    scalars = {k: v for k, v in row.items() if isinstance(v, (str, int, float, bool)) or v is None}
    return dict(itertools.islice(scalars.items(), max_fields))


def build_client(settings) -> OfbizClient:
    if settings.ofbiz_mode == "live":
        return LiveOfbizClient(
            base_url=settings.ofbiz_base_url,
            username=settings.ofbiz_username,
            password=settings.ofbiz_password.get_secret_value(),
            verify_tls=settings.ofbiz_verify_tls,
            timeout=settings.ofbiz_timeout_seconds,
        )
    return MockOfbizClient()
