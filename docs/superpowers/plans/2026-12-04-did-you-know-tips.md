# "Did you know?" Tips Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. In this repo also load `executing-plans-tellr` (see `CLAUDE.md`).

Execution: chained

**Goal:** A centred "Did you know?" popup that shows one short feature tip at most once a week per browser, kept 3 days apart from the satisfaction survey, with no opt-out. It ships with seven starter tips, and the `release-tellr` skill learns how to add more.

**Architecture:** The model is a pure TypeScript file (`frontend/src/tips/tipModel.ts`) holding the tip type, validation, the due rule, the rotation rule and the localStorage readers and writers. A Vite glue file bundles `tips.json` and the screenshots. A hook mounted with the other editor overlays decides once per app load whether a tip opens. It reads the tour state and a new `autoOpensThisLoad` flag from `WhatsNewContext`, and records the tip as soon as it opens. The survey hook gains a 3-day gap after a tip. A Playwright capture config, kept out of CI, makes the screenshots.

**Tech Stack:** React 19, TypeScript, Vite (`import.meta.glob`), Tailwind, lucide-react, Vitest + Testing Library (jsdom), Playwright.

**Spec:** `docs/superpowers/specs/2026-12-04-did-you-know-tips-design.md`

## Global Constraints

- Frontend only. No backend, database or API change. All state lives in browser `localStorage`.
- Timing values: `TIP_INTERVAL_MS = 7 * 24 * 60 * 60 * 1000` and `SURVEY_GAP_MS = 3 * 24 * 60 * 60 * 1000`. The tip opens after the same 800 ms delay What's new uses.
- Storage keys, all holding epoch milliseconds as a decimal string, except the history, which is a JSON object of id to epoch ms:
  - `tellr-tips-clock-start`
  - `tellr-tip-last-shown`
  - `tellr-tips-shown` (the history)
  - `tellr_survey_last_shown` (the survey's existing key, which must not be renamed)
- Popup copy, exactly:
  - The dialog's accessible name and visible header are both `Did you know?`.
  - The one button is `Got it`. The close button's `aria-label` is `Close`.
  - The icon is lucide `Lightbulb` on an amber tile (`bg-amber-500`).
- Tip copy rules (from the spec and the What's new bullets):
  - Titles are plain words with no trailing period.
  - The body is one sentence ending in a period. The spec says about 20 words; the validator's hard ceiling is **25 words**.
  - Write for users: no internal terms and no PR numbers.
- Don't change What's new or welcome guide behaviour. The survey changes only by adding the 3-day gap after a tip.
- No tip on the presenter route (`/sessions/:sessionId/present`).
- No opt-out, no browsing of tips, no "Take me there" link and no mode gating.
- Local Vitest on Node 26 needs `NODE_OPTIONS=--no-experimental-webstorage`. Every vitest command below includes it.
- A new worktree has no `frontend/node_modules`. Run `(cd frontend && npm ci)` once before Task 1. Run E2E locally with `cd frontend && npx playwright test <spec>`. It uses mocks (`setupMocks`) and needs no backend.
- The PR body carries a `## What's new` section, per `CLAUDE.md`. Suggested bullet: `- **Did you know? tips.** About once a week, Tellr shows a short tip about a feature you might have missed.`
- The owner reviews the screenshots in the PR (spec, "Starter tips"), so the PR body must also have a `## Tips` section listing:
  - each shipped tip's exact title and body, with its screenshot embedded (a link to the image file on the branch);
  - every tip that Task 2 reworded or dropped, and every tip that Task 7 couldn't capture;
  - the Step 4 → Step 5 capture deviation described below.
- The owner's uncommitted release-skill table edit (branch `docs/release-skill-content-table`, in another worktree) must not be touched.

## Deviation from the spec (flag in the PR body)

The spec says that in `release-tellr` Step 4, a new tip's screenshot is captured into a scratch folder for the owner to approve. That isn't safe. Steps 1–4 run "from whatever worktree you are in", which may not be at the release commit, so a screenshot taken there can show the wrong UI. Task 8 moves capture to Step 5, which runs in the release worktree at the main SHA, and adds the image paths to the Step 6 go-ahead question. The owner still approves every picture in the terminal before anything merges or publishes.

## Review Focus

1. **Garbage or future values in storage:**
   - `tellr-tip-last-shown = "abc"`, `"-5"`, or a time later than now.
   - `tellr-tips-shown = "[1,2]"` or `"{\"x\":\"y\"}"`.

   Expected: each is treated as missing, nothing throws, and no tip shows more than once a week. Pinned in Task 1.
2. **A retired tip:** history holds an id that's no longer in `tips.json`, and that tip was the last one shown. Expected: the weekly gap still runs from `tellr-tip-last-shown`, and rotation ignores the unknown id. Pinned in Task 1.
3. **The user opens What's new from the sidebar within 800 ms of load, on a load where a tip is due.** Expected: no tip over it, and nothing recorded. Pinned in Task 4.
4. **Esc on the tip while a generation is running.** Expected: the tip closes and the generation keeps going (the key event is `defaultPrevented`). Pinned in Task 3.
5. **A tip whose screenshot fails to load at runtime.** Expected: the popup still shows the heading, sentence and Got it, and the image has alt text. Pinned in Task 3.

---

### Task 1: Tip model

Models: test=opus impl=sonnet

**Files:**
- Create: `frontend/src/tips/tipModel.ts`
- Test: `frontend/src/tips/tipModel.test.ts`

**Interfaces:**
- Consumes: nothing.
- Produces (all exported from `frontend/src/tips/tipModel.ts`; no `import.meta`, no DOM globals, because Playwright imports this file under Node):
  ```ts
  export const TIP_INTERVAL_MS: number;            // 7 days
  export const SURVEY_GAP_MS: number;              // 3 days
  export const TIP_CLOCK_START_KEY = 'tellr-tips-clock-start';
  export const TIP_LAST_SHOWN_KEY = 'tellr-tip-last-shown';
  export const TIP_HISTORY_KEY = 'tellr-tips-shown';
  export const SURVEY_LAST_SHOWN_KEY = 'tellr_survey_last_shown';
  export const TIP_BODY_MAX_WORDS = 25;

  export interface Tip { id: string; title: string; body: string; screenshot: boolean }
  export type TipHistory = Record<string, number>;
  export interface TipTiming { clockStart: number | null; lastTipShownAt: number | null; lastSurveyShownAt: number | null }
  export type TipStorage = Pick<Storage, 'getItem' | 'setItem'>;

  export function parseTips(raw: unknown): Tip[];                       // throws Error naming the index and id
  export function readTimestamp(raw: string | null, now: number): number | null;
  export function parseHistory(raw: string | null): TipHistory;
  export function readTipTiming(storage: TipStorage, now: number): TipTiming;
  export function isTipDue(timing: TipTiming, now: number): boolean;
  export function nextTip(tips: Tip[], history: TipHistory): Tip | null;
  export function recordTipShown(storage: TipStorage, id: string, now: number): void;
  export function startClockIfNeeded(storage: TipStorage, now: number): void;
  export function surveyBlockedByTip(lastTipShownAt: number | null, now: number): boolean;
  ```

- [ ] **Step 1: Write the failing tests** in `tipModel.test.ts`. Use a `Map`-backed fake `TipStorage`. `DAY = 86_400_000` and `NOW = Date.UTC(2026, 11, 4)`. Tests and assertions:
  - `parseTips`:
    - `parseTips([{id:'deck-prompts',title:'You can x',body:'Do y.'}])` returns `[{id:'deck-prompts',title:'You can x',body:'Do y.',screenshot:false}]`. An absent `screenshot` means `false`.
    - `screenshot: true` is kept as `true`.
    - `toThrow` for each of these: a non-array; a non-object entry; an id not matching `/^[a-z0-9]+(-[a-z0-9]+)*$/` (`'Deck_Prompts'`, `''`); a duplicate id; an empty or whitespace title; a title ending in `.`; an empty body; a body not ending in `.`; a 26-word body; a `screenshot` of `'yes'`.
    - A body of exactly 25 words passes.
    - The error message for the duplicate case contains the id.
  - `readTimestamp`: `'1700000000000'` gives `1700000000000`. Each of `null`, `''`, `'abc'`, `'-5'`, `'1.5'`, `'12abc'` and `String(NOW + 1)` (a time in the future) gives `null` when `now = NOW`. `String(NOW)` gives `NOW`.
  - `parseHistory`:
    - `'{"a":5,"b":"x","c":-1}'` gives `{a:5}`.
    - Each of `null`, `'[1,2]'`, `'not json'` and `'"str"'` gives `{}`.
  - `isTipDue`, with `now = NOW`:
    - No anchor at all (`clockStart: null, lastTipShownAt: null`) gives `false`.
    - `clockStart = NOW - 7*DAY` gives `true`. `NOW - 7*DAY + 1` gives `false`.
    - When `lastTipShownAt` is set, it wins over `clockStart`: `lastTipShownAt = NOW - 6*DAY` with `clockStart = NOW - 30*DAY` gives `false`.
    - The survey gap: anchor 8 days ago with `lastSurveyShownAt = NOW - 3*DAY + 1` gives `false`. With `NOW - 3*DAY` it gives `true`.
  - `nextTip`:
    - With tips `a, b, c` and history `{}`, it returns `a`. With history `{a:1}`, `b`. With `{a:1, b:2}`, `c`.
    - When every tip has been shown (`{a:30, b:10, c:20}`), it returns `b`. On a tie (`{a:5, b:5, c:9}`), it returns `a`.
    - A history id not in `tips` is ignored: `{zzz:1, a:2, b:3, c:4}` returns `a`.
    - With `[]`, it returns `null`.
  - `recordTipShown(s, 'b', NOW)` sets `TIP_LAST_SHOWN_KEY` to `String(NOW)` and `TIP_HISTORY_KEY` to JSON with `b: NOW`. Entries already in the history are kept. If the history held garbage, it's replaced by `{b: NOW}`.
  - `startClockIfNeeded`:
    - It writes `String(NOW)` when both the clock and the last-shown time read as `null`.
    - It leaves an existing valid clock alone.
    - It writes nothing when `tellr-tip-last-shown` is valid and the clock is missing.
    - It overwrites a garbage clock (`'abc'`) when the last-shown time is also missing.
  - `readTipTiming` reads all three keys through `readTimestamp` with the given `now`.
  - `surveyBlockedByTip`: `null` gives `false`. `NOW - 3*DAY + 1` gives `true`. `NOW - 3*DAY` gives `false`.

- [ ] **Step 2: Run to verify they fail**

  Run: `cd frontend && NODE_OPTIONS=--no-experimental-webstorage npx vitest run src/tips/tipModel.test.ts`
  Expected: FAIL (the module isn't found).

- [ ] **Step 3: Implement `frontend/src/tips/tipModel.ts`.**
  - `readTimestamp` accepts `/^\d+$/` only, then requires `0 < n <= now`.
  - `isTipDue`: the anchor is `lastTipShownAt ?? clockStart`. It returns `anchor !== null && now - anchor >= TIP_INTERVAL_MS && !(lastSurveyShownAt !== null && now - lastSurveyShownAt < SURVEY_GAP_MS)`.
  - `nextTip`: the first tip with no history entry, in array order. Otherwise the smallest timestamp, with ties going to the earlier tip in the array.
  - Word count is `body.trim().split(/\s+/).length`.

- [ ] **Step 4: Run to verify they pass** (same command; expected: PASS).

- [ ] **Step 5: Commit**

  ```bash
  git add frontend/src/tips/tipModel.ts frontend/src/tips/tipModel.test.ts
  git commit -m "feat(tips): tip model — validation, weekly due rule, rotation, storage"
  ```

---

### Task 2: Tip content bundle and starter tips

Models: test=opus impl=sonnet

**Files:**
- Create: `frontend/src/tips/tips.json`
- Create: `frontend/src/tips/tips.ts`
- Create: `frontend/src/tips/images/.gitkeep` (Task 7 adds the PNGs)
- Create: `frontend/src/tips/README.md`
- Test: `frontend/src/tips/tips.test.ts`

**Interfaces:**
- Consumes: `parseTips` and `Tip` from Task 1.
- Produces:
  ```ts
  // frontend/src/tips/tips.ts (Vite glue, like whatsNew/releases.ts)
  export const TIPS: Tip[];                                   // parseTips(tips.json), in file order
  export function tipImageUrl(tip: Tip): string | null;       // URL of images/<id>.png when tip.screenshot, else null
  ```
  Build the image map with `import.meta.glob('./images/*.png', { eager: true, query: '?url', import: 'default' })`. That puts only URL strings in the JS bundle. The browser fetches an image only when its `<img>` renders.
- `tips.json` is a JSON array of `{ "id", "title", "body", "screenshot"? }`. Order means the order the tips were added, and new tips are appended.

- [ ] **Step 1: Write the failing tests** in `tips.test.ts`. Read the glob keys with `import.meta.glob('./images/*.png')`.
  - `TIPS` is non-empty, and it equals `parseTips(raw)` for the raw JSON imported from `./tips.json`.
  - Every tip with `screenshot: true` has `tipImageUrl(tip)` non-null. Every tip with `screenshot: false` returns `null`.
  - Every `images/*.png` file stem is the id of a tip with `screenshot: true` (no orphan images).

  The sabotage notes go in the file header, the way `releases.test.ts` does it. For example, an orphan `images/zzz.png` must turn the file red.

- [ ] **Step 2: Run to verify they fail**

  Run: `cd frontend && NODE_OPTIONS=--no-experimental-webstorage npx vitest run src/tips/tips.test.ts`
  Expected: FAIL (the module isn't found).

- [ ] **Step 3: Check each starter tip's claim against the app** before writing `tips.json`. Read the code behind each one:
  - the Tools row in `AgentConfigBar.tsx` and `ToolPicker.tsx`;
  - paste handling in `ChatPanel/ChatInput.tsx`;
  - the Deck Prompt selector;
  - what Save as Profile stores;
  - the Images page and whether the agent can use library images;
  - Save Points preview and restore;
  - the P shortcut in presenter mode.

  If a claim is wrong, reword the tip to match the app, or drop it if it can't be fixed. Never drop tips 1–3. Record every change in the commit message so the final agent can list it in the PR body.

- [ ] **Step 4: Write `tips.json`** with the spec's starter tips, in this order and with `screenshot: false` for all of them (Task 7 turns screenshots on). Use the text as given, unless Step 3 changed it:

  | id | title | body |
  |---|---|---|
  | `external-tools` | You can connect your own tools | Add a Genie Agent, Agent Bricks, a vector index, an MCP server or a model endpoint from the Tools row in the agent config. |
  | `paste-image` | You can paste an image into the chat | Copy any picture, press ⌘V or Ctrl+V in the chat box, and ask Tellr to put it on a slide. |
  | `deck-prompts` | You can give every deck the same structure | Save an outline as a Deck Prompt, then pick it in the agent config for any new deck. |
  | `agent-profiles` | You can save your setup | Save as Profile keeps your tools, style and deck prompt, so a new deck can start the same way. |
  | `image-library` | You can keep your logos in one place | Upload images to the Images library once, and Tellr can use them in any deck. |
  | `save-points` | You can go back to an earlier version | Open Save Points above the deck to preview an earlier version and restore it. |
  | `presenter-view` | You can see your talk track while presenting | Press P while presenting to open a private window with your talk track and the next slide. |

- [ ] **Step 5: Implement `tips.ts`.** Then write `README.md`, covering:
  - the format;
  - the copy rules, including the 25-word ceiling;
  - that the order means order added, and new tips are appended;
  - that ids are never reused;
  - that new tips normally arrive through the `release-tellr` skill;
  - that fixing or retiring a tip is an ordinary PR, and that deleting a tip also deletes its image and its capture recipe;
  - that screenshots come from `npm run capture:tips` (Task 7).

- [ ] **Step 6: Run to verify they pass.** Use the same command, then `cd frontend && npx tsc -b`. Expected: PASS, and no type errors.

- [ ] **Step 7: Commit**

  ```bash
  git add frontend/src/tips/tips.json frontend/src/tips/tips.ts frontend/src/tips/tips.test.ts frontend/src/tips/README.md frontend/src/tips/images/.gitkeep
  git commit -m "feat(tips): bundled starter tips with validation"
  ```

---

### Task 3: The popup component

Models: test=sonnet impl=haiku

**Files:**
- Create: `frontend/src/components/DidYouKnow/DidYouKnowModal.tsx`
- Test: `frontend/src/components/DidYouKnow/DidYouKnowModal.test.tsx`

**Interfaces:**
- Consumes: `Tip` (Task 1).
- Produces: `export function DidYouKnowModal({ tip, imageUrl, onClose }: { tip: Tip; imageUrl: string | null; onClose: () => void }): JSX.Element`. It always renders (the caller decides whether to mount it).

- [ ] **Step 1: Write the failing tests:**
  - `getByRole('dialog', { name: 'Did you know?' })` exists, with `aria-modal="true"`.
  - It shows the text `Did you know?`, `tip.title` (in a `strong` or heading element) and `tip.body`.
  - `Got it` has focus after render.
  - Clicking `Got it` calls `onClose` once. So does clicking the `Close` button, and so does clicking the backdrop. Clicking inside the dialog panel does not.
  - With `imageUrl = '/x.png'`, an `img` with `src` ending `/x.png` and non-empty `alt` renders. With `imageUrl = null`, no `img` renders.
  - Firing `error` on the `img` still leaves the title, body and `Got it` visible (Review Focus 5).
  - Review Focus 4: dispatch a `keydown` Escape on `window`. `onClose` is called, and the event's `defaultPrevented` is `true`. To check this, add a `window` listener registered *after* render that records `e.defaultPrevented`.

- [ ] **Step 2: Run to verify they fail**

  Run: `cd frontend && NODE_OPTIONS=--no-experimental-webstorage npx vitest run src/components/DidYouKnow/DidYouKnowModal.test.tsx`
  Expected: FAIL.

- [ ] **Step 3: Implement it** by following `WhatsNewModal.tsx`'s structure and classes:
  - the same backdrop (`fixed inset-0 z-[10001] … bg-black/40 backdrop-blur-sm`);
  - a panel `max-w-md` (narrower than What's new's `max-w-xl`);
  - in the header, a `Lightbulb` on a `bg-amber-500` tile;
  - the body is the bold title, then the body text, then the optional image (`w-full rounded-lg border border-gray-200`);
  - the footer holds `Got it`;
  - the Esc handler calls `preventDefault()`, exactly like `WhatsNewModal`.

- [ ] **Step 4: Run to verify they pass** (same command; expected: PASS).

- [ ] **Step 5: Commit**

  ```bash
  git add frontend/src/components/DidYouKnow/DidYouKnowModal.tsx frontend/src/components/DidYouKnow/DidYouKnowModal.test.tsx
  git commit -m "feat(tips): Did you know? popup component"
  ```

---

### Task 4: When a tip opens, and wiring it in

Models: test=opus impl=sonnet

**Files:**
- Modify: `frontend/src/contexts/WhatsNewContext.tsx` (add `autoOpensThisLoad`)
- Modify: `frontend/src/contexts/WhatsNewContext.test.tsx` (one describe for the new field)
- Create: `frontend/src/components/DidYouKnow/useDidYouKnow.ts`
- Create: `frontend/src/components/DidYouKnow/DidYouKnow.tsx`
- Modify: `frontend/src/App.tsx` (`EditorOverlays` renders `<DidYouKnow />` after `<WhatsNewModal />`)
- Modify: `frontend/src/App.presenterRoute.test.tsx` (mock `./components/DidYouKnow/DidYouKnow` as `TIP OVERLAY` and add it to `OVERLAYS`)
- Test: `frontend/src/components/DidYouKnow/useDidYouKnow.test.tsx`

**Interfaces:**
- Consumes: Task 1 (`readTipTiming`, `isTipDue`, `nextTip`, `parseHistory`, `recordTipShown`, `startClockIfNeeded`, `TIP_HISTORY_KEY`), Task 2 (`TIPS`, `tipImageUrl`), Task 3 (`DidYouKnowModal`).
- Produces:
  ```ts
  // WhatsNewContextValue gains:
  autoOpensThisLoad: boolean;   // decided once at mount: hasCompletedTour && something unseen; never changes afterwards
  // useDidYouKnow.ts
  export function useDidYouKnow(opts?: { tips?: Tip[]; delayMs?: number }): { tip: Tip | null; close: () => void };
  // DidYouKnow.tsx
  export function DidYouKnow(): JSX.Element | null;   // useDidYouKnow() + DidYouKnowModal with tipImageUrl(tip)
  ```

**The rules** (spec, "How it behaves"):
- **The decision happens once, at mount**, using mount-time values. A timer is armed for `delayMs` (default 800) only if all of these hold:
  - `hasCompletedTour` is true;
  - `autoOpensThisLoad` is false;
  - `isTipDue(readTipTiming(localStorage, Date.now()), Date.now())` is true;
  - `nextTip(tips, parseHistory(…))` is not null.
- **When the timer fires**, read the live values through refs. Open only if the tour isn't active, the welcome guide isn't showing and What's new isn't open. If so, call `recordTipShown(localStorage, tip.id, Date.now())` and then show the tip. Otherwise record nothing.
- **The clock:** an effect runs `startClockIfNeeded(localStorage, Date.now())` whenever `hasCompletedTour` is true. That covers both mount and the moment the welcome guide or tour is finished.
- **`close()`** hides the tip and records nothing more.
- **Unmount** clears the timer.

- [ ] **Step 1: Write the failing tests.**

  Harness: the real `TourProvider` and the real `WhatsNewProvider` (pass `releases`), fake timers and `vi.setSystemTime(NOW)`. Seed `tellr-app-tour-completed` as needed, and use a probe that renders `tip?.id` and a close button. `DAY` and `NOW` are as in Task 1, and `TIPS3 = [a, b, c]`.

  Tests and assertions:
  - **An existing user whose tip is due:** tour done, clock `NOW - 8*DAY`, `releases=[]`.
    - At 799 ms, no tip. At 800 ms, the tip is `a`.
    - `tellr-tip-last-shown` is `String(NOW + 800)`, and the history has `a` at that time.
  - **Not due:** the clock is `NOW - 6*DAY`. After 2000 ms there's no tip, and the last-shown key is still `null`.
  - **Within 3 days of the survey:** the clock is `NOW - 8*DAY` and `tellr_survey_last_shown` is `NOW - DAY`. No tip, and nothing recorded.
  - **What's new auto-opens this load:** tour done, clock old, and `releases` holds an unseen release with items. What's new's `isOpen` turns true at 800 ms, the tip stays `null`, and nothing is recorded.
  - **What's new opened by hand before the delay (Review Focus 3):** releases are all seen. Call `open()` at 100 ms. At 800 ms, no tip and nothing recorded.
  - **The tour starts before the delay:** call `startTour()` at 100 ms. No tip and nothing recorded.
  - **A brand-new user:** no tour key and no tip keys.
    - The welcome guide shows, no tip arms and the clock key is `null`.
    - After `dismissWelcome()` at `NOW + 5000`, the clock is `String(NOW + 5000)`, and still no tip.
  - **An existing user with no tip record:** tour done and no tip keys. The clock is `String(NOW)` after mount, and there's no tip after 2000 ms.
  - **Rotation:** tour done, last-shown `NOW - 8*DAY`, history `{a: NOW - 8*DAY}`. The tip is `b`.
  - **`close()`:** after it's called, the tip is `null`. Unmount and remount (same storage, same time + 1 s) and there's no tip, because it isn't due.
  - **No tips (`tips: []`):** no tip and no timer error.
  - **`autoOpensThisLoad`** (in `WhatsNewContext.test.tsx`):
    - `true` for tour done with an unseen release.
    - `false` for an up-to-date user.
    - `false` for a brand-new user (tour not done). It stays `false` after `dismissWelcome()`.
  - **Presenter route:** the updated `App.presenterRoute.test.tsx` expects `TIP OVERLAY` on editor routes and not on `/sessions/x/present`.

- [ ] **Step 2: Run to verify they fail**

  Run: `cd frontend && NODE_OPTIONS=--no-experimental-webstorage npx vitest run src/components/DidYouKnow src/contexts/WhatsNewContext.test.tsx src/App.presenterRoute.test.tsx`
  Expected: the new tests FAIL. The existing WhatsNewContext tests still pass.

- [ ] **Step 3: Implement** the `autoOpensThisLoad` field (computed from `mountRef` once, held in a ref or a `useState` initialiser), `useDidYouKnow`, `DidYouKnow` and the `EditorOverlays` line. Copy the ref pattern `WhatsNewContext` uses for live tour values.

- [ ] **Step 4: Run to verify they pass.** Use the same command, then the whole unit suite: `cd frontend && NODE_OPTIONS=--no-experimental-webstorage npx vitest run`. Expected: PASS. Any failure has to be explained by cause, not count (`executing-plans-tellr` §3).

- [ ] **Step 5: Commit**

  ```bash
  git add frontend/src/contexts/WhatsNewContext.tsx frontend/src/contexts/WhatsNewContext.test.tsx frontend/src/components/DidYouKnow/useDidYouKnow.ts frontend/src/components/DidYouKnow/useDidYouKnow.test.tsx frontend/src/components/DidYouKnow/DidYouKnow.tsx frontend/src/App.tsx frontend/src/App.presenterRoute.test.tsx
  git commit -m "feat(tips): open a due tip once per load, never stacked; mount with editor overlays"
  ```

---

### Task 5: The survey keeps 3 days clear of a tip

Models: test=sonnet impl=haiku

**Files:**
- Modify: `frontend/src/hooks/useSurveyTrigger.ts`
- Test: `frontend/src/hooks/useSurveyTrigger.test.ts`

**Interfaces:**
- Consumes: `SURVEY_LAST_SHOWN_KEY`, `TIP_LAST_SHOWN_KEY`, `readTimestamp` and `surveyBlockedByTip` from Task 1.
- Produces: no new exports. `useSurveyTrigger`'s return shape doesn't change.

- [ ] **Step 1: Write the failing tests** using `renderHook`, fake timers and `vi.setSystemTime(NOW)`:
  - **Existing behaviour pinned:** with no keys, `onGenerationComplete()` then 30 000 ms gives `showSurvey === true`, and `tellr_survey_last_shown === String(NOW + 30000)`.
  - **Within 7 days of the last survey:** the survey key is `NOW - 6*DAY`. It never shows.
  - **The new rule:** `tellr-tip-last-shown = NOW - 3*DAY + 1`. No survey after 30 s, and the survey key is not written.
  - **3 days after a tip:** `tellr-tip-last-shown = NOW - 3*DAY`. The survey shows.
  - **Garbage last-shown (`'abc'`):** the survey shows.

- [ ] **Step 2: Run to verify they fail**

  Run: `cd frontend && NODE_OPTIONS=--no-experimental-webstorage npx vitest run src/hooks/useSurveyTrigger.test.ts`
  Expected: the new-rule test FAILS, and the existing-behaviour tests PASS.

- [ ] **Step 3: Implement.**
  - Replace the private `STORAGE_KEY` with the imported `SURVEY_LAST_SHOWN_KEY`. The value is the same.
  - `isEligible` also requires `!surveyBlockedByTip(readTimestamp(localStorage.getItem(TIP_LAST_SHOWN_KEY), Date.now()), Date.now())`.
  - Update the header comment to match.

- [ ] **Step 4: Run to verify they pass** (same command; expected: PASS).

- [ ] **Step 5: Commit**

  ```bash
  git add frontend/src/hooks/useSurveyTrigger.ts frontend/src/hooks/useSurveyTrigger.test.ts
  git commit -m "feat(tips): survey waits 3 days after a tip"
  ```

---

### Task 6: End-to-end

Models: test=opus impl=sonnet

**Files:**
- Create: `frontend/tests/helpers/did-you-know.ts` (Node-side: reads `src/tips/tips.json` with `fs` and parses it with `parseTips`; it must not import `tips.ts`, which needs Vite)
- Create: `frontend/tests/e2e/did-you-know.spec.ts`

**Interfaces:**
- Consumes: Task 1 keys and `parseTips`, and `whatsNewSeenStorage()` / `hasReleaseNotesWithItems()` from `tests/helpers/whats-new.ts`.
- Produces: `export function bundledTips(): Tip[]` in the helper.

- [ ] **Step 1: Write the spec.**

  Every describe sets its own `storageState`, the way `whats-new.spec.ts` does. The base is tour done, plus `whatsNewSeenStorage()` unless the test says otherwise. Timestamps are computed in the test from `Date.now()`. `tip = (page) => page.getByRole('dialog', { name: 'Did you know?', exact: true })`. Negative checks anchor on the sidebar "What's new" button being visible, then wait 1500 ms (copy `waitPastAutoOpen`).

  Tests:
  - **A due tip opens**, with the clock 8 days ago:
    - The dialog shows `bundledTips()[0].title`. `Got it` closes it.
    - `tellr-tips-shown` parses to an object containing that id, and `tellr-tip-last-shown` is a number within 60 s of now.
    - After `page.reload()`, no dialog.
  - **Rotation:** last-shown 8 days ago, and the history marks tip 0 shown 8 days ago. The dialog shows tip 1's title.
  - **A screenshot tip**, run only if some tip has `screenshot: true`: set the history so that tip is next. Its `img` is visible, and `naturalWidth > 0` (the asset really loads).
  - **Not due:** the clock is 6 days ago. No dialog.
  - **The survey gap:** the clock is 8 days ago and `tellr_survey_last_shown` is 1 day ago. No dialog.
  - **What's new takes priority**, skipped unless `hasReleaseNotesWithItems()`: tour done with no What's new seen, and the clock 8 days ago.
    - The What's new dialog is visible, and the tip's count is 0.
    - Close What's new and reload: the tip is visible.
  - **A brand-new user** (empty storage):
    - The welcome guide shows, and no tip.
    - Close the guide. `tellr-tips-clock-start` is a number within 60 s of now.
    - Reload: no tip.

- [ ] **Step 2: Run it.** With Tasks 1–5 in place it should pass. Then sabotage-check two cases (`executing-plans-tellr` §1) and revert each:
  - Change `TIP_INTERVAL_MS` to `6 * DAY`. The "not due" test should go red.
  - Delete the `autoOpensThisLoad` check in `useDidYouKnow`. The "What's new takes priority" test should go red.

  Run: `cd frontend && npx playwright test tests/e2e/did-you-know.spec.ts`
  Expected: all pass. The skips happen only when their conditions say so.

- [ ] **Step 3: Confirm the rest of the E2E suite stays tip-free** without changes. Run `whats-new.spec.ts` and one long journey spec (`graph-release-conversation-journey.spec.ts`). Expected: the same results as on `main`.

- [ ] **Step 4: Commit**

  ```bash
  git add frontend/tests/helpers/did-you-know.ts frontend/tests/e2e/did-you-know.spec.ts
  git commit -m "test(e2e): Did you know? tips — due, rotation, gaps, priority, new user"
  ```

---

### Task 7: Screenshot capture and the starter screenshots

Models: test=sonnet impl=sonnet

**Files:**
- Create: `frontend/playwright.tips-capture.config.ts` (spreads the base config; `testDir: './tips-capture'`, `fullyParallel: false`, `retries: 0`, `reporter: 'list'`)
- Create: `frontend/tips-capture/capture-tips.spec.ts`
- Modify: `frontend/package.json` (script `"capture:tips": "playwright test -c playwright.tips-capture.config.ts"`)
- Modify: `frontend/tsconfig.node.json`, adding `playwright.tips-capture.config.ts` to `include`
- Modify: `frontend/tsconfig.e2e.json`, adding `tips-capture/**/*.ts` to `include`

  Together these mean `tsc -b` type-checks the new files.
- Modify: `frontend/src/tips/tips.json` (set `screenshot: true` for each tip whose capture works)
- Create: `frontend/src/tips/images/<id>.png` for `external-tools`, `deck-prompts`, `agent-profiles`, `image-library` and `save-points`
- Delete: `frontend/src/tips/images/.gitkeep`
- Modify: `frontend/src/tips/README.md` (how to run a capture and add a recipe)

**Interfaces:**
- Consumes: `bundledTips()` (Task 6 helper) and `setupMocks` (`tests/helpers/setup-mocks.ts`).
- Produces: `RECIPES: Record<string, (page: Page) => Promise<{ outline: Locator[]; clip: Locator[] }>>` in the capture spec. The spec writes `<id>.png` into `process.env.TIPS_CAPTURE_OUT ?? 'src/tips/images'` for every tip with a recipe. It **fails** if a tip with `screenshot: true` has no recipe.

- [ ] **Step 1: Write the capture spec.**
  - Each recipe navigates to the right place and opens any menu it needs, then returns what to outline and what to clip.
  - Outline each element with `3px solid #FF3621` and `outline-offset: 2px`, the user-guide style.
  - Clip to the union of the `clip` bounding boxes plus 16 px padding, kept inside the viewport.
  - Use viewport 1280×800 and `deviceScaleFactor: 2`.
  - The recipes, per the spec's "Starter tips" table:
    - `external-tools`: the agent config bar expanded, with the Tools row's add menu open; outline the Tools row.
    - `deck-prompts`: the Deck Prompt selector, plus Deck Prompts in the sidebar.
    - `agent-profiles`: the Save as Profile button.
    - `image-library`: Images in the sidebar.
    - `save-points`: the Save Points menu open.
  - If a recipe can't be made to work with the mocks, leave that tip at `screenshot: false` and note it for the PR body. Never fake the UI.

- [ ] **Step 2: Check the capture config stays out of CI.**

  Run: `cd frontend && npx playwright test --list | grep -c tips-capture`
  Expected: `0`.

  Run: `npx playwright test -c playwright.tips-capture.config.ts --list`
  Expected: it lists the capture test.

- [ ] **Step 3: Run the capture**, then look at every PNG (Read each file).
  - Run: `cd frontend && npm run capture:tips`
  - Each image shows the outlined control, is legible at popup width (about 400 CSS px) and is under 300 KB (`ls -l src/tips/images`).
  - Then set `screenshot: true` for exactly the captured tips.

- [ ] **Step 4: Run the bundle tests and the E2E spec.**

  Run: `cd frontend && NODE_OPTIONS=--no-experimental-webstorage npx vitest run src/tips && npx tsc -b && npx playwright test tests/e2e/did-you-know.spec.ts`
  Expected: PASS and no type errors, including the screenshot-tip E2E test, which now runs.

- [ ] **Step 5: Commit.** Delete `frontend/src/tips/images/.gitkeep` first. `git add` on the folder stages the deletion.

  ```bash
  git add frontend/playwright.tips-capture.config.ts frontend/tips-capture/capture-tips.spec.ts frontend/package.json frontend/tsconfig.node.json frontend/tsconfig.e2e.json frontend/src/tips/tips.json frontend/src/tips/images frontend/src/tips/README.md
  git commit -m "feat(tips): screenshot capture (out of CI) and starter screenshots"
  ```

---

### Task 8: `release-tellr` proposes and ships tips

Models: test=opus impl=opus

**Files:**
- Modify: `.claude/skills/release-tellr/SKILL.md`

**Interfaces:**
- Consumes: the `tips.json` format and copy rules (Task 2 README), `npm run capture:tips` and `RECIPES` (Task 7).
- Produces: no code.

- [ ] **Step 1: Write the acceptance checks first** (the "test" for a document task). Put them in the task report, then run each one after the edit:
  - `grep -n "tips.json" .claude/skills/release-tellr/SKILL.md` hits in Steps 3, 4 and 5.
  - Step 4 prints a sixth item, **Tips**, after the after-deploy notes. The subagent hand-off list includes it.
  - Step 4 still writes nothing (the "Write nothing before approval" line is unchanged).
  - Step 5's `git status --short` expectation and its `git add` list both cover `tips.json`, the new images and the capture spec.
  - The Step 6 go-ahead question names the new screenshot paths.
  - A Gotchas row says tips are optional and the publish guard doesn't require them.

- [ ] **Step 2: Edit the skill.**
  - **Step 3** gets a new rule 9, **Tips**:
    - After drafting the bullets, propose a tip for any feature in this release that users are likely to miss once the popup is gone. Most releases propose none.
    - Accept a tip the owner asks for about any feature, old or new.
    - Each proposal gives the id, title and body, and says whether it needs a screenshot and what the screenshot shows.
    - The copy rules are those in `frontend/src/tips/README.md`. Titles start "You can …", like the starter set.
  - **Step 4:**
    - Check that no proposed id is already in `git show <main sha>:frontend/src/tips/tips.json`.
    - Print **6. Tips**, exactly as users will read them:

      ```
      Did you know?
      **<title>**
      <body>
      [screenshot: <what it shows>]
      ```

      or `(no new tips)`.
    - The approval question names the tips. If the owner's table-style edit has landed on `main` by then, put the tips in that table instead.
  - **Step 5:**
    - Append each approved tip to the end of `tips.json`, and add a recipe to `RECIPES` for each tip that needs a screenshot.
    - Run `npm run capture:tips`. Look at the image yourself, then run `npx vitest run src/tips`.
    - Extend the `git status` expectation and the `git add` list.
    - The PR body gains a `### Tips` list with each tip's exact text.
    - Explain why capture happens here and not in Step 4: Steps 1–4 may run from a worktree that isn't at the release commit.
  - **Step 6:** the go-ahead question adds "The new tip screenshots are at `<absolute paths>`; check them before saying yes."
  - **Gotchas:** tips are optional, and `publish.yml` doesn't check them.

- [ ] **Step 3: Run the Step 1 checks** and paste the results into the task report. Expected: all hold.

- [ ] **Step 4: Commit**

  ```bash
  git add .claude/skills/release-tellr/SKILL.md
  git commit -m "docs(release-tellr): propose, approve and ship Did you know? tips"
  ```
