# Install Casa as a Home Assistant Sidebar Panel

Single self-contained file → drops into HA `config/www/` → appears as a "Casa" icon in the sidebar → full-screen on the iPad.

---

## 1 — Upload the file

Copy **`dashboard.html`** (190 KB — same folder this README is in) to your HA host at:

```
/config/www/casa.html
```

> Note: I renamed it `casa.html` in the destination so the URL reads cleanly as `/local/casa.html`. If the `www` folder doesn't exist yet, create it — HA serves anything inside it at `/local/<filename>`.

How you get the file in there depends on your setup:

- **Samba add-on** → drag `dashboard.html` from Finder into the share's `www/` folder, rename to `casa.html`
- **File Editor / Studio Code Server add-on** → use its Upload button on the `www/` folder
- **SSH** → `scp "dashboard.html" root@homeassistant.local:/config/www/casa.html`

---

## 2 — Register the sidebar panel (Webpage dashboard)

> **⚠ Note:** the old YAML `panel_iframe:` was removed from Home Assistant in **2024.6**. On any modern HA you must use the **Webpage dashboard** UI flow instead — same behaviour, just configured through the UI.

1. **HA → Settings → Dashboards → "+ Add Dashboard"**
2. Pick the **"Webpage"** type
3. Fill in:
   - **URL**: `/local/casa.html`
   - **Title**: `Casa`
   - **Icon**: `mdi:home-roof`
   - **Show in sidebar**: ✅ ON
   - **Require admin**: OFF
4. Save

A **Casa** icon appears in the sidebar immediately — **no restart needed**.

If you previously had a `panel_iframe:` block in `configuration.yaml`, delete it (it's silently ignored on current HA — harmless but dead).

---

## 3 — Make it the iPad's home screen app

On the iPad, in Safari:

1. Open `http://homeassistant.local:8123/local/casa.html` directly (skips HA's chrome entirely — full-screen)
2. Tap the **Share** button → **Add to Home Screen** → name it "Casa"
3. Launch from the home-screen icon for a chromeless, fullscreen, kiosk-style app

You can also leave it on the HA app and just use the sidebar panel; the panel version stays inside HA, the home-screen version is standalone.

---

## 4 — Useful follow-ups

- **Auto-launch on iPad wake:** combine with the [HA Companion app](https://companion.home-assistant.io/) in kiosk mode or with [Fully Kiosk Browser](https://www.fully-kiosk.com/) for a true wall-tablet feel
- **Disable iPad sleep while charging:** Settings → Display & Brightness → Auto-Lock → Never (do this only when charging)
- **Lock orientation** to landscape for the iPad in Control Center

---

## ⚠ Security note

`casa.html` contains your **long-lived HA access token** in plain text. Anyone who can reach `http://homeassistant.local:8123/local/casa.html` on your LAN can read it.

For a home LAN where only you and Michal use the network, that's fine.

If you ever want stricter access:
- Set a non-obvious filename, e.g. `/config/www/casa-a8f72e.html`, and reference that URL in `panel_iframe.casa.url`
- Or rotate the token by going to HA → Profile → Security → Long-Lived Access Tokens → revoke + create new, then paste it back into `dashboard.html`'s `CONFIG.token`

---

## Updating later

When you edit `dashboard.html` locally:
1. Upload it again (overwrite `/config/www/casa.html`)
2. **Hard refresh** on the iPad: Safari → Tap-and-hold the reload icon → "Reload Without Content Blockers" (or just close and reopen the home-screen app). HA panels are iframed and cached aggressively, so a normal reload sometimes shows stale content.

No HA restart needed for content changes — only when you change `configuration.yaml`.
