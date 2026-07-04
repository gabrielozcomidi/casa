# Casa → HACS Integration — Plan

Turning Casa from a hand-copied `dashboard.html` into a **proper HA integration** installable via HACS with a config-flow wizard.

Status: **DRAFT** — everything below is up for revision.

---

## Where we are today

- One `dashboard.html` (287 KB) with a hardcoded HA URL + long-lived token in `CONFIG`.
- Install flow: user manually copies the file to `/config/www/`, adds a Webpage dashboard in HA, pastes their token.
- Every value is editable via the in-app Settings screen (Phases 1-4 of the backend), so post-install customisation is already frictionless.

## Where we want to be

- User adds a **single URL to HACS** → clicks Install → Restarts HA → tapping **Casa** in the HA sidebar opens the dashboard, already wired up.
- **No token to paste.** Auth flows through HA's own session because Casa runs embedded inside HA.
- **No entity IDs to guess.** A **Config Flow** wizard walks the user through picking their key entities via HA's native `EntitySelector` (searchable dropdowns with domain filters, exactly like Casa's own EntityPicker but reused from HA's frontend).
- **Auto-discovery** pre-fills the wizard with sensible defaults (Sonos found? use the first speaker as `mainSpeaker`. WLED found? auto-populate `wledTargets`. UniFi found? auto-wire the Network board).

---

## What "an integration" means for Casa

Casa is a self-contained web app, not something that talks to a physical device. So it's a **frontend-only integration** — a custom_component that:

1. **Serves `casa.html`** from a stable path (no `/config/www/` involved).
2. **Registers a `panel_custom`** in the sidebar automatically on install.
3. **Exposes a Config Flow** so the setup lives in HA's Settings → Devices & Services UI.
4. **Stores its config** via `.storage/casa.<entry_id>.json` (HA's own persistence — same mechanism we're already using via `frontend/user_data`).

The dashboard itself becomes an iframed HTML document served from `/api/casa/dashboard.html`. When it detects it's embedded, it skips the token entirely and uses HA's session auth.

---

## Repo layout

Single repo, both installation paths supported:

```
casa/
├── README.md                            # Product README with screenshots + HACS install button
├── info.md                              # HACS-shown description (copied into HACS card)
├── hacs.json                            # HACS metadata (integration category, min HA version)
├── LICENSE
├── dashboard.html                       # Standalone version — still works for manual install
├── INSTALL.md                           # Standalone install instructions
├── PRODUCT-PLAN.md                      # This file
├── BACKEND-PLAN.md                      # Historical (Phase 1-4 of the Settings backend)
├── TASKS.md
│
├── custom_components/
│   └── casa/
│       ├── __init__.py                  # Setup entry, panel registration, static route
│       ├── manifest.json                # HA integration manifest
│       ├── const.py
│       ├── config_flow.py               # UI wizard for entity mapping
│       ├── translations/
│       │   ├── en.json
│       │   └── he.json                  # (Gabriel + Michal read Hebrew)
│       └── frontend/
│           └── casa.html                # (symlink or build-copy of ../../dashboard.html)
│
└── .github/
    ├── workflows/
    │   ├── validate.yml                 # hassfest + HACS validation
    │   └── release.yml                  # auto-tag on version bump
    └── ISSUE_TEMPLATE/
```

---

## Install experience (target)

**One-time HACS setup (already done by most HA users):**
1. Install HACS if not already installed.

**Casa install:**
1. HACS → Integrations → ⋮ menu → Custom repositories → paste `https://github.com/gabrielozcomidi/casa` → category "Integration" → Add.
2. HACS → search "Casa" → Install → Restart HA.
3. Settings → Devices & Services → **+ Add Integration** → search "Casa" → click.
4. Wizard: pick your key entities (or accept the auto-detected defaults) → Submit.
5. **Casa** appears in the sidebar. Tap it. Done.

Total time: ~3 minutes, mostly HA restart + typing "casa" in a search box.

---

## Build phases

### Phase A — HACS-installable skeleton (the biggest UX win)
The core custom_component that serves `casa.html` from a stable path and auto-registers the sidebar panel. HACS-compliant repo layout so `Add custom repo` → `Install` works. No config flow yet — first version reads config from a hardcoded `configuration.yaml` block. **This alone eliminates the "copy file to /config/www/" step.**

Ships:
- `custom_components/casa/__init__.py` + `manifest.json`
- Static asset route serving `casa.html`
- `panel_custom` registration in the sidebar
- `hacs.json` + `info.md`
- README rewrite for GitHub product framing

### Phase B — Native HA auth (no token)
Modify `dashboard.html` to detect if it's running embedded (inside HA's iframe) and use HA's built-in `hassConnection` for WebSocket calls instead of a manually-configured token. Falls back to the existing CONFIG.token path when standalone.

Ships:
- `casa.html` boot logic: `if(window.parent?.hass)` → use parent's connection
- Standalone-mode preserved (for iPad kiosk direct-URL usage)

### Phase C — Config Flow wizard
UI-driven setup instead of hand-editing `configuration.yaml`. Uses HA's `EntitySelector` schema so users pick entities from dropdowns.

Ships:
- `config_flow.py` with steps for each entity role
- Auto-discovery helpers (walk registry, guess defaults per domain)
- Options Flow for post-install re-configuration
- Translations (en + he)

### Phase D — Product polish
- GitHub Actions: `hassfest`, HACS validation, release automation
- README with hero screenshots + demo GIF
- Issue templates
- Version tagging + changelog
- (Stretch) Casa logo / brand icon

---

## Open questions

Before we start writing Python, three calls:

1. **Repo strategy.** Same repo carrying both the standalone `dashboard.html` and the `custom_components/casa/` integration, OR split into two repos (`casa` for the integration, `casa-dashboard` for the raw file)?

2. **Phase A scope.** Ship a minimal HACS-installable skeleton first (no config flow yet — user still edits `configuration.yaml` for the entity mapping, and existing Settings screen still works for everything else), OR go bigger and land Phases A+C together (config flow included)?

3. **Native auth (Phase B) priority.** Is dropping the "paste your long-lived token" step a **must-have for v1** or a **v2 nice-to-have**? It's the biggest UX win for other users, but requires a nontrivial rewrite of Casa's boot / WebSocket layer.
