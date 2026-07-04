"""Casa — Interactive Home Assistant Dashboard.

A tablet-first, animation-rich, drag-and-drop dashboard for Home Assistant.
This integration serves the self-contained `casa.html` from a stable static
path, registers a sidebar panel, and exposes two WebSocket commands the
dashboard uses to read and persist its entity mappings.
"""
from __future__ import annotations

import logging
from pathlib import Path

import voluptuous as vol

from homeassistant.components import frontend, websocket_api
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.typing import ConfigType

from .const import (
    DOMAIN,
    ENTITY_ROLES,
    PANEL_URL_PATH,
    STATIC_URL_PATH,
    WS_GET_CONFIG,
    WS_SET_CONFIG,
)

_LOGGER = logging.getLogger(__name__)
FRONTEND_DIR = Path(__file__).parent / "frontend"


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up integration-wide (non-entry) hooks: static route + WS commands."""
    # Register the WebSocket commands used by the dashboard to read/write config.
    websocket_api.async_register_command(hass, ws_get_config)
    websocket_api.async_register_command(hass, ws_set_config)

    # Serve the dashboard file. Modern HA (2024.11+) uses async_register_static_paths;
    # older versions use the sync register_static_path. Try new first, fall back.
    try:
        await hass.http.async_register_static_paths(
            [
                StaticPathConfig(
                    STATIC_URL_PATH,
                    str(FRONTEND_DIR),
                    cache_headers=False,
                )
            ]
        )
    except (AttributeError, TypeError):
        # Fallback for older HA versions where the sync API is what's available.
        hass.http.register_static_path(STATIC_URL_PATH, str(FRONTEND_DIR), False)

    _LOGGER.debug("Casa static assets served from %s at %s", FRONTEND_DIR, STATIC_URL_PATH)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up a Casa config entry — registers the sidebar panel."""
    hass.data.setdefault(DOMAIN, {})
    hass.data[DOMAIN][entry.entry_id] = dict(entry.data or {})

    # Register the sidebar panel — HA's built-in "iframe" panel type embeds our HTML.
    dashboard_url = f"{STATIC_URL_PATH}/casa.html"
    frontend.async_register_built_in_panel(
        hass,
        component_name="iframe",
        sidebar_title=entry.title or "Casa",
        sidebar_icon="mdi:home-roof",
        frontend_url_path=PANEL_URL_PATH,
        config={"url": dashboard_url},
        require_admin=False,
    )
    _LOGGER.info("Casa sidebar panel registered at /%s", PANEL_URL_PATH)

    # Push updates back to the dashboard if the user re-runs the Options Flow.
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Tear down when the user removes the integration."""
    frontend.async_remove_panel(hass, PANEL_URL_PATH)
    hass.data.get(DOMAIN, {}).pop(entry.entry_id, None)
    _LOGGER.info("Casa sidebar panel removed")
    return True


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Options Flow saved new values — refresh the cached copy."""
    hass.data[DOMAIN][entry.entry_id] = {**(entry.data or {}), **(entry.options or {})}
    _LOGGER.debug("Casa entry %s reconfigured; new keys: %s", entry.entry_id, list(hass.data[DOMAIN][entry.entry_id]))


# ---------------------------------------------------------------------------
# WebSocket commands — the dashboard uses these to read + write its config.
# ---------------------------------------------------------------------------

@websocket_api.websocket_command({vol.Required("type"): WS_GET_CONFIG})
@callback
def ws_get_config(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    """Return the merged config for the (single) Casa entry.

    The dashboard calls this on boot and merges the result into its CONFIG.entities
    (plus anything else the wizard asked for). Falls back to an empty dict if the
    integration is loaded but no config entry exists yet.
    """
    entries = hass.config_entries.async_entries(DOMAIN)
    if not entries:
        connection.send_result(msg["id"], {"entities": {}})
        return
    entry = entries[0]
    merged = {**(entry.data or {}), **(entry.options or {})}

    # Split into what the dashboard understands: {entities: {...}, meta: {...}}
    entities = {key: merged[key] for key, *_ in ENTITY_ROLES if key in merged and merged[key]}
    connection.send_result(
        msg["id"],
        {
            "entities": entities,
            "meta": {
                "entry_id": entry.entry_id,
                "title": entry.title,
                "user": merged.get("user"),
                "place": merged.get("place"),
            },
        },
    )


@websocket_api.websocket_command(
    {
        vol.Required("type"): WS_SET_CONFIG,
        vol.Required("value"): dict,
    }
)
@websocket_api.async_response
async def ws_set_config(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict,
) -> None:
    """Merge a partial config patch into the Casa entry.

    Called when the user changes an entity mapping from inside the dashboard
    (Settings → Entities). The overlay is stored as entry options so it survives
    HA restarts and is portable across devices via the same integration.
    """
    entries = hass.config_entries.async_entries(DOMAIN)
    if not entries:
        connection.send_error(msg["id"], "no_entry", "Casa is not configured yet.")
        return
    entry = entries[0]
    new_options = {**(entry.options or {}), **(msg.get("value") or {})}
    hass.config_entries.async_update_entry(entry, options=new_options)
    connection.send_result(msg["id"], {"ok": True})
