# Plan review (round 2): 2026-12-09-htmlit-robert-feedback.md

Reviewed: `/Users/morgan.williams/Vibe/repo-wt/htmlit-export/docs/superpowers/plans/2026-12-09-htmlit-robert-feedback.md`
Against: `/Users/morgan.williams/Vibe/tellr_conversation/plans/2026-12-09-robert-htmlit-feedback.md` and the plan's own Requirements section.
Code checked read-only at `/Users/morgan.williams/Vibe/repo-wt/htmlit-export` (branch feat/htmlit-tellr-export). Nothing was run.

## Verdict: PASS

| Dimension | Score |
|---|---|
| Testability | 4 |
| Dependency integrity | 4 |
| Spec coverage | 5 |
| Correctness and assumptions | 4 |
| Executable-as-written | 4 |

All three round-1 blockers are fixed, and I checked each fix against the code. Every round-1 improvement is addressed. One nit (N3) was declined with a stated reason. What remains are five improvements and four nits. None of them stops a task: each either heals inside the task's own red-green cycle, or the plan's catch-all rule covers it.

## Round-1 findings, verified

| Round 1 | Status | Evidence |
|---|---|---|
| B1 FILES tests unlisted | Fixed | Both tests are in the Expected-edits table (plan lines 179-180), and the catch-all now covers Requirements (line 188). I also checked the tests that loop over `FILES` (`test_htmlit_routes.py` 304, 370, 393, 416, 443; `test_htmlit_deck.py` 365). They pick up the single file and still pass, because it is served with marker `"page"` and starts with `<!doctype html`. |
| B2 useToast in the frame | Fixed | Global Constraints lines 103-104 and the Task 8 note (656-657) add the `onNotice` prop. `showToast(message, type?)` in `ToastContext.tsx` line 25 accepts `'error' \| 'success'`. A Task 8 test proves the frame renders with no provider. |
| B3 anchor without `(` | Fixed | The `OLD` is `  window.HTMLIT_DECK={getState:function(){return clone(publicState());},`, which occurs once in `DEMO_DECK.html` (line 2635) with the leading two spaces. Line 74 makes "every OLD contains a `(`" a rule. The other new anchors each hold a `(` and each occurs once: line 11, line 1967 (exact text checked), line 1802, and lines 2639-2641. |
| I1 Task 11 on Task 8 | Fixed | Line 156. |
| I2 stale look/title | Fixed | `refreshHtmlitBlock` (line 557), wired to the Story view's `onSaved` and to Task 11's `onBlockChanged`. Both AppLayout-level tests mock only the network. |
| I3 brand in cache | Fixed | Lines 848-853 apply the brand after `_built`. `src.core.database.get_db_session` exists (`database.py` line 391), and `htmlit_design_system_id(db=None)` uses the same pattern (`htmlit_deck.py` lines 495-515). `DesignSystem.version` goes up on every PUT (`settings/design_systems.py` line 756), so the LRU key `(id, version, updated_at)` stays fresh after a token edit. |
| I4 mapping and font ambiguity | Fixed | The algorithm is per token, first row wins (871-876). I checked the test's expected values by hand: `text-primary` lands in R6, `border-subtle` in R2, `text-secondary` in R3, `page-background` in R4. Font choice by token beats the alphabetical sort. Assets are matched by `filename` (`DesignSystemAsset.filename` exists, model line 264). |
| I5 round trip | Fixed | `test_a_typed_edit_finds_its_element_after_a_reload` (726-731). `collapse` runs on both sides (670-674). `.pnum` is excluded. |
| I6 skip-green | Fixed | Every browser step carries `SHARED_BROWSER_CDP` and `-rs`, with "0 skipped" as the pass rule (but see I-C below). |
| I7 thumbnails in a browser | Fixed | `test_htmlit_topic_previews_browser.py` (464-470). |
| I8 src pins | Fixed | Line 183 is complete. I grepped every `?v=` in the frontend tests. `AppLayout.htmlit.test.tsx` 408 and `AppLayout.htmlitPresentBack.test.tsx` 276 are not affected, because `KIT_LINK` carries its own query and replaces the base's. `HtmlitDeckFrame.test.tsx` 100 uses `toContain`, which still passes. |
| I9 parallel line | Fixed | Now conservative (see N2). |
| I10 pre-pass exemption | Fixed | Lines 138-139. Task 4 was added too. |
| I11 wiring | Fixed | `readOnly={isReadOnly \|\| isGenerating}` and `onSaved` go to `refreshHtmlitBlock`. |
| I12 spec gaps | Fixed | The PR-body bullet has the hyperlinks disclosure. The tip explains html-it: 23 words, one sentence, no `. ` inside, which passes `tips.test.ts` line 143. The Robert confirmation and the reply message are under "Outside the plan". |
| N1, N2, N4 | Fixed | `#next-btn`, "contains `embed=1`", `HostCommand`, shared files. |
| N3 | Declined, with a reason | Acceptable. |

The html-it checkout `/Users/morgan.williams/.claude/plugins/marketplaces/html-it` is at `32c31cfc` today (`.git/refs/heads/main`), as the plan says.

## Findings (most severe first)

### I-A. improvement: three more toolbar tests break in Task 2 and are not listed
- Where: Expected-edits row for Task 2 (plan line 182).
- Defect: three tests in `frontend/src/components/HtmlitDeck/HtmlitDeckFrame.toolbar.test.tsx` call `button('Builds on')` and are not named. They are "ignores a host-state from another window" (line 155, assert at 164), "ignores fields that are not booleans" (167, assert at 172) and "starts over on a new version" (175, assert at 180).
- Failure scenario: Task 2 removes the button, and `getByRole` throws in all three. The catch-all (line 188) allows the edit under point 7, so the task does not stop. But the PR-body list and the reviewer's sabotage targets are built from the table, so three edited tests would go unreviewed.
- Fix: name the three in the row. Each keeps its Theme and Notes checks and drops only the Builds assertion. Optionally, "not booleans" can also assert that `present: 1` posts no builds command.

### I-B. improvement: where the single file is built, and how `render` reaches it, is ambiguous
- Where: Task 1 Produces (line 223, "`render(story, SINGLE_FILE_NAME)` returns it, cached with the other files by story") and the Design bullet `single_file_html(story)`: start from `render(story, "deck.html")` (line 241).
- Defect 1: `render` refuses any name outside `("deck.html", "runbook.html")` (`htmlit_deck.py` line 210). Adding the name to `FILES` alone does not reach it.
- Defect 2: "cached with the other files" invites putting the single file inside `_build_all`. But `single_file_html` calls `render(story, "deck.html")`, which goes back to `_built`. The key is not stored until `_build_all` returns (lines 185-197), so the call recurses until `RecursionError`. That error is not a `ValueError`, so the route answers 500.
- Defect 3: the Task 1 test "feed a doctored deck through a monkeypatched `render`" only works if `single_file_html` calls the module-level `render`. A version built inside `_build_all` from a local string would not see the monkeypatch.
- Fix: state that `render` dispatches `SINGLE_FILE_NAME` to `single_file_html(story)` outside `_build_all`. Its inputs, the deck and the presenter, are already cached or static. Replace "cached with the other files" with "built from the cached deck on each call".

### I-C. improvement: "0 skipped" conflicts with a legitimate skip in `test_htmlit_browser.py`
- Where: Global Constraints lines 99-102. The Step 4 commands of Tasks 1, 2 and 4 include `tests/unit/test_htmlit_browser.py`.
- Defect: `test_the_deck_csp_lets_the_export_libraries_and_fonts_load` skips when `cdn.jsdelivr.net`, `fonts.googleapis.com` or `fonts.gstatic.com` cannot be reached on port 443 (lines 116-123, 279-280). That skip has nothing to do with whether the browser was reached.
- Failure scenario: a supervisor runs where the proxy blocks a raw socket to one CDN host. The browser is up and every other test is green. One skip reads as a failed step under the rule, and the supervisor loops or parks a green task.
- Fix: say "0 skipped, except the named CDN-reachability skip in `test_htmlit_browser.py`". Or apply the 0-skipped rule to the task's own new browser file and to module-level skips only.

### I-D. improvement: Task 5 merges before it checks, so a refused edit can surface as the wrong error
- Where: Task 5 `save_story_edit` (lines 505-510): "merge `keep_person_edits(...)`; `check_story` errors → `ValueError` carrying the errors".
- Defect: `keep_lines`, which `keep_person_edits` calls first, renders the merged story whenever the stored story has lines (`htmlit_deck.py` line 771). A schema-invalid edit then fails inside the kit's builder with the generic "the story is missing or misshapes a field" `ValueError` (line 182), before `check_story` produces its list.
- Failure scenario: the Task 5 test "400 with the refusal list" uses a stored story that has lines and an edit with a bad field. The route returns the builder's single string, not `check_story`'s errors (at most 8). The test is red until the implementer reorders.
- Fix: run `check_story(edit)` first, refusing with its errors. Then merge with `keep_person_edits`. Then check again (cheap, since the build is cached).

### I-E. improvement: `refreshHtmlitBlock` failure handling is unspecified
- Where: Task 6 Produces (lines 557-560).
- Defect: the only stated model is the effect at `AppLayout.tsx` lines 243-250, which calls `setHtmlit(null)` on a failed read.
- Failure scenario: a Story or Look save succeeds, then `api.getSlides` fails once. A copied catch sets `htmlit` to null, and the html-it frame is replaced by `SlideViewer` with an empty deck until the next turn.
- Fix: on a failed refresh, keep the current block and apply only the version the save returned (as `handleHtmlitLineVersion` does), plus a test for it.

### N1. nit: the frame's source-sync pins should be named
- `tests/unit/test_htmlit_host_toolbar_browser.py` lines 297-299 require these strings in `HtmlitDeckFrame.tsx`, verbatim:
  - `onLoad={() => send({ cmd: 'state' })}`
  - `data.type === 'htmlit:present'`
  - `postMessage({ type: 'htmlit:host-cmd', ...message }, '*')`
- Tasks 2, 3, 4, 8, 9 and 11 all edit the frame, and Task 3 retypes `send`. Say "keep these three strings verbatim" once in Global Constraints, so a refactor does not turn a browser file red for a non-behavioural reason.

### N2. nit: the parallel note understates
- Line 169 says the only file-disjoint pairs are 2 with 1 and 2 with 5. Task 2 also shares no file with Tasks 7 and 10, and Task 6 shares none with Task 7. Chained mode does not use this line, and an understated list is safe.

### N3. nit: frontend Step 4 commands drop the env prefix
- Several `cd frontend && npx vitest run ...` Step 4 commands omit `DATABRICKS_CONFIG_FILE=/dev/null BROWSER=true`. Their Step 2 commands carry it. The global rule (line 59) still binds, and Vitest under jsdom builds no Databricks client, so the risk is low. Add the prefix for consistency.

### N4. nit: Task 10's mapping test bullet mixes two token sets
- Line 913 asserts `--accent-ink:#0055AA` "by fallback". Line 914 says `primary-dark #003366` sets `--accent-ink`. Both cannot hold in one token set. Say `primary-dark` is a separate case.

## Spec requirements with no task

None. Spec rows 1 to 8 and Requirements 1 to 7 each map to a task. The two non-code items, confirming with Robert (row 2) and the reply message ("Proposed order" item 3), are listed under "Outside the plan".

## What to check on the next round

1. The Task 2 Expected-edits row names the three extra toolbar tests (I-A).
2. Task 1 says `render` sends `SINGLE_FILE_NAME` to `single_file_html` outside `_build_all` (I-B).
3. The 0-skipped rule allows the CDN-reachability skip (I-C).
4. Task 5 runs `check_story` on the edit before `keep_person_edits` (I-D).
5. `refreshHtmlitBlock` keeps the block on a failed read (I-E).
