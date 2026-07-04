"""Config Flow + Options Flow for Casa.

The wizard is a single form with entity-selector dropdowns for the 7 key roles.
Users can accept the auto-detected defaults or pick their own; anything left
blank stays unset (the dashboard shows a graceful "not configured" chip for
those slots and everything else is still fully editable from inside the app).

Options Flow allows re-editing the same fields later from Settings → Devices &
Services → Casa → Configure.
"""
from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.selector import (
    EntitySelector,
    EntitySelectorConfig,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .const import DOMAIN, ENTITY_ROLES


def _first_entity_of_domain(hass: HomeAssistant, domain: str) -> str | None:
    """Return the first entity_id in the given domain, or None if none exist."""
    for state in hass.states.async_all():
        if state.entity_id.startswith(f"{domain}."):
            return state.entity_id
    return None


def _build_schema(hass: HomeAssistant, existing: dict[str, Any] | None) -> vol.Schema:
    """Build the entity-selector schema, pre-filling from existing data or auto-guess."""
    existing = existing or {}
    fields: dict[Any, Any] = {}

    # user / place — friendly labels used across the dashboard's greeting.
    fields[vol.Optional("user", default=existing.get("user", "Gabriel"))] = TextSelector(
        TextSelectorConfig(type=TextSelectorType.TEXT)
    )
    fields[vol.Optional("place", default=existing.get("place", "Home"))] = TextSelector(
        TextSelectorConfig(type=TextSelectorType.TEXT)
    )

    for key, _label, domain in ENTITY_ROLES:
        default = existing.get(key) or _first_entity_of_domain(hass, domain)
        selector = EntitySelector(EntitySelectorConfig(domain=domain))
        if default:
            fields[vol.Optional(key, default=default)] = selector
        else:
            fields[vol.Optional(key)] = selector

    return vol.Schema(fields)


class CasaConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Initial-install wizard."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Single-step form asking for the 7 key entities + user/place."""
        # Only allow one Casa instance — subsequent attempts land here.
        if self._async_current_entries():
            return self.async_abort(reason="single_instance_allowed")

        if user_input is not None:
            # Trim any empty strings so the entry data is clean.
            cleaned = {k: v for k, v in user_input.items() if v not in (None, "")}
            return self.async_create_entry(title="Casa", data=cleaned)

        schema = _build_schema(self.hass, existing=None)
        return self.async_show_form(
            step_id="user",
            data_schema=schema,
            description_placeholders={"docs_url": "https://github.com/gabrielozcomidi/casa"},
        )

    @staticmethod
    @callback
    def async_get_options_flow(
        entry: config_entries.ConfigEntry,
    ) -> config_entries.OptionsFlow:
        """Return the Options Flow so users can re-edit after install."""
        return CasaOptionsFlow(entry)


class CasaOptionsFlow(config_entries.OptionsFlow):
    """Re-edit entity mappings after install."""

    def __init__(self, entry: config_entries.ConfigEntry) -> None:
        self._entry = entry

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Same shape as the install wizard, but writes to entry.options."""
        if user_input is not None:
            cleaned = {k: v for k, v in user_input.items() if v not in (None, "")}
            return self.async_create_entry(title="", data=cleaned)

        # Prefer options over data (options is the "latest" the user chose in a
        # previous Options Flow); fall back to data (from the initial install).
        existing = {**(self._entry.data or {}), **(self._entry.options or {})}
        schema = _build_schema(self.hass, existing=existing)
        return self.async_show_form(step_id="init", data_schema=schema)
