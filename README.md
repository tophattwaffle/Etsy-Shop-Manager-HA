# Etsy Shop Manager for Home Assistant

Shows open Etsy orders in Home Assistant from your self-hosted **Etsy Shop Manager** service. Home Assistant talks
only to that service on your LAN (with an API key); the service is the one that talks to Etsy.

It replaces the old `etsyapp` integration. The domain is different (`etsy_shop_manager`), so both can run side by
side while you switch dashboards and automations over.

The dashboard card that shows these orders, `etsy-orders-card`, lives in its own repository,
[Etsy-Shop-Manager-HA-Card](https://github.com/tophattwaffle/Etsy-Shop-Manager-HA-Card).

## What you get

For each shop connected in the app:

- A device, and an **Open orders** sensor (`sensor.<shop>_open_orders`). Its state is the number of open
  (paid, not yet shipped) orders. Its attributes are the same ones the old `etsyapp` Open Orders sensor had, so the
  `etsy-orders-card` works unchanged:
  `open_orders_count`, `total_items_needed`, `items_needed`, `open_orders` (each with `receipt_id`, `buyer_name`,
  `ship_by_ts`, `order_total`, `currency_code`, `items[]` with `title`, `quantity`, `variations`, `personalization`,
  `image_url`, …), plus `shop_id`, `shop_name` and `orders_synced_at`. Each item also has `transaction_id` and
  `made_quantity` (units marked made in the app or on the card). `color_config` carries the app's order colors,
  and `address_alerts` carries active USPS address alerts for open orders. `open_orders`, `items_needed`,
  `color_config` and `address_alerts` are kept out of the recorder (HA limits recorded attributes to 16 KB).
- An event, `etsy_shop_manager_new_order`, when an order appears that wasn't open at the previous update, and a
  matching **New order received** device trigger. Event data: `device_id`, `shop_id`, `shop_name`, `new_orders`,
  `receipts` (the new orders, same shape as `open_orders`) and `orders` (their items, flattened). Orders already
  open when Home Assistant starts are not announced.
- An action, **Mark item made** (`etsy_shop_manager.set_made`, integration 0.4.0 or later), with `receipt_id`,
  `transaction_id` and `made` (units made, 0 to unmark). It saves the mark in the app, the same mark the app's Orders
  and To make pages set, and the sensor shows it right away. Nothing is sent to Etsy. The card's Made checkboxes use it.
  When the app has split an item into pieces, each piece is its own item with an id like `9001-2`; from 0.6.1 the
  action takes those ids too.

Shops connected in the app later get their sensor automatically at the next update.

For the service itself (integration 0.7.0 or later):

- A **Notifications** sensor (`sensor.etsy_shop_manager_notifications`). Its state is the number of active visual
  notifications (`active_count`). Attributes carry `active_count`, `unread_count`, `critical_count`, `warning_count`,
  `generated_at`, `colors`, `app_url`, and `notifications[]` (`notifications` and `colors` are kept out of the
  recorder).
- Actions **Dismiss notification** (`etsy_shop_manager.dismiss_notification`, with `notification_id`) and **Dismiss
  all notifications** (`etsy_shop_manager.dismiss_all_notifications`), used by `etsy-shop-manager-notifications-card`
  and automations. Alerts marked `reappears_until_resolved` (such as orders whose BOM still needs picking) will
  reappear on the next app sweep until resolved in the app.

## Install

**HACS:** add `https://github.com/tophattwaffle/Etsy-Shop-Manager-HA` in HACS → ⋮ → Custom repositories (category *Integration*),
install **Etsy Shop Manager**, and restart Home Assistant.

**Manually:** copy `custom_components/etsy_shop_manager` into your Home Assistant `config/custom_components/`
folder and restart.

## Set up

1. In the Etsy Shop Manager app: **Admin → API keys → Create key** (name it e.g. "Home Assistant"). Copy the key
   (it starts with `esm_` and is only shown once).
2. In Home Assistant: **Settings → Devices & services → Add integration → Etsy Shop Manager**. Enter the address you
   open the app at (e.g. `https://etsy.example.lan`) and the key. Turn off *Verify the SSL certificate* only if the
   app uses a certificate Home Assistant doesn't trust.
3. Optional: **Configure** sets how often Home Assistant asks the service for open orders (default 30 s, 5–3600).
   That's cheap: it stays on the LAN. How often the *service* checks Etsy is set in the app under
   **Admin → Settings → Order polling** (default 5 minutes, as the old integration polled).

If the key is revoked in the app, Home Assistant asks for a new one (a repair/re-authenticate prompt).

If the service is briefly unreachable (for example while it restarts after an update), the sensors keep their
last values for up to 5 minutes instead of going unavailable, so dashboards don't blank out.

Once the card and automations use the new sensors and event, remove the `etsyapp` integration.

## Development

```bash
pip install pytest-homeassistant-custom-component
pytest
```

The tests run the integration in a real Home Assistant against a mocked service (config flow, sensors, new-order
events, re-authentication, options). On Windows, `tests/conftest.py` adapts HA's Linux-oriented test setup, and
HA's cleanup check reports one lingering shutdown thread on the first test; the tests themselves pass.

The service side (the `/api/v1` API this integration reads, see `docs/API.md`) is in the Etsy Shop Manager app
repository. Since 0.6.0 the integration uses `/api/v1`, so it needs an app from November 2026 or later (which no
longer serves the old `/api/ha/v1` path that 0.5.0 and earlier read).
