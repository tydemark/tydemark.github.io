# Tydemark v13: privacy, own fonts, consent banner (off)

22 December 2026.

## Changes

- **Privacy section:** "Privacy, cookies and storage" on the How it works page (about.html#privacy), linked from every footer. It covers no cookies, no analytics or ads, the region choice kept in the browser tab, and GitHub Pages' IP logging.
- **Fonts served from the site itself:** Inter and Space Grotesk now load from `site/static/fonts/` (Latin subsets, 188 KB, SIL Open Font License, licence files alongside). Pages no longer contact Google Fonts, so no visitor data goes to a third party.
- **Consent banner, switched off:** set `brand.consent.enabled` to `true` in config.json only when analytics or ads are added. When on:
  - Reject all and Accept all are the same size and style, with Choose for per-purpose boxes. No box is pre-ticked.
  - Scripts listed in `brand.consent.scripts` (`{"category": "analytics" or "ads", "src": "https://..."}`) load only after that purpose is accepted. Only https sources are accepted.
  - The choice is kept in the browser for 180 days, then asked again. Raising `brand.consent.version` asks everyone again.
  - "Cookie settings" appears in every footer to change or withdraw the choice. Withdrawing reloads the page so nothing optional keeps running.
  - The privacy section lists the optional purposes automatically.
- **Search Console tag:** `brand.google_site_verification` adds Google's verification meta tag to every page when filled in. Empty by default.

## Tests

63 tests, all passing: `python3 -m unittest discover -s tests`.
