# "Did you know?" tips — design

Date: 2026-12-04. Branch: `feat/did-you-know-tips`.

## Why

Tellr has features people would use if they knew they were there: connecting their own tools,
pasting an image into the chat, Deck Prompts, and more. The welcome guide and tour show once, on
the first visit. What's new shows once per release, and only covers what changed. Nothing reminds
a regular user of what has been there all along.

A "Did you know?" tip is a short popup about one feature, shown about once a week. Over time
everyone sees every tip, and the list grows as features ship.

## Goals

- One short tip about one feature, in a popup in the middle of the screen. The look matches
  What's new.
- At most one tip a week per browser, spaced away from the satisfaction survey. That caps it at
  two popups a week: one tip and one survey.
- No opt-out. You can close a tip, but you can't turn tips off.
- Every tip eventually reaches every regular user. When a new tip ships, it is the next one each
  user sees.
- Tips are added the way What's new notes are: the `release-tellr` skill drafts them, the owner
  approves the wording (and the screenshot) in the terminal, and the skill writes the files into
  the bump PR.
- This build ships the framework plus a starter set of more than three tips (see "Starter tips").
- Anyone who wants to can see every tip, whenever they like (added 2026-12-09, see "Browsing all
  tips").

## Non-goals

- No "don't show these again" setting, and no per-user or admin switch.
- No list or search of tips. Browsing is one tip at a time, in the popup (see "Browsing all
  tips"). This replaces the original non-goal "No way to browse tips", which the owner reversed
  on 2026-12-09.
- No "Take me there" button or link. The screenshot shows where the feature is.
- No server-side tracking. Like the tour, What's new and the survey, tips are tracked in the
  browser. A new laptop or cleared browser data starts over, and that's fine.
- No targeting. Tips aren't skipped for people who already use the feature, and they don't
  depend on Agent or Legacy mode.
- Admins can't edit tips. They ship with the app.

## Anti-goals (a failure even if it technically works)

- Popups stacking: a tip on top of, or straight after, the welcome guide, the tour, What's new
  or the survey.
- A tip coming back on refresh, or showing more than once a week.
- A tip interrupting the presenter window.
- A tip that is stale or wrong: a screenshot of a screen that no longer looks like that, or a
  description of a feature that has moved.
- Long tips. A tip is one heading and one sentence, and reads at a glance.

## How it behaves

### When a tip can appear

A tip is considered once, when the app loads (the same moment What's new decides whether to
auto-open). It opens after the same short delay What's new uses, but only if **all** of these
hold:

1. **The weekly clock has run.** At least 7 days since the last tip opened in this browser. If no
   tip has opened yet, at least 7 days since the clock started (see "The clock").
2. **Away from the survey.** At least 3 days since the survey last showed.
3. **Nothing else is showing on this load.** The welcome guide isn't up, the tour isn't running,
   and What's new isn't going to auto-open on this load. If What's new opens, the tip waits for a
   later load.
4. **Not the presenter window.** Tips mount with the other editor overlays (`EditorOverlays` in
   `frontend/src/App.tsx`), which never mount on `/sessions/:id/present`.
5. **There is at least one tip.**

The survey gets the mirror-image rule. Today it can show if 7 days have passed since it last
showed (`frontend/src/hooks/useSurveyTrigger.ts`). From now on it also needs at least 3 days
since the last tip. Everything else about the survey stays the same: it still waits for a
finished generation plus 30 seconds idle.

### The clock (how new and existing users start)

The clock starts when the browser has finished the welcome guide (closed it, or completed or
skipped the tour, which is what `hasCompletedTour` in `TourContext` records) and has no tip
record yet. The first tip can open 7 days after that.

- **New users:** the clock starts when they finish the welcome guide (`WhatsNewContext`
  already watches that change from not-done to done). Their first week has no tips.
- **Existing users:** their guide was finished long ago, so the clock starts on their first
  visit after the update. Their first tip comes about a week later, so it doesn't arrive in the
  same week as the What's new that announces this release.
- **E2E tests:** every test starts with fresh storage, so the clock starts during the test and
  no tip ever opens unless a test sets one up deliberately. The existing E2E suite needs no
  changes to stay tip-free. The builder must confirm this.

### When a tip counts as shown

The moment it opens, not when it's closed. The time is recorded straight away, so a refresh,
a second tab or a closed window doesn't bring it back. The survey already works this way.

### Which tip shows next

- Tips the browser hasn't shown yet come first, in the order they were added.
- Once every tip has been shown, the one shown longest ago comes next, so the tips cycle.
- A tip shipped in a new release hasn't been shown to anyone yet. Someone who has already seen
  every other tip gets it at their next weekly slot. Someone still working through unseen tips
  gets it after those, because unseen tips go strictly in the order they were added. (My call:
  the starter set reaches new users in its intended order. The cost is that a new tip reaches
  those users later.)
- Tips are only considered when the app loads. A tab left open for days without reloading sees
  no tip until the next load. That's accepted, and there's no timer or route-change trigger.
- Each tip has a stable id, and the record of what's been shown is kept by id. Deleting a tip
  just drops its entry. Reordering or adding tips doesn't change anyone's history.

### Browsing all tips

Added 2026-12-09 at the owner's request ("I want people to be able to see all tips if they
want"). The owner approved this description in chat.

- **Tips** in the sidebar footer, with the lightbulb icon, sits after App Tour and What's new.
  Like What's new, it shows once the welcome guide or tour is done. It opens the popup on the
  first tip.
- The popup, whether it opened on its own or from Tips, has **Previous** and **Next** buttons
  and a counter such as "3 of 7". They step through every tip in file order. There's no
  wrap-around: Previous is greyed out on the first tip and Next on the last. There are no arrow-key
  shortcuts, so the popup can't fight the slide viewer's keys.
- A tip someone pages to counts as seen (its id joins the history), so the weekly popup moves on
  to tips they haven't read. Only the weekly tip moves the weekly clock: opening Tips or paging
  never uses up the weekly slot, and never counts toward the survey gap.
- Tips never opens over the welcome guide, the tour or What's new. If the weekly tip's timer
  fires while someone is already browsing, the weekly tip neither replaces what they're reading
  nor gets recorded.
- If storage can't be written, browsing still works: the user asked for the tip, so it shows
  unrecorded.

## The popup

Approved in the mockup
(`.superpowers/brainstorm/28754-1796377338/content/tip-design.html` in this worktree,
gitignored; the layout was picked in `tip-layout.html`, option A):

- In the middle of the screen, with the app dimmed and blurred behind it, the same way as
  What's new (`frontend/src/components/WhatsNew/WhatsNewModal.tsx`). It's narrower than
  What's new.
- **Header:** a lightbulb icon on an amber tile, the words "Did you know?" and a ✕ button. The
  amber is there so it doesn't look like What's new's blue sparkle.
- **Body:** the tip's heading in bold on one line, then one sentence. An optional screenshot sits
  under the sentence, full width, with a thin border and rounded corners. A tip without a
  screenshot is just the text.
- **Footer:** Previous, the "N of M" counter and Next on the left (see "Browsing all tips"),
  and a "Got it" button on the right, which gets focus when the popup opens.
- **Closing:** "Got it", ✕, Esc and clicking outside all close it. Esc must be marked as handled
  (`preventDefault`) so `useEscapeToStop` doesn't also stop a running generation. What's new
  does the same.
- `role="dialog"`, `aria-modal="true"` and an accessible name.

## Tip content

### What a tip is

| Field | Rule |
|---|---|
| id | Stable, unique, kebab-case (e.g. `deck-prompts`). Never reused for a different tip. |
| title | The bold heading. Plain words, no trailing period (same rule as release-note titles). |
| body | One sentence, about 20 words at most, saying what the user can do. |
| image | Optional. A screenshot cropped to the area that matters, with the relevant control outlined. |
| order | The order it was added. New tips go last. |

The same writing rules as the What's new bullets apply: written for users, no internal terms,
no PR numbers.

Tips are validated the way release notes are (`frontend/src/whatsNew/releaseNotes.ts` and its
tests). If a tip file has a missing field, a duplicate id, a title ending in a period or an image
that doesn't exist, the test suite fails.

### Screenshots

- They come from the app running locally, captured with Playwright in the same way
  `frontend/tests/user-guide/shared.ts` takes the user-guide pictures. They're cropped to the
  relevant region, and the control in question gets the same red outline the user guide uses
  (`#FF3621`).
- Capturing is a script or spec you run when you need it. It is **not** part of the CI E2E run,
  so tip images are never rewritten as a side effect. (The user-guide specs do rewrite
  `docs/user-guide/images` on every run, which makes noisy diffs.)
- Tip images must not bloat the main bundle. Load an image only when its tip is shown.
- The user-guide images in `docs/user-guide/images` are several versions old. Don't reuse them.
  Capture fresh ones.

### Adding tips: the `release-tellr` skill

The skill (`.claude/skills/release-tellr/SKILL.md`) gains tips alongside the What's new
wording:

- **Step 3 (drafting):** looking at the same merged PRs, suggest a tip for any feature people are
  likely to miss. Most releases get none. The owner can also ask for a tip about any feature,
  old or new, during the approval step.
- **Step 4 (approval):** show each proposed tip's exact heading and sentence next to the popup
  wording, plus the path to its screenshot so the owner can open it. Steps 1–4 write nothing
  into the repo, so any screenshot captured for approval goes in a scratch folder outside the
  repo, and the skill gives its absolute path.
- **Step 5 (bump PR):** write the approved tip files and images into the bump PR, next to the
  notes file.
- Tips are optional. The publish guard (`publish.yml` refuses a tag without a notes file) does
  **not** gain a tip requirement.
- The skill change lands in this build's PR, written against `main`. A separate edit is pending:
  the owner wants the Step 4 popup draft shown as a single exact-text table with source and
  change columns. That edit sits uncommitted in another worktree (branch
  `docs/release-skill-content-table`, which has no commits yet), and this build must not touch
  it. Whichever lands second adapts to the other. If the table edit is on `main` by the time
  this build reaches the skill, show tips in the same table style.
- Fixing or retiring a tip outside a release is an ordinary PR. The README in the tips folder
  should say so, and should also say that new tips normally arrive through the release skill.

## Starter tips

The owner asked for more than three at launch. The first three are the owner's. The rest are
my proposal, and the owner approves the wording when they approve this document.

- The builder checks every claim against the current app before capturing. A tip whose claim
  turns out wrong is reworded to match the app, or dropped if it can't be. Either way it's
  listed in the PR body. Tips 1–3 must ship. The build never stops to wait for the owner.
- The owner reviews the screenshots in the PR, not during the build. The PR body lists each
  tip's text with its image, so the review happens in one place.
- Mode: the Tools row, Deck Prompt selector, Save as Profile, Images and Save Points are there on
  both Agent and Legacy decks (in the config bar, only Genie One is Agent-only). So no tip needs
  mode gating. Talk tracks exist only on Agent decks, and tip 7 is fine as written because new
  decks are Agent decks.

| # | id | Heading | Sentence | Screenshot |
|---|---|---|---|---|
| 1 | `external-tools` | You can connect your own tools | Add a Genie Agent, Agent Bricks, a vector index, an MCP server or a model endpoint from the Tools row in the agent config. | Yes: the Tools row with its add menu open, outlined |
| 2 | `paste-image` | You can paste an image into the chat | Copy any picture, press ⌘V or Ctrl+V in the chat box, and ask Tellr to put it on a slide. | No |
| 3 | `deck-prompts` | You can give every deck the same structure | Save an outline as a Deck Prompt, then pick it in the agent config for any new deck. | Yes: Deck Prompts in the sidebar and the Deck Prompt selector |
| 4 | `agent-profiles` | You can save your setup | Save as Profile keeps your tools, style and deck prompt, so a new deck can start the same way. | Yes: the Save as Profile button |
| 5 | `image-library` | You can keep your logos in one place | Upload images to the Images library once, and Tellr can use them in any deck. | Yes: Images in the sidebar |
| 6 | `save-points` | You can go back to an earlier version | Open Save Points above the deck to preview an earlier version and restore it. | Yes: the Save Points menu open |
| 7 | `presenter-view` | You can see your talk track while presenting | Press P while presenting to open a private window with your talk track and the next slide. | No |

## Constraints

- Frontend only. No backend, database or API change.
- Browser storage only, like `TourContext`, `WhatsNewContext` and `useSurveyTrigger`.
- Mount with the other editor overlays so the presenter window stays clean.
- Don't change the What's new or welcome guide behaviour. Change the survey only by adding the
  3-day gap after a tip.
- Run Node 26 vitest with `--no-experimental-webstorage` (a known local quirk, see the What's new
  build).

## Left to the builder

- Where the tip files and images live, the file format, and the storage key names.
- How the tip popup learns that What's new is about to auto-open on this load. For example, both
  could read one shared "is anything else opening" decision, or the tip logic could live
  alongside `WhatsNewProvider`.
- How the image loads lazily, and the image format and size.
- How the capture script is run, and how it's kept out of the CI E2E run.
- How much E2E coverage the popup itself gets. At minimum: seed storage so a tip is due, check
  it opens, closes, records the time and doesn't reopen on reload, and check that What's new
  takes priority on the same load.
- Exact spacing, sizes and icon (lucide's `Lightbulb` is the obvious choice).

## Calls I made (not discussed with the owner)

- The tip is considered once per app load, a "visit" means a page load, and it opens after the
  same delay What's new uses.
- The 3-day gap from the survey works in both directions.
- The clock starts when the welcome guide is finished, or on the first load after the update
  for people who finished it long ago. Either way, the first tip comes a week later.
- Unseen tips go strictly in the order they were added. A new tip reaches someone still working
  through the starter set only once they've seen those.
- Tips only appear on app load. A tab kept open for days gets no tip until it's reloaded.
- Amber lightbulb icon. No "Take me there" button.
- Tips are not tied to Agent or Legacy mode.
- Screenshots are cropped and outlined in red, the capture script stays out of CI, and the owner
  reviews the screenshots in the PR.
- The release-skill change ships in this PR, written against `main`. The pending table-style
  edit is left alone.
- Starter tips 4–7, and the wording of all seven.
