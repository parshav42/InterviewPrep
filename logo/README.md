# InterviewAI — website logo kit

## Design
A single speech bubble and check mark communicate conversation, practice and progress. Primary violet `#6238D8`, deep ink `#201933`, white knockout `#FFFFFF`. The wordmark is converted to vector outlines for consistent rendering without external fonts. All logo PNGs have transparent backgrounds. The preview sheet is intentionally opaque.

## Repository integration (parshav42/InterviewPrep, main)
The existing brand() function in js/app.js renders the brand in the sidebar, mobile topbar, authentication visual and live interview topbar. Preserve its text and accessibility behavior; only replace its symbol.

1. Copy `brand-mark.svg` to `css/artwork/brand-mark.svg`.
2. In `css/artwork.css`, activate the brand slot inside `:root`:
   ```css
   --brand-mark: url("./artwork/brand-mark.svg");
   ```
   Verify artwork.css is loaded in the relevant page and leave the current CSS dimensions intact. The frontend build already copies the css directory recursively. The current mobile live interview CSS deliberately hides the symbol; remove that rule only if desired.
3. Replace root `favicon.svg` with the supplied SVG. In `index.html` AND `admin.html`, correct the current mismatch (both declare an SVG but link to `/favicon.ico`):
   ```html
   <link rel="icon" type="image/svg+xml" href="/favicon.svg" />
   ```
   `deploy/build-frontend.mjs` already copies `favicon.svg` to dist.
4. Optional: copy `favicon.ico`, `apple-touch-icon.png`, and `app-icon-192.png` / `app-icon-512.png` into the repository root and add explicit copy steps to `deploy/build-frontend.mjs` before referencing them in HTML. No manifest currently identified; app icons are future-ready, not an existing PWA requirement.
5. The standalone `logo.svg` is useful on light backgrounds, and `logo-dark.svg` is the white-wordmark variant for dark backgrounds. To use these as full lockups, put them under `css/artwork/` and replace the existing visual spans in `brand()` with an image while preserving the button and its accessible name. The recommended minimal integration uses the existing text plus `brand-mark.svg`.

## Files
- logo.svg / logo.png / logo-4k.png: main light-background lockup.
- logo-dark.svg / logo-dark.png / logo-dark-4k.png: dark-background lockup.
- logo-icon.svg / logo-icon.png / logo-icon-4k.png: symbol, avatar, etc.
- brand-mark.svg: deployment-ready copy of the same icon.
- favicon.svg, favicon.ico, favicon-16.png, favicon-32.png, favicon-48.png: browser icons.
- apple-touch-icon.png (180px), app-icon-192.png, app-icon-512.png: mobile/app use.
- brand-preview.png: overview of the design and color palette.

No changes have been made to the GitHub repository. Test the live frontend after integration.
