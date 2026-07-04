# Casa Backend — Plan

Design doc for adding a management/settings layer to the Casa dashboard so we can change entities, tokens, and settings without editing `dashboard.html` by hand.

Status: **DRAFT** — everything below is up for revision.

---

## Goal in one sentence

Turn every hard-coded value in `CONFIG` into something Gabriel can change from inside the dashboard, without editing HTML.

## Why this matters

Today, adding a new light to a room, tweaking an app in the launcher, or rotating the HA token means: edit `dashboard.html` → re-upload to `/config/www/` → hard-refresh the iPad. That's fine for us building it, but bad UX and easy to break.

## What "backend" means here (and doesn't)

**It means** an in-app settings UI that persists changes and hot-reloads them. No separate server; still a single `casa.html` file. HA is still the source of truth for entity state.

**It doesn't mean** running a Node/Python service alongside HA. That's overkill for a single-family setup and adds moving parts to maintain.

---

## Architecture

### Data flow
```
dashboard.html ships with default CONFIG (baseline)
              ↓
   Overlay from localStorage["casa.config"] on top of the baseline (deep merge)
              ↓
   Runtime CONFIG (used by all boards)
              ↓
   Settings UI edits the overlay → writes back to localStorage → live-refreshes affected boards
```

The baseline stays in the HTML file. The overlay is a **partial config** — only fields you changed. That way when we ship a dashboard update with new defaults (e.g. a new mood scene), old user overlays keep working.

### Persistence options — we go with 1 for MVP, keep 3 in mind

1. **localStorage** (MVP)
   - Zero infrastructure
   - Per-device (iPad ≠ your Mac ≠ Michal's phone)
   - Export/Import JSON so you can move config between devices manually
2. **HA `input_text` helpers**
   - 255-char limit per helper — would need to shard the config
   - Feels wrong; input_text isn't designed for JSON blobs
3. **Small HA custom_component** (later, if we need cross-device sync)
   - Registers a WS endpoint that reads/writes `.storage/casa` file
   - ~80 lines of Python, HACS-installable
   - Config becomes truly cross-device

### Access & security

- **Trigger**: a **gear icon** in the top-right of the header (or long-press the "Good evening" greeting for a hidden entrance)
- **Guard**: a simple 4-digit PIN stored in localStorage (`casa.pin`) — set on first entry. Not real security, just a "kids can't wreck it" wall.
- **Later**: swap the PIN for a call to HA's `auth/current_user` WS command and only allow HA admins in

---

## The Settings UI — sections

Full-screen board (same shell as the other boards, opens **outside** the dock so it doesn't add a permanent button).

### 1. Connection
- HA URL (with **Test connection** button — opens a WS, tries auth, reports result)
- Long-lived access token (masked field, "regenerate on HA" link)
- User name, Place name
- Toggle: **demo mode**

### 2. Entities (the big one)
For each logical role, an **entity picker** that:
- Filters by the right domain (light picker only shows `light.*`)
- Shows the entity's friendly name + current state
- Searchable
- Live-updates from HA when new entities appear

Roles to expose:
- `light_living`, `light_kitchen`, `light_bed`, `wled_tv`
- `climate` (the whole-home group)
- `media` (default speaker)
- `weather`

### 3. Media
- Main speaker, Living TV, Google TV Streamer, ADB entity, Music Assistant browse
- **Apps launcher** — add/remove/reorder tiles (name, activity string, brand color, domain for favicon, monogram fallback)
- **Speakers** — the drag-to-speaker pods (Living Room / Kitchen / Wardrobe today)
- **Source logos** — Netflix, YouTube, Spotify, etc. (already keyed by source name)
- Audio input format sensor

### 4. Lights
- **Rooms** — add / remove / reorder rooms; for each: name, icon, list of light entity_ids
- WLED targets (for lightshow / party)
- Ambient light entity
- Effects list, color presets, temp presets
- **Moods** — Relax / Movie / Bright / Night, each with a list of light service-call actions

### 5. Climate
- Units — for each AC: name, entity, icon, PM2.5 sensor, feature prefix/suffix
- Whole-home group entity
- Outdoor AQI sensor, outdoor PM10 sensor
- Features list (Quiet / Sleep / Turbo / Health)

### 6. Utilities
- Appliances — Dishwasher, Laundry — sensor mappings + option switches

### 7. Network
- Internet-block switch entity
- Gateway (Router) — all its sensors + restart + firmware update entity
- UniFi devices list (switches + APs)
- PoE ports — buttons + labels
- Featured clients — device_tracker list with icons

### 8. About / Advanced
- Version + last-updated timestamp
- **Export config** (downloads `casa-config.json`)
- **Import config** (file picker or paste)
- **Reset all to defaults**
- **Clear cache & reload**

---

## What the UI looks like (design language)

Same frosted-glass + fidget feel as the rest. Reused components:
- `.head-info` pill for section headers
- `.util-card` / `.nw-card` for grouped sections
- `.cl-opt-row` toggles for booleans
- `bp` pill for numeric ranges
- `sec-h` / `sec-t` for section titles

New components we'll need to build (once):
- **EntityPicker** — dropdown/modal that queries `STORE.all`, filters by domain, searches, shows icon + state per row
- **ListEditor** — drag-to-reorder list with add/remove for things like apps, rooms, moods
- **ActionEditor** — for mood scenes, a mini-editor for a `service_call` (domain → service → target entity → data JSON)

---

## Build phases

### Phase 1 — MVP (the "unblocks day-to-day tweaks" cut)
- Settings entrance (gear icon + PIN wall)
- Connection panel (HA URL + token + Test)
- Entities panel (EntityPicker for every logical role)
- About panel (Export / Import / Reset)

That alone kills the "edit HTML to swap an entity" pain.

### Phase 2 — rich editors
- Media apps launcher (add/remove/reorder tiles)
- Lights: rooms + moods editor
- Network: featured clients list

### Phase 3 — the rest
- Climate units editor
- Utilities appliances editor
- PoE ports editor

### Phase 4 (optional) — HA-backed sync
- Ship a small HACS custom_component so config lives in HA, roams across devices

---

## Open questions for you

Before I start building, three quick calls I'd like your take on:

1. **Where does the Settings entrance live?** Gear icon always visible in the header? A hidden long-press? Or a Settings item at the end of the dock (7th)?
2. **PIN gate on first entry** — yes or no? (Recommended yes so the iPad in the kitchen can't be re-configured by someone tapping around, but if it's just you and Michal on the LAN maybe overkill.)
3. **Phase 1 scope** — is "Connection + Entities + Export/Import" enough for MVP, or should Media apps + Moods be in Phase 1 too?

Answer any, all, or none — I'll take the ones you address and make reasonable calls on the rest.
