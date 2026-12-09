# Did you know? tips

The weekly "Did you know?" popup shows one tip from `tips.json`. `tips.ts` validates the file
when it is imported and looks up each tip's screenshot. `npm run build` does not run that check:
a bad tip fails `tips.test.ts` (part of CI's unit tests) and would stop the app from loading, so
run that test before you push.

## Format

`tips.json` is an array of objects:

```json
{ "id": "save-points", "title": "You can go back to an earlier version", "body": "One sentence.", "screenshot": true }
```

- `id`: lowercase words joined by hyphens. It is also the screenshot's file name,
  `images/<id>.png`.
- `title`: a short heading. No trailing period.
- `body`: one sentence ending in a period.
- `screenshot`: `true` when `images/<id>.png` exists, otherwise `false` (or leave it out).

## Copy rules

- Write for users: say what they can now do. No internal terms and no PR numbers.
- The body is one sentence of about 20 words. It must never go over 25 words; `parseTips`
  rejects anything longer.
- Use the labels the app shows (for example "Save as Profile", "Images").
- Describe what a new (Agent) deck offers.

## Order and ids

- Order means the order the tips were added. New tips are appended.
- It is also the order people page through when they open **Tips** in the sidebar: tip 1 first,
  then Previous and Next through the rest.
- Ids are never reused, even after a tip is deleted.

## Adding, fixing and retiring tips

- New tips normally arrive through the `release-tellr` skill, which drafts them from the PRs
  merged since the last release.
- Fixing or retiring a tip is an ordinary PR. Deleting a tip also deletes its image and its
  capture recipe.

## Screenshots

Screenshots are PNGs in `images/`, made by `npm run capture:tips`, which writes `images/<id>.png`.
It does not edit `tips.json`: set `screenshot: true` by hand on exactly the tips it captured. Every
PNG must belong to a tip with `screenshot: true`.

### Running a capture

From `frontend/`, run `npm run capture:tips`. It drives the real app in Playwright with mocked API
data (the same mocks as the E2E tests), outlines the control in Databricks red and writes the PNGs
into `src/tips/images/`. It is not part of CI: the spec lives in `frontend/tips-capture/`, outside
`tests/`, with its own config.

- Check that nothing listens on port 3000 first (`lsof -nP -iTCP:3000 -sTCP:LISTEN`). Playwright
  reuses a server it finds there, which may be another checkout's code.
- Set `TIPS_CAPTURE_OUT` to write somewhere other than `src/tips/images/`.
- Look at every PNG before you commit it: the outlined control is visible, the text is legible, and
  no popup or stray control is in the picture.

### Adding a recipe

1. In `frontend/tips-capture/capture-tips.spec.ts`, add an entry to `RECIPES`, keyed by the tip's id.
   A recipe takes the page (mocks are already set up), drives the real UI to the right state, and
   returns `{ outline, clip }`: the locators to outline, and the locators whose union (plus 16 px)
   is the picture. It must not change the page's DOM.
2. Choose `clip` so the picture fits what `tips.test.ts` enforces: a real PNG under 300 KB, 600 to
   1600 px wide (a 300 to 800 CSS px clip, captured at 2x and shown at about 400 CSS px) and no
   taller than it is wide. Give a narrow control some context.
3. Run `npm run capture:tips`, look at the PNG, then set `screenshot: true` on the tip by hand.

The capture spec fails if a tip with `screenshot: true` has no recipe, or if a recipe's id is not a
bundled tip. Deleting a tip therefore deletes its recipe and its image too.
