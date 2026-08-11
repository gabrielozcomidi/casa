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
    """Tear down when the user removes the integration.

    Only tear down the surface we actually registered — the fallback path
    means we might have created a panel OR a dashboard on setup, not both.
    """
    surface = hass.data.get(DOMAIN, {}).get(entry.entry_id, {}).get("_surface")

    if surface == SURFACE_DASHBOARD:
        await _remove_dashboard(hass)
    elif surface == SURFACE_PANEL:
        try:
            frontend.async_remove_panel(hass, PANEL_URL_PATH)
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("No Casa panel to remove: %s", err)
    else:
        # Unknown surface — try both, best effort.
        await _remove_dashboard(hass)
        try:
            frontend.async_remove_panel(hass, PANEL_URL_PATH)
        except Exception:  # noqa: BLE001
            pass

    hass.data.get(DOMAIN, {}).pop(entry.entry_id, None)
    _LOGGER.info("Casa integration unloaded (surface=%s)", surface)
    return True


# ---------------------------------------------------------------------------
# Lovelace dashboard registration — the modern path.
# ---------------------------------------------------------------------------

def _lovelace_members(lovelace_data):
    """Yield (name, value) pairs of HA's lovelace data container.

    hass.data["lovelace"] is a plain dict on old HA and a ``LovelaceData``
    object on newer HA — and the object's field names have changed between
    versions (e.g. HA 2026.7 no longer exposes ``.dashboards_collection`` under
    that name). Normalise both shapes to a list of members so callers can find
    the pieces they need by identity rather than a fixed key.
    """
    if isinstance(lovelace_data, dict):
        return list(lovelace_data.items())
    members = []
    for name in dir(lovelace_data):
        if name.startswith("_"):
            continue
        try:
            members.append((name, getattr(lovelace_data, name)))
        except Exception:  # noqa: BLE001
            continue
    return members


def _find_dashboards_collection(lovelace_data):
    """Locate the storage-backed dashboards collection, version-agnostically.

    It's the ``DashboardsCollection`` (a StorageCollection whose items each
    carry a ``url_path``). Identify it by class name first, then fall back to
    duck-typing on the collection API + item shape so we don't confuse it with
    the sibling *resources* collection (which has the same methods but items
    keyed by ``url``/``type``).
    """
    fallback = None
    for _name, val in _lovelace_members(lovelace_data):
        if val is None:
            continue
        if type(val).__name__ == "DashboardsCollection":
            return val
        if hasattr(val, "async_create_item") and hasattr(val, "async_items"):
            try:
                items = list(val.async_items())
            except Exception:  # noqa: BLE001
                continue
            if items and "url_path" in items[0]:
                return val
            if not items and type(val).__name__ != "ResourceStorageCollection":
                fallback = fallback or val
    return fallback


def _find_dashboards_map(lovelace_data):
    """Locate the url_path -> LovelaceConfig map, version-agnostically.

    It's the dict whose values are LovelaceConfig objects (they expose
    ``async_save``), as opposed to the ``yaml_dashboards`` dict of plain config
    dicts. Returns {} if not found.
    """
    for _name, val in _lovelace_members(lovelace_data):
        if isinstance(val, dict) and val:
            sample = next(iter(val.values()))
            if not isinstance(sample, dict) and hasattr(sample, "async_save"):
                return val
    return {}


async def _register_dashboard(
    hass: HomeAssistant,
    entry: ConfigEntry,
    title: str,
    dashboard_url: str,
) -> str | None:
    """Register Casa as a Lovelace 'webpage' dashboard (iframe view).

    Returns SURFACE_DASHBOARD on success, or None if the Lovelace API isn't
    reachable and the caller should fall back to the legacy panel path.
    """
    try:
        # Import lazily so a broken import path degrades gracefully to the panel fallback.
        from homeassistant.components.lovelace import DOMAIN as LOVELACE_DOMAIN  # noqa: PLC0415
    except ImportError:
        _LOGGER.debug("Lovelace component unavailable; using panel fallback")
        return None

    lovelace_data = hass.data.get(LOVELACE_DOMAIN)
    if not lovelace_data:
        _LOGGER.debug("Lovelace data not initialised; using panel fallback")
        return None

    dashboards_collection = _find_dashboards_collection(lovelace_data)
    if not dashboards_collection:
        _LOGGER.debug("Lovelace dashboards_collection missing; using panel fallback")
        return None

    try:
        # Check if a dashboard with our url_path already exists (e.g. from a
        # previous install or a manual Webpage dashboard the user created).
        existing = None
        for item in dashboards_collection.async_items():
            if item.get("url_path") == PANEL_URL_PATH:
                existing = item
                break

        if existing is None:
            # NOTE: do not pass "mode" here — the DashboardsCollection create
            # schema uses PREVENT_EXTRA and only accepts url_path/title/icon/
            # show_in_sidebar/require_admin. Storage mode is implied. The
            # url_path MUST contain a hyphen (url_slug validator) or this raises.
            await dashboards_collection.async_create_item(
                {
                    "url_path": PANEL_URL_PATH,
                    "title": title,
                    "icon": DASHBOARD_ICON,
                    "show_in_sidebar": True,
                    "require_admin": False,
                }
            )
            _LOGGER.info("Casa Lovelace dashboard created at /%s", PANEL_URL_PATH)
        else:
            _LOGGER.debug("Casa dashboard entry already exists — reusing")

        # Populate the dashboard config with a single iframe view so it renders
        # our HTML full-screen. Safe to overwrite even if it existed — we're
        # the integration that owns this url_path.
        dashboards = _find_dashboards_map(lovelace_data)
        dashboard = dashboards.get(PANEL_URL_PATH)
        if dashboard is not None:
            iframe_config = {
                "views": [
                    {
                        "type": "panel",
                        "path": "casa",
                        "title": title,
                        "cards": [
                            {
                                "type": "iframe",
                                "url": dashboard_url,
                                "aspect_ratio": "100%",
                            }
                        ],
                    }
                ]
            }
            try:
                await dashboard.async_save(iframe_config)
                _LOGGER.debug("Casa dashboard config populated with iframe view")
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning(
                    "Casa dashboard entry exists but config couldn't be saved: %s. "
                    "Open the dashboard once in HA to seed it manually.", err,
                )

        return SURFACE_DASHBOARD
    except Exception as err:  # noqa: BLE001
        _LOGGER.warning("Could not register Casa as a Lovelace dashboard: %s; falling back to panel", err)
        return None


async def _remove_dashboard(hass: HomeAssistant) -> None:
    """Remove the Casa Lovelace dashboard entry on integration unload."""
    try:
        from homeassistant.components.lovelace import DOMAIN as LOVELACE_DOMAIN  # noqa: PLC0415
    except ImportError:
        return
    lovelace_data = hass.data.get(LOVELACE_DOMAIN)
    if not lovelace_data:
        return
    dashboards_collection = _find_dashboards_collection(lovelace_data)
    if not dashboards_collection:
        return
    try:
        for item in list(dashboards_collection.async_items()):
            if item.get("url_path") == PANEL_URL_PATH:
                await dashboards_collection.async_delete_item(item["id"])
                _LOGGER.info("Casa Lovelace dashboard removed")
                break
    except Exception as err:  # noqa: BLE001
        _LOGGER.debug("Could not remove Casa dashboard (already gone?): %s", err)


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
