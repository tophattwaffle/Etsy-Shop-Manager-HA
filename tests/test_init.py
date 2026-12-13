"""Config flow, sensors, new-order events and the set_made action against a mocked service."""

import pytest
import voluptuous as vol

from homeassistant import config_entries
from homeassistant.const import CONF_API_KEY, CONF_URL
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import device_registry as dr
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_capture_events

from custom_components.etsy_shop_manager.const import CONF_SCAN_INTERVAL, CONF_VERIFY_SSL, DOMAIN, EVENT_NEW_ORDER

from .conftest import API_KEY, URL, mock_service, notification, notifications_payload, order, shop_payload

SHOPS = [shop_payload("42", "ShopOne", [order("1")]), shop_payload("43", "ShopTwo", [])]


async def _setup(hass: HomeAssistant, aioclient_mock, shops=SHOPS) -> MockConfigEntry:
    mock_service(aioclient_mock, shops)
    entry = MockConfigEntry(
        domain=DOMAIN, unique_id=URL, data={CONF_URL: URL, CONF_API_KEY: API_KEY, CONF_VERIFY_SSL: True}
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_config_flow_creates_entry(hass: HomeAssistant, aioclient_mock) -> None:
    mock_service(aioclient_mock, SHOPS)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert result["type"] is FlowResultType.FORM

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_URL: URL + "/", CONF_API_KEY: API_KEY, CONF_VERIFY_SSL: True}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_URL] == URL
    assert aioclient_mock.mock_calls[0][3]["Authorization"] == f"Bearer {API_KEY}"


async def test_config_flow_reports_bad_key_and_unreachable(hass: HomeAssistant, aioclient_mock) -> None:
    mock_service(aioclient_mock, SHOPS, status=401)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_URL: URL, CONF_API_KEY: "esm_bad", CONF_VERIFY_SSL: True}
    )
    assert result["errors"] == {"base": "invalid_auth"}

    mock_service(aioclient_mock, SHOPS, status=500)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_URL: URL, CONF_API_KEY: API_KEY, CONF_VERIFY_SSL: True}
    )
    assert result["errors"] == {"base": "cannot_connect"}


async def test_sensor_per_shop_with_card_attributes(hass: HomeAssistant, aioclient_mock) -> None:
    entry = await _setup(hass, aioclient_mock)

    one = hass.states.get("sensor.shopone_open_orders")
    two = hass.states.get("sensor.shoptwo_open_orders")
    assert one is not None and two is not None
    assert one.state == "1"
    assert two.state == "0"
    assert one.attributes["open_orders"][0]["receipt_id"] == "1"
    assert one.attributes["total_items_needed"] == 1
    assert one.attributes["items_needed"][0]["title"] == "Galaxy vase"

    names = {d.name for d in dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)}
    assert names == {"ShopOne", "ShopTwo", "Etsy Shop Manager"}


async def test_new_order_fires_event_only_after_first_poll(hass: HomeAssistant, aioclient_mock) -> None:
    events = async_capture_events(hass, EVENT_NEW_ORDER)
    entry = await _setup(hass, aioclient_mock)
    assert events == []  # orders already open at startup are not "new"

    mock_service(
        aioclient_mock,
        [shop_payload("42", "ShopOne", [order("1"), order("2")]), shop_payload("43", "ShopTwo", [])],
    )
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()

    assert len(events) == 1
    data = events[0].data
    assert data["shop_name"] == "ShopOne"
    assert data["new_orders"] == 1
    assert [r["receipt_id"] for r in data["receipts"]] == ["2"]
    assert data["orders"][0]["title"] == "Galaxy vase"
    device = dr.async_get(hass).async_get(data["device_id"])
    assert device is not None and device.name == "ShopOne"
    assert hass.states.get("sensor.shopone_open_orders").state == "2"


async def test_shop_added_later_gets_a_sensor(hass: HomeAssistant, aioclient_mock) -> None:
    entry = await _setup(hass, aioclient_mock, shops=[SHOPS[0]])
    assert hass.states.get("sensor.shoptwo_open_orders") is None

    mock_service(aioclient_mock, SHOPS)
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()

    assert hass.states.get("sensor.shoptwo_open_orders").state == "0"


async def test_rejected_key_starts_reauth(hass: HomeAssistant, aioclient_mock) -> None:
    entry = await _setup(hass, aioclient_mock)
    mock_service(aioclient_mock, SHOPS, status=401)
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()

    flows = [f for f in hass.config_entries.flow.async_progress() if f["context"]["source"] == config_entries.SOURCE_REAUTH]
    assert len(flows) == 1

    mock_service(aioclient_mock, SHOPS)
    result = await hass.config_entries.flow.async_configure(flows[0]["flow_id"], {CONF_API_KEY: "esm_new"})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert entry.data[CONF_API_KEY] == "esm_new"


async def test_options_set_polling_interval(hass: HomeAssistant, aioclient_mock) -> None:
    entry = await _setup(hass, aioclient_mock)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {CONF_SCAN_INTERVAL: 120})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.runtime_data.update_interval.total_seconds() == 120


async def test_brief_outage_keeps_last_data_then_goes_unavailable(hass: HomeAssistant, aioclient_mock, freezer) -> None:
    entry = await _setup(hass, aioclient_mock)
    mock_service(aioclient_mock, SHOPS, status=503)  # e.g. the service restarting after a deploy

    freezer.tick(60)
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    state = hass.states.get("sensor.shopone_open_orders")
    assert state.state == "1"
    assert state.attributes["open_orders"][0]["receipt_id"] == "1"

    freezer.tick(600)
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get("sensor.shopone_open_orders").state == "unavailable"


async def test_options_change_does_not_reload(hass: HomeAssistant, aioclient_mock) -> None:
    entry = await _setup(hass, aioclient_mock)
    coordinator = entry.runtime_data
    result = await hass.config_entries.options.async_init(entry.entry_id)
    await hass.config_entries.options.async_configure(result["flow_id"], {CONF_SCAN_INTERVAL: 45})
    await hass.async_block_till_done()
    assert entry.runtime_data is coordinator
    assert coordinator.update_interval.total_seconds() == 45


COLORS = {"colors": {"Copper": ["#B87333"]}, "metallic": ["Copper"], "random_words": ["random"], "version": "a1"}


async def test_color_list_from_the_app_reaches_every_shop_sensor(hass: HomeAssistant, aioclient_mock) -> None:
    mock_service(aioclient_mock, SHOPS, color_config=COLORS)
    entry = MockConfigEntry(
        domain=DOMAIN, unique_id=URL, data={CONF_URL: URL, CONF_API_KEY: API_KEY, CONF_VERIFY_SSL: True}
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert hass.states.get("sensor.shopone_open_orders").attributes["color_config"] == COLORS
    assert hass.states.get("sensor.shoptwo_open_orders").attributes["color_config"] == COLORS

    # A color edit in the app shows up even when no order changed.
    changed = {**COLORS, "colors": {"Copper": ["#B87333"], "Teal": ["#008080"]}, "version": "b2"}
    mock_service(aioclient_mock, SHOPS, color_config=changed)
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get("sensor.shopone_open_orders").attributes["color_config"] == changed


async def test_older_app_without_colors_leaves_the_attribute_out(hass: HomeAssistant, aioclient_mock) -> None:
    await _setup(hass, aioclient_mock)
    assert "color_config" not in hass.states.get("sensor.shopone_open_orders").attributes


async def test_set_made_saves_in_the_app_and_shows_at_once(hass: HomeAssistant, aioclient_mock) -> None:
    await _setup(hass, aioclient_mock)
    aioclient_mock.post(f"{URL}/api/v1/orders/1/items/10/made", json={"receipt_id": "1", "transaction_id": "10", "made_quantity": 1})

    response = await hass.services.async_call(
        DOMAIN, "set_made", {"receipt_id": "1", "transaction_id": "10", "made": 1}, blocking=True, return_response=True
    )

    assert response["made_quantity"] == 1
    method, url, body, headers = aioclient_mock.mock_calls[-1][:4]
    assert (method, str(url), body) == ("POST", f"{URL}/api/v1/orders/1/items/10/made", {"made": 1})
    assert headers["Authorization"] == f"Bearer {API_KEY}"
    # The card sees it without waiting for the next poll.
    state = hass.states.get("sensor.shopone_open_orders")
    assert state.attributes["open_orders"][0]["items"][0]["made_quantity"] == 1


async def test_set_made_marks_one_piece_of_a_split_item(hass: HomeAssistant, aioclient_mock) -> None:
    split = order("1")
    split["items"] = [
        {**split["items"][0], "transaction_id": "10-1"},
        {**split["items"][0], "transaction_id": "10-2"},
    ]
    await _setup(hass, aioclient_mock, shops=[shop_payload("42", "ShopOne", [split])])
    aioclient_mock.post(
        f"{URL}/api/v1/orders/1/items/10-2/made", json={"receipt_id": "1", "transaction_id": "10-2", "made_quantity": 1}
    )

    response = await hass.services.async_call(
        DOMAIN, "set_made", {"receipt_id": "1", "transaction_id": "10-2", "made": 1}, blocking=True, return_response=True
    )

    assert response == {"receipt_id": "1", "transaction_id": "10-2", "made_quantity": 1}
    items = hass.states.get("sensor.shopone_open_orders").attributes["open_orders"][0]["items"]
    assert [i["made_quantity"] for i in items] == [0, 1]


@pytest.mark.parametrize("transaction_id", ["10-", "-1", "10-1-2", "10/../x", "abc"])
async def test_set_made_refuses_a_malformed_item_id(hass: HomeAssistant, aioclient_mock, transaction_id: str) -> None:
    await _setup(hass, aioclient_mock)
    calls = len(aioclient_mock.mock_calls)

    with pytest.raises(vol.Invalid):
        await hass.services.async_call(
            DOMAIN, "set_made", {"receipt_id": "1", "transaction_id": transaction_id, "made": 1}, blocking=True
        )
    assert len(aioclient_mock.mock_calls) == calls


async def test_set_made_reports_an_unknown_item(hass: HomeAssistant, aioclient_mock) -> None:
    await _setup(hass, aioclient_mock)
    aioclient_mock.post(f"{URL}/api/v1/orders/1/items/99/made", status=404)

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(DOMAIN, "set_made", {"receipt_id": "1", "transaction_id": "99", "made": 1}, blocking=True)
    assert hass.states.get("sensor.shopone_open_orders").attributes["open_orders"][0]["items"][0]["made_quantity"] == 0


async def test_sensor_address_alerts_attribute(hass: HomeAssistant, aioclient_mock) -> None:
    alert = {
        "receipt_id": "1",
        "order_id": 1,
        "buyer_name": "Jane Doe",
        "status": "NotFound",
        "message": "USPS cannot find this address.",
        "is_suggestion": False,
        "suggested_address": None,
    }
    shops = [shop_payload("42", "ShopOne", [order("1")], address_alerts=[alert])]
    await _setup(hass, aioclient_mock, shops=shops)

    sensor = hass.states.get("sensor.shopone_open_orders")
    assert sensor is not None
    assert sensor.attributes["address_alerts"] == [alert]

    entity = hass.data["entity_components"]["sensor"].get_entity("sensor.shopone_open_orders")
    assert "address_alerts" in entity._unrecorded_attributes


async def test_notifications_sensor_states_icons_and_attributes(hass: HomeAssistant, aioclient_mock) -> None:
    entry = await _setup(hass, aioclient_mock)
    sensor = hass.states.get("sensor.etsy_shop_manager_notifications")
    assert sensor is not None
    assert sensor.state == "0"
    assert sensor.attributes["icon"] == "mdi:bell-outline"
    assert sensor.attributes["app_url"] == URL
    assert sensor.attributes["notifications"] == []

    entity = hass.data["entity_components"]["sensor"].get_entity("sensor.etsy_shop_manager_notifications")
    assert "notifications" in entity._unrecorded_attributes
    assert "colors" in entity._unrecorded_attributes

    # Warning alert changes icon to bell-badge.
    warn_item = notification(10, severity="warning")
    mock_service(aioclient_mock, SHOPS, notifications=notifications_payload([warn_item]))
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()

    sensor = hass.states.get("sensor.etsy_shop_manager_notifications")
    assert sensor.state == "1"
    assert sensor.attributes["icon"] == "mdi:bell-badge"
    assert sensor.attributes["warning_count"] == 1
    assert sensor.attributes["notifications"][0]["title"] == warn_item["title"]

    # Critical alert changes icon to bell-alert.
    crit_item = notification(11, event="ShopNeedsReauth", severity="critical", title="Reconnect required")
    mock_service(aioclient_mock, SHOPS, notifications=notifications_payload([warn_item, crit_item]))
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()

    sensor = hass.states.get("sensor.etsy_shop_manager_notifications")
    assert sensor.state == "2"
    assert sensor.attributes["icon"] == "mdi:bell-alert"
    assert sensor.attributes["critical_count"] == 1


async def test_dismiss_notification_and_reappear_on_next_poll(hass: HomeAssistant, aioclient_mock) -> None:
    bom_alert = notification(42, event="OrderBomNeedsPick", severity="warning", reappears_until_resolved=True)
    mock_service(aioclient_mock, SHOPS, notifications=notifications_payload([bom_alert]))
    entry = MockConfigEntry(
        domain=DOMAIN, unique_id=URL, data={CONF_URL: URL, CONF_API_KEY: API_KEY, CONF_VERIFY_SSL: True}
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    aioclient_mock.post(f"{URL}/api/v1/notifications/42/dismiss", json={"ok": True, "id": 42, "dismissed": True})
    response = await hass.services.async_call(
        DOMAIN, "dismiss_notification", {"notification_id": 42}, blocking=True, return_response=True
    )
    assert response == {"ok": True, "id": 42, "dismissed": True}

    # Optimistically removed right away.
    sensor = hass.states.get("sensor.etsy_shop_manager_notifications")
    assert sensor.state == "0"
    assert sensor.attributes["notifications"] == []

    # Reappears on the next poll while unresolved in the app.
    mock_service(aioclient_mock, SHOPS, notifications=notifications_payload([bom_alert]))
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    sensor = hass.states.get("sensor.etsy_shop_manager_notifications")
    assert sensor.state == "1"
    assert sensor.attributes["notifications"][0]["id"] == 42


async def test_dismiss_all_notifications(hass: HomeAssistant, aioclient_mock) -> None:
    items = [notification(1), notification(2)]
    mock_service(aioclient_mock, SHOPS, notifications=notifications_payload(items))
    entry = MockConfigEntry(
        domain=DOMAIN, unique_id=URL, data={CONF_URL: URL, CONF_API_KEY: API_KEY, CONF_VERIFY_SSL: True}
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    aioclient_mock.post(f"{URL}/api/v1/notifications/dismiss-all", json={"ok": True, "dismissed_count": 2})
    response = await hass.services.async_call(
        DOMAIN, "dismiss_all_notifications", {}, blocking=True, return_response=True
    )
    assert response == {"ok": True, "dismissed_count": 2}
    assert hass.states.get("sensor.etsy_shop_manager_notifications").state == "0"


async def test_older_app_without_notifications_endpoint_marks_sensor_unavailable(hass: HomeAssistant, aioclient_mock) -> None:
    mock_service(aioclient_mock, SHOPS, notifications_status=404)
    entry = MockConfigEntry(
        domain=DOMAIN, unique_id=URL, data={CONF_URL: URL, CONF_API_KEY: API_KEY, CONF_VERIFY_SSL: True}
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert hass.states.get("sensor.shopone_open_orders").state == "1"
    assert hass.states.get("sensor.etsy_shop_manager_notifications").state == "unavailable"
