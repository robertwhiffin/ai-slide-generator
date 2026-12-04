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
- Use the labels the app shows (for example "Save as Profile", "Deck Prompt").
- Describe what a new (Agent) deck offers.

## Order and ids

- Order means the order the tips were added. New tips are appended.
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
