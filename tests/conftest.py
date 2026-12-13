"""Fixtures and a mocked Etsy Shop Manager service."""

import sys

import pytest

from custom_components.etsy_shop_manager.const import DOMAIN

if sys.platform == "win32":
    # HA's test plugin blocks sockets before each test, but Windows' event loop needs a local socket pair
    # internally. Skip the block on Windows; HTTP is still mocked (aioclient_mock), so nothing reaches the network.
    import asyncio

    import pytest_socket
    from homeassistant import runner

    pytest_socket.disable_socket = lambda *args, **kwargs: None
    # HA's HTTP client (aiodns) needs a selector loop; Windows defaults to the proactor loop.
    if hasattr(runner, "HassEventLoopPolicy"):
        runner.HassEventLoopPolicy._loop_factory = asyncio.SelectorEventLoop
    elif hasattr(asyncio, "WindowsSelectorEventLoopPolicy"):
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

URL = "https://etsy.example.lan"
API_KEY = "esm_testkey"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Load integrations from custom_components."""
    yield


def order(receipt_id: str, ship_by: int = 1760800000) -> dict:
    return {
        "receipt_id": receipt_id,
        "buyer_name": f"Buyer {receipt_id}",
        "ship_by_ts": ship_by,
        "order_total": 19.99,
        "currency_code": "USD",
        "items": [
            {
                "transaction_id": f"{receipt_id}0",
                "title": "Galaxy vase",
                "quantity": 1,
                "made_quantity": 0,
                "variations": [{"property": "Color", "value": "Black"}],
                "listing_id": "7001",
                "image_url": "https://i.etsystatic.com/x.jpg",
            }
        ],
    }


def shop_payload(shop_id: str, name: str, orders: list[dict], address_alerts: list[dict] | None = None) -> dict:
    return {
        "shop_id": shop_id,
        "shop_name": name,
        "url": f"https://www.etsy.com/shop/{name}",
        "open_orders_count": len(orders),
        "total_items_needed": len(orders),
        "items_needed": [{"title": "Galaxy vase", "quantity": len(orders)}] if orders else [],
        "open_orders": orders,
        "address_alerts": address_alerts or [],
        "orders_synced_at": 1760900000,
    }


def notification(
    notification_id: int = 1,
    event: str = "OrderBomNeedsPick",
    severity: str = "warning",
    title: str = "Pick BOM parts · #1",
    message: str = "Buyer 1 · Key Switch — pick sub-items so workshop stock stays accurate.",
    reappears_until_resolved: bool = True,
) -> dict:
    return {
        "id": notification_id,
        "event": event,
        "category": "Orders",
        "severity": severity,
        "accent_color": "#e5a13a" if severity == "warning" else "#ef6b5b" if severity == "critical" else "#5aa2ee",
        "title": title,
        "message": message,
        "dedupe_key": f"order:{notification_id}:bom-needs-pick",
        "shop_id": "42",
        "shop_name": "ShopOne",
        "receipt_id": "1",
        "listing_id": None,
        "action_url": "orders?q=1",
        "has_image": True,
        "image_url": "https://i.etsystatic.com/x.jpg",
        "occurrence_count": 1,
        "is_dismissed": False,
        "is_resolved": False,
        "auto_resolved": False,
        "reappears_until_resolved": reappears_until_resolved,
        "created_at_ts": 1760900000,
        "updated_at_ts": 1760900000,
    }


def notifications_payload(items: list[dict] | None = None, app_url: str | None = URL) -> dict:
    items = items or []
    return {
        "generated_at": 1760900000,
        "app_url": app_url,
        "active_count": len(items),
        "unread_count": len(items),
        "critical_count": sum(1 for i in items if i.get("severity") == "critical"),
        "warning_count": sum(1 for i in items if i.get("severity") == "warning"),
        "colors": {
            "info": "#5aa2ee",
            "success": "#5cc98d",
            "warning": "#e5a13a",
            "critical": "#ef6b5b",
        },
        "notifications": items,
    }


def mock_service(
    aioclient_mock,
    shops: list[dict],
    status: int = 200,
    color_config: dict | None = None,
    notifications: dict | None = None,
    notifications_status: int | None = None,
) -> None:
    aioclient_mock.clear_requests()
    aioclient_mock.get(
        f"{URL}/api/v1/shops",
        status=status,
        json={"shops": [{"shop_id": s["shop_id"], "shop_name": s["shop_name"]} for s in shops]},
    )
    payload = {"shops": shops}
    if color_config is not None:
        payload["color_config"] = color_config
    aioclient_mock.get(f"{URL}/api/v1/open-orders", status=status, json=payload)
    aioclient_mock.get(
        f"{URL}/api/v1/notifications?include_dismissed=false&limit=50",
        status=notifications_status if notifications_status is not None else status,
        json=notifications if notifications is not None else notifications_payload(),
    )
