"""Casa — Interactive Home Assistant Dashboard.

A tablet-first, animation-rich, drag-and-drop dashboard for Home Assistant.
This integration serves the self-contained `casa.html` from a stable static
path, registers Casa as a real Lovelace dashboard (so it appears in
Settings → Dashboards and is default-settable per device), and exposes two
WebSocket commands the dashboard uses to read and persist its entity
mappings. Falls back to the older sidebar-panel mechanism if the Lovelace
dashboards collection API isn't available on the running HA version.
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
DASHBOARD_ICON = "mdi:home-roof"
# What kind of frontend surface we registered for this entry. Kept in
# hass.data[DOMAIN][entry_id]["_surface"] so async_unload_entry cleans up the right thing.
SURFACE_DASHBOARD = "dashboard"
SURFACE_PANEL = "panel"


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
    """Set up a Casa config entry.

    Prefers registering Casa as a proper Lovelace dashboard so it shows up in
    Settings → Dashboards and can be picked as the default per device. Falls
    back to the legacy sidebar-panel mechanism if the Lovelace collection API
    isn't reachable (older HA versions or an unusual state during setup).
    """
    hass.data.setdefault(DOMAIN, {})
    hass.data[DOMAIN][entry.entry_id] = {**(entry.data or {}), "_surface": None}

    dashboard_url = f"{STATIC_URL_PATH}/casa.html"
    title = entry.title or "Casa"

    surface = await _register_dashboard(hass, entry, title, dashboard_url)
    if surface is None:
        # Fall back to the legacy panel registration — sidebar still works,
        # just not default-settable in Settings → Dashboards.
        frontend.async_register_built_in_panel(
            hass,
            component_name="iframe",
            sidebar_title=title,
            sidebar_icon=DASHBOARD_ICON,
            frontend_url_path=PANEL_URL_PATH,
            config={"url": dashboard_url},
            require_admin=False,
        )
        surface = SURFACE_PANEL
        _LOGGER.info("Casa registered as sidebar panel at /%s (fallback mode)", PANEL_URL_PATH)

    hass.data[DOMAIN][entry.entry_id]["_surface"] = surface

    # Push updates back to the dashboard if the user re-runs the Options Flow.
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Tear down on unload (reload OR removal).

    A storage dashboard outlives the config entry — leave it registered so a
    reload doesn't flap it (and so we don't delete a persisted dashboard on a
    mere reload; real removal is handled by async_remove_entry). Only the legacy
    iframe *panel* must be torn down here, or re-registering it on reload raises
    an "overwriting panel" error.
    """
    surface = hass.data.get(DOMAIN, {}).get(entry.entry_id, {}).get("_surface")

    if surface == SURFACE_PANEL:
        try:
            frontend.async_remove_panel(hass, PANEL_URL_PATH)
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("No Casa panel to remove: %s", err)

    hass.data.get(DOMAIN, {}).pop(entry.entry_id, None)
    _LOGGER.info("Casa integration unloaded (surface=%s)", surface)
    return True


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Real removal of the integration — delete the dashboard and any panel."""
    await _remove_dashboard(hass)
    try:
        frontend.async_remove_panel(hass, PANEL_URL_PATH)
    except Exception as err:  # noqa: BLE001
        _LOGGER.debug("No Casa panel to remove on entry removal: %s", err)


# ---------------------------------------------------------------------------
# Lovelace dashboard registration — the modern path.
# ---------------------------------------------------------------------------

def _iframe_view_config(title: str, dashboard_url: str) -> dict:
    """The Lovelace config that renders Casa full-screen via a single iframe view."""
    return {
        "views": [
            {
                "type": "panel",
                "path": "casa",
                "title": title,
                "cards": [
                    {"type": "iframe", "url": dashboard_url, "aspect_ratio": "100%"}
                ],
            }
        ]
    }


async def _register_dashboard(
    hass: HomeAssistant,
    entry: ConfigEntry,
    title: str,
    dashboard_url: str,
) -> str | None:
    """Register Casa as a real storage-backed Lovelace dashboard.

    On HA 2026.7 the live ``DashboardsCollection`` is a local variable in
    lovelace's ``async_setup`` and is not stored anywhere reachable, so we can't
    call it directly. Instead we:

      1. persist a dashboard item into the shared ``lovelace_dashboards`` Store
         via our own ``DashboardsCollection`` instance (so it survives restarts
         and, from the next boot on, HA loads and registers it itself); and
      2. mirror HA's own load behaviour for the current session — put a
         ``LovelaceStorage`` into ``hass.data['lovelace'].dashboards``, seed its
         iframe config, and register a lovelace-mode sidebar panel — so it shows
         up (in the sidebar *and* Settings → Dashboards) without a second restart.

    Returns SURFACE_DASHBOARD on success, or None to fall back to the legacy
    iframe panel path.
    """
    try:
        # Import lazily so a broken import path degrades gracefully to the fallback.
        from homeassistant.components.lovelace.dashboard import (  # noqa: PLC0415
            DashboardsCollection,
            LovelaceStorage,
        )
    except ImportError as err:
        _LOGGER.debug("Lovelace dashboard API unavailable (%s); using panel fallback", err)
        return None

    lovelace_data = hass.data.get("lovelace")
    dashboards_map = getattr(lovelace_data, "dashboards", None)
    if dashboards_map is None:
        _LOGGER.debug("Lovelace data/dashboards not available; using panel fallback")
        return None

    try:
        # If HA already loaded our dashboard from the store at boot, we're done —
        # it's fully registered (sidebar + Settings list) and owns the panel.
        if PANEL_URL_PATH in dashboards_map:
            _LOGGER.debug("Casa dashboard already registered from storage; reusing")
            return SURFACE_DASHBOARD

        # Persist to (or find in) the shared lovelace_dashboards store. Our own
        # collection instance shares the same Store, so async_load() sees the
        # user's existing dashboards and we save the full set — nothing is lost.
        collection = DashboardsCollection(hass)
        await collection.async_load()
        item = next(
            (i for i in collection.async_items() if i.get("url_path") == PANEL_URL_PATH),
            None,
        )
        if item is None:
            # NOTE: no "mode" key — the create schema is PREVENT_EXTRA and accepts
            # only url_path/title/icon/show_in_sidebar/require_admin. url_path MUST
            # contain a hyphen (url_slug validator) or this raises.
            item = await collection.async_create_item(
                {
                    "url_path": PANEL_URL_PATH,
                    "title": title,
                    "icon": DASHBOARD_ICON,
                    "show_in_sidebar": True,
                    "require_admin": False,
                }
            )
            _LOGGER.info("Casa Lovelace dashboard persisted at /%s", PANEL_URL_PATH)

        # Mirror HA's storage_dashboard_changed(ADDED) handler for this session.
        storage_dashboard = LovelaceStorage(hass, item)
        try:
            await storage_dashboard.async_save(_iframe_view_config(title, dashboard_url))
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Casa dashboard config seed skipped (%s); open it once to seed", err)
        dashboards_map[PANEL_URL_PATH] = storage_dashboard

        # Register the sidebar/panel entry exactly like lovelace's _register_panel
        # does for storage dashboards (component "lovelace", mode storage).
        frontend.async_register_built_in_panel(
            hass,
            component_name="lovelace",
            frontend_url_path=PANEL_URL_PATH,
            sidebar_title=item.get("title", title),
            sidebar_icon=item.get("icon", DASHBOARD_ICON),
            require_admin=item.get("require_admin", False),
            config={"mode": "storage"},
            update=False,
        )
        _LOGGER.info("Casa registered as Lovelace dashboard at /%s", PANEL_URL_PATH)
        return SURFACE_DASHBOARD
    except Exception as err:  # noqa: BLE001
        _LOGGER.warning(
            "Could not register Casa as a Lovelace dashboard: %s; falling back to panel", err
        )
        return None


async def _remove_dashboard(hass: HomeAssistant) -> None:
    """Delete Casa's storage dashboard and its live registration.

    Called only on real integration removal (async_remove_entry), not on a
    reload — a reload should leave the dashboard in place. Removes the live
    sidebar entry + dashboards-map entry for this session and deletes the item
    from the shared store so it isn't re-loaded on the next boot.
    """
    dashboards_map = getattr(hass.data.get("lovelace"), "dashboards", None)
    if isinstance(dashboards_map, dict):
        dashboards_map.pop(PANEL_URL_PATH, None)

    try:
        from homeassistant.components.lovelace.dashboard import (  # noqa: PLC0415
            DashboardsCollection,
        )
    except ImportError:
        return
    try:
        collection = DashboardsCollection(hass)
        await collection.async_load()
        for item in list(collection.async_items()):
            if item.get("url_path") == PANEL_URL_PATH:
                await collection.async_delete_item(item["id"])
                _LOGGER.info("Casa Lovelace dashboard removed from storage")
                break
    except Exception as err:  # noqa: BLE001
        _LOGGER.debug("Could not remove Casa dashboard from storage (already gone?): %s", err)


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
