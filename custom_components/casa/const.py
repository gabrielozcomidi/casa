"""Constants for the Casa integration."""
from __future__ import annotations

DOMAIN = "casa"

# The URL path where the served dashboard HTML is exposed.
STATIC_URL_PATH = "/casa_dashboard"
# The dashboard/sidebar path (users see /casa-home in the URL bar). Home
# Assistant's Lovelace dashboards collection requires the url_path to contain a
# hyphen (url_slug validator), so a bare "casa" is rejected there and only works
# for the legacy panel fallback — keep the hyphen so the real dashboard registers.
PANEL_URL_PATH = "casa-home"

# The 7 logical entity roles Casa wires into. Everything else is edited via the
# in-app Settings screen (Settings → Entities); this list is what the Config Flow
# wizard asks for at first install so nothing is broken out of the box.
ENTITY_ROLES = [
    ("light_living", "Living Room light", "light"),
    ("light_kitchen", "Kitchen light", "light"),
    ("light_bed", "Bedroom light", "light"),
    ("wled_tv", "TV WLED strip", "light"),
    ("climate", "Whole-home climate", "climate"),
    ("media", "Default speaker", "media_player"),
    ("weather", "Weather entity", "weather"),
]

# WebSocket command types the dashboard uses to talk back to the integration.
WS_GET_CONFIG = f"{DOMAIN}/get_config"
WS_SET_CONFIG = f"{DOMAIN}/set_config"
