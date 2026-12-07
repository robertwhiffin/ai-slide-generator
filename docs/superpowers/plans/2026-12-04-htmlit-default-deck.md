# html-it decks as Tellr's default deck: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: load `executing-plans-tellr`
> (`.claude/skills/executing-plans-tellr/`) with `superpowers:subagent-driven-development`, and run
> this plan task by task. Steps use checkbox (`- [ ]`) syntax for tracking.

Execution: chained

**Publish:** run with `{{PUBLISH}}=no`. The final agent writes the handover and the PR body draft into
the ledger and the worktree, and neither pushes nor opens the PR. Morgan Williams's coordinating Claude
Code session pushes the branch and opens the PR itself. No stage sends a Slack message. **No stage opens
a browser tab, window, or viewer:** the browser tests in Task 16 attach to the shared headless browser
on port 9555 and open only their own disposable contexts.

**Ruling on Task 16 (browser tests).** The pre-pass brief marks browser tasks "outside the chain"
(`.claude/skills/executing-plans-tellr/pre-pass-brief.md:63`-`:64`). This plan overrides that for Task 16:
it runs **inside** the chain, because its tests skip themselves unless `SHARED_BROWSER_CDP` or `CI` is set,
so writing and committing them needs no browser. Task 18 then runs them against the shared browser on port
9555. No test in this plan ever launches a local browser.

**Ruling on fail-closed readers.** `htmlit_deck.session_kind` raises `HtmlitKindUnavailableError` on a lookup
error. Only `GET /api/sessions/{id}/slides` (and through it the dropdown) uses the quiet fallback,
`session_kind_quietly`. Every other new reader (the refused routes, the `/htmlit/{file}` route,
the `POST /versions/create` route, `duplicate_session`, and the MCP reply) lets the error propagate, and the
app answers 503 with `Tellr couldn't check this deck right now. Try again in a minute.` A chat or MCP turn
fails as any failed turn does. The save-point minting and `deck_changed` read the turn's own state, so they
do no lookup. `SessionManager.create_version` does no kind lookup either: it takes the story only from the
`deck_dict` it is given, so a failed lookup never costs a turn its save point.

**Goal:** New Tellr decks become html-it decks (one whole HTML deck with builds, html-it 0.5.3's
presenter, and a talk-track runbook, built by html-it's own builder from one JSON story), while
existing decks, Legacy decks, and every other design system keep Tellr's slide builder.

**Architecture:** A built-in design system (`created_by = "system:htmlit"`) is seeded as the org default.
`htmlit_deck.session_kind` fixes a deck's kind from stored facts. On an html-it deck the architect runs in
an html-it mode that sees the story as a `DeckSpec` and returns early, and the router sends build and
edit turns to a new `story_writer` node instead of the foreman. The story writer writes or revises the
story through a new code-owned runtime entry point, checks it, saves it in one fenced transaction, and
Tellr serves the three built files sandboxed from one folder route.

**Tech Stack:** Python 3.11, FastAPI, SQLAlchemy, LangGraph, jsonschema, pytest (`uv run`); React,
TypeScript, Vitest, Vite; Playwright attached over the Chrome DevTools Protocol (CDP) for browser tests.

**Spec:** `docs/superpowers/specs/2026-12-04-htmlit-default-deck-design.md` (commit `7fdc0604`, which is also its last technical change). Read it in
full before any task. Its line anchors were checked by three review rounds on `origin/main` `f642f592`;
the corrections pre-pass re-checks them against this branch.

**Prototype to port from:** `/Users/morgan.williams/Vibe/repo-wt/htmlit-faithful` (branch
`proto/htmlit-faithful`, never pushed). Copy its code as the starting point where a task says so, then
change it as the task says. Never merge or rebase it in.

## Global Constraints

- Python env: a per-worktree uv `.venv`. Run `uv sync --extra dev` once in
  `/Users/morgan.williams/Vibe/repo-wt/htmlit-default`, then run every command through `uv run`. Never
  `pip install`. A new dependency goes in `pyproject.toml` and `uv lock`, and also in
  `packages/databricks-tellr-app/pyproject.toml` (the file the Apps build resolves). `jsonschema` must be
  in both; check before adding.
- Baseline before Task 1: `uv run --no-sync pytest tests/unit -n auto -q -p no:cacheprovider 2>&1 | tail -5`
  and `cd frontend && npm ci && npm run test:unit && npm run typecheck`. Record every failing test and
  its *cause* in the ledger. A task may not add a failure; a baseline failure is not a task's to fix.
- The vendored kit is html-it **0.5.3**, commit **`32c31cf`**, from
  `/Users/morgan.williams/.claude/plugins/marketplaces/html-it` only. Never from the field copy
  (`fe-html-it@fe-vibe`, 0.4.1) or from `/Users/morgan.williams/Vibe/code/html-it`. Never edit a vendored
  file by hand.
- The built-in row is identified by `created_by = "system:htmlit"` and nothing else. Its manifest is
  exactly `{"name": <name>, "x-tellr-deck-kind": "htmlit"}`.
- The three served files are exactly `deck.html`, `deck_presenter.html`, `runbook.html`.
- The deck Content Security Policy (CSP), verbatim:
  `sandbox allow-scripts allow-popups allow-popups-to-escape-sandbox allow-modals allow-downloads; default-src 'none'; script-src 'unsafe-inline' https://cdn.jsdelivr.net; style-src 'unsafe-inline' https://fonts.googleapis.com; font-src data: https://fonts.gstatic.com; img-src data: blob:; connect-src https://cdn.jsdelivr.net https://fonts.googleapis.com https://fonts.gstatic.com; frame-src 'self'; form-action 'none'; base-uri 'none'; object-src 'none'`.
  The presenter and runbook policy is the same plus `; frame-ancestors 'self'`.
- User-facing strings, verbatim (tests pin them):
  - 409 for edits: `This is an html-it deck. Change it through the chat.`
  - 409 for exports: `This is an html-it deck. Export it from the deck's Print menu.`
  - 409 for the built-in row's PUT: `The html-it design system is built in`
  - 503 when a deck's kind cannot be read: `Tellr couldn't check this deck right now. Try again in a minute.`
  - Reply: `Wrote the story and built the html-it deck: N topics.` / `Revised the story and rebuilt the html-it deck: N topics.`
  - Pasted story: `Building the deck from the story you gave.`
  - Failure prefix: `html-it's builder reported:` (up to 8 errors, each cut to 300 characters)
  - Kit fallback page: `This deck was made with an earlier html-it. Send any message in the chat to rebuild it.`
  - Phase labels: `Writing the story…`, `Building the deck…` (with the `…` every other phase label carries,
    `frontend/src/utils/turnProgress.ts:11`-`:16`)
  - Stop dialog: `Your deck is being written. If you stop now, the deck goes back to how it was before you sent this message.`
  - Tooltips: `html-it decks run on Agent mode.` and `Start a new deck to switch between html-it and Tellr slides.`
  - Settings panel line: `Built in. html-it builds these decks with its own Databricks look.`
  - Save point descriptions: `html-it deck: wrote the story` / `html-it deck: revised the story`
  - Export menu lines: `Export this deck from its Print menu: PowerPoint or PDF.` and `For Google Slides, download the PowerPoint file, then open it in Google Slides.`
  - Presenter page note: `This deck presents from its own Present button.` with a link `Back to the deck`
- "Legacy" (`deck_mode = 'legacy'`) is Tellr's own name for that Deck Mode, beside Agent. This plan uses it
  as Tellr does.
- No html-it turn writes `session_slides`. No architect prompt change.
- The story writer is not a Graph Release role. Do not touch `GRAPH_V1_AGENT_KEYS`,
  `_EXPECTED_AGENT_KEYS`, or the frozen manifest.
- Commits: `git -c commit.gpgSign=false commit` if signing fails; every message ends with the line
  `Co-authored-by: Isaac <no-reply@databricks.com>`.

## Review Focus

These five inputs are implied by the spec but no spec test names them. Each has a pinning test in its
owning task.

1. **Story text carrying markup** (`<script>`, `"`, `&`, `</section>` in a headline or script). It
   must reach the deck escaped, and must not split a topic. Pinned by
   `test_story_markup_is_escaped_and_never_splits_a_topic` in Task 1.
2. **A minimal story** (only the schema's required fields: no `key_numbers`, no `deck` block), as a
   pasted story often is. `architect_view` must still validate, with no figures and the title as the
   argument. Pinned by `test_architect_view_of_a_minimal_story` in Task 5.
3. **A contributor's turn on an html-it deck.** The kind, the story read, and the save all resolve to
   the deck owner, and the save is attributed to the contributor. Pinned by
   `test_contributor_session_reads_the_owner_kind` (Task 3) and
   `test_contributor_save_lands_on_the_owner_and_is_attributed` (Task 7).
4. **A file request with no story, or an unknown file name.** `GET /htmlit/deck.html` on a session
   with no story is a 404 under the html-it headers, and `/htmlit/../x` is a 404, never a 500. Pinned by
   `test_htmlit_route_404s_without_a_story_or_for_an_unknown_file` in Task 11.
5. **A model answer that is not a story object** (no `story` key, or `story` as a string, so the
   runtime's structured output fails to parse or validate). It must count as a failed check and get the
   one retry, then fail the turn with html-it's message, never a generic error. Pinned by
   `test_an_answer_without_a_story_object_gets_the_retry` in Task 8.

## File map

| File | Responsibility | Task |
|---|---|---|
| `src/vendor/html_it/**`, `scripts/sync_html_it_kit.sh` | The vendored kit and its sync | 1 |
| `src/database/models/htmlit_deck.py` | `HtmlitDeck` (`session_htmlit_decks`) | 1 |
| `src/services/htmlit_deck.py` | Kit loading, build cache, checks, topics, storage, kind, prompt | 1, 3, 5, 7, 8 |
| `src/core/database.py` | `_migrate_session_htmlit_decks`, `_migrate_generation_snapshot_htmlit`, `_seed_htmlit_design_system` | 1, 2, 7 |
| `src/api/routes/settings/design_systems.py`, `src/core/settings_db.py` | Built-in row guards, `deck_kind` | 2 |
| `src/api/services/session_manager.py`, `src/api/routes/chat.py`, `src/api/routes/agent_config.py`, `src/api/routes/profiles.py` | `strip_for_legacy` writers; save points; duplicate | 3, 10 |
| `src/api/main.py` | The 503 handler for `HtmlitKindUnavailableError` | 3 |
| `src/services/graph/state.py`, `builder.py`, `routers.py`, `progress.py` | Turn keys, edges, phases | 4, 8 |
| `src/services/graph/nodes.py` | Architect html-it mode; analyst synthesis | 4, 5 |
| `src/services/agent_runtime.py`, `agent_runtime_identity.py` | `run_code_owned_prompt`, `prompt_owner` | 6 |
| `src/services/generation_rollback.py`, `src/database/models/generation_snapshot.py` | Snapshot and restore of the story | 7 |
| `src/services/graph/story_writer.py` (new) | The `story_writer` node | 8 |
| `src/api/services/chat_service.py`, `src/api/services/job_queue.py` | Failure path, save point minting | 9, 10 |
| `src/api/routes/sessions.py`, `src/api/middleware/security_headers.py` | File route, `htmlit` block, headers | 11 |
| `src/api/routes/slides.py`, `verification.py`, `export.py`, `google_slides.py`, `src/api/routes/_htmlit_guard.py` (new) | Refused routes | 12 |
| `src/api/mcp_server.py`, `src/services/mcp_deck_preview.py` | MCP reply and preview | 13 |
| `frontend/src/components/HtmlitDeck/*`, `Layout/AppLayout.tsx`, `Layout/page-header.tsx`, `Presenter/PresenterPage.tsx`, `services/api.ts` | Frame, Present bridge, hidden tools, Export lines | 14 |
| `frontend/src/components/AgentConfigBar/AgentConfigBar.tsx`, `contexts/AgentConfigContext.tsx`, `types/turnProgress.ts`, `ChatPanel/stopGenerationCopy.ts`, `config/DesignSystemDetailPanel.tsx` | Dropdown, Legacy re-read, phases, stop copy, panel line | 15 |
| `tests/unit/test_htmlit_browser.py` (new) | Browser checks on the shared browser | 16 |
| `evals/story_writer/*` (new), `evals/run_eval.py` | Story-writer eval | 17 |

## Model tiers

| Task | Models | Why |
|---|---|---|
| 1 Kit, storage model, checks, cache | `test=opus impl=sonnet` | Real code, but the plan gives its shape |
| 2 Seed and admin guards | `test=opus impl=opus` | Runs at every startup; a quiet mistake replaces defaults or aborts boot |
| 3 `session_kind` and `strip_for_legacy` | `test=opus impl=opus` | Fail-closed rules across four writers |
| 4 Turn state keys | `test=opus impl=sonnet` | Closed-map registration, plan gives the code |
| 5 Architect html-it mode | `test=opus impl=opus` | Surgery in a 6,000-line node; skipped steps must be skipped by construction |
| 6 Code-owned runtime entry point | `test=opus impl=opus` | Must resolve exactly as `run` does |
| 7 Save transaction, snapshot, rollback | `test=opus impl=opus` | Stop and restore correctness |
| 8 Story writer node, router, phases | `test=opus impl=opus` | The new node; retries and replies |
| 9 Failure path | `test=opus impl=sonnet` | Narrow branches, plan gives the code |
| 10 Save points, duplicate, `deck_changed` | `test=opus impl=sonnet` | Additive fields in known functions |
| 11 File route and headers | `test=opus impl=opus` | Security boundary |
| 12 Refused routes | `test=opus impl=sonnet` | Mechanical, but each route finds its session differently |
| 13 MCP reply and preview | `test=opus impl=sonnet` | Additive |
| 14 Frontend frame and Present | `test=opus impl=sonnet` | `postMessage` checks |
| 15 Frontend selectors, phases, copy | `test=opus impl=sonnet` | Additive UI rules |
| 16 Browser tests | `test=opus impl=sonnet` | Test-only task: the test author writes them, the implementer fixes only what they expose |
| 17 Story-writer eval | `test=opus impl=sonnet` | Deterministic scorers |
| 18 Full verification and PR body | `test=n/a impl=opus` | Run by the final agent |

## Order and parallelism

Tasks run in number order. A task may start only when every task on its `Depends on` line is committed.
The chained build runs one supervisor at a time, so the parallel groups below are what a single-session
run may overlap; they never share a file.

| Task | Depends on | May run beside |
|---|---|---|
| 1 | none | none |
| 2 | 1 | 6 |
| 3 | 1, 2 | 6 |
| 4 | 3 | 6 |
| 5 | 1, 3, 4 | 6, 7 |
| 6 | none (independent of the html-it code) | 2, 3, 4, 5 |
| 7 | 1, 3 | 5 |
| 8 | 1, 4, 5, 6, 7 | none |
| 9 | 8 | 11, 12 |
| 10 | 7, 8 | 11, 12 |
| 11 | 1, 3 | 9, 10, 12 |
| 12 | 3 | 9, 10, 11 |
| 13 | 3, 11 | 14, 15 |
| 14 | 11 | 13, 15, 17 |
| 15 | 2, 8, 11 | 13, 14, 17 |
| 16 | 11, 14 | 17 |
| 17 | 8 | 14, 15, 16 |
| 18 | 1 to 17 | none |

---

### Task 1: Vendor html-it 0.5.3, the story table, and the build core

**Models:** `test=opus impl=sonnet`

**Depends on:** none.

**Files:**
- Create: `scripts/sync_html_it_kit.sh` (copy from the prototype), `src/vendor/html_it/` (by running the
  script), `src/database/models/htmlit_deck.py`, `src/services/htmlit_deck.py`,
  `tests/unit/test_htmlit_deck.py`, `tests/unit/fixtures/htmlit_stories/` (four JSON fixtures)
- Modify: `src/database/models/__init__.py` (export `HtmlitDeck`), `src/core/database.py` (add
  `_migrate_session_htmlit_decks(conn, schema)`, called from `_run_migrations` right after
  `_migrate_generation_snapshots(conn, schema)`, `:671`), `pyproject.toml` and
  `packages/databricks-tellr-app/pyproject.toml` (`jsonschema`, absent from both today), `uv.lock`

**Interfaces:**
- Consumes: nothing from earlier tasks.
- Produces (all in `src.services.htmlit_deck`):
  - constants `KIT: pathlib.Path`, `CREATED_BY = "system:htmlit"`, `DECK_KIND = "htmlit"`,
    `DECK_KIND_KEY = "x-tellr-deck-kind"`, `FILES = ("deck.html", "deck_presenter.html", "runbook.html")`,
    `PRESENTER_NAME = "deck_presenter.html"`, `STORY_KEY = "htmlit_story"`, `MAX_FAIL_ERRORS = 8`,
    `MAX_ERROR_CHARS = 300`
  - `class HtmlitStoryNotBuiltError(Exception)` with `.errors: list[str]`; `str(e)` is
    `"html-it's builder reported: " + "; ".join(errors[:8], each cut to 300 chars)`
  - `kit() -> dict[str, module]` (keys `deck`, `runbook`, `lint`), `kit_version() -> str`
  - `render(story: dict, which: str) -> str` (cached; raises `ValueError` on a story the builder rejects
    or an unknown `which`)
  - `@dataclass(frozen=True) class Topic: id: str; label: str; whole_say: str | None; settled_say: str | None`
  - `topics(story: dict) -> list[Topic]` (from the cached deck), `topic_count(story: dict) -> int`
  - `@dataclass(frozen=True) class StoryCheck: errors: list[str]; gaps: list[str]` with property `ok`
    (`not errors`)
  - `check_story(story: Any) -> StoryCheck` (schema, URL schemes, both builds → `errors`; whole-slide
    gaps and stray `deck.whole_say` keys → `gaps`)
  - `story_in_message(message: str) -> dict | None`
  - `clear_build_cache() -> None` (tests only)
- `src.database.models.HtmlitDeck`: table `session_htmlit_decks`, columns `id`, `session_id`
  (FK `user_sessions.id`, unique, `ondelete="CASCADE"`), `story_json` (Text), `version` (Integer, not
  null), `created_at`, `updated_at`. No `kit_version`.

- [ ] **Step 1: Vendor the kit**

```bash
cd /Users/morgan.williams/Vibe/repo-wt/htmlit-default
cp /Users/morgan.williams/Vibe/repo-wt/htmlit-faithful/scripts/sync_html_it_kit.sh scripts/
git -C /Users/morgan.williams/.claude/plugins/marketplaces/html-it rev-parse --short HEAD   # expect 32c31cf
bash scripts/sync_html_it_kit.sh /Users/morgan.williams/.claude/plugins/marketplaces/html-it
grep -n "| Version |\|| Commit |" src/vendor/html_it/PROVENANCE.md     # expect 0.5.3 and 32c31cf
ls src/vendor/html_it src/vendor/html_it/examples/*
```

If the script does not record the commit, add one line to it that writes
`| Commit | $(git -C "$SRC" rev-parse --short HEAD) |` into the PROVENANCE table, and run it again. This is
the script, not a vendored file, so editing it is allowed.

- [ ] **Step 2: Write the fixtures**

Create `tests/unit/fixtures/htmlit_stories/` with four stories, each written by a script from the
vendored examples so they stay valid:

```bash
uv run python - <<'EOF'
import json, pathlib, copy
kit = pathlib.Path("src/vendor/html_it/examples")
out = pathlib.Path("tests/unit/fixtures/htmlit_stories"); out.mkdir(parents=True, exist_ok=True)
demo = json.loads((kit / "demo-package/demo_story.json").read_text())
pov = json.loads((kit / "pov-package/pov_story.json").read_text())
(out / "demo_example.json").write_text(json.dumps(demo, indent=1))
(out / "pov_example.json").write_text(json.dumps(pov, indent=1))
proto = json.loads(pathlib.Path("/Users/morgan.williams/Vibe/repo-wt/htmlit-faithful/src/vendor/html_it/examples/demo-package/demo_story.json").read_text())
(out / "prototype_tested.json").write_text(json.dumps(proto, indent=1))
no_ws = copy.deepcopy(pov); no_ws.get("deck", {}).pop("whole_say", None)
(out / "no_whole_say.json").write_text(json.dumps(no_ws, indent=1))
EOF
```

- [ ] **Step 3: Write the failing tests**

`tests/unit/test_htmlit_deck.py`. Start from the prototype's file
(`/Users/morgan.williams/Vibe/repo-wt/htmlit-faithful/tests/unit/test_htmlit_deck.py`): keep its kit,
build, story-in-message and POV tests; drop its policy and `session_is_htmlit` tests (Tasks 3 and 11 own
those); change `check_story(...) == []` to `check_story(...).ok`. Then add:

```python
import copy, json, pathlib, re
import pytest
from src.services import htmlit_deck

FIX = pathlib.Path(__file__).parent / "fixtures" / "htmlit_stories"

def _load(name):
    return json.loads((FIX / name).read_text(encoding="utf-8"))

@pytest.fixture(autouse=True)
def _fresh_cache():
    htmlit_deck.clear_build_cache()
    yield
    htmlit_deck.clear_build_cache()

def test_provenance_records_053_and_its_commit():
    text = (htmlit_deck.KIT / "PROVENANCE.md").read_text(encoding="utf-8")
    assert htmlit_deck.kit_version() == "0.5.3"
    assert "32c31cf" in text

@pytest.mark.parametrize("name", ["demo_example.json", "pov_example.json", "prototype_tested.json", "no_whole_say.json"])
def test_kit_compatibility_fixtures_build(name):
    """Every re-vendor must still build every stored-story fixture."""
    check = htmlit_deck.check_story(_load(name))
    assert check.ok, check.errors
    assert htmlit_deck.topic_count(_load(name)) == len(htmlit_deck.topics(_load(name))) > 0

def test_worked_examples_have_no_whole_say_gaps():
    for name in ("demo_example.json", "pov_example.json"):
        assert htmlit_deck.check_story(_load(name)).gaps == []

def test_a_story_without_whole_say_reports_gaps_but_passes():
    check = htmlit_deck.check_story(_load("no_whole_say.json"))
    assert check.ok and check.gaps
    ids = {t.id for t in htmlit_deck.topics(_load("no_whole_say.json"))}
    assert all(g.split(":")[0].strip() in ids or g.startswith("whole_say") for g in check.gaps)

def test_a_stray_whole_say_key_is_a_gap_not_an_error():
    story = _load("pov_example.json")
    story["deck"]["whole_say"]["no-such-topic"] = "A script for nothing."
    check = htmlit_deck.check_story(story)
    assert check.ok
    assert any("no-such-topic" in g for g in check.gaps)

@pytest.mark.parametrize("path,value", [
    (("products", 0, "docs"), "javascript:alert(1)"),
    (("resources", 0, "url"), "data:text/html,<b>x</b>"),
    (("title",), "javascript:alert(1)"),            # not a link field: still refused
    (("products", 0, "docs"), "ftp://example.com/x"),
])
def test_non_http_urls_are_errors_anywhere_in_the_story(path, value):
    story = _load("demo_example.json")
    node = story
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    check = htmlit_deck.check_story(story)
    assert not check.ok
    assert any("/".join(map(str, path)) in e for e in check.errors)

def test_an_acts_url_with_a_bad_scheme_is_refused():
    story = _load("demo_example.json")
    story["acts"][0]["url"] = "vbscript:msgbox"
    assert not htmlit_deck.check_story(story).ok

def test_https_and_http_and_plain_text_with_colons_pass():
    story = _load("demo_example.json")
    story["products"][0]["docs"] = "http://docs.databricks.com/aws/en/"
    story["decision"] = "Ratio: 3 to 1, see note"   # a colon after a space is not a scheme
    assert htmlit_deck.check_story(story).ok

def test_story_markup_is_escaped_and_never_splits_a_topic():
    """Review Focus 1."""
    story = _load("pov_example.json")
    before = htmlit_deck.topic_count(story)
    story["title"] = 'Churn <script>alert("x")</script> & </section> "quoted"'
    assert htmlit_deck.check_story(story).ok
    deck = htmlit_deck.render(story, "deck.html")
    assert '<script>alert("x")</script>' not in deck
    assert htmlit_deck.topic_count(story) == before

def test_the_build_cache_builds_once_and_is_bounded(monkeypatch):
    calls = []
    real = htmlit_deck.kit()["deck"].build
    monkeypatch.setattr(htmlit_deck.kit()["deck"], "build", lambda s, p: calls.append(1) or real(s, p))
    story = _load("pov_example.json")
    for _ in range(3):
        htmlit_deck.render(story, "deck.html")
    assert len(calls) == 1
    for i in range(65):
        s = copy.deepcopy(story); s["title"] = f"Deck {i}"
        htmlit_deck.render(s, "deck.html")
    htmlit_deck.render(story, "deck.html")   # evicted: built again
    assert len(calls) == 67

def test_failure_message_caps_count_and_length():
    err = htmlit_deck.HtmlitStoryNotBuiltError([f"e{i} " + "x" * 400 for i in range(12)])
    text = str(err)
    assert text.startswith("html-it's builder reported:")
    assert text.count("e") >= 8 and "e8 " not in text
    assert all(len(part) <= 300 for part in text.split(": ", 1)[1].split("; "))

def test_the_migration_creates_the_table_on_an_install_that_predates_it():
    """create_all makes the table on a fresh install, so drop it first: only the migration brings it back."""
    from sqlalchemy import inspect, text
    from src.core import database as db_mod
    from tests.unit.conftest import _make_in_memory_engine
    engine = _make_in_memory_engine()
    with engine.begin() as c:
        c.execute(text("DROP TABLE session_htmlit_decks"))
    assert "session_htmlit_decks" not in inspect(engine).get_table_names()
    with engine.begin() as c:
        db_mod._migrate_session_htmlit_decks(c, None)
    cols = {c["name"] for c in inspect(engine).get_columns("session_htmlit_decks")}
    assert {"session_id", "story_json", "version"} <= cols and "kit_version" not in cols

def test_a_tab_or_newline_inside_a_scheme_is_still_refused():
    """Browsers drop tab, newline and carriage return inside a URL, so java<TAB>script: runs as javascript:."""
    for value in ("java\tscript:alert(1)", "java\nscript:alert(1)", "\x01javascript:alert(1)", " JaVaScRiPt:alert(1)"):
        story = _load("demo_example.json")
        story["products"][0]["docs"] = value
        assert not htmlit_deck.check_story(story).ok, repr(value)

def test_words_ending_in_a_colon_are_not_links():
    story = _load("pov_example.json")
    story["decision"] = "Leakage:"          # the POV example's own deck.title_lead ends this way
    story["next_step"] = "Readmissions: from a spike to a plan"
    assert htmlit_deck.check_story(story).ok
```

- [ ] **Step 4: Run them to confirm red**

Run: `uv run --no-sync pytest tests/unit/test_htmlit_deck.py -q`
Expected: FAIL (`ModuleNotFoundError: src.services.htmlit_deck` or missing attributes).

- [ ] **Step 5: Implement**

Copy the prototype's `src/services/htmlit_deck.py` and `src/database/models/htmlit_deck.py`, then:

1. Model: delete `kit_version`. The prototype's `session_id` is already unique with `ondelete="CASCADE"`;
   keep it.
2. Migration in `src/core/database.py`, with the signature and schema handling of
   `_migrate_generation_snapshots` (`:1526`), called right after `_migrate_generation_snapshots(conn, schema)`
   in `_run_migrations` (`:671`):

```python
def _migrate_session_htmlit_decks(conn, schema: str | None = None) -> None:
    """Ensure the ``session_htmlit_decks`` table exists (idempotent, dialect-safe).

    ``create_all`` makes it on a fresh install; this earns its keep on databases
    provisioned before html-it decks.
    """
    from src.database.models.htmlit_deck import HtmlitDeck

    table = HtmlitDeck.__table__
    if schema and table.schema is None:
        table.schema = schema
    table.create(bind=conn, checkfirst=True)
    logger.info("Migration: session_htmlit_decks table ensured")
```

3. Dependency: `jsonschema` is only a transitive entry in `uv.lock` today, and in neither pyproject. Add
   `"jsonschema>=4.25"` to the dependencies of both `pyproject.toml` and
   `packages/databricks-tellr-app/pyproject.toml`, then run `uv lock && uv sync --extra dev`.

4. In the service, replace the prototype's `render`, `check_story`, and `topic_count`, and add the rest:

```python
import hashlib, html as _html
from collections import OrderedDict
from dataclasses import dataclass

CREATED_BY = "system:htmlit"
MAX_FAIL_ERRORS = 8
MAX_ERROR_CHARS = 300
_CACHE_MAX = 64
_cache: "OrderedDict[str, dict[str, str]]" = OrderedDict()
_cache_lock = threading.Lock()
# A URL candidate is "scheme:" at the start, followed straight away by a non-space character.
# "Ratio: 3 to 1" and "Leakage:" are words, not links; "javascript:alert(1)" is a link.
_SCHEME = re.compile(r"^([A-Za-z][A-Za-z0-9+.\-]*):(?=\S)")
# Browsers drop tab, newline and carriage return anywhere in a URL, and leading C0 controls and spaces,
# so the check reads the value the way the browser will.
_URL_IGNORED = re.compile(r"[\t\n\r]")
_SECTION = re.compile(r"<section\b([^>]*)>", re.S)
_ATTR = lambda name: re.compile(rf'\s{name}="([^"]*)"')


class HtmlitStoryNotBuiltError(Exception):
    def __init__(self, errors):
        self.errors = [str(e)[:MAX_ERROR_CHARS] for e in errors][:MAX_FAIL_ERRORS]
        super().__init__("html-it's builder reported: " + "; ".join(self.errors))


@dataclass(frozen=True)
class Topic:
    id: str
    label: str
    whole_say: str | None
    settled_say: str | None


@dataclass(frozen=True)
class StoryCheck:
    errors: list
    gaps: list

    @property
    def ok(self) -> bool:
        return not self.errors


def _key(story: dict) -> str:
    body = json.dumps(story, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(body).hexdigest() + ":" + kit_version()


def _build_all(story: dict) -> dict:
    k = kit()
    try:
        return {"deck.html": k["deck"].build(story, PRESENTER_NAME),
                "runbook.html": k["runbook"].render(story, "deck.html")}
    except SystemExit as exc:
        raise ValueError(str(exc)) from None
    except (KeyError, TypeError, IndexError, AttributeError, ValueError) as exc:
        raise ValueError(f"the story is missing or misshapes a field the deck needs: {exc!r}") from None


def _built(story: dict) -> dict:
    key = _key(story)
    with _cache_lock:
        if key in _cache:
            _cache.move_to_end(key)
            return _cache[key]
    files = _build_all(story)
    with _cache_lock:
        _cache[key] = files
        _cache.move_to_end(key)
        while len(_cache) > _CACHE_MAX:
            _cache.popitem(last=False)
    return files


def clear_build_cache() -> None:
    with _cache_lock:
        _cache.clear()


def render(story: dict, which: str) -> str:
    if which == PRESENTER_NAME:
        return (KIT / "template-present-notes.html").read_text(encoding="utf-8")
    if which not in ("deck.html", "runbook.html"):
        raise ValueError(f"unknown file {which!r}")
    return _built(story)[which]


def topics(story: dict) -> list:
    out = []
    for m in _SECTION.finditer(render(story, "deck.html")):
        attrs = m.group(1)
        sid = _ATTR("data-slide-id").search(attrs)
        if not sid:
            continue
        get = lambda n: (lambda x: _html.unescape(x.group(1)) if x else None)(_ATTR(n).search(attrs))
        out.append(Topic(id=sid.group(1), label=get("aria-label") or sid.group(1),
                         whole_say=get("data-whole-say"), settled_say=get("data-settled-say")))
    return out


def topic_count(story: dict) -> int:
    return len(topics(story))


def _url_errors(value, path=()) -> list:
    if isinstance(value, dict):
        return [e for k, v in value.items() for e in _url_errors(v, path + (k,))]
    if isinstance(value, list):
        return [e for i, v in enumerate(value) for e in _url_errors(v, path + (i,))]
    if isinstance(value, str):
        seen = _URL_IGNORED.sub("", value).lstrip("".join(chr(c) for c in range(0x21)))
        m = _SCHEME.match(seen)
        if m and m.group(1).lower() not in ("http", "https"):
            return [f"{'/'.join(map(str, path))}: only https: and http: links are allowed, not {m.group(1)}:"]
        if m and not re.match(r"^https?://[^\s/]+", seen, re.I):
            return [f"{'/'.join(map(str, path))}: a link must be an absolute https: or http: URL"]
    return []


def check_story(story) -> StoryCheck:
    if not isinstance(story, dict):
        return StoryCheck(["the story must be one JSON object"], [])
    import jsonschema
    validator = jsonschema.Draft202012Validator(_schema())
    errors = []
    for err in sorted(validator.iter_errors(story), key=lambda e: list(e.absolute_path)):
        where = "/".join(str(p) for p in err.absolute_path) or "(top level)"
        errors.append(f"{where}: {err.message[:MAX_ERROR_CHARS]}")
    errors += _url_errors(story)
    if errors:
        return StoryCheck(errors, [])
    try:
        deck = render(story, "deck.html")
        render(story, "runbook.html")
    except ValueError as exc:
        return StoryCheck([f"build: {exc}"], [])
    ids = [t.id for t in topics(story)]
    gaps = [f"{sid}: no whole-slide script (deck.whole_say)" for sid in kit()["deck"].whole_say_gaps(deck)]
    stray = sorted(set(((story.get("deck") or {}).get("whole_say") or {})) - set(ids))
    gaps += [f"whole_say.{k}: names no topic in the deck" for k in stray]
    return StoryCheck([], gaps)
```

The `_SCHEME` pattern above was checked against every string in both vendored worked examples and the
prototype's story: none is flagged, while `javascript:`, `data:`, `vbscript:`, `mailto:` and `ftp:` values are.

Delete the prototype's `is_htmlit_design_system`, `session_is_htmlit`, `_call_model`, and `story_for_turn`
(Tasks 3 and 8 replace them). Keep `load`, `load_quietly`, `_owner`, `_write`, `save`, `restore_from_save_point`,
`save_point_snapshot`, `story_in_message`, `_parse_json`, `_positioning_names`, `WRITE_RULES`,
`REVISE_RULES`, `build_prompt`, and `warnings` for now, with `kit_version` removed from `_write` and from
`load`'s returned dict.

- [ ] **Step 6: Run the tests to confirm green**

Run: `uv run --no-sync pytest tests/unit/test_htmlit_deck.py -q`
Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add scripts/sync_html_it_kit.sh src/vendor/html_it src/database/models src/services/htmlit_deck.py \
  src/core/database.py tests/unit/test_htmlit_deck.py tests/unit/fixtures/htmlit_stories pyproject.toml \
  packages/databricks-tellr-app/pyproject.toml uv.lock
git -c commit.gpgSign=false commit -m "feat(htmlit): vendor html-it 0.5.3 and add the story table and build core

Co-authored-by: Isaac <no-reply@databricks.com>"
```

---

### Task 2: Seed the built-in html-it design system, and guard it

**Models:** `test=opus impl=opus`

**Depends on:** 1.

**Files:**
- Modify: `src/core/database.py` (`_seed_htmlit_design_system(conn, inspector, schema, _qual, is_sqlite)`, called
  from `_run_migrations` right after `_migrate_design_system_partial_name_index(...)`, `:594`-`:596`),
  `src/api/routes/settings/design_systems.py` (`DesignSystemSummary` `:161` and `_summary` `:443` gain
  `deck_kind`; the `update_design_system` guard at `:694`), `src/core/settings_db.py`
  (`get_default_design_system_id` docstring at `:116`)
- Test: `tests/unit/test_htmlit_seed.py`

**Interfaces:**
- Consumes: `htmlit_deck.CREATED_BY`, `DECK_KIND_KEY`, `DECK_KIND` (Task 1).
- Produces:
  - `src.core.database._seed_htmlit_design_system(conn, inspector, schema, _qual, is_sqlite) -> None` (never raises)
  - `src.services.htmlit_deck.SEED_MIGRATION = "seed_htmlit_design_system_v1"`
  - `src.services.htmlit_deck.SEED_NAMES = ("html-it deck", "html-it deck (built in)", "html-it deck (built in 2)")`
  - `DesignSystemSummary.deck_kind: Optional[Literal["htmlit"]] = None` (also on `DesignSystemDetail`)

Facts this task relies on (checked on `f642f592`): the soft-delete column is `is_active`
(`design_system.py:156`), live means `is_active` true; `version` and `is_default` are NOT NULL with
Python-side defaults only (`:146`, `:160`); `_data_migration_applied(conn, insp, schema, _qual, name)`
returns None when `data_migrations` is missing (`database.py:2336`-`:2350`), and
`_record_data_migration(conn, _qual, name)` (`:2353`) is NOT a no-op then, so the seed records only when the
check returned False. The design-system routes are mounted at `/api/settings/design-systems`
(`main.py:596`, router prefix `design_systems.py:71`) and take `db: Session = Depends(get_db)`.

- [ ] **Step 1: Write the failing tests**

```python
"""The built-in html-it design system: seeded once as the org default, and guarded."""
import json
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from src.core import database as db_mod
from src.core.database import Base, get_db
from src.database.models.design_system import DesignSystem
from src.services import htmlit_deck

def _engine():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    db_mod._run_migrations(engine)
    return engine

def _rows(engine):
    with engine.connect() as c:
        return [dict(r) for r in c.execute(text(
            "select id, name, is_default, created_by, is_active from design_system order by id")).mappings()]

def _htmlit(engine):
    return [r for r in _rows(engine) if r["created_by"] == htmlit_deck.CREATED_BY]

def _add_ds(engine, **values):
    row = {"name": "Brand", "manifest_json": {"name": values.get("name", "Brand")}, "published": True,
           "is_default": False, "is_active": True, "version": 1, "created_by": "admin@x"}
    row.update(values)
    with engine.begin() as c:
        c.execute(DesignSystem.__table__.insert().values(**row))

def _forget_seed(engine):
    with engine.begin() as c:
        c.execute(DesignSystem.__table__.delete().where(DesignSystem.created_by == htmlit_deck.CREATED_BY))
        c.execute(text("delete from data_migrations where name = :n"), {"n": htmlit_deck.SEED_MIGRATION})

def test_seed_runs_once_and_sets_the_default():
    engine = _engine()
    [row] = _htmlit(engine)
    assert row["is_default"] and row["is_active"] and row["name"] == "html-it deck"
    assert sum(bool(r["is_default"]) for r in _rows(engine)) == 1
    db_mod._run_migrations(engine)
    assert len(_htmlit(engine)) == 1

def test_the_seed_replaces_an_existing_default_once():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    _add_ds(engine, name="Old default", is_default=True)
    db_mod._run_migrations(engine)
    defaults = [r["name"] for r in _rows(engine) if r["is_default"]]
    assert defaults == ["html-it deck"]

def test_the_manifest_is_minimal_and_marks_the_kind():
    engine = _engine()
    with engine.connect() as c:
        manifest = c.execute(text("select manifest_json from design_system where created_by = :c"),
                             {"c": htmlit_deck.CREATED_BY}).scalar_one()
    m = json.loads(manifest) if isinstance(manifest, str) else manifest
    assert m == {"name": "html-it deck", "x-tellr-deck-kind": "htmlit"}

@pytest.mark.parametrize("action", ["set_other_default", "clear_default", "soft_delete"])
def test_the_seed_never_undoes_an_admin_choice(action):
    engine = _engine()
    with engine.begin() as c:
        c.execute(text("update design_system set is_default = :f"), {"f": False})
        if action == "soft_delete":
            c.execute(text("update design_system set is_active = :f where created_by = :c"),
                      {"f": False, "c": htmlit_deck.CREATED_BY})
    if action == "set_other_default":
        _add_ds(engine, name="Brand", is_default=True)
    before = _rows(engine)
    db_mod._run_migrations(engine)
    assert _rows(engine) == before

def test_a_soft_deleted_row_blocks_the_seed_even_without_the_migration_record():
    engine = _engine()
    with engine.begin() as c:
        c.execute(text("update design_system set is_active = :f, is_default = :f where created_by = :c"),
                  {"f": False, "c": htmlit_deck.CREATED_BY})
        c.execute(text("delete from data_migrations where name = :n"), {"n": htmlit_deck.SEED_MIGRATION})
    db_mod._run_migrations(engine)
    assert [r["is_active"] for r in _htmlit(engine)] == [False]

def test_a_name_clash_takes_a_suffixed_name():
    engine = _engine()
    _forget_seed(engine)
    _add_ds(engine, name="html-it deck", created_by="someone")
    db_mod._run_migrations(engine)
    [row] = _htmlit(engine)
    assert row["name"] == "html-it deck (built in)" and row["is_default"]

def test_a_failed_seed_never_aborts_startup(monkeypatch):
    engine = _engine()
    _forget_seed(engine)
    monkeypatch.setattr(htmlit_deck, "SEED_NAMES", ())        # nothing to try: logged, not raised
    db_mod._run_migrations(engine)
    assert _htmlit(engine) == []
    monkeypatch.undo()
    db_mod._run_migrations(engine)                             # the next boot tries again
    assert len(_htmlit(engine)) == 1

def test_an_unexpected_error_rolls_back_only_the_seed(monkeypatch):
    engine = _engine()
    _forget_seed(engine)
    class Boom:
        def __iter__(self):
            raise RuntimeError("disk full")
    monkeypatch.setattr(htmlit_deck, "SEED_NAMES", Boom())
    db_mod._run_migrations(engine)                             # must not raise
    assert _htmlit(engine) == []
    with engine.connect() as c:
        assert c.execute(text("select 1 from data_migrations where name = :n"),
                         {"n": htmlit_deck.SEED_MIGRATION}).first() is None

def test_without_data_migrations_a_hard_delete_reseeds():
    engine = _engine()
    with engine.begin() as c:
        c.execute(text("drop table data_migrations"))
        c.execute(DesignSystem.__table__.delete().where(DesignSystem.created_by == htmlit_deck.CREATED_BY))
    # create_all would recreate data_migrations, so call the seed the way _run_migrations does
    with engine.begin() as c:
        insp = inspect(c)
        db_mod._seed_htmlit_design_system(c, insp, None, lambda t: f'"{t}"', True)
    [row] = _htmlit(engine)
    assert row["is_default"]

@pytest.fixture
def client_and_engine(monkeypatch):
    from src.api.main import app
    from src.api.routes import _authz
    engine = _engine()
    session = sessionmaker(autocommit=False, autoflush=False, bind=engine)()
    def override_get_db():
        yield session
    app.dependency_overrides[get_db] = override_get_db
    monkeypatch.setattr(_authz, "_is_production", lambda: True)
    monkeypatch.setattr(_authz, "get_current_user", lambda: "admin@test.com")
    monkeypatch.setattr(_authz, "_admin_acl_probe", lambda user: True)
    _authz.reset_admin_cache()
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c, engine, session
    app.dependency_overrides.clear()
    _authz.reset_admin_cache()
    session.close()

def test_the_seeded_row_survives_the_list_endpoint_and_the_compiler(client_and_engine):
    from src.services.design_system_compiler import ensure_compiled_style_content_current
    client, engine, session = client_and_engine
    r = client.get("/api/settings/design-systems")
    assert r.status_code == 200
    [item] = [i for i in r.json()["design_systems"] if i["deck_kind"] == "htmlit"]
    assert all(i["deck_kind"] is None for i in r.json()["design_systems"] if i["id"] != item["id"])
    ds = session.get(DesignSystem, item["id"])
    assert isinstance(ensure_compiled_style_content_current(ds), str)

def test_put_on_the_built_in_row_accepts_only_name_and_description(client_and_engine):
    client, engine, _ = client_and_engine
    ds_id = _htmlit(engine)[0]["id"]
    url = f"/api/settings/design-systems/{ds_id}"
    assert client.put(url, json={"name": "Decks"}).status_code == 200
    assert client.put(url, json={"description": "x"}).status_code == 200
    r = client.put(url, json={"manifest_json": {"name": "x"}})
    assert r.status_code == 409 and r.json()["detail"] == "The html-it design system is built in"
    assert client.put(url, json={"tokens": []}).status_code == 409
```

- [ ] **Step 2: Run them to confirm red**

Run: `uv run --no-sync pytest tests/unit/test_htmlit_seed.py -q`
Expected: FAIL (`AttributeError: SEED_MIGRATION`, or no html-it row).

- [ ] **Step 3: Implement the seed**

In `htmlit_deck.py`, add `SEED_MIGRATION` and `SEED_NAMES`. In `database.py`:

```python
def _seed_htmlit_design_system(conn, inspector, schema, _qual, is_sqlite) -> None:
    """Seed the built-in html-it design system and make it the org default, once.

    This REPLACES the install's current default design system, once. An admin can make
    another design system the default again, or clear the default; the seed never runs
    again after it has run (data_migrations), and never while any row it made exists,
    active or soft-deleted. With no data_migrations table (a hand-built schema;
    create_all always makes it), a HARD delete of the row means the next boot seeds it
    again. Any failure rolls back only this seed and is logged; startup carries on.
    """
    from sqlalchemy import text
    from sqlalchemy.exc import IntegrityError
    from src.database.models.design_system import DesignSystem
    from src.services import htmlit_deck as h

    outer = conn.begin_nested()
    try:
        applied = _data_migration_applied(conn, inspector, schema, _qual, h.SEED_MIGRATION)
        if applied:
            outer.commit()
            return
        exists = conn.execute(
            text(f"SELECT 1 FROM {_qual('design_system')} WHERE created_by = :c"),
            {"c": h.CREATED_BY},
        ).first()
        if exists:
            if applied is False:
                _record_data_migration(conn, _qual, h.SEED_MIGRATION)
            outer.commit()
            return
        table = DesignSystem.__table__
        if schema and table.schema is None:
            table.schema = schema
        for name in h.SEED_NAMES:
            attempt = conn.begin_nested()
            try:
                new_id = conn.execute(
                    table.insert().values(
                        name=name,
                        description="html-it decks: whole HTML decks with builds, a presenter, and a runbook.",
                        manifest_json={"name": name, h.DECK_KIND_KEY: h.DECK_KIND},
                        published=True,
                        is_default=False,
                        is_active=True,
                        version=1,
                        created_by=h.CREATED_BY,
                        updated_by=h.CREATED_BY,
                    )
                ).inserted_primary_key[0]
                attempt.commit()
            except IntegrityError:
                attempt.rollback()          # the live-name index: try the next name
                continue
            conn.execute(table.update().where(table.c.id != new_id).values(is_default=False))
            conn.execute(table.update().where(table.c.id == new_id).values(is_default=True))
            if applied is False:
                _record_data_migration(conn, _qual, h.SEED_MIGRATION)
            outer.commit()
            logger.info("Migration: seeded the built-in html-it design system as the default")
            return
        outer.rollback()
        logger.warning("html-it design system not seeded: every name is taken; the next boot tries again")
    except Exception:
        outer.rollback()
        logger.exception("html-it design system seed failed; startup continues, the next boot tries again")
```

Call it in `_run_migrations` right after `_migrate_design_system_partial_name_index(conn, inspector, schema,
_qual, is_sqlite)` (`:594`-`:596`). `table.insert()` applies the model's Python-side defaults for
`created_at` and `updated_at`. `manifest_json` is `JSON().with_variant(JSONB(), "postgresql")`
(`design_system.py:106`), so pass the dict. `inspector`, `schema`, `_qual` and `is_sqlite` are in scope at the call
site, as the sibling calls at `:574`-`:596` show.

- [ ] **Step 4: Implement the guards and the docstring**

In `design_systems.py`, add `deck_kind: Optional[Literal["htmlit"]] = None` to `DesignSystemSummary` (`:161`)
and `DesignSystemDetail`, set in `_summary` (`:443`) and `_detail` (`:464`) as
`deck_kind="htmlit" if ds.created_by == htmlit_deck.CREATED_BY else None`. In `update_design_system`
(`:694`), right after `_require_creator_or_admin(ds)`:

```python
        if ds.created_by == htmlit_deck.CREATED_BY and (
            request.tokens is not None or request.manifest_json is not None
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="The html-it design system is built in",
            )
```

`DesignSystemUpdate` has exactly `name`, `description`, `tokens`, `manifest_json` (`:225`-`:229`), so this
admits only a rename and a description change. Update `get_default_design_system_id`'s docstring
(`settings_db.py:116`): every design system is user-uploaded except the one built-in html-it row. No logic
change.

- [ ] **Step 5: Run the tests to confirm green**

Run: `uv run --no-sync pytest tests/unit/test_htmlit_seed.py tests/unit -k "design_system" -q`
Expected: PASS. An existing test that builds its engine with `_run_migrations` and counts design systems or
asserts "no default" now sees the seeded row. Fix each such test by excluding
`created_by == "system:htmlit"` from what it counts, never by disabling the seed, and list every test you
touched in the commit message.

- [ ] **Step 6: Commit**

```bash
git add src/core/database.py src/api/routes/settings/design_systems.py src/core/settings_db.py \
  src/services/htmlit_deck.py tests/unit
git -c commit.gpgSign=false commit -m "feat(htmlit): seed the built-in html-it design system as the default, once

Co-authored-by: Isaac <no-reply@databricks.com>"
```

---

### Task 3: Which sessions are html-it decks, and Legacy decks never keep the row

**Models:** `test=opus impl=opus`

**Depends on:** 1, 2.

**Files:**
- Modify: `src/services/htmlit_deck.py` (`HtmlitKindUnavailableError`, `session_kind`, `session_kind_quietly`,
  `load_deck_kind`, `htmlit_design_system_id`, `strip_for_legacy`), `src/api/main.py` (one exception handler),
  `src/api/services/session_manager.py` (`add_user_message` lock, `:2156`-`:2185`), `src/api/routes/chat.py`
  (`_maybe_create_session` sync, `:536`-`:548`), `src/api/routes/agent_config.py` (`put_agent_config`, `:270`),
  `src/api/routes/profiles.py` (`load_profile_into_session`, write at `:272`)
- Test: `tests/unit/test_htmlit_session_kind.py`

**Interfaces:**
- Consumes: `HtmlitDeck` (Task 1), the seeded row (Task 2).
- Produces:
  - `class HtmlitKindUnavailableError(RuntimeError)`; `KIND_UNAVAILABLE_DETAIL = "Tellr couldn't check this deck right now. Try again in a minute."`
  - `session_kind(session_id: str, db=None) -> Literal["htmlit", "slides"]` (any lookup error is raised as
    `HtmlitKindUnavailableError`)
  - `session_kind_quietly(session_id: str | None) -> Literal["htmlit", "slides"]` (logs, answers `"slides"`;
    used only by `GET /api/sessions/{id}/slides`)
  - `load_deck_kind(session_factory, session_id: str) -> str` (the `invoke_graph` loader, Task 4)
  - `htmlit_design_system_id(db=None) -> int | None` (the active built-in row's id)
  - `strip_for_legacy(agent_config: dict | None, deck_mode: str | None, db=None) -> dict | None`
  - an app exception handler: `HtmlitKindUnavailableError` → 503 `{"detail": KIND_UNAVAILABLE_DETAIL}`

Facts this task relies on: the soft-delete flag is `DesignSystem.is_active` (`design_system.py:156`);
`session_slides.session_id` is the owner's `user_sessions.id` directly (`session.py:604`), so the slide-row
check needs no join; a contributor's owner is one hop away through `parent_session_id`
(`session_manager.py:1446`); the four writers write `agent_config` on the requesting session
(`chat.py:544`, `agent_config.py:270`, `profiles.py:272`) or the owner (the lock).

- [ ] **Step 1: Write the failing tests**

```python
"""session_kind's four rules, fail closed, and the four Legacy writers."""
import pytest
from sqlalchemy import text
from src.database.models import UserSession, SessionSlide
from src.database.models.design_system import DesignSystem
from src.database.models.htmlit_deck import HtmlitDeck
from src.services import htmlit_deck
from tests.unit.conftest import _make_in_memory_engine, _make_factory, _make_fake_db, _new_session_id

@pytest.fixture
def env(monkeypatch):
    engine = _make_in_memory_engine()
    factory = _make_factory(engine)
    fake = _make_fake_db(factory)
    for target in ("src.core.database.get_db_session", "src.api.services.session_manager.get_db_session",
                   "src.api.routes.agent_config.get_db_session", "src.api.routes.profiles.get_db_session"):
        monkeypatch.setattr(target, fake, raising=False)
    monkeypatch.setattr("src.core.settings_db.get_default_slide_style_id", lambda: 5)
    with engine.connect() as c:
        ds_id = c.execute(text("select id from design_system where created_by = :c"),
                          {"c": htmlit_deck.CREATED_BY}).scalar_one()
    return engine, factory, ds_id

def _session(factory, *, config=None, deck_mode=None, parent_pk=None):
    db = factory(); sid = _new_session_id()
    db.add(UserSession(session_id=sid, created_by="u@x", agent_config=config, deck_mode=deck_mode,
                       parent_session_id=parent_pk))
    db.commit(); pk = db.query(UserSession).filter_by(session_id=sid).one().id; db.close()
    return sid, pk

def _add(factory, row):
    db = factory(); db.add(row); db.commit(); db.close()

def test_rule1_a_story_row_means_htmlit(env):
    _, factory, _ = env
    sid, pk = _session(factory, config={"slide_style_id": 3})
    _add(factory, HtmlitDeck(session_id=pk, story_json="{}", version=1))
    assert htmlit_deck.session_kind(sid) == "htmlit"

def test_rule2_slide_rows_mean_slides_even_with_the_htmlit_row_selected(env):
    _, factory, ds_id = env
    sid, pk = _session(factory, config={"design_system_id": ds_id}, deck_mode="agent")
    _add(factory, SessionSlide(session_id=pk, position=0, html="<div>1</div>"))
    assert htmlit_deck.session_kind(sid) == "slides"

def test_rule3_the_active_row_on_agent_or_unlocked_mode_means_htmlit(env):
    _, factory, ds_id = env
    assert htmlit_deck.session_kind(_session(factory, config={"design_system_id": ds_id}, deck_mode="agent")[0]) == "htmlit"
    assert htmlit_deck.session_kind(_session(factory, config={"design_system_id": ds_id})[0]) == "htmlit"

def test_rule3_needs_an_active_row_and_not_legacy(env):
    engine, factory, ds_id = env
    assert htmlit_deck.session_kind(_session(factory, config={"design_system_id": ds_id}, deck_mode="legacy")[0]) == "slides"
    with engine.begin() as c:
        c.execute(DesignSystem.__table__.update().where(DesignSystem.id == ds_id).values(is_active=False))
    assert htmlit_deck.session_kind(_session(factory, config={"design_system_id": ds_id}, deck_mode="agent")[0]) == "slides"

def test_an_imported_row_with_the_marker_is_ordinary(env):
    engine, factory, _ = env
    with engine.begin() as c:
        other = c.execute(DesignSystem.__table__.insert().values(
            name="Look-alike", manifest_json={"name": "x", "x-tellr-deck-kind": "htmlit"}, published=True,
            is_default=False, is_active=True, version=1, created_by="admin@x")).inserted_primary_key[0]
    assert htmlit_deck.session_kind(_session(factory, config={"design_system_id": other}, deck_mode="agent")[0]) == "slides"

def test_rule4_otherwise_slides(env):
    _, factory, _ = env
    assert htmlit_deck.session_kind(_session(factory, config={"slide_style_id": 1})[0]) == "slides"

def test_contributor_session_reads_the_owner_kind(env):
    """Review Focus 3: the kind is the deck owner's."""
    _, factory, ds_id = env
    owner_sid, owner_pk = _session(factory, config={"design_system_id": ds_id}, deck_mode="agent")
    contrib_sid, _ = _session(factory, config={"slide_style_id": 1}, parent_pk=owner_pk)
    assert htmlit_deck.session_kind(contrib_sid) == htmlit_deck.session_kind(owner_sid) == "htmlit"

def test_lookup_errors_fail_closed_and_quietly_only_where_allowed(monkeypatch, caplog):
    def boom(*a, **k):
        raise RuntimeError("database unavailable")
    monkeypatch.setattr(htmlit_deck, "_owner", boom)
    with pytest.raises(htmlit_deck.HtmlitKindUnavailableError):
        htmlit_deck.session_kind("s1")
    assert htmlit_deck.session_kind_quietly("s1") == "slides"
    assert "html-it" in caplog.text

def test_the_app_maps_an_unavailable_kind_to_503(monkeypatch):
    from fastapi.testclient import TestClient
    from src.api.main import app
    @app.get("/__test_kind_unavailable")
    def _raise():
        raise htmlit_deck.HtmlitKindUnavailableError("db down")
    try:
        r = TestClient(app, raise_server_exceptions=False).get("/__test_kind_unavailable")
        assert r.status_code == 503 and r.json()["detail"] == htmlit_deck.KIND_UNAVAILABLE_DETAIL
    finally:
        app.router.routes[:] = [rt for rt in app.router.routes if getattr(rt, "path", "") != "/__test_kind_unavailable"]

def test_strip_for_legacy(env):
    _, _, ds_id = env
    stripped = htmlit_deck.strip_for_legacy({"design_system_id": ds_id, "tools": [1]}, "legacy")
    assert stripped["design_system_id"] is None and stripped["tools"] == [1] and stripped["slide_style_id"] == 5
    same = {"design_system_id": ds_id}
    assert htmlit_deck.strip_for_legacy(same, "agent") is same
    other = {"design_system_id": 999999}
    assert htmlit_deck.strip_for_legacy(other, "legacy") is other

def test_the_lock_strips_the_owner_config(env):
    from src.api.services.session_manager import SessionManager
    _, factory, ds_id = env
    sid, pk = _session(factory, config={"design_system_id": ds_id})
    SessionManager().add_user_message(sid, "first", message_type="user_query", requested_deck_mode="legacy")
    db = factory(); stored = db.get(UserSession, pk).agent_config; db.close()
    assert stored.get("design_system_id") is None and stored.get("slide_style_id") == 5

def test_the_chat_sync_strips_on_a_legacy_session(env):
    from types import SimpleNamespace
    from src.api.routes.chat import _maybe_create_session
    _, factory, ds_id = env
    sid, pk = _session(factory, config={"slide_style_id": 5}, deck_mode="legacy")
    from src.api.services.session_manager import SessionManager
    request = SimpleNamespace(session_id=sid, agent_config={"design_system_id": ds_id}, deck_mode="legacy")
    _maybe_create_session(request, SessionManager())
    db = factory(); stored = db.get(UserSession, pk).agent_config; db.close()
    assert stored.get("design_system_id") != ds_id

def test_agent_config_put_and_load_profile_strip_on_a_legacy_session(env, route_client):
    _, factory, ds_id = env
    sid, pk = _session(factory, config={"slide_style_id": 5}, deck_mode="legacy")
    assert route_client.put(f"/api/sessions/{sid}/agent-config", json={"design_system_id": ds_id}).status_code == 200
    db = factory(); assert db.get(UserSession, pk).agent_config.get("design_system_id") != ds_id; db.close()
    profile_id = route_client.make_profile(agent_config={"design_system_id": ds_id})
    assert route_client.post(f"/api/sessions/{sid}/load-profile/{profile_id}").status_code == 200
    db = factory(); assert db.get(UserSession, pk).agent_config.get("design_system_id") != ds_id; db.close()
```

`route_client` is a fixture in this file: `TestClient(app)` with `_check_deck_permission_for_session`
patched to a no-op in `src.api.routes.agent_config` and `src.api.routes.profiles`, `_validate_references`
patched to a no-op in `agent_config`, `get_permission_service().require_use_profile` patched to a no-op,
and `make_profile(agent_config=...)` inserting a `ConfigProfile` row through the same factory.
`_maybe_create_session` reads `request.session_id` and `request.agent_config` and, on an existing session,
calls `session_manager.get_session(...)` (`chat.py:462`-`:467`), so the test passes a real `SessionManager`. Pre-pass:
confirm that the `AgentConfig.model_validate` and `normalize_style_source_exclusivity` calls at
`chat.py:427`-`:448` accept `{"design_system_id": <the html-it id>}` against this engine; if one of them needs a
database it does not get through the patched targets, add that module's `get_db_session` to the list.

- [ ] **Step 2: Run them to confirm red**

Run: `uv run --no-sync pytest tests/unit/test_htmlit_session_kind.py -q`
Expected: FAIL (`AttributeError: session_kind`).

- [ ] **Step 3: Implement**

```python
KIND_UNAVAILABLE_DETAIL = "Tellr couldn't check this deck right now. Try again in a minute."


class HtmlitKindUnavailableError(RuntimeError):
    """The deck's kind could not be read. Turns fail; routes answer 503."""


def htmlit_design_system_id(db=None):
    from src.database.models.design_system import DesignSystem

    def q(s):
        row = (s.query(DesignSystem.id)
                .filter(DesignSystem.created_by == CREATED_BY, DesignSystem.is_active.is_(True))
                .first())
        return row[0] if row else None
    if db is not None:
        return q(db)
    from src.core.database import get_db_session
    with get_db_session() as s:
        return q(s)


def _kind(db, session_id: str) -> str:
    from src.database.models import HtmlitDeck, SessionSlide
    owner = _owner(db, session_id)
    if owner is None:
        return "slides"
    if db.query(HtmlitDeck.id).filter(HtmlitDeck.session_id == owner.id).first():
        return "htmlit"
    if db.query(SessionSlide.session_id).filter(SessionSlide.session_id == owner.id).first():
        return "slides"
    ds_id = (owner.agent_config or {}).get("design_system_id")
    if ds_id and ds_id == htmlit_design_system_id(db) and owner.deck_mode != "legacy":
        return "htmlit"
    return "slides"


def session_kind(session_id: str, db=None) -> str:
    try:
        if db is not None:
            return _kind(db, session_id)
        from src.core.database import get_db_session
        with get_db_session() as s:
            return _kind(s, session_id)
    except HtmlitKindUnavailableError:
        raise
    except Exception as exc:
        raise HtmlitKindUnavailableError(str(exc)) from exc


def load_deck_kind(session_factory, session_id: str) -> str:
    with session_factory() as db:
        return session_kind(session_id, db=db)


def session_kind_quietly(session_id):
    if not session_id:
        return "slides"
    try:
        return session_kind(session_id)
    except HtmlitKindUnavailableError:
        logger.warning("html-it kind lookup failed; showing a Tellr slides deck", exc_info=True)
        return "slides"


def strip_for_legacy(agent_config, deck_mode, db=None):
    if deck_mode != "legacy" or not isinstance(agent_config, dict):
        return agent_config
    ds_id = agent_config.get("design_system_id")
    if not ds_id or ds_id != htmlit_design_system_id(db):
        return agent_config
    out = dict(agent_config)
    out["design_system_id"] = None
    if not out.get("slide_style_id"):
        from src.core import settings_db
        out["slide_style_id"] = settings_db.get_default_slide_style_id()
    return out
```

`agent_config` is a `NormalizedAgentConfig` column (`session.py:216`), so read it as the dict the ORM
returns. In `src/api/main.py`, beside the app's other exception handlers:

```python
@app.exception_handler(htmlit_deck.HtmlitKindUnavailableError)
async def _htmlit_kind_unavailable(request, exc):
    return JSONResponse(status_code=503, content={"detail": htmlit_deck.KIND_UNAVAILABLE_DETAIL})
```

Apply `strip_for_legacy` at the four writers, each inside its existing transaction:

1. The lock (`session_manager.py:2171`, inside `if chosen == DECK_MODE_LEGACY:`):
   `owner.agent_config = htmlit_deck.strip_for_legacy(owner.agent_config, DECK_MODE_LEGACY, db)`, and the
   same for `session` when it is not `owner`.
2. The chat sync (`chat.py:544`): before `session.agent_config = agent_config_data`, resolve the owner with
   `get_session_manager()._get_deck_owner_session(db, session)` and set
   `agent_config_data = htmlit_deck.strip_for_legacy(agent_config_data, owner.deck_mode or request.deck_mode, db)`.
   A NULL `deck_mode` with `request.deck_mode == "legacy"` counts as Legacy, because the lock runs later in
   the same request.
3. `put_agent_config` (`agent_config.py:270`) and 4. `load_profile_into_session` (`profiles.py:272`): the
   same, using the owner's `deck_mode`, on the dict they are about to write (`config.model_dump()`), and
   return the stripped config.

- [ ] **Step 4: Run the tests to confirm green**

Run: `uv run --no-sync pytest tests/unit/test_htmlit_session_kind.py tests/unit -k "agent_config or profile or deck_mode or chat_route" -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/services/htmlit_deck.py src/api tests/unit
git -c commit.gpgSign=false commit -m "feat(htmlit): session_kind fails closed, and Legacy decks never keep the html-it row

Co-authored-by: Isaac <no-reply@databricks.com>"
```

---

### Task 4: Turn state keys and the analyst's synthesis

**Models:** `test=opus impl=sonnet`

**Depends on:** 3.

**Files:**
- Modify: `src/services/graph/state.py` (`_EMPTY_FOR` at `:59`; `GraphState` fields),
  `src/services/graph/builder.py` (`invoke_graph` at `:255`: a `kind_loader` parameter beside `pin_loader` and
  `root_loader`, `:263`-`:264`; the keys next to `describe_only` at `:369`), `src/services/graph/nodes.py`
  (`data_analyst_node` updates at `:6486`-`:6491`; rounds-cap return at `:6309`), every unit fixture that
  patches `builder_module.get_session_local` with a fake factory (see Step 3)
- Test: `tests/unit/test_htmlit_graph_state.py`; update `tests/unit/test_graph_nodes.py:1883`

**Interfaces:**
- Consumes: `htmlit_deck.load_deck_kind`, `HtmlitKindUnavailableError` (Task 3).
- Produces:
  - state keys `htmlit_deck` (bool), `user_request` (str), `htmlit_saved` (bool | None), `analyst_synthesis`
    (list[str], `turn_scoped_concat`), `htmlit_changes` (dict | None), each read only through `scoped_vals`
  - `invoke_graph(..., kind_loader: Callable[[sessionmaker, str], str] | None = None)`; `None` means
    `builder.load_deck_kind`, looked up at call time so a fixture can patch it

- [ ] **Step 1: Write the failing tests**

```python
import pytest
from src.services import htmlit_deck
from src.services.graph import builder as builder_module
from src.services.graph import state as st
from src.services.graph.builder import invoke_graph
from src.services.graph.state import scoped, scoped_vals, turn_scoped_concat
from tests.unit.test_graph_builder import fake_graph  # noqa: F401  (the fixture)
from tests.unit.conftest_graph import graph_env  # noqa: F401  (the fixture)

NEW = {"htmlit_deck": False, "user_request": "", "htmlit_saved": None, "analyst_synthesis": [], "htmlit_changes": None}

def test_the_five_keys_are_registered_with_their_empty_values():
    for key, empty in NEW.items():
        assert key in st._EMPTY_FOR and st._EMPTY_FOR[key] == empty
        assert scoped_vals({"turn_id": "t"}, key) == empty

def test_graph_state_declares_them_and_synthesis_concatenates():
    for key in NEW:
        assert key in st.GraphState.__annotations__
    merged = turn_scoped_concat(scoped("t", ["one"]), scoped("t", ["two"]))
    assert scoped_vals({"turn_id": "t", "analyst_synthesis": merged}, "analyst_synthesis") == ["one", "two"]

def test_invoke_graph_seeds_the_keys_from_the_turn(fake_graph):
    invoke_graph("sess-42", {"architect_message": "Build a churn deck"}, kind_loader=lambda f, s: "htmlit")
    state = fake_graph.calls[0]["state"]
    assert scoped_vals(state, "htmlit_deck") is True
    assert scoped_vals(state, "user_request") == "Build a churn deck"
    assert scoped_vals(state, "htmlit_saved") is None

def test_a_slides_deck_reads_false(fake_graph):
    invoke_graph("sess-42", {"architect_message": "x"}, kind_loader=lambda f, s: "slides")
    assert scoped_vals(fake_graph.calls[0]["state"], "htmlit_deck") is False

def test_the_loader_gets_the_session_factory_and_id(fake_graph):
    seen = []
    invoke_graph("sess-42", {}, kind_loader=lambda f, s: seen.append((f, s)) or "slides")
    assert seen == [(builder_module.get_session_local(), "sess-42")]

def test_invoke_graph_fails_closed_when_the_kind_lookup_fails(fake_graph):
    def boom(factory, sid):
        raise htmlit_deck.HtmlitKindUnavailableError("db down")
    with pytest.raises(htmlit_deck.HtmlitKindUnavailableError):
        invoke_graph("sess-42", {"architect_message": "x"}, kind_loader=boom)
    assert fake_graph.calls == []

def test_the_analyst_writes_the_message_it_hands_the_architect(graph_env):
    from src.services.graph.nodes import data_analyst_node
    from src.domain.skill_io import AnalystOutput
    graph_env.skills.set("data_analyst", AnalystOutput(outcome="missing_data", gap="none"))
    state = graph_env.state(architect_message="DATA REQUEST: churn")
    updates = data_analyst_node(state)
    merged = {**state, **updates}
    assert scoped_vals(merged, "analyst_synthesis") == [updates["architect_message"]]

def test_the_rounds_cap_writes_no_synthesis(graph_env):
    from src.services.graph.nodes import data_analyst_node, MAX_ANALYST_ROUNDS_PER_TURN
    state = graph_env.state(architect_message="DATA REQUEST: x")
    state["analyst_rounds"] = scoped(state["turn_id"], [{"answers": 1}] * MAX_ANALYST_ROUNDS_PER_TURN)
    updates = data_analyst_node(state)
    assert scoped_vals({**state, **updates}, "analyst_synthesis") == []
```

`AnalystOutput` is `src.domain.skill_io.AnalystOutput` (`skill_io.py:141`).

- [ ] **Step 2: Run them to confirm red**

Run: `uv run --no-sync pytest tests/unit/test_htmlit_graph_state.py -q`
Expected: FAIL (`TypeError: unexpected keyword argument 'kind_loader'`, missing keys).

- [ ] **Step 3: Implement**

`state.py`, in `_EMPTY_FOR`:

```python
    # html-it decks (see src/services/htmlit_deck.py). False, not None: the router's
    # html-it branch must read a bool on a turn that set nothing.
    "htmlit_deck":          False,
    "user_request":         "",
    "htmlit_saved":         None,
    "analyst_synthesis":    [],
    "htmlit_changes":       None,
```

and in `GraphState`: `htmlit_deck: Any`, `user_request: Any`, `htmlit_saved: Any`,
`analyst_synthesis: Annotated[Any, turn_scoped_concat]`, `htmlit_changes: Any`.

`builder.py`: `from src.services.htmlit_deck import load_deck_kind` at module level, the parameter
`kind_loader: Optional[Callable[[sessionmaker, str], str]] = None` after `root_loader`, and right after the root
load (`:346`):

```python
    # The deck's kind, read after the pin and the root and fail closed: a lookup
    # that cannot run raises HtmlitKindUnavailableError and the turn fails.
    deck_kind = (kind_loader or load_deck_kind)(get_session_local(), session_id)
```

Then in the state dict, next to `describe_only`:

```python
            "htmlit_deck": scoped(turn_id, deck_kind == "htmlit"),
            "user_request": scoped(turn_id, (initial or {}).get("architect_message") or ""),
            "htmlit_saved": scoped(turn_id, None),
```

`kind_loader or load_deck_kind` reads the module global at call time, so a fixture can patch
`builder_module.load_deck_kind`. Patch it in every unit fixture that replaces `builder_module.get_session_local`
with a fake factory: `monkeypatch.setattr(builder_module, "load_deck_kind", lambda factory, sid: "slides")`.
Find them with `grep -rln "get_session_local" tests/unit`; today that is `test_graph_builder.py` (`fake_graph`,
`:186`), `test_graph_nodes.py`, `test_generation_rollback.py`, `test_generation_fence_writers.py`,
`test_checkpointer.py`, `test_graph_gateway_mcp.py`, and `test_architect_stage_context.py`. A fixture that hands
`invoke_graph` a real factory over a real schema (for example `graph_env_threadsafe`) needs no patch: the real
loader reads that schema.

`nodes.py`, in `data_analyst_node`'s `updates` (`:6486`-`:6491`):
`"analyst_synthesis": scoped(turn_id, [architect_message]),`; at the rounds-cap return (`:6309`), add
`"analyst_synthesis": scoped(turn_id, []),`. Update the key-order assertion at `test_graph_nodes.py:1883` to
`["architect_message", "analyst_figures", "analyst_rounds", "analyst_synthesis"]`.

- [ ] **Step 4: Run the tests to confirm green**

Run: `uv run --no-sync pytest tests/unit/test_htmlit_graph_state.py tests/unit/test_graph_builder.py tests/unit/test_graph_nodes.py tests/unit/test_generation_rollback.py tests/unit/test_checkpointer.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/services/graph tests/unit
git -c commit.gpgSign=false commit -m "feat(htmlit): turn-scoped html-it keys, a kind loader, and the analyst synthesis

Co-authored-by: Isaac <no-reply@databricks.com>"
```

---

### Task 5: The architect on an html-it deck

**Models:** `test=opus impl=opus`

**Depends on:** 1, 3, 4.

**Files:**
- Modify: `src/services/htmlit_deck.py` (`architect_view`), `src/services/graph/nodes.py`
  (`architect_node` at `:4687`; `_plan_answer` at `:3156`; `_design_system_library` at `:1019`)
- Test: `tests/unit/test_htmlit_architect.py`

**Interfaces:**
- Consumes: `topics`, `load`, `story_in_message`, `htmlit_design_system_id` (Tasks 1, 3); state keys (Task 4).
- Produces:
  - `htmlit_deck.architect_view(story: dict, htmlit_design_system_id: int) -> DeckSpec`
  - `_plan_answer(..., htmlit: bool = False)` (keyword-only, default False)
  - architect updates on an html-it build or edit: `deck_spec` (dict), `htmlit_changes`
    (`scoped(turn_id, {"target_positions", "operations", "deck_changes"})`) on an edit, and the existing
    `architect_intent`, `architect_message`.

- [ ] **Step 1: Write the failing tests**

```python
import json, pathlib
import pytest
from src.domain.deck_spec import DeckSpec
from src.services import htmlit_deck
from src.services.graph.state import scoped_vals

FIX = pathlib.Path(__file__).parent / "fixtures" / "htmlit_stories"
STORIES = ["demo_example.json", "pov_example.json", "prototype_tested.json", "no_whole_say.json"]

@pytest.mark.parametrize("name", STORIES)
def test_architect_view_validates_and_mirrors_the_topics(name):
    story = json.loads((FIX / name).read_text())
    spec = htmlit_deck.architect_view(story, 7)
    DeckSpec.model_validate(spec.model_dump())
    topics = htmlit_deck.topics(story)
    assert [s.position for s in spec.slides] == list(range(len(topics)))
    assert [s.purpose for s in spec.slides] == [t.label for t in topics]
    assert spec.narrative_arc == [t.label for t in topics]
    assert spec.design_contract.design_system_id == 7
    assert spec.title == story["title"] and spec.call_to_action == story["next_step"]
    for s, t in zip(spec.slides, topics):
        assert s.content_brief == (t.whole_say or t.settled_say or "")

def test_architect_view_of_a_minimal_story():
    """Review Focus 2: only the schema's required fields, no key numbers and no deck block."""
    story = json.loads((FIX / "pov_example.json").read_text())
    story.pop("key_numbers", None)
    story.pop("deck", None)
    assert htmlit_deck.check_story(story).ok
    spec = htmlit_deck.architect_view(story, 7)
    DeckSpec.model_validate(spec.model_dump())
    assert spec.resolved_data.figures == []
    assert spec.argument == story["title"]
    assert len(spec.slides) == htmlit_deck.topic_count(story) > 0

def test_a_key_number_without_a_source_is_attributed_to_the_story():
    story = json.loads((FIX / "demo_example.json").read_text())
    first = next(k for k in story["key_numbers"] if not k.get("source"))
    spec = htmlit_deck.architect_view(story, 7)
    fig = next(f for f in spec.resolved_data.figures if f.key == first["label"])
    assert fig.value == first["value"] and fig.source == "html-it story"

def test_topic_three_resolves_to_position_two(architect_harness):
    run = architect_harness(htmlit=True, story="pov_example.json", message="Change topic 3 to lead with cost")
    payload = run.payload
    assert payload["committed_slide_count"] == htmlit_deck.topic_count(run.story)
    assert any(r.get("position") == 2 for r in payload["slide_references"])
    assert payload["stage_slide"] is None
    assert payload["design_system_library"] == []

def test_plan_answer_never_refuses_in_htmlit_mode(architect_harness):
    run = architect_harness(htmlit=True, story="pov_example.json",
                            answer={"intent": "edit", "target_positions": [99], "operations": [{"op": "delete", "position": 99}]})
    assert run.updates["architect_intent"] == "edit"
    assert run.model_calls == 1                   # no ask-again

def test_the_image_tool_is_not_bound(architect_harness):
    run = architect_harness(htmlit=True, story="pov_example.json", image_generation_available=True)
    assert run.image_tool_bound is False

def test_an_edit_reaches_the_story_writer_with_no_slide_or_deck_writes(architect_harness):
    run = architect_harness(htmlit=True, story="pov_example.json",
                            answer={"intent": "edit", "target_positions": [2],
                                    "operations": [{"op": "insert", "position": 1}], "deck_changes": {"title": "New"}})
    changes = scoped_vals(run.state_after, "htmlit_changes")
    assert changes == {"target_positions": [2], "operations": [{"op": "insert", "position": 1}], "deck_changes": {"title": "New"}}
    assert run.session_slides_written == 0
    assert run.write_deck_level_columns_calls == 0
    assert "title" not in run.updates and "brand" not in run.updates
    assert run.build_or_edit_say_calls == 0       # the say at :5437
    assert run.say_calls == 1                     # the one early-return say

def test_a_build_puts_the_answer_spec_with_genie_figures(architect_harness):
    run = architect_harness(htmlit=True, story=None, answer={"intent": "build"}, genie_figures=[{"key": "Churn", "value": "4%"}])
    spec = run.updates["deck_spec"]
    assert isinstance(spec, DeckSpec)                       # GraphState.deck_spec is Optional[DeckSpec] (state.py:221)
    assert any(f.key == "Churn" for f in spec.resolved_data.figures)

def test_a_pasted_story_makes_no_model_call(architect_harness):
    story = json.loads((FIX / "pov_example.json").read_text())
    run = architect_harness(htmlit=True, story=None, message="```json\n" + json.dumps(story) + "\n```")
    assert run.model_calls == 0
    assert run.updates["architect_intent"] == "build"
    assert run.said == ["Building the deck from the story you gave."]

def test_slides_decks_are_unchanged_and_never_see_the_htmlit_row(architect_harness):
    run = architect_harness(htmlit=False, story=None, answer={"intent": "build"})
    htmlit_id = htmlit_deck.htmlit_design_system_id()
    assert htmlit_id is not None
    assert all(d["design_system_id"] != htmlit_id for d in run.payload["design_system_library"])
    assert run.went_through_full_build_path
```

`architect_harness` is a fixture in this file built on `graph_env` (`tests/unit/conftest_graph.py:480`),
which gives a real in-memory schema with the seeded html-it row, a `SkillStub` runtime
(`graph_env.skills.set("architect", output)`, `graph_env.skills.calls_for("architect")`), and patched
`get_db_session` in the graph modules. The harness also patches `src.core.database.get_db_session` with
`conftest_graph._fake_db(graph_env.factory)`, because `htmlit_deck` imports it lazily from there. It builds the
architect's answer with the `architect_build` / `make_spec` helpers the existing architect tests use
(`test_graph_nodes.py:300`). It seeds `htmlit_deck` and `user_request` through `scoped`, stores the
named fixture story with `htmlit_deck.save` when given, and records: the payload sent to the model,
`model_calls`, whether `_ImageToolPass` was constructed, the updates, the say calls (and separately the
build-or-edit say), `session_slides` rows written, and `write_deck_level_columns` calls (patched). Its
results are the assertions above; do not loosen them to fit the harness.

- [ ] **Step 2: Run them to confirm red**

Run: `uv run --no-sync pytest tests/unit/test_htmlit_architect.py -q`
Expected: FAIL.

- [ ] **Step 3: Implement `architect_view`**

```python
def architect_view(story: dict, htmlit_design_system_id: int):
    from src.domain.deck_spec import DeckSpec, DesignContractRef, ResolvedData, ResolvedFigure, SlideSpec
    ts = topics(story)
    deck = story.get("deck") or {}
    figures = [ResolvedFigure(key=k["label"], value=k["value"], source=k.get("source") or "html-it story")
               for k in (story.get("key_numbers") or [])]
    return DeckSpec(
        title=story["title"], audience=story["audience"], purpose=story["decision"],
        argument=deck.get("headline") or story["title"], call_to_action=story["next_step"],
        narrative_arc=[t.label for t in ts],
        design_contract=DesignContractRef(design_system_id=htmlit_design_system_id),
        resolved_data=ResolvedData(synthesis="", figures=figures, gaps=[]),
        slides=[SlideSpec(position=i, purpose=t.label, content_brief=t.whole_say or t.settled_say or "",
                          assumes="", hands_off="", data_references=[]) for i, t in enumerate(ts)],
    )
```

These names are the real ones (`src/domain/deck_spec.py:42`-`:178`): `ResolvedFigure(key, value, source)` takes strings, and the schema makes `key_numbers[].value` a string (`demo_story.schema.json:102`-`:104`), so no conversion is needed. `title`, `audience`, `decision` and `next_step` are required strings in the schema. `DeckSpec` validates a non-empty title and unique slide positions.

- [ ] **Step 4: Implement html-it mode in `architect_node`**

At the top of the node, after `turn_id` is known:

```python
    htmlit = bool(scoped_vals(state, "htmlit_deck"))
    htmlit_story = None
    htmlit_ds_id = None
    if htmlit:
        loaded = htmlit_deck.load(session_id)            # fail closed: a read error fails the turn
        htmlit_story = loaded["story"] if loaded else None
        htmlit_ds_id = htmlit_deck.htmlit_design_system_id()
        pasted = htmlit_deck.story_in_message(scoped_vals(state, "user_request"))
        if pasted is not None:
            message = "Building the deck from the story you gave."
            _say_architect_message(state, message, "build", metadata=None)
            return {"architect_intent": "build", "architect_message": message,
                    "target_positions": None, "fix_target": None, "error_state": None}
```

Then, at the payload (`:4859`-`:4910`), when `htmlit`:

- `persisted_spec_dict = htmlit_deck.architect_view(htmlit_story, htmlit_ds_id).model_dump() if htmlit_story else None`
  in place of `read_deck_spec(session_id)`, and `prior_spec` from it;
- `committed_positions = range(htmlit_deck.topic_count(htmlit_story)) if htmlit_story else []`, so
  `committed_slide_count` is the topic count and `architect_slide_payload` gets positions `0..n-1`, with
  `slide_rows=[]` and `stage_slide=None`;
- `"design_system_library": [] if htmlit else [d for d in _design_system_library() if d["design_system_id"] != htmlit_deck.htmlit_design_system_id()]`
  (`_design_system_library` returns `{"design_system_id", "name", "description", "is_default", "templates"}` per
  row, `nodes.py:1091`-`:1100`);
- the image tool: `images = (... ) if not describe_only and not htmlit and _image_generation_available() else None` (`:4959`).

Pass `htmlit=htmlit` to `_plan_answer`, and in `_plan_answer` change the non-build return condition
(`:3223`) to `if intent not in ("build", "edit") or htmlit:`.

At the early return (`:5186`), change the condition to `if intent not in ("build", "edit") or htmlit:`,
and inside it, before `_say_architect_message`, add:

```python
        if htmlit and intent in ("build", "edit"):
            spec_out = spec if spec is not None else (
                htmlit_deck.architect_view(htmlit_story, htmlit_ds_id) if htmlit_story else None)
            if spec_out is not None:
                genie_figures = _code_owned_genie_figures(state, prior_spec)
                if genie_figures:
                    spec_out = _with_genie_figures(spec_out, genie_figures)
                updates["deck_spec"] = spec_out          # a DeckSpec, as nodes.py:5657 writes it
            if intent == "edit":
                updates["htmlit_changes"] = scoped(turn_id, {
                    "target_positions": list(out.target_positions or []),
                    "operations": [o.model_dump() if hasattr(o, "model_dump") else o for o in (out.operations or [])],
                    "deck_changes": (out.deck_changes.model_dump() if hasattr(out.deck_changes, "model_dump") else out.deck_changes),
                })
```

These are the real call shapes (`nodes.py:5227`-`:5232`): `_code_owned_genie_figures(state, prior_spec)` and
`_with_genie_figures(spec, figures)`. `deck_spec` is declared `Optional[DeckSpec]` (`state.py:221`). The
existing `ask_data` handling inside the branch stays as it is.

- [ ] **Step 5: Run the tests to confirm green**

Run: `uv run --no-sync pytest tests/unit/test_htmlit_architect.py tests/unit/test_graph_nodes.py -q`
Expected: PASS, with every existing architect test unchanged.

- [ ] **Step 6: Commit**

```bash
git add src/services/htmlit_deck.py src/services/graph/nodes.py tests/unit/test_htmlit_architect.py
git -c commit.gpgSign=false commit -m "feat(htmlit): architect html-it mode sees topics as slides and returns early

Co-authored-by: Isaac <no-reply@databricks.com>"
```

---

### Task 6: `AgentRuntime.run_code_owned_prompt` and `prompt_owner`

**Models:** `test=opus impl=opus`

**Depends on:** none.

**Files:**
- Modify: `src/services/agent_runtime.py` (new method beside `run`, `:1061`; a private keyword on
  `_run_resolved`, `:1238`), `src/services/agent_runtime_identity.py` (`AgentInvocationIdentity`, `:14`)
- Test: `tests/unit/test_agent_runtime.py` (extend `test_run_published_baseline_resolves_exactly_as_run_does`,
  `:1679`), `tests/unit/test_htmlit_runtime.py`

**Interfaces:**
- Consumes: nothing from earlier tasks.
- Produces:
  - `AgentInvocationIdentity.prompt_owner: str | None = None` (last field, defaulted)
  - `AgentRuntime.run_code_owned_prompt(self, agent_key: str, graph_release_id: int, prompt: str, schema: type[BaseModel], assembly_context: AgentAssemblyContext) -> AgentInvocationResult`;
    `result.output` is an instance of `schema`
  - an answer that does not validate against `schema` raises `AgentOutputValidationError`
    (`agent_schema_registry.py:361`), the type `run` raises for an invalid answer

How the code-owned path differs from `run`, and only this: the definition is resolved by `run`'s exact
role check and loader try/except; its content is validated and its protected bundle resolved as
`_run_resolved` does (`:1248`-`:1266`); then the registry's `compose` and the `PromptAssembler.assemble` step are
skipped. The prompt and the schema are the arguments. The model configuration is the definition's own
`saved_model_configuration(content.model)` (`:228`, `:1301`). The identity carries `prompt_owner="htmlit"`. The
answer is validated with `schema.model_validate(...)`, not `self._schema_registry.validate_output` (`:1371`),
because the registry composes only the seven roles' schemas; a pydantic `ValidationError` is re-raised as
`AgentOutputValidationError`.

- [ ] **Step 1: Write the failing tests**

In `tests/unit/test_agent_runtime.py`, extend the AST test at `:1679`:

```python
    assert resolution(AgentRuntime.run_code_owned_prompt) == resolution(AgentRuntime.run)
```

`tests/unit/test_htmlit_runtime.py`:

```python
from types import SimpleNamespace
from typing import Any
import pytest
from pydantic import BaseModel
from src.services.agent_runtime import (
    AgentAssemblyContext, AgentRuntime, ModelProviderUnavailableError, UnknownAgentKeyError,
    saved_model_configuration,
)
from src.services.agent_runtime_identity import RecordingAgentInvocationIdentitySink
from src.services.agent_schema_registry import AgentOutputValidationError
from src.services.graph_definition_manifest import load_graph_v1_manifest, definition_content_hash
from src.services.persisted_graph_release import PinnedInvocationEndpointError, ResolvedDefinition

class StoryAnswer(BaseModel):
    story: dict[str, Any]

class FakeAdapter:
    def __init__(self, answer=None, unavailable=False):
        self.answer, self.unavailable, self.calls = answer, unavailable, []
    def invoke(self, *, agent_key, configuration, schema, prompt):
        self.calls.append(SimpleNamespace(agent_key=agent_key, configuration=configuration, schema=schema, prompt=prompt))
        if self.unavailable:
            raise ModelProviderUnavailableError("endpoint down")
        return self.answer

def _runtime(adapter):
    content = next(d for d in load_graph_v1_manifest().definitions if d.agent_key == "builder")
    loader = SimpleNamespace(resolve=lambda graph_release_id, agent_key: ResolvedDefinition(
        graph_version=3, graph_release_id=graph_release_id, agent_key=agent_key,
        agent_definition_revision_id=41, content_hash=definition_content_hash(content), content=content))
    sink = RecordingAgentInvocationIdentitySink()
    return AgentRuntime(persisted_release_loader=loader, model_adapter=adapter, identity_sink=sink), sink, content

CTX = AgentAssemblyContext(False, root_session_id="owner", actor_session_id="actor")

def test_it_uses_the_pinned_builder_config_and_records_prompt_owner():
    adapter = FakeAdapter(answer=StoryAnswer(story={"title": "x"}))
    rt, sink, content = _runtime(adapter)
    result = rt.run_code_owned_prompt("builder", 11, "PROMPT", StoryAnswer, CTX)
    [call] = adapter.calls
    assert call.prompt == "PROMPT" and call.schema is StoryAnswer and call.agent_key == "builder"
    assert call.configuration == saved_model_configuration(content.model)
    [identity] = sink.calls
    assert (identity.agent_key, identity.graph_release_id, identity.agent_definition_revision_id) == ("builder", 11, 41)
    assert identity.prompt_owner == "htmlit"
    assert (identity.root_session_id, identity.actor_session_id) == ("owner", "actor")
    assert isinstance(result.output, StoryAnswer) and result.output.story == {"title": "x"}

def test_every_other_call_records_no_prompt_owner():
    from tests.fixtures.deterministic_model_adapter import DeterministicFakeModelAdapter
    rt, sink, _ = _runtime(DeterministicFakeModelAdapter())
    rt.run("builder", 11, {"message": "m"}, AgentAssemblyContext(False))
    assert sink.calls[-1].prompt_owner is None

def test_an_unknown_key_is_refused_before_resolution():
    rt, sink, _ = _runtime(FakeAdapter())
    with pytest.raises(UnknownAgentKeyError):
        rt.run_code_owned_prompt("story_writer", 11, "P", StoryAnswer, CTX)
    assert sink.calls == []

def test_provider_unavailable_maps_to_pinned_endpoint_error():
    rt, _, _ = _runtime(FakeAdapter(unavailable=True))
    with pytest.raises(PinnedInvocationEndpointError):
        rt.run_code_owned_prompt("builder", 11, "P", StoryAnswer, CTX)

def test_an_answer_that_does_not_validate_raises_the_runtime_s_output_error():
    class NotAStory(BaseModel):
        story: str
    rt, _, _ = _runtime(FakeAdapter(answer=NotAStory(story="not an object")))
    with pytest.raises(AgentOutputValidationError):
        rt.run_code_owned_prompt("builder", 11, "P", StoryAnswer, CTX)
```

The imports match `tests/unit/test_agent_runtime.py:43`-`:56`, and `_runtime` is that file's
`_baseline_runtime` (`:1692`) with the builder's content. Pre-pass: confirm at
`tests/fixtures/deterministic_model_adapter.py` that `DeterministicFakeModelAdapter` answers a `builder` call
whose payload is `{"message": "m"}`; if it needs more keys, use the payload the existing builder runtime tests pass.

- [ ] **Step 2: Run them to confirm red**

Run: `uv run --no-sync pytest tests/unit/test_htmlit_runtime.py tests/unit/test_agent_runtime.py -q -k "code_owned or resolves_exactly or prompt_owner or story"`
Expected: FAIL (`AttributeError: run_code_owned_prompt`).

- [ ] **Step 3: Implement**

`agent_runtime_identity.py`, last field of `AgentInvocationIdentity`:

```python
    # Set only by ``AgentRuntime.run_code_owned_prompt``: the prompt was not the
    # definition's, so the revision and hash name the definition whose endpoint and
    # limits the call used, and this names whose prompt it was.
    prompt_owner: str | None = None
```

`agent_runtime.py`: `run_code_owned_prompt` is `run` with the same two top-level statements (the role check
`if` and the loader `try`), copied verbatim, and a final
`return self._run_resolved(definition, {}, assembly_context, _code_owned=(prompt, schema))`. In `_run_resolved`
add the keyword-only `_code_owned: tuple[str, type[BaseModel]] | None = None` and, when it is set:

1. inside the existing `try`, keep the content validation, the role match, `schema_contract_identity`, the
   v1 overlay check, and `resolve_bundle`; skip `self._schema_registry.compose(...)` and
   `self._prompt_assembler.assemble(...)`;
2. `prompt = _code_owned[0]`; the adapter gets `schema=_code_owned[1]`; the identity is built with
   `prompt_owner="htmlit"`; a set `toolset` raises `TypeError("a code-owned prompt runs no tools")`;
3. the callback returns
   `ValidatedAgentOutput(canonical_output=_validated(schema, provider_output), additional_fields={})`, where
   `_validated` does `schema.model_validate(provider_output.model_dump(mode="python"))` and turns a
   `ValidationError` into
   `AgentOutputValidationError((_runtime_issue("output_invalid_canonical_field", "Output contains an invalid canonical field."),))`
   (import `_runtime_issue` from `agent_schema_registry`, `:379`);
4. the diagnostics carry `assembled_prompt=prompt`, `assembly_stages=()`, and the resolved
   `schema_contract` and `protected_prompt`.

Every `run` path is unchanged: with `_code_owned=None` the method runs exactly as before.

The AST call-site guards (`TestAgentRuntimeSeam` at `test_graph_nodes.py:285` and
`TestNoCallSiteMayTraceBlank` at `:6556`) scan only `nodes.py` for `.run(`, so they neither see nor count the
new method. Task 8 adds the matching guard for `story_writer.py`.

- [ ] **Step 4: Run the tests to confirm green**

Run: `uv run --no-sync pytest tests/unit/test_htmlit_runtime.py tests/unit/test_agent_runtime.py tests/unit/test_graph_nodes.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/services/agent_runtime.py src/services/agent_runtime_identity.py tests/unit
git -c commit.gpgSign=false commit -m "feat(runtime): run_code_owned_prompt with prompt_owner on the call record

Co-authored-by: Isaac <no-reply@databricks.com>"
```

---

### Task 7: The save transaction, the snapshot, and the rollback

**Models:** `test=opus impl=opus`

**Depends on:** 1, 3.

**Files:**
- Modify: `src/services/htmlit_deck.py` (`save_story`), `src/database/models/generation_snapshot.py`
  (`htmlit_deck_json`, beside `:24`-`:38`), `src/core/database.py` (`_migrate_generation_snapshot_htmlit(conn,
  inspector, schema, _qual, is_sqlite)`, called right after `_migrate_generation_snapshots(conn, schema)`, `:671`),
  `src/services/generation_rollback.py` (`take_generation_snapshot` `:183`; `_restore_deck` `:436`, before the
  early return at `:453`)
- Test: `tests/unit/test_htmlit_storage.py`

**Interfaces:**
- Consumes: `HtmlitDeck`, `_owner`, `_write`, `topic_count` (Task 1).
- Produces:
  - `htmlit_deck.save_story(session_id: str, story: dict, *, graph_release_id: int | None) -> int` (the new
    story version). `session_id` is the acting session (owner or contributor); `graph_release_id` is its
    persisted pin (`state["graph_release_id"]` in a turn).
  - `GenerationSnapshot.htmlit_deck_json` (Text, nullable): the JSON of `{"story_json": str, "version": int}`, or NULL

The real attribution call (`shared_deck_attribution.py:64`-`:74`) needs `requesting_session` (the acting
`UserSession`), `deck_owner`, `deck` (the owner's `SessionSlideDeck`), `actor=MutationActor(session_id,
graph_release_id)`, `operation`, `object_type`, and `object_id`. It checks that the actor's persisted pin equals
`graph_release_id`. `SharedDeckMutationEvent.actor_session_id` is the acting session's integer primary key
(`session.py:479`).

- [ ] **Step 1: Write the failing tests**

```python
import json, pathlib
from src.api.services.session_manager import get_session_manager
from src.services import htmlit_deck
from tests.unit.test_generation_rollback import (  # noqa: F401  (env is the fixture)
    RollbackResult, env, in_turn, press_enter, roll_back,
)

FIX = pathlib.Path(__file__).parent / "fixtures" / "htmlit_stories"
POV = json.loads((FIX / "pov_example.json").read_text())

def _pin(env, sid):
    return env.session_row(sid)["graph_release_id"]

def _events(env, owner_sid):
    pk = env.pk(owner_sid)
    return [e for e in env.tables()["shared_deck_mutation_event"] if e["root_session_id"] == pk]

def _first_turn(env, sid, story=POV):
    rid = press_enter(env, sid)
    with in_turn(rid):
        version = htmlit_deck.save_story(sid, story, graph_release_id=_pin(env, sid))
    return rid, version

def test_save_story_writes_story_deck_row_and_mutation_together(env):
    sid = env.new_session(created_by="owner@x", title="t")
    _, version = _first_turn(env, sid)
    assert version == 1
    deck = env.deck_row(sid)
    assert deck["title"] == POV["title"] and deck["slide_count"] == htmlit_deck.topic_count(POV)
    assert env.slide_htmls(sid) == []
    [event] = _events(env, sid)
    assert (event["operation"], event["object_type"], event["actor_session_id"]) == ("save_deck", "deck", env.pk(sid))

def test_a_stopped_turn_cannot_save(env):
    sid = env.new_session(created_by="owner@x", title="t")
    rid = press_enter(env, sid)
    assert roll_back(rid, "cancelled", None, True) == RollbackResult.ROLLED_BACK
    with in_turn(rid):
        try:
            htmlit_deck.save_story(sid, POV, graph_release_id=_pin(env, sid))
        except Exception as exc:
            assert type(exc).__name__ == "TurnFencedError"
        else:
            raise AssertionError("a stopped turn saved its story")
    assert htmlit_deck.load(sid) is None and env.deck_row(sid) is None

def test_contributor_save_lands_on_the_owner_and_is_attributed(env):
    """Review Focus 3. Outside a turn, as the rollback suite's foreign_edit does (no request id, no fence)."""
    owner = env.new_session(created_by="owner@x", title="t")
    htmlit_deck.save_story(owner, POV, graph_release_id=_pin(env, owner))
    contrib = env.contributor(owner)
    htmlit_deck.save_story(contrib, dict(POV, title="Theirs"), graph_release_id=_pin(env, contrib))
    assert htmlit_deck.load(owner)["version"] == 2
    assert htmlit_deck.load(contrib)["story"]["title"] == "Theirs"
    assert _events(env, owner)[-1]["actor_session_id"] == env.pk(contrib)

def test_stop_after_save_on_a_first_build_removes_story_and_deck_row(env):
    sid = env.new_session(created_by="owner@x", title="t")
    rid, _ = _first_turn(env, sid)
    assert roll_back(rid, "cancelled", None, True) == RollbackResult.ROLLED_BACK
    assert htmlit_deck.load(sid) is None
    assert env.deck_row(sid) is None

def test_stop_after_save_on_an_edit_returns_the_previous_story(env):
    sid = env.new_session(created_by="owner@x", title="t")
    htmlit_deck.save_story(sid, POV, graph_release_id=_pin(env, sid))     # an earlier, finished build
    rid = press_enter(env, sid)
    with in_turn(rid):
        htmlit_deck.save_story(sid, dict(POV, title="Revised"), graph_release_id=_pin(env, sid))
    assert roll_back(rid, "cancelled", None, True) == RollbackResult.ROLLED_BACK
    back = htmlit_deck.load(sid)
    assert back["story"]["title"] == POV["title"] and back["version"] == 1

def test_a_foreign_contributor_save_refuses_the_stop(env):
    owner = env.new_session(created_by="owner@x", title="t")
    rid, _ = _first_turn(env, owner)
    contrib = env.contributor(owner)
    htmlit_deck.save_story(contrib, dict(POV, title="Theirs"), graph_release_id=_pin(env, contrib))
    assert roll_back(rid, "cancelled", None, True) == RollbackResult.REFUSED_FOREIGN_CHANGE
```

The `env` fixture routes `src.core.database.get_session_local` onto its engine
(`test_generation_rollback.py:243`), so `htmlit_deck`'s lazy `get_db_session` import lands there too. The event
table is `shared_deck_mutation_event` (`session.py:458`); `_events` reads it through `env.tables()`.

- [ ] **Step 2: Run them to confirm red**

Run: `uv run --no-sync pytest tests/unit/test_htmlit_storage.py -q`
Expected: FAIL (`AttributeError: save_story`).

- [ ] **Step 3: Implement the save**

```python
def save_story(session_id: str, story: dict, *, graph_release_id) -> int:
    from src.api.services.session_manager import get_session_manager
    from src.core.database import get_db_session
    from src.database.models import SessionSlideDeck
    from src.services.generation_fence import fence_turn_write
    from src.services.shared_deck_attribution import MutationActor, record_shared_deck_mutation

    with get_db_session() as db:
        fence_turn_write(db)
        manager = get_session_manager()
        session = manager._get_session_or_raise(db, session_id)
        owner = manager._get_deck_owner_session(db, session)
        version = _write(db, owner.id, story)
        deck = owner.slide_deck
        if deck is None:
            deck = SessionSlideDeck(session_id=owner.id, html_content="", slide_count=0, version=1)
            db.add(deck)
            db.flush()
        deck.title = story.get("title") or deck.title
        deck.slide_count = topic_count(story)
        record_shared_deck_mutation(
            db,
            requesting_session=session,
            deck_owner=owner,
            deck=deck,
            actor=MutationActor(session_id, graph_release_id),
            operation="save_deck",
            object_type="deck",
            object_id=None,
        )
        return version
```

This mirrors `SlideWriter` (`slide_repository.py:214`-`:288`): the fence first, the owner hop, a minimal deck row
created when there is none (`:218`-`:225`), and the evidence inside the same transaction.

- [ ] **Step 4: Implement the snapshot and the restore**

Add `htmlit_deck_json = Column(Text, nullable=True)` to `GenerationSnapshot`, holding `json.dumps(...)` as the
model's other snapshot columns do (`deck_columns_json`, `slide_rows_json`, `generation_snapshot.py:30`-`:32`), and
the migration, in the sibling shape of `_migrate_session_slide_speaker_notes` (`database.py:1574`):

```python
def _migrate_generation_snapshot_htmlit(conn, inspector, schema, _qual, is_sqlite) -> None:
    """Add ``generation_snapshots.htmlit_deck_json`` (nullable, idempotent)."""
    from sqlalchemy import text

    try:
        cols = {c["name"] for c in inspector.get_columns("generation_snapshots", schema=schema)}
    except Exception:
        return
    if not cols or "htmlit_deck_json" in cols:
        return
    conn.execute(text(f"ALTER TABLE {_qual('generation_snapshots')} ADD COLUMN htmlit_deck_json TEXT NULL"))
```

The table is `generation_snapshots` (`generation_snapshot.py:22`). The inspector was taken before
`_migrate_generation_snapshots` created the table on an old install; there `cols` is empty and `create_all` of
the model already includes the column, so returning is right.

`take_generation_snapshot` (`:183`): after `owner` is resolved (`:194`), read the owner's `HtmlitDeck` row and pass
`htmlit_deck_json=json.dumps({"story_json": row.story_json, "version": row.version})` (or None) to the snapshot it
builds.

`_restore_deck` (`:436`): as its **first** statements, before the slide delete and the
`if not snapshot.deck_present:` early return (`:453`):

```python
    from src.database.models import HtmlitDeck

    row = db.query(HtmlitDeck).filter(HtmlitDeck.session_id == owner.id).first()
    saved = json.loads(snapshot.htmlit_deck_json) if snapshot.htmlit_deck_json else None
    if saved is None:
        if row is not None:
            db.delete(row)
    else:
        if row is None:
            row = HtmlitDeck(session_id=owner.id)
            db.add(row)
        row.story_json, row.version = saved["story_json"], saved["version"]
    db.flush()
```

The existing restore then removes the deck row the turn created (the snapshot had no deck), as it does for a
slides deck. `_foreign_change_since` (`:384`) reads every event after the watermark whose actor is not the turn's,
with no operation filter, so a contributor's `save_deck` refuses the stop with no change.

- [ ] **Step 5: Run the tests to confirm green**

Run: `uv run --no-sync pytest tests/unit/test_htmlit_storage.py tests/unit/test_generation_rollback.py -q`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add src tests/unit/test_htmlit_storage.py
git -c commit.gpgSign=false commit -m "feat(htmlit): fenced story save, snapshot column, and rollback restore

Co-authored-by: Isaac <no-reply@databricks.com>"
```

---

### Task 8: The story writer node, its routing, and its progress phases

**Models:** `test=opus impl=opus`

**Depends on:** 1, 4, 5, 6, 7.

**Files:**
- Create: `src/services/graph/story_writer.py`
- Modify: `src/services/htmlit_deck.py` (`build_prompt(payload, errors)`, `WRITE_RULES`, `REVISE_RULES`,
  `StoryAnswer`), `src/services/graph/routers.py` (`architect_router`), `src/services/graph/builder.py`
  (`build_graph`: node, edge map, `story_writer → END`; module docstring "Six nodes" → seven, `:18`),
  `src/services/graph/progress.py` (`TurnPhase`, `PHASE_RANK`)
- Test: `tests/unit/test_htmlit_story_writer.py`, `tests/unit/test_graph_routers.py` (extend),
  `tests/unit/test_graph_builder.py` (the topology tests, `:46`-`:77`)

**Interfaces:**
- Consumes: `check_story`, `save_story`, `load`, `story_in_message`, `topic_count`, `HtmlitStoryNotBuiltError`
  (Tasks 1, 7); state keys (Task 4); `run_code_owned_prompt` (Task 6); `_turn_analyst_figures` (`nodes.py:3605`),
  `_assembly_context` (`nodes.py:269`).
- Produces:
  - `story_writer.story_writer_node(state: dict) -> dict` (updates `htmlit_saved = scoped(turn_id, True)` on a save)
  - `story_writer.story_payload(state: dict, current: dict | None) -> dict` with keys `request`, `outline`,
    `changes`, `data`, `architect_message`, `current_story`
  - `htmlit_deck.StoryAnswer` (pydantic, `story: dict[str, Any]`)
  - `htmlit_deck.build_prompt(payload: dict, errors: list[str] | None = None) -> str`
  - `TurnPhase.WRITING_STORY = "writing_story"` (rank 3), `TurnPhase.BUILDING_DECK = "building_deck"` (rank 4)
  - `architect_router` returns `"story_writer"` for a foreman destination on an html-it deck.

- [ ] **Step 1: Write the failing tests**

```python
import json, pathlib, copy
import pytest
from src.services import htmlit_deck
from src.services.graph import story_writer as sw
from src.services.graph.state import scoped, scoped_vals
from src.services.graph.progress import TurnPhase, PHASE_RANK

FIX = pathlib.Path(__file__).parent / "fixtures" / "htmlit_stories"
POV = json.loads((FIX / "pov_example.json").read_text())

def test_new_phases_rank_after_the_existing_ones():
    assert PHASE_RANK[TurnPhase.WRITING_STORY] == 3 and PHASE_RANK[TurnPhase.BUILDING_DECK] == 4

def test_write_saves_replies_and_reports_both_phases(writer_env):
    run = writer_env.run(answers=[{"story": POV}], intent="build")
    assert run.updates["htmlit_saved"] == scoped(run.turn_id, True)
    assert htmlit_deck.load(run.session_id)["version"] == 1
    assert run.phases == [TurnPhase.WRITING_STORY, TurnPhase.BUILDING_DECK]
    [reply] = run.replies
    assert reply.text.startswith(f"Wrote the story and built the html-it deck: {htmlit_deck.topic_count(POV)} topics.")
    assert reply.message_type == "llm_response" and reply.after_architect_message
    assert run.renamed is False and run.save_points_minted == 0

def test_revise_says_revised(writer_env):
    writer_env.store(POV)
    run = writer_env.run(answers=[{"story": dict(POV, title="New")}], intent="edit")
    assert run.replies[0].text.startswith("Revised the story and rebuilt the html-it deck:")
    assert htmlit_deck.load(run.session_id)["version"] == 2

def test_a_schema_error_gets_one_retry_with_the_errors(writer_env):
    run = writer_env.run(answers=[{"story": {"title": "x"}}, {"story": POV}], intent="build")
    assert run.model_calls == 2
    assert "did not build" in run.prompts[1] and "story" in run.prompts[1]

def test_gaps_get_one_retry_then_save_and_list(writer_env):
    no_ws = json.loads((FIX / "no_whole_say.json").read_text())
    run = writer_env.run(answers=[{"story": no_ws}, {"story": no_ws}], intent="build")
    assert run.model_calls == 2
    assert htmlit_deck.load(run.session_id) is not None
    assert "whole-slide" in run.replies[0].text

def test_a_stray_whole_say_key_gets_a_retry(writer_env):
    stray = copy.deepcopy(POV); stray["deck"]["whole_say"]["ghost"] = "x"
    run = writer_env.run(answers=[{"story": stray}, {"story": POV}], intent="build")
    assert run.model_calls == 2 and "ghost" in run.prompts[1]

@pytest.mark.parametrize("mutate", [
    lambda s: s["products"][0].__setitem__("docs", "javascript:alert(1)") if s.get("products") else s.__setitem__("decision", "javascript:alert(1)"),
    lambda s: s.__setitem__("decision", "javascript:alert(1)"),
])
def test_a_bad_url_after_the_retry_fails_and_keeps_the_stored_deck(writer_env, mutate):
    writer_env.store(POV)
    bad = copy.deepcopy(POV); mutate(bad)
    with pytest.raises(htmlit_deck.HtmlitStoryNotBuiltError) as exc:
        writer_env.run(answers=[{"story": bad}, {"story": bad}], intent="edit")
    assert str(exc.value).startswith("html-it's builder reported:")
    assert htmlit_deck.load(writer_env.session_id)["version"] == 1

def test_change_topic_three_end_to_end(writer_env):
    writer_env.store(POV)
    before = htmlit_deck.topics(POV)
    changed = copy.deepcopy(POV)
    third_id = before[2].id
    changed["deck"].setdefault("whole_say", {})[third_id] = "A new whole-slide script for the third topic."
    run = writer_env.run(answers=[{"story": changed}], intent="edit",
                         htmlit_changes={"target_positions": [2], "operations": [], "deck_changes": None})
    sent = run.payloads[0]
    assert sent["changes"]["target_positions"] == [2]
    after = htmlit_deck.topics(htmlit_deck.load(run.session_id)["story"])
    assert after[2] != before[2]
    assert [t for i, t in enumerate(after) if i != 2] == [t for i, t in enumerate(before) if i != 2]

def test_a_pasted_story_makes_no_model_call_and_a_bad_one_saves_nothing(writer_env):
    run = writer_env.run(answers=[], intent="build", user_request="```json\n" + json.dumps(POV) + "\n```")
    assert run.model_calls == 0 and htmlit_deck.load(run.session_id)["version"] == 1
    writer_env2 = writer_env.fresh()
    with pytest.raises(htmlit_deck.HtmlitStoryNotBuiltError):
        writer_env2.run(answers=[], intent="build", user_request=json.dumps({"title": "x", "story": {}}))
    assert htmlit_deck.load(writer_env2.session_id) is None

def test_the_payload_carries_request_outline_data_and_current(writer_env):
    writer_env.store(POV)
    run = writer_env.run(answers=[{"story": POV}], intent="edit", analyst_synthesis=["Genie said churn is 4%"],
                         analyst_figures=[{"key": "Churn", "value": "4%", "source": "Genie"}])
    p = run.payloads[0]
    assert p["request"] == run.user_request
    assert p["current_story"] == POV
    assert "Genie said churn is 4%" in p["data"]["synthesis"]
    assert p["data"]["figures"][0]["key"] == "Churn"

def test_an_answer_without_a_story_object_gets_the_retry(writer_env):
    """Review Focus 5."""
    from src.services.agent_schema_registry import AgentOutputValidationError
    run = writer_env.run(answers=[AgentOutputValidationError(()), {"story": POV}], intent="build")
    assert run.model_calls == 2 and "not one JSON story object" in run.prompts[1]
    assert htmlit_deck.load(run.session_id)["version"] == 1
    with pytest.raises(htmlit_deck.HtmlitStoryNotBuiltError) as exc:
        writer_env.fresh().run(answers=[AgentOutputValidationError(()), AgentOutputValidationError(())], intent="build")
    assert "not one JSON story object" in str(exc.value)

def test_a_first_story_with_only_gaps_survives_a_broken_retry(writer_env):
    no_ws = json.loads((FIX / "no_whole_say.json").read_text())
    broken = {"title": "x"}
    run = writer_env.run(answers=[{"story": no_ws}, {"story": broken}], intent="build")
    assert htmlit_deck.load(run.session_id)["story"] == no_ws
    assert "whole-slide" in run.replies[0].text

def test_every_runtime_call_in_story_writer_passes_five_arguments_and_the_one_context_helper():
    import ast, inspect
    from src.services.graph import story_writer
    calls = [c for c in ast.walk(ast.parse(inspect.getsource(story_writer)))
             if isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute) and c.func.attr == "run_code_owned_prompt"]
    assert len(calls) == 1
    [call] = calls
    assert len(call.args) == 5 and call.keywords == []
    ctx = call.args[4]
    assert isinstance(ctx, ast.Call) and isinstance(ctx.func, ast.Name) and ctx.func.id == "_assembly_context"
    assert len(ctx.args) == 3 and ctx.keywords == []

def test_it_calls_the_runtime_with_the_builder_role_and_the_session_pin(writer_env):
    run = writer_env.run(answers=[{"story": POV}], intent="build")
    [call] = run.runtime_calls
    assert call.agent_key == "builder" and call.graph_release_id == run.pinned_release_id
    assert call.schema is htmlit_deck.StoryAnswer

@pytest.mark.parametrize("entry", ["chat_stream", "job_queue", "mcp_create_deck"])
def test_all_three_entry_points_reach_the_story_writer(entry_point_runner, entry):
    """Hazard: browser chat, the job queue, and MCP all reach send_message_streaming."""
    result = entry_point_runner(entry, story_answer={"story": POV})
    assert result.nodes_visited[-1] == "story_writer"
    assert result.session_slide_rows == 0
    assert htmlit_deck.load(result.session_id)["version"] == 1
```

`entry_point_runner` drives each entry the way its existing test does (`POST /chat/stream`, a queued
`POST /chat/async` request run by the job queue's worker function, and MCP `create_deck`), on an
html-it session, with the architect's model faked to answer `build` and the runtime's
`run_code_owned_prompt` faked to return `story_answer`. It records the node names the graph visited.

In `tests/unit/test_graph_routers.py`, add:

```python
@pytest.mark.parametrize("intent,htmlit,expected", [
    ("build", True, "story_writer"), ("edit", True, "story_writer"),
    ("build", False, "foreman"), ("edit", False, "foreman"),
    ("discuss", True, END), ("ask_data", True, "data_analyst"),
])
def test_architect_router_html_it(intent, htmlit, expected):
    state = {"turn_id": "t", "architect_intent": intent, "htmlit_deck": scoped("t", htmlit)}
    assert architect_router(state) == expected

def test_describe_only_never_reaches_the_story_writer():
    state = {"turn_id": "t", "architect_intent": "build", "htmlit_deck": scoped("t", True), "describe_only": scoped("t", True)}
    assert architect_router(state) == END

def test_build_graph_has_story_writer_to_end():
    assembled = build_graph(checkpointer=False).builder
    assert "story_writer" in assembled.nodes
    assert ("story_writer", END) in assembled.edges
```

The destinations are the real `_INTENT_ROUTES` values (`routers.py:44`-`:50`): `"data_analyst"`, `"foreman"`,
`END`. Update the topology tests this graph change breaks, in `tests/unit/test_graph_builder.py`: `NODE_NAMES`
(`:46`) gains `"story_writer"` and `test_exactly_six_nodes_and_no_seventh` (`:68`) is renamed
`test_exactly_seven_nodes`; `test_the_static_edges_are_exactly_these_five` (`:71`) gains
`("story_writer", END)` and becomes "these six". `test_the_two_conditionally_routed_nodes` stays as it is.

`writer_env` is a fixture in the story-writer test file, built on `graph_env` (`conftest_graph.py:480`) with
`src.core.database.get_db_session` also patched to `conftest_graph._fake_db(graph_env.factory)`. It provides:
- `run(answers, intent, user_request=..., htmlit_changes=None, analyst_synthesis=(), analyst_figures=())`: builds
  `graph_env.state(...)` with `architect_intent=intent`, `user_request`, `htmlit_changes`, `analyst_synthesis` and
  `analyst_figures` wrapped in `scoped(turn_id, ...)`, runs `story_writer_node`, and returns a record;
- a fake runtime patched at `src.services.agent_runtime.get_agent_runtime` whose `run_code_owned_prompt`
  takes the next queued answer: an exception is raised, a dict becomes
  `SimpleNamespace(output=StoryAnswer(**answer))`; it records `(agent_key, graph_release_id, prompt, schema)`;
- `report_phase` patched at `src.services.graph.story_writer.report_phase` to record phases;
- `_say` and `_emit` patched at `src.services.graph.nodes` to record replies (`text`, `message_type`), with
  `after_architect_message` true when the reply follows the architect's recorded message;
- `SessionManager.rename_session` and `create_version` patched to count calls;
- `build_prompt` wrapped to record each `payload` it receives and each prompt it returns;
- `store(story)` (a direct `_write` outside any turn), `fresh()` (a new session in the same env), and
  `session_id`, `turn_id`, `pinned_release_id`.

- [ ] **Step 2: Run them to confirm red**

Run: `uv run --no-sync pytest tests/unit/test_htmlit_story_writer.py tests/unit/test_graph_routers.py -q`
Expected: FAIL.

- [ ] **Step 3: Implement the prompt**

In `htmlit_deck.py`:

```python
from pydantic import BaseModel

class StoryAnswer(BaseModel):
    story: dict[str, Any]
```

Add to `WRITE_RULES`, before "Return ONLY":

```
- Write "deck.whole_say" for every topic that has builds: two to four short
  spoken beats for the slide shown whole, ending on the topic's settled
  question. Key each entry by the topic's id.
- Use only names and figures from DATA and REQUEST. Never invent one.
```

Add to `REVISE_RULES`: `When CHANGES names target positions, they are topics in deck order, counting from
0. Change those topics and keep every other topic exactly as it is.`

Replace `build_prompt` with a payload form:

```python
def build_prompt(payload: dict, errors: list | None = None) -> str:
    verticals, layers = _positioning_names()
    parts = [WRITE_RULES,
             "VERTICALS:\n" + "\n".join(f"- {v}" for v in verticals),
             "LAYERS:\n" + "\n".join(f"- {l}" for l in layers),
             "HTML-IT STORY GUIDE (DEMO_PACKAGE.md):\n" + (KIT / "DEMO_PACKAGE.md").read_text(encoding="utf-8"),
             "JSON SCHEMA (demo_story.schema.json):\n" + (KIT / "demo_story.schema.json").read_text(encoding="utf-8"),
             # the two worked examples, as in the prototype, POV first
             ...]
    current = payload.get("current_story")
    if current is not None:
        parts += [REVISE_RULES, "CURRENT STORY:\n" + json.dumps(current, indent=1)]
        if payload.get("changes"):
            parts.append("CHANGES:\n" + json.dumps(payload["changes"], indent=1))
    elif payload.get("outline"):
        parts.append("OUTLINE (the architect's plan; follow its order and points):\n" + json.dumps(payload["outline"], indent=1))
    parts += ["REQUEST:\n" + (payload.get("request") or ""),
              "WHAT THE ARCHITECT TOLD THE USER:\n" + (payload.get("architect_message") or ""),
              "DATA:\n" + json.dumps(payload.get("data") or {}, indent=1)]
    if errors:
        parts.append("Your last answer did not build. Fix every one of these and return the whole story again:\n"
                     + "\n".join(f"- {e}" for e in errors))
    return "\n\n".join(parts)
```

Write the `...` as the prototype's two worked-example parts, verbatim (`htmlit_deck.py:349`-`:354` on the
prototype). Keep `test_story_writer_shows_the_pov_example_first` passing with the new signature
(`build_prompt({"request": "A point of view on leakage"})`).

- [ ] **Step 4: Implement the node**

```python
"""The story writer: writes or revises the html-it story for a build or edit turn on an html-it deck."""
from __future__ import annotations
import json, logging
from typing import Any
from src.services import htmlit_deck
from src.services.graph.progress import TurnPhase, report_phase
from src.services.graph.state import scoped, scoped_vals

logger = logging.getLogger(__name__)


def story_payload(state: dict, current):
    from src.services.graph.nodes import _turn_analyst_figures
    spec = state.get("deck_spec")            # Optional[DeckSpec] (state.py:221); a dict only in old checkpoints
    outline = spec.model_dump(mode="json") if hasattr(spec, "model_dump") else (spec if isinstance(spec, dict) else None)
    return {
        "request": scoped_vals(state, "user_request"),
        "outline": outline,
        "changes": scoped_vals(state, "htmlit_changes"),
        "data": {
            "figures": [f.model_dump() if hasattr(f, "model_dump") else f for f in _turn_analyst_figures(state)],
            "synthesis": "\n\n".join(scoped_vals(state, "analyst_synthesis")),
            "resolved_data": (outline or {}).get("resolved_data"),
        },
        "architect_message": state.get("architect_message") or "",
        "current_story": current,
    }


NOT_A_STORY = "the answer was not one JSON story object"


def _call(state, prompt):
    """One model call. An answer the runtime cannot parse or validate is a failed check, not a crash."""
    from src.services.agent_runtime import get_agent_runtime, is_provider_parse_error
    from src.services.agent_schema_registry import AgentOutputValidationError
    from src.services.graph.nodes import _assembly_context
    try:
        result = get_agent_runtime().run_code_owned_prompt(
            "builder",
            state["graph_release_id"],
            prompt,
            htmlit_deck.StoryAnswer,
            _assembly_context(False, state.get("root_session_id"), state.get("actor_session_id")),
        )
    except AgentOutputValidationError:
        return None
    except Exception as exc:
        if is_provider_parse_error(exc):
            return None
        raise
    return result.output.story


def story_writer_node(state: dict) -> dict[str, Any]:
    turn_id = state["turn_id"]
    session_id = state["actor_session_id"]
    report_phase(TurnPhase.WRITING_STORY)
    loaded = htmlit_deck.load(session_id)
    current = loaded["story"] if loaded else None
    pasted = htmlit_deck.story_in_message(scoped_vals(state, "user_request"))
    if pasted is not None:
        story, check = pasted, htmlit_deck.check_story(pasted)
        verb = "Wrote the story and built"
    else:
        payload = story_payload(state, current)
        story = _call(state, htmlit_deck.build_prompt(payload))
        check = htmlit_deck.check_story(story) if story is not None else htmlit_deck.StoryCheck([NOT_A_STORY], [])
        if check.errors or check.gaps:
            retry = _call(state, htmlit_deck.build_prompt(payload, check.errors + check.gaps))
            retry_check = (htmlit_deck.check_story(retry) if retry is not None
                           else htmlit_deck.StoryCheck([NOT_A_STORY], []))
            # Keep the first story when it built with only gaps and the retry broke it.
            if not (check.ok and not retry_check.ok):
                story, check = retry, retry_check
        verb = "Revised the story and rebuilt" if current is not None else "Wrote the story and built"
    if check.errors:
        raise htmlit_deck.HtmlitStoryNotBuiltError(check.errors)
    report_phase(TurnPhase.BUILDING_DECK)
    htmlit_deck.save_story(session_id, story, graph_release_id=state["graph_release_id"])
    n = htmlit_deck.topic_count(story)
    reply = f"{verb} the html-it deck: {n} topics."
    if check.gaps:
        reply += "\n\nThese topics read their build lines with Builds off, because they have no whole-slide script yet:\n" + \
                 "\n".join(f"- {g}" for g in check.gaps)
    _persist_reply(state, reply)
    return {"htmlit_saved": scoped(turn_id, True)}
```

`result.output` is a `StoryAnswer` (Task 6). `_persist_reply(state, reply)` says the reply on both surfaces,
exactly as `_say_architect_message` does (`nodes.py:2866`-`:2887`):
`nodes._emit(StreamEventType.ASSISTANT, content=reply, metadata={"node": "story_writer", "intent": state.get("architect_intent")})`
then `nodes._say(state, reply)`. `_say` (`nodes.py:457`) persists an `llm_response` row and takes the request id
from the turn's ContextVar, so the row lands after the architect's message, tagged with the turn. The session id
keys (`actor_session_id`, `root_session_id`, `graph_release_id`) are the ones `invoke_graph` writes
(`builder.py:360`-`:368`). `save_story` goes to the owner through the owner hop, with the actor's pin.

- [ ] **Step 5: Implement routing, the graph, and phases**

`progress.py`, keeping the class body to `NAME = "value"` lines (the frontend conformance test reads it
as text):

```python
    WRITING_STORY = "writing_story"
    BUILDING_DECK = "building_deck"
```

and `TurnPhase.WRITING_STORY: 3, TurnPhase.BUILDING_DECK: 4` in `PHASE_RANK`.

`routers.py`, after the describe-only guard:

```python
    if destination == "foreman" and scoped_vals(state, "htmlit_deck"):
        return "story_writer"
```

`builder.py`: `graph.add_node("story_writer", story_writer_node)`; add `"story_writer": "story_writer"` to the
architect's conditional-edge map; `graph.add_edge("story_writer", END)`; docstring "Six nodes" → "Seven
nodes" with one line describing the story writer.

- [ ] **Step 6: Run the tests to confirm green**

Run: `uv run --no-sync pytest tests/unit/test_htmlit_story_writer.py tests/unit/test_graph_routers.py tests/unit/test_graph_builder.py tests/unit/test_htmlit_deck.py -q`
Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add src/services tests/unit
git -c commit.gpgSign=false commit -m "feat(htmlit): story_writer node, routing, and progress phases

Co-authored-by: Isaac <no-reply@databricks.com>"
```

---

### Task 9: When the story writer fails

**Models:** `test=opus impl=sonnet`

**Depends on:** 8.

**Files:**
- Modify: `src/api/services/chat_service.py` (`run_graph`'s `except Exception` branch, `:2059`-`:2081`)
- Test: `tests/unit/test_htmlit_failure.py`, `tests/unit/test_mcp_server.py` (one case); extend `tests/unit/test_job_queue_rollback.py` (beside
  `test_graph_failure_rolls_back`, `:634`) and `frontend/src/components/ChatPanel/ChatPanel.stop.test.tsx` (`:1018`)

**Interfaces:**
- Consumes: `HtmlitStoryNotBuiltError` (Task 1); the node raising it (Task 8).
- Produces: on a failed html-it build, `run_graph` puts `StreamEvent(type=ERROR, error=str(e))` on the event
  queue and stores the `HtmlitStoryNotBuiltError` itself (not a `GraphTurnFailedError`) in
  `error_container["error"]`, so `_send_message_streaming_graph` re-raises it (`:2181`) and the job queue rolls
  back with `error_message=str(e)` (`job_queue.py:393`-`:407`).

`run_graph` (`chat_service.py:2019`) is a thread function, not a generator. It reports a failure by setting
`error_container["error"]` and calling `event_queue.put(StreamEvent(type=StreamEventType.ERROR, error=...))`
(`:2077`-`:2081`); the field is `error=`. Its comment says the client gets the code-owned message, never
`str(e)` (`:2063`-`:2064`), because exception text can carry model output. `HtmlitStoryNotBuiltError` is the one
exception, for a stated reason: its text is built by Tellr's code from html-it's schema and build errors, at most
eight, each cut to 300 characters, and the only story text it can quote is the story's own values, which are the
deck content the user asked for. Say so in the comment.

- [ ] **Step 1: Write the failing tests**

`tests/unit/test_htmlit_failure.py`, in the shape of `tests/unit/test_graph_turn_error_text.py`:

```python
import threading
from unittest.mock import MagicMock, patch
import pytest
from src.api.schemas.streaming import StreamEventType
from src.api.services.chat_service import GRAPH_TURN_FAILED_MESSAGE, ChatService
from src.services import htmlit_deck

ERR = htmlit_deck.HtmlitStoryNotBuiltError(["build: the story is missing topics"])

def _service() -> ChatService:
    service = ChatService.__new__(ChatService)
    service._deck_cache = {}
    service._cache_lock = threading.Lock()
    service._get_or_load_deck = MagicMock(return_value=None)
    service.get_slides = MagicMock(return_value=None)
    return service

@patch("src.api.services.chat_service.get_session_manager")
def test_the_error_event_and_the_re_raise_carry_html_it_s_message(_sm):
    def failing_invoke_graph(session_id, state, *, emitter, request_id=None):
        raise ERR
    events = []
    with patch("src.services.graph.builder.invoke_graph", failing_invoke_graph):
        stream = _service()._send_message_streaming_graph(session_id="s-1", message="m", is_first_message=False)
        with pytest.raises(htmlit_deck.HtmlitStoryNotBuiltError) as raised:
            for event in stream:
                events.append(event)
    [error] = [e for e in events if e.type == StreamEventType.ERROR]
    assert error.error == str(ERR) and error.error.startswith("html-it's builder reported:")
    assert error.error != GRAPH_TURN_FAILED_MESSAGE
    assert raised.value is ERR

@patch("src.api.services.chat_service.get_session_manager")
def test_any_other_failure_still_gets_the_code_owned_message(_sm):
    def failing_invoke_graph(session_id, state, *, emitter, request_id=None):
        raise RuntimeError("model said SECRET")
    events = []
    with patch("src.services.graph.builder.invoke_graph", failing_invoke_graph):
        stream = _service()._send_message_streaming_graph(session_id="s-1", message="m", is_first_message=False)
        with pytest.raises(Exception):
            for event in stream:
                events.append(event)
    [error] = [e for e in events if e.type == StreamEventType.ERROR]
    assert error.error == GRAPH_TURN_FAILED_MESSAGE

```

Write the MCP test as a copy of `test_status_of_an_errored_turn_still_reports_its_own_error`
(`test_mcp_server.py:2603`), which calls `_db_terminal_status(fake_request, identity, db_status="error",
error_message=...)`, with `error_message=str(ERR)` and `reported=str(ERR)`. Put it in that test's class, so it uses
the same `fake_request` and `identity` fixtures and the `_db_terminal_status` helper.

In `tests/unit/test_job_queue_rollback.py`, add a case beside `test_graph_failure_rolls_back` (`:634`) whose
`env.graph.body` raises `ERR` after `first_generation_turn`, and assert `_assert_rolled_back_to_enter(...,
terminal_status="error", error_message=str(ERR), ...)`.

Frontend: in `frontend/src/components/ChatPanel/ChatPanel.stop.test.tsx`, beside
`test_failure_rolled_back_behaves_like_stop_with_failed_notice` (`:1018`), add a case copied from it with the server
message `"html-it's builder reported: build: the story is missing topics"`, and assert both `FAILED_NOTICE` and
that message (its muted second line, `ChatPanel.tsx:152`-`:155`) are shown.

- [ ] **Step 2: Run them to confirm red**

Run: `uv run --no-sync pytest tests/unit/test_htmlit_failure.py tests/unit/test_job_queue_rollback.py -q -k "html_it or htmlit or code_owned"`
Expected: the event and job-queue tests FAIL (they see `GRAPH_TURN_FAILED_MESSAGE`). The code-owned test and the
MCP test already pass; keep them as pins.

- [ ] **Step 3: Implement**

In `run_graph`'s `except Exception as e:` branch, replace the `if isinstance(e, SessionNotFoundError): ... else: ...`
block and the `event_queue.put(...)` after it with:

```python
                if isinstance(e, SessionNotFoundError):
                    # The routes map this type to their own code-owned text.
                    error_container["error"] = e
                    client_text = GRAPH_TURN_FAILED_MESSAGE
                elif isinstance(e, HtmlitStoryNotBuiltError):
                    # The one exception to "never str(e)": this text is built by
                    # htmlit_deck from html-it's schema and build errors, at most
                    # eight, each cut to 300 characters. The only story text it can
                    # quote is the story's own values, the deck content the user
                    # asked for, so it carries no provider internals.
                    error_container["error"] = e
                    client_text = str(e)
                else:
                    failure = GraphTurnFailedError()
                    failure.__cause__ = e
                    error_container["error"] = failure
                    client_text = GRAPH_TURN_FAILED_MESSAGE
                event_queue.put(StreamEvent(type=StreamEventType.ERROR, error=client_text))
```

with `from src.services.htmlit_deck import HtmlitStoryNotBuiltError` at the top of the module.

- [ ] **Step 4: Run the tests to confirm green**

Run: `uv run --no-sync pytest tests/unit/test_htmlit_failure.py tests/unit/test_graph_turn_error_text.py tests/unit/test_job_queue_rollback.py -q && (cd frontend && npx vitest run src/components/ChatPanel)`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/api/services/chat_service.py tests/unit frontend/src/components/ChatPanel
git -c commit.gpgSign=false commit -m "feat(htmlit): a story that cannot be built fails the turn with html-it's errors

Co-authored-by: Isaac <no-reply@databricks.com>"
```

---

### Task 10: Save points, restore, duplicate, and `deck_changed`

**Models:** `test=opus impl=sonnet`

**Depends on:** 7, 8.

**Files:**
- Modify: `src/api/services/chat_service.py` (the post-seal save point, `:2198`-`:2241`; the `COMPLETE` metadata,
  `:2243`-`:2252`), `src/api/services/session_manager.py` (`create_version` `:3529`, its returned count `:3647`;
  `restore_version` `:3816`; `duplicate_session` `:1693`, the deck dict at `:1746`), `src/api/mcp_server.py`
  (`deck_changed`, `:941`-`:944`), `src/api/routes/slides.py` (the `POST /versions/create` handler, `:742`-`:783`)
- Test: `tests/unit/test_htmlit_versions.py`; one case in `tests/unit/test_mcp_server.py`

**Interfaces:**
- Consumes: `load`, `restore_from_save_point`, `save_point_snapshot`, `topic_count`, `STORY_KEY`, `session_kind`
  (Tasks 1, 3); `htmlit_deck`, `htmlit_saved` in the final state (Tasks 4, 8).
- Produces:
  - a save point's `deck_json` carries `htmlit_story` and `slide_count` whenever the owner has a story;
  - the `COMPLETE` metadata gains `"htmlit_deck": bool` and `"htmlit_saved": bool`;
  - the `POST /versions/create` route and `duplicate_session` read the kind with `session_kind` (fail closed:
    they answer 503 through Task 3's handler);
  - `create_version` does no kind lookup; it adds the story whenever `htmlit_deck.load` returns one.

The routes are mounted at `/api/slides` (`slides.py:66`) and take `session_id` in the body or the query:
`POST /api/slides/versions/create` with `{"session_id", "description"}` (`:728`-`:732`),
`POST /api/slides/versions/{n}/restore` with `{"session_id"}` (`:722`-`:725`), and
`POST /api/sessions/{session_id}/duplicate` (`sessions.py:676`).

- [ ] **Step 1: Write the failing tests**

```python
import json, pathlib
import pytest
from src.services import htmlit_deck
FIX = pathlib.Path(__file__).parent / "fixtures" / "htmlit_stories"
POV = json.loads((FIX / "pov_example.json").read_text())

def test_one_save_point_per_saving_turn_and_none_on_discuss(turn_env):
    turn_env.complete_turn(intent="build", htmlit_saved=True, story=POV)
    turn_env.complete_turn(intent="discuss", htmlit_saved=None)
    [sp] = turn_env.save_points()
    assert sp["description"] == "html-it deck: wrote the story"
    assert json.loads(sp["deck_json"])["htmlit_story"] == POV
    assert json.loads(sp["deck_json"])["slide_count"] == htmlit_deck.topic_count(POV)
    turn_env.complete_turn(intent="edit", htmlit_saved=True, story=dict(POV, title="x"))
    assert turn_env.save_points()[-1]["description"] == "html-it deck: revised the story"

def test_complete_metadata_carries_the_html_it_flags(turn_env):
    meta = turn_env.complete_turn(intent="build", htmlit_saved=True, story=POV)
    assert meta["htmlit_deck"] is True and meta["htmlit_saved"] is True

def test_versions_create_reports_the_topic_count_and_restore_round_trips(turn_env):
    turn_env.store(POV)
    r = turn_env.client.post("/api/slides/versions/create", json={"session_id": turn_env.sid, "description": "mine"})
    assert r.status_code == 200 and r.json()["slide_count"] == htmlit_deck.topic_count(POV)
    n = r.json()["version_number"]
    turn_env.store(dict(POV, title="later"))
    assert turn_env.client.post(f"/api/slides/versions/{n}/restore", json={"session_id": turn_env.sid}).status_code == 200
    assert htmlit_deck.load(turn_env.sid)["story"]["title"] == POV["title"]

def test_a_restore_that_has_no_story_leaves_the_current_one(turn_env):
    turn_env.store(POV)
    turn_env.client.post("/api/slides/versions/create", json={"session_id": turn_env.sid, "description": "a"})
    n = turn_env.mint_raw_version(deck_json={"title": "no story", "slides": []})   # a save point with no htmlit_story
    assert turn_env.client.post(f"/api/slides/versions/{n}/restore", json={"session_id": turn_env.sid}).status_code == 200
    assert htmlit_deck.load(turn_env.sid)["story"] == POV

def test_duplicate_live_and_from_a_version(turn_env):
    turn_env.store(POV)
    live = turn_env.duplicate()
    assert htmlit_deck.load(live)["story"] == POV and htmlit_deck.load(live)["version"] == 1
    assert turn_env.deck_row(live)["slide_count"] == htmlit_deck.topic_count(POV)
    n = turn_env.client.post("/api/slides/versions/create", json={"session_id": turn_env.sid, "description": "v"}).json()["version_number"]
    turn_env.store(dict(POV, title="later"))
    old = turn_env.duplicate(version_number=n)
    assert htmlit_deck.load(old)["story"]["title"] == POV["title"]
    assert htmlit_deck.session_kind(old) == "htmlit"

def test_create_version_and_duplicate_answer_503_when_the_kind_cannot_be_read(turn_env, monkeypatch):
    turn_env.store(POV)
    def boom(*a, **k):
        raise htmlit_deck.HtmlitKindUnavailableError("db down")
    monkeypatch.setattr(htmlit_deck, "session_kind", boom)
    r = turn_env.client.post("/api/slides/versions/create", json={"session_id": turn_env.sid, "description": "v"})
    assert r.status_code == 503 and r.json()["detail"] == htmlit_deck.KIND_UNAVAILABLE_DETAIL
    assert turn_env.client.post(f"/api/sessions/{turn_env.sid}/duplicate", json={}).status_code == 503

def test_the_post_seal_save_point_survives_a_failed_kind_lookup(turn_env, monkeypatch):
    def boom(*a, **k):
        raise htmlit_deck.HtmlitKindUnavailableError("db down")
    monkeypatch.setattr(htmlit_deck, "session_kind", boom)
    turn_env.complete_turn(intent="build", htmlit_saved=True, story=POV)
    [sp] = turn_env.save_points()
    assert json.loads(sp["deck_json"])["htmlit_story"] == POV
```

`turn_env` is a fixture in this file: the `env` of `tests/unit/test_generation_rollback.py` (it routes every
`get_db_session` onto one engine) plus `TestClient(app)` with `_check_deck_permission_for_session` and the
duplicate route's current-user lookup patched to the session's owner. Its helpers:
- `store(story)`: `htmlit_deck._write` on the owner, outside any turn;
- `complete_turn(intent, htmlit_saved, story=None)`: stores `story` when given, then runs
  `ChatService._send_message_streaming_graph` with `invoke_graph` patched to return
  `{"architect_intent": intent, "htmlit_deck": scoped(t, True), "htmlit_saved": scoped(t, htmlit_saved), "turn_id": t}`
  and `seal_generation` patched to `True`, as `tests/unit/test_job_queue_rollback.py` drives a completed turn;
  returns the `COMPLETE` event's metadata;
- `save_points()`: the owner's `slide_deck_versions` rows, oldest first;
- `mint_raw_version(deck_json)`: `SessionManager().create_version(sid, "raw", deck_json)` with a `deck_json` that
  has no `htmlit_story`, so the row has none (no patch needed: `create_version` reads no story row);
- `duplicate(version_number=None)`: `POST /api/sessions/{sid}/duplicate`, returning the new session id;
- `deck_row(sid)`: the deck row as a dict.

In `tests/unit/test_mcp_server.py`, beside `test_status_of_an_agent_build_reports_the_reply_and_a_changed_deck`
(`:2305`), add three cases built the same way, with `_agent_status(fake_request, identity,
result_metadata={**_graph_metadata("build"), "htmlit_deck": ..., "htmlit_saved": ...}, turn=turn)`:
`htmlit_deck` true with `htmlit_saved` true → `deck_changed` true; `htmlit_deck` true with `htmlit_saved` false on a
`build` → false; `htmlit_deck` absent (a slides turn) on a `build` → true, as today.

- [ ] **Step 2: Run them to confirm red**

Run: `uv run --no-sync pytest tests/unit/test_htmlit_versions.py -q`
Expected: FAIL.

- [ ] **Step 3: Implement**

- `chat_service.py`, the save point (`:2219`-`:2241`): read the final state once,
  `final = state_container.get("state") or {}`, and branch:

```python
            if scoped_vals(final, "htmlit_deck"):
                if scoped_vals(final, "htmlit_saved"):
                    loaded = htmlit_deck.load(session_id)
                    if loaded is not None:
                        get_session_manager().create_version(
                            session_id=session_id,
                            description=("html-it deck: wrote the story" if loaded["version"] == 1
                                         else "html-it deck: revised the story"),
                            deck_dict=htmlit_deck.save_point_snapshot(loaded["story"]),
                            verification_map={},
                            request_id=request_id,
                        )
            else:
                deck_for_save_point = self._get_or_load_deck(session_id)
                ...  # unchanged
```

  It stays inside the existing `try` (a failure logs and never fails the turn, `TurnFencedError` included).
  `create_save_point` (`:3340`) is not used for an html-it deck, because it needs a `SlideDeck`.
- The `COMPLETE` metadata (`:2246`-`:2251`): add
  `"htmlit_deck": bool(scoped_vals(final, "htmlit_deck"))` and `"htmlit_saved": bool(scoped_vals(final, "htmlit_saved"))`.
- `create_version`: after `deck_dict` is final and before the row is written, take
  `story = deck_dict.get(htmlit_deck.STORY_KEY)`. When there is one, set
  `deck_dict = {**deck_dict, "slide_count": htmlit_deck.topic_count(story)}`. It reads no story row and calls no
  `session_kind`: both html-it callers pass the story through `save_point_snapshot`, and its only other caller,
  `create_save_point`, runs on slide decks, which have no story. So the post-seal save point never loses its
  version to a failed kind lookup, and a slide save point runs the same queries as today. The returned
  `slide_count` (`:3647`) then reads it.
- `slides.py`, the `POST /versions/create` handler (`:742`-`:783`): after the permission check and BEFORE its
  `try` (whose `except Exception` would turn the error into a 500), call
  `kind = htmlit_deck.session_kind(request.session_id)`, so a failed lookup raises `HtmlitKindUnavailableError`
  and Task 3's handler answers 503. Today the handler calls `chat_service.create_save_point`, which raises
  `ValueError` (a 400) when the deck has no slides, and an html-it deck has none. So inside the `try`, when
  `kind == "htmlit"`, mint the version the way the post-seal save point does, then return its info:

```python
        if kind == "htmlit":
            loaded = htmlit_deck.load(request.session_id)
            if loaded is None:
                raise ValueError("No html-it story available to save")
            version_info = await asyncio.to_thread(
                get_session_manager().create_version,
                session_id=request.session_id,
                description=request.description,
                deck_dict=htmlit_deck.save_point_snapshot(loaded["story"]),
                verification_map={},
            )
        else:
            ...  # the existing create_save_point call, unchanged
```
- `restore_version`: inside its transaction, after the owner is resolved,
  `htmlit_deck.restore_from_save_point(db, owner.id, deck_dict)` (a no-op without the key).
- `duplicate_session`: after the new session and its deck row exist, when the source's kind is `htmlit`, copy the
  story (the live row, or the version's `deck_dict[STORY_KEY]` when `version_number` is set) with an `HtmlitDeck`
  insert at `version=1`, and set the new deck row's `slide_count` to `topic_count(story)`.
- `mcp_server.py:941`-`:944`:

```python
                deck_changed = result_metadata.get("architect_intent") in ("build", "edit") and (
                    not result_metadata.get("htmlit_deck") or result_metadata.get("htmlit_saved") is True
                )
```

  This reads the turn's own result, so it needs no kind lookup.

- [ ] **Step 4: Run the tests to confirm green**

Run: `uv run --no-sync pytest tests/unit/test_htmlit_versions.py tests/unit/test_mcp_server.py tests/unit -k "version or duplicate or save_point or deck_changed" -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src tests/unit
git -c commit.gpgSign=false commit -m "feat(htmlit): save points, restore, and duplicate carry the story

Co-authored-by: Isaac <no-reply@databricks.com>"
```

---

### Task 11: The three file routes, their headers, and the deck view block

**Models:** `test=opus impl=opus`

**Depends on:** 1, 3.

**Files:**
- Modify: `src/api/middleware/security_headers.py` (marker and policies from the prototype, tightened),
  `src/api/routes/sessions.py` (`GET /{id}/htmlit/{file}`; the `htmlit` block in `GET /{id}/slides`; the
  session lists at `:275`-`:276` need no change, but are tested)
- Test: `tests/unit/test_htmlit_routes.py`

**Interfaces:**
- Consumes: `render`, `load`, `load_quietly`, `kit_version`, `FILES` (Task 1); `session_kind_quietly` (Task 3).
- Produces:
  - `security_headers.HTMLIT_DECK_MARKER = "x-tellr-htmlit"` (values `"deck"` or `"page"`),
    `HTMLIT_DECK_CSP`, `HTMLIT_PAGE_CSP` (exact strings in Global Constraints)
  - `GET /api/sessions/{session_id}/htmlit/{file_name}` → 200 HTML, or 404
  - `GET /api/sessions/{id}/slides` gains `htmlit: {version, title, mode, updated_at, kit_version} | null`

- [ ] **Step 1: Write the failing tests**

```python
import json, pathlib
import pytest
from src.api.middleware import security_headers as sh
from src.services import htmlit_deck

FIX = pathlib.Path(__file__).parent / "fixtures" / "htmlit_stories"
POV = json.loads((FIX / "pov_example.json").read_text())
DECK_CSP = ("sandbox allow-scripts allow-popups allow-popups-to-escape-sandbox allow-modals allow-downloads; "
            "default-src 'none'; script-src 'unsafe-inline' https://cdn.jsdelivr.net; "
            "style-src 'unsafe-inline' https://fonts.googleapis.com; font-src data: https://fonts.gstatic.com; "
            "img-src data: blob:; connect-src https://cdn.jsdelivr.net https://fonts.googleapis.com https://fonts.gstatic.com; "
            "frame-src 'self'; form-action 'none'; base-uri 'none'; object-src 'none'")

def test_policies_are_exact():
    assert sh.HTMLIT_DECK_CSP == DECK_CSP
    assert sh.HTMLIT_PAGE_CSP == DECK_CSP + "; frame-ancestors 'self'"
    assert "allow-same-origin" not in DECK_CSP and "allow-forms" not in DECK_CSP

def test_deck_headers(app_client):
    app_client.store(POV)
    r = app_client.get_file("deck.html")
    assert r.status_code == 200
    assert r.headers["Content-Security-Policy"] == DECK_CSP
    assert "X-Frame-Options" not in r.headers
    assert r.headers["Referrer-Policy"] == "no-referrer"
    assert r.headers["Cache-Control"] == "no-store"
    assert sh.HTMLIT_DECK_MARKER not in r.headers
    assert 'data-notes-url="deck_presenter.html"' in r.text

@pytest.mark.parametrize("name", ["deck_presenter.html", "runbook.html"])
def test_presenter_and_runbook_headers(app_client, name):
    app_client.store(POV)
    r = app_client.get_file(name)
    assert r.headers["Content-Security-Policy"] == DECK_CSP + "; frame-ancestors 'self'"
    assert r.headers["X-Frame-Options"] == "SAMEORIGIN"
    assert r.headers["Referrer-Policy"] == "no-referrer" and r.headers["Cache-Control"] == "no-store"

def test_every_other_response_keeps_todays_headers(app_client):
    r = app_client.client.get(f"/api/sessions/{app_client.sid}/slides")
    assert r.headers["X-Frame-Options"] == "DENY" and r.headers["Referrer-Policy"] == "same-origin"

def test_htmlit_route_404s_without_a_story_or_for_an_unknown_file(app_client):
    """Review Focus 4."""
    assert app_client.get_file("deck.html").status_code == 404
    app_client.store(POV)
    for bad in ("../secrets.html", "deck.htm", "index.html"):
        assert app_client.get_file(bad).status_code == 404

def test_view_permission_is_required(app_client, monkeypatch):
    from fastapi import HTTPException
    app_client.store(POV)
    def deny(session_id, min_permission):
        raise HTTPException(status_code=403, detail="no")
    monkeypatch.setattr("src.api.routes.sessions._check_deck_permission_for_session", deny)
    assert app_client.get_file("deck.html").status_code == 403

def test_a_failed_story_read_answers_503(app_client, monkeypatch):
    app_client.store(POV)
    monkeypatch.setattr(htmlit_deck, "load", lambda s: (_ for _ in ()).throw(RuntimeError("db")))
    r = app_client.get_file("deck.html")
    assert r.status_code == 503 and r.json()["detail"] == htmlit_deck.KIND_UNAVAILABLE_DETAIL

def test_a_story_the_kit_no_longer_builds_gets_the_fallback_page(app_client, monkeypatch):
    app_client.store(POV)
    monkeypatch.setattr(htmlit_deck, "render", lambda s, w: (_ for _ in ()).throw(ValueError("old")) if w != "deck_presenter.html" else "")
    r = app_client.get_file("deck.html")
    assert r.status_code == 200
    assert "This deck was made with an earlier html-it. Send any message in the chat to rebuild it." in r.text
    assert r.headers["Content-Security-Policy"] == DECK_CSP

def test_slides_read_has_the_htmlit_block_and_never_fails_on_html_it(app_client, monkeypatch):
    app_client.store(POV)
    block = app_client.client.get(f"/api/sessions/{app_client.sid}/slides").json()["htmlit"]
    assert block["version"] == 1 and block["title"] == POV["title"] and block["kit_version"] == "0.5.3"
    monkeypatch.setattr(htmlit_deck, "load", lambda s: (_ for _ in ()).throw(RuntimeError("db")))
    r = app_client.client.get(f"/api/sessions/{app_client.sid}/slides")
    assert r.status_code == 200 and r.json().get("htmlit") is None

def test_session_lists_show_the_topic_count(app_client):
    app_client.store_via_save_story(POV)
    item = app_client.list_item()
    assert item["has_slide_deck"] is True and item["slide_count"] == htmlit_deck.topic_count(POV)
```

`app_client` is a fixture in this file: `TestClient(app)` on the `env` engine of
`tests/unit/test_generation_rollback.py` (it routes every `get_db_session` there), with
`src.api.routes.sessions._check_deck_permission_for_session` patched to a no-op unless a test replaces it. Helpers:
`store(story)` (a direct `_write` on the owner), `store_via_save_story(story)` (Task 7's `save_story` outside a turn),
`get_file(name)` (`GET /api/sessions/{sid}/htmlit/{name}`), and `list_item()` (this session's item from
`GET /api/sessions`, with `get_current_user` patched to the owner).

- [ ] **Step 2: Run them to confirm red**

Run: `uv run --no-sync pytest tests/unit/test_htmlit_routes.py -q`
Expected: FAIL.

- [ ] **Step 3: Implement**

Port the prototype's `security_headers.py` marker block, with `HTMLIT_DECK_CSP` set to the exact deck
string and `HTMLIT_PAGE_CSP = HTMLIT_DECK_CSP + "; frame-ancestors 'self'"`. For a response carrying the
marker: drop the marker header; set the CSP by marker value; for `"deck"` remove `X-Frame-Options`, for
`"page"` set `SAMEORIGIN`; set `Referrer-Policy: no-referrer`; keep `X-Content-Type-Options: nosniff`.
Every other response is unchanged.

Port the prototype's route from its `sessions.py` (`/htmlit/{file_name}`), with:

```python
@router.get("/{session_id}/htmlit/{file_name}", response_class=HTMLResponse)
async def get_htmlit_file(session_id: str, file_name: str):
    if file_name not in htmlit_deck.FILES:
        raise HTTPException(status_code=404)
    await asyncio.to_thread(_check_deck_permission_for_session, session_id, PermissionLevel.CAN_VIEW)
    try:
        loaded = await asyncio.to_thread(htmlit_deck.load, session_id)
    except Exception as exc:          # fail closed: the app's handler answers 503
        raise htmlit_deck.HtmlitKindUnavailableError(str(exc)) from exc
    if loaded is None:
        raise HTTPException(status_code=404)
    marker = "deck" if file_name == "deck.html" else "page"
    try:
        body = htmlit_deck.render(loaded["story"], file_name)
    except ValueError:
        body = _FALLBACK_PAGE
    return HTMLResponse(body, headers={HTMLIT_DECK_MARKER: marker, "Cache-Control": "no-store"})
```

`_FALLBACK_PAGE` is a small self-contained HTML page with one paragraph carrying the exact fallback
sentence. The permission call is the one `get_session_slides` makes (`sessions.py:1086`-`:1088`):
`_check_deck_permission_for_session(session_id, min_permission)` (`_authz.py:187`), which reads the current user
itself, already imported in `sessions.py` (`:21`, `:38`). The render runs in `asyncio.to_thread` too when it misses
the cache. The 404 for a missing story must
also go through the middleware without the marker (a plain JSON 404 is fine).

In `GET /{id}/slides`, add `"htmlit": _htmlit_block(session_id)` where `_htmlit_block` uses
`load_quietly` and returns `{version, title, mode, updated_at, kit_version}` or None.

- [ ] **Step 4: Run the tests to confirm green**

Run: `uv run --no-sync pytest tests/unit/test_htmlit_routes.py tests/unit -k "security_headers or sessions_route" -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/api tests/unit/test_htmlit_routes.py
git -c commit.gpgSign=false commit -m "feat(htmlit): sandboxed file routes, fallback page, and the slides block

Co-authored-by: Isaac <no-reply@databricks.com>"
```

---

### Task 12: Refused routes

**Models:** `test=opus impl=sonnet`

**Depends on:** 3.

**Files:**
- Create: `src/api/routes/_htmlit_guard.py`
- Modify: `src/api/routes/slides.py` (`:190`, `:278`, `:348`, `:418`, `:476`, `:546`, `:623`, `:787`, `:842`),
  `src/api/routes/verification.py` (`:111`, `:298`), `src/api/routes/export.py` (`:541`, `:725`, `:948`, `:1015`,
  `:1065`, `:1399`), `src/api/routes/google_slides.py` (`:361`, `:547`, `:619`)
- Test: `tests/unit/test_htmlit_refused_routes.py`

**Interfaces:**
- Consumes: `session_kind`, `HtmlitKindUnavailableError` (Task 3).
- Produces: `refuse_if_htmlit(session_id: str | None, *, export: bool = False) -> None`: raises
  `HTTPException(409, EDIT_DETAIL or EXPORT_DETAIL)` on an html-it deck; a failed lookup raises
  `HtmlitKindUnavailableError`, which the app answers 503 (Task 3). Nothing for `None`.

Every route reads `session_id` from its request body or query, never its path. The mounts are `/api/slides`
(`slides.py:66`), `/api/verification` (`verification.py:22`), `/api/export` (`export.py:32`), and
`/api/export/google-slides` (`google_slides.py:39`). Two export bodies make `session_id` optional:
`ExportPPTXFromRecordsRequest` (`export.py:942`) and `ExportPPTXFromImagesRequest` (`:1007`). Both refuse only when
it is given.

- [ ] **Step 1: Write the failing tests**

```python
import pytest
from src.services import htmlit_deck

EDIT = "This is an html-it deck. Change it through the chat."
EXPORT = "This is an html-it deck. Export it from the deck's Print menu."

def _routes(sid):
    return [
        ("post", "/api/slides", {"json": {"session_id": sid, "position": 0}}, EDIT),
        ("put", "/api/slides/reorder", {"json": {"session_id": sid, "new_order": [0]}}, EDIT),
        ("patch", "/api/slides/0", {"json": {"session_id": sid, "html": "<div/>"}}, EDIT),
        ("patch", "/api/slides/0/notes", {"json": {"session_id": sid, "speaker_notes": "x"}}, EDIT),
        ("post", "/api/slides/0/duplicate", {"json": {"session_id": sid}}, EDIT),
        ("delete", "/api/slides/0", {"params": {"session_id": sid}}, EDIT),
        ("patch", "/api/slides/0/verification", {"json": {"session_id": sid, "verification": None}}, EDIT),
        ("patch", "/api/slides/versions/1/verification", {"json": {"session_id": sid, "verification_map": {}}}, EDIT),
        ("post", "/api/slides/versions/sync-verification", {"json": {"session_id": sid}}, EDIT),
        ("post", "/api/verification/0", {"json": {"session_id": sid}}, EDIT),
        ("post", "/api/verification/0/feedback", {"json": {"session_id": sid, "slide_index": 0, "is_positive": True}}, EDIT),
        ("post", "/api/export/pptx", {"json": {"session_id": sid}}, EXPORT),
        ("post", "/api/export/pptx/async", {"json": {"session_id": sid}}, EXPORT),
        ("post", "/api/export/pptx/editable/from-records", {"json": {"session_id": sid, "slides": []}}, EXPORT),
        ("post", "/api/export/pptx/editable", {"json": {"session_id": sid}}, EXPORT),
        ("post", "/api/export/pptx/editable/huashu/from-html", {"json": {"session_id": sid}}, EXPORT),
        ("post", "/api/export/pptx/editable/from-images", {"json": {"session_id": sid, "images": []}}, EXPORT),
        ("post", "/api/export/google-slides", {"json": {"session_id": sid}}, EXPORT),
        ("post", "/api/export/google-slides/from-records", {"json": {"session_id": sid, "title": "t", "slides": []}}, EXPORT),
        ("post", "/api/export/google-slides/from-huashu", {"json": {"session_id": sid}}, EXPORT),
    ]

@pytest.mark.parametrize("index", range(20))
def test_every_refused_route_returns_its_409(guard_client, index):
    method, path, kwargs, detail = _routes(guard_client.htmlit_sid)[index]
    r = getattr(guard_client.client, method)(path, **kwargs)
    assert r.status_code == 409, (path, r.status_code, r.text)
    assert r.json()["detail"] == detail

@pytest.mark.parametrize("path,body", [
    ("/api/export/pptx/editable/from-images", {"images": []}),
    ("/api/export/pptx/editable/from-records", {"slides": []}),
])
def test_an_optional_session_id_refuses_only_when_given(guard_client, path, body):
    assert guard_client.client.post(path, json=body).status_code != 409

@pytest.mark.parametrize("index", range(20))
def test_a_slides_deck_is_never_refused(guard_client, index):
    method, path, kwargs, _ = _routes(guard_client.slides_sid)[index]
    assert getattr(guard_client.client, method)(path, **kwargs).status_code != 409

def test_the_version_routes_keep_working(guard_client):
    sid = guard_client.htmlit_sid
    c = guard_client.client
    assert c.post("/api/slides/versions/create", json={"session_id": sid, "description": "d"}).status_code != 409
    assert c.get("/api/slides/versions", params={"session_id": sid}).status_code != 409
    assert c.get("/api/slides/versions/current", params={"session_id": sid}).status_code != 409

def test_a_failed_kind_lookup_answers_503(guard_client, monkeypatch):
    def boom(*a, **k):
        raise htmlit_deck.HtmlitKindUnavailableError("db down")
    monkeypatch.setattr(htmlit_deck, "session_kind", boom)
    r = guard_client.client.patch("/api/slides/0/notes", json={"session_id": guard_client.htmlit_sid, "speaker_notes": "x"})
    assert r.status_code == 503 and r.json()["detail"] == htmlit_deck.KIND_UNAVAILABLE_DETAIL
```

`guard_client` is a fixture in this file: `TestClient(app, raise_server_exceptions=False)` on the `env` engine of
`tests/unit/test_generation_rollback.py`, with every `_check_deck_permission_for_session` and
`_require_slide_permission` the four route modules import patched to a no-op, and two sessions: `htmlit_sid` (with a
stored story) and `slides_sid` (with one `session_slides` row). Each refusal runs **after** the permission check
and **before** any other work, so these bodies need only pass request validation. On the slides session a route may
answer anything but 409 (a 404 or 422 from its own logic is fine).

- [ ] **Step 2: Run them to confirm red**

Run: `uv run --no-sync pytest tests/unit/test_htmlit_refused_routes.py -q`
Expected: FAIL (no 409s).

- [ ] **Step 3: Implement**

```python
"""One refusal for every per-slide and export route on an html-it deck."""
from fastapi import HTTPException

from src.services import htmlit_deck

EDIT_DETAIL = "This is an html-it deck. Change it through the chat."
EXPORT_DETAIL = "This is an html-it deck. Export it from the deck's Print menu."


def refuse_if_htmlit(session_id, *, export: bool = False) -> None:
    """409 on an html-it deck. A failed lookup raises HtmlitKindUnavailableError (503), never a quiet pass."""
    if session_id and htmlit_deck.session_kind(session_id) == "htmlit":
        raise HTTPException(status_code=409, detail=EXPORT_DETAIL if export else EDIT_DETAIL)
```

Call it first in each listed handler, right after its permission check, with the `session_id` that handler
already reads (`request.session_id`, `request_body.session_id`, or the `session_id` query parameter of
`delete_slide`, `:546`-`:549`), and `export=True` in `export.py` and `google_slides.py`. Where a handler runs its
blocking work off the event loop, call it through `asyncio.to_thread` the same way. An async handler that holds an
`HTTPException` handler around its body must re-raise `HTTPException` and `HtmlitKindUnavailableError` untouched;
check each handler's `except` clauses.

- [ ] **Step 4: Run the tests to confirm green**

Run: `uv run --no-sync pytest tests/unit/test_htmlit_refused_routes.py tests/unit -k "slides_route or export or verification or google" -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/api/routes tests/unit/test_htmlit_refused_routes.py
git -c commit.gpgSign=false commit -m "feat(htmlit): refuse per-slide edits and Tellr exports on html-it decks

Co-authored-by: Isaac <no-reply@databricks.com>"
```

---

### Task 13: The MCP reply and preview

**Models:** `test=opus impl=sonnet`

**Depends on:** 3, 11.

**Files:**
- Modify: `src/api/mcp_server.py` (`_build_deck_reply`, `:624`-`:705`), `src/services/mcp_deck_preview.py`
  (`build_htmlit_preview`, beside `build_deck_preview` at `:125`)
- Test: `tests/unit/test_mcp_server.py` (beside `test_get_deck_reply_keeps_speaker_notes_out`, `:4039`),
  `tests/unit/test_htmlit_mcp_preview.py`

**Interfaces:**
- Consumes: `topics`, `render`, `load`, `session_kind` (Tasks 1, 3).
- Produces: `build_htmlit_preview(deck_html: str, *, title: str | None, deck_url: str) -> DeckPreview`
  (`mcp_deck_preview.py:63`: `html`, `slides_shown`, `slides_total`, `images_hidden`, `note`). On an html-it deck
  `_build_deck_reply` sets `slide_count` to the topic count and uses this preview. The JSON part keeps its shape.

`_build_deck_reply` reads the kind with `session_kind`, so a failed lookup raises `HtmlitKindUnavailableError`.
The tool implementations wrap unexpected errors as `MCPToolError(f"Internal error: {e}")` (for `get_deck`,
`mcp_server.py:1224`-`:1226`). Add, before that `except Exception` in both `_get_deck_impl` and
`_get_deck_status_impl`:
`except htmlit_deck.HtmlitKindUnavailableError as e: raise MCPToolError(htmlit_deck.KIND_UNAVAILABLE_DETAIL) from e`,
and a test that a patched `session_kind` raising gives that message.

- [ ] **Step 1: Write the failing tests**

`tests/unit/test_htmlit_mcp_preview.py`:

```python
import json, pathlib
from src.services import htmlit_deck
from src.services.mcp_deck_preview import MCP_RESULT_BUDGET_BYTES, build_htmlit_preview

STORY = json.loads((pathlib.Path(__file__).parent / "fixtures/htmlit_stories/demo_example.json").read_text())

def test_the_preview_lists_the_topics_in_order_and_links_the_deck():
    preview = build_htmlit_preview(htmlit_deck.render(STORY, "deck.html"), title=STORY["title"],
                                   deck_url="https://tellr.example/sessions/s1")
    labels = [t.label for t in htmlit_deck.topics(STORY)]
    positions = [preview.html.index(label) for label in labels]
    assert positions == sorted(positions)
    assert "Preview: open the full html-it deck in tellr" in preview.html
    assert 'href="https://tellr.example/sessions/s1"' in preview.html
    assert preview.slides_shown == preview.slides_total == len(labels) and preview.images_hidden == 0
    assert len(preview.html.encode()) < MCP_RESULT_BUDGET_BYTES

def test_the_preview_never_carries_a_script():
    preview = build_htmlit_preview(htmlit_deck.render(STORY, "deck.html"), title=STORY["title"], deck_url="https://x")
    for topic in htmlit_deck.topics(STORY):
        for script in (topic.whole_say, topic.settled_say):
            if script:
                assert script not in preview.html
```

In `tests/unit/test_mcp_server.py`, add `test_get_deck_reply_keeps_scripts_out_for_an_htmlit_deck`, a copy of
`test_get_deck_reply_keeps_speaker_notes_out` (`:4039`) whose session has a stored html-it story (patch
`htmlit_deck.session_kind` to `"htmlit"` and `htmlit_deck.load` to return the story); assert `slide_count` is the topic
count, and that no topic's `whole_say` or `settled_say` appears in the JSON part or the preview HTML.

- [ ] **Step 2: Run them to confirm red**

Run: `uv run --no-sync pytest tests/unit/test_htmlit_mcp_preview.py tests/unit/test_mcp_server.py -q -k "htmlit or html_it or preview"`
Expected: FAIL (`ImportError: build_htmlit_preview`).

- [ ] **Step 3: Implement**

```python
def build_htmlit_preview(deck_html: str, *, title: Optional[str], deck_url: str) -> DeckPreview:
    """An html-it deck's preview: its title, its topics in order, and a link. No slide HTML, no scripts."""
    labels = [html_lib.unescape(m.group(1))
              for m in re.finditer(r'<section\b[^>]*\sdata-slide-id="[^"]*"[^>]*\saria-label="([^"]*)"', deck_html)]
    items = "".join(f"<li>{html_lib.escape(label)}</li>" for label in labels)
    body = (f"<h1>{html_lib.escape(title or 'html-it deck')}</h1><ol>{items}</ol>"
            + _link_div(deck_url, "Preview: open the full html-it deck in tellr"))
    return DeckPreview(html=body, slides_shown=len(labels), slides_total=len(labels), images_hidden=0,
                       note=f"Showing the {len(labels)} topics of this html-it deck. Open the full deck in tellr.")
```

Add `import re` at the top of the module. `_link_div` (`:87`) escapes the URL. The pattern must match the order of attributes the builder writes
(`data-slide-id` then `aria-label`, as in the built deck's `<section class="slide" data-slide-id="title" ...
aria-label="Title" ...>`); match `htmlit_deck.topics`' parse instead if simpler, by passing the labels in.

In `_build_deck_reply`, before the slides preview (`:676`): when `htmlit_deck.session_kind(session_id) == "htmlit"`
and `loaded := htmlit_deck.load(session_id)`, set `slide_count = htmlit_deck.topic_count(loaded["story"])`, build
`preview = build_htmlit_preview(htmlit_deck.render(loaded["story"], "deck.html"), title=title, deck_url=head["deck_url"])`,
and return `McpToolReply(payload_with(preview.as_payload()), preview.html)`. Compute `slide_count` before
`payload_with` sizes the placeholder, so the JSON part's size is right.

- [ ] **Step 4: Run the tests to confirm green**

Run: `uv run --no-sync pytest tests/unit/test_htmlit_mcp_preview.py tests/unit/test_mcp_server.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/api/mcp_server.py src/services/mcp_deck_preview.py tests/unit
git -c commit.gpgSign=false commit -m "feat(htmlit): MCP replies and previews for html-it decks

Co-authored-by: Isaac <no-reply@databricks.com>"
```

---

### Task 14: The deck frame, Present, hidden tools, and the Export lines

**Models:** `test=opus impl=sonnet`

**Depends on:** 11.

**Files:**
- Create: `frontend/src/components/HtmlitDeck/HtmlitDeckFrame.tsx` (from the prototype),
  `frontend/src/components/HtmlitDeck/presentBridge.ts`, `frontend/src/components/HtmlitDeck/HtmlitDeckFrame.test.tsx`,
  `frontend/src/components/HtmlitDeck/presentBridge.test.ts`
- Modify: `frontend/src/services/api.ts` (`htmlit` type on the slides read; `htmlitFileUrl(sessionId, file)`),
  `frontend/src/components/Layout/AppLayout.tsx` (frame in place of `SlideViewer` at `:1371`; `handlePresent`
  `:952`; export and per-slide props at `:1163`-`:1167`), `frontend/src/components/Layout/page-header.tsx`
  (`exportNote?: string[]`), `frontend/src/components/Presenter/PresenterPage.tsx` (note for html-it decks)
- Test: the two new test files, plus `AppLayout.htmlit.test.tsx`, `PresenterPage.test.tsx` (extend)

**Interfaces:**
- Consumes: the `htmlit` block (Task 11).
- Produces:
  - `HTMLIT_FRAME_NAME = "htmlit-deck"`, `HTMLIT_FRAME_SANDBOX = "allow-scripts allow-popups allow-popups-to-escape-sandbox allow-modals allow-downloads"`
  - `requestPresenterUrl(frame: HTMLIFrameElement, timeoutMs?: number): Promise<string>` and
    `openHtmlitPresenter(frame: HTMLIFrameElement): Promise<Window | null>` in `presentBridge.ts`
  - `HTMLIT_EXPORT_LINES: readonly [string, string]`

- [ ] **Step 1: Write the failing tests**

`presentBridge.test.ts`:

```ts
import { describe, it, expect, vi } from 'vitest';
import { requestPresenterUrl, openHtmlitPresenter } from './presentBridge';

function frameAt(src: string) {
  const frame = document.createElement('iframe');
  frame.src = src;
  document.body.appendChild(frame);
  return frame;
}

describe('present bridge', () => {
  it('asks the deck for state and resolves the relative presenter link against the frame URL', async () => {
    const frame = frameAt('http://localhost/api/sessions/s1/htmlit/deck.html');
    const post = vi.spyOn(frame.contentWindow!, 'postMessage');
    const p = requestPresenterUrl(frame);
    expect(post).toHaveBeenCalledWith({ type: 'htmlit:host-cmd', cmd: 'state' }, '*');
    window.dispatchEvent(new MessageEvent('message', { source: frame.contentWindow, data: { type: 'htmlit:host-state', presenter: 'deck_presenter.html#t=abc' } }));
    await expect(p).resolves.toBe('http://localhost/api/sessions/s1/htmlit/deck_presenter.html#t=abc');
  });

  it('ignores a host-state message from any other window', async () => {
    const frame = frameAt('http://localhost/api/sessions/s1/htmlit/deck.html');
    const p = requestPresenterUrl(frame, 50);
    window.dispatchEvent(new MessageEvent('message', { source: window, data: { type: 'htmlit:host-state', presenter: 'evil.html' } }));
    await expect(p).rejects.toThrow();
  });

  it('opens the presenter without noopener so it can find its opener', async () => {
    const frame = frameAt('http://localhost/api/sessions/s1/htmlit/deck.html');
    const open = vi.spyOn(window, 'open').mockReturnValue({} as Window);
    const done = openHtmlitPresenter(frame);
    window.dispatchEvent(new MessageEvent('message', { source: frame.contentWindow, data: { type: 'htmlit:host-state', presenter: 'deck_presenter.html' } }));
    await done;
    const features = open.mock.calls[0][2] ?? '';
    expect(features).not.toMatch(/noopener|noreferrer/);
  });
});
```

`HtmlitDeckFrame.test.tsx`: the frame renders with `name="htmlit-deck"`, `sandbox` equal to
`HTMLIT_FRAME_SANDBOX`, `allow` containing `clipboard-write`, and `src` equal to
`/api/sessions/s1/htmlit/deck.html?v=<version>`.

`AppLayout.htmlit.test.tsx` (copy the arrange from `AppLayout.exportBusy.test.tsx`): with a slides read that
carries an `htmlit` block, the frame renders and `SlideViewer` does not; `PageHeader` gets no
`onExportPPTX`, `onExportGoogleSlides`, or `onExportHTML`, and gets `exportNote` equal to
`HTMLIT_EXPORT_LINES`; the per-slide tools (Edit slide HTML, reorder, duplicate slide, delete, insert,
notes editor, verification) are absent; Tellr's Present calls `openHtmlitPresenter`.

`PresenterPage.test.tsx`: opened for an html-it deck, it shows `This deck presents from its own Present
button.` and a `Back to the deck` link to `/sessions/s1`.

- [ ] **Step 2: Run them to confirm red**

Run: `cd frontend && npx vitest run src/components/HtmlitDeck src/components/Layout/AppLayout.htmlit.test.tsx src/components/Presenter`
Expected: FAIL.

- [ ] **Step 3: Implement**

`presentBridge.ts`:

```ts
export const HTMLIT_FRAME_NAME = 'htmlit-deck';
export const HTMLIT_FRAME_SANDBOX = 'allow-scripts allow-popups allow-popups-to-escape-sandbox allow-modals allow-downloads';
export const HTMLIT_EXPORT_LINES = [
  'Export this deck from its Print menu: PowerPoint or PDF.',
  'For Google Slides, download the PowerPoint file, then open it in Google Slides.',
] as const;

export function requestPresenterUrl(frame: HTMLIFrameElement, timeoutMs = 3000): Promise<string> {
  return new Promise((resolve, reject) => {
    const target = frame.contentWindow;
    if (!target) return reject(new Error('The deck is not loaded yet.'));
    const timer = window.setTimeout(() => { window.removeEventListener('message', onMessage); reject(new Error('The deck did not answer.')); }, timeoutMs);
    function onMessage(event: MessageEvent) {
      if (event.source !== target) return;
      const data = event.data as { type?: string; presenter?: string } | null;
      if (!data || data.type !== 'htmlit:host-state' || typeof data.presenter !== 'string') return;
      window.clearTimeout(timer);
      window.removeEventListener('message', onMessage);
      resolve(new URL(data.presenter, frame.src).toString());
    }
    window.addEventListener('message', onMessage);
    target.postMessage({ type: 'htmlit:host-cmd', cmd: 'state' }, '*');
  });
}

export async function openHtmlitPresenter(frame: HTMLIFrameElement): Promise<Window | null> {
  const url = await requestPresenterUrl(frame);
  // No noopener: html-it's presenter finds the deck through window.opener and the frame named htmlit-deck.
  return window.open(url, 'htmlit-presenter');
}
```

The deck's host protocol is in the vendored `examples/demo-package/DEMO_DECK.html` (`:2467`-`:2493` on html-it
0.5.3): the deck answers only when it is framed, on an `http:` or `https:` URL, and not in `embed` mode; it starts
reporting after the first `{type: "htmlit:host-cmd", cmd: "state"}` from its parent; its report is
`{type: "htmlit:host-state", version: 1, theme, notes, edit, present, builds, frame, presenter}`, posted to its own
URL's origin (`location.origin`, which is Tellr's even inside the opaque sandbox). `presenter` is the relative link
`deck_presenter.html?htmlit=<token>&deck=htmlit-deck`; the `deck=` part is added only when the frame's name is
exactly `htmlit-deck`.

Port `HtmlitDeckFrame.tsx` from the prototype, with `name={HTMLIT_FRAME_NAME}`, `sandbox={HTMLIT_FRAME_SANDBOX}`,
`allow="clipboard-write"`, and a `ref` forwarded so `AppLayout` can pass it to `openHtmlitPresenter`.

`AppLayout.tsx`: when `slides.htmlit` is present, render the frame in place of `SlideViewer`, pass
`exportNote={HTMLIT_EXPORT_LINES}` and leave the export and per-slide callbacks undefined, and make
`handlePresent` call `openHtmlitPresenter(frameRef.current)`. `page-header.tsx`: when `exportNote` is set,
the Export menu shows those two lines as plain text items and no export actions.
`PresenterPage.tsx`: when the session's slides read has `htmlit`, render only the note and the link.

- [ ] **Step 4: Run the tests to confirm green**

Run: `cd frontend && npx vitest run src/components/HtmlitDeck src/components/Layout src/components/Presenter && npm run typecheck`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add frontend/src
git -c commit.gpgSign=false commit -m "feat(htmlit): deck frame, Present bridge, hidden slide tools, and Export lines

Co-authored-by: Isaac <no-reply@databricks.com>"
```

---

### Task 15: Selectors, the Legacy re-read, phases, stop copy, and the Settings line

**Models:** `test=opus impl=sonnet`

**Depends on:** 2, 8, 11.

**Files:**
- Modify: `frontend/src/components/AgentConfigBar/AgentConfigBar.tsx` (list `:785`; mutual clear `:826`),
  `frontend/src/contexts/AgentConfigContext.tsx` (re-read after the first Legacy send), `frontend/src/services/api.ts`
  (`deck_kind` on design-system items), `frontend/src/types/turnProgress.ts` (`TURN_PHASES`, `:7`),
  `frontend/src/utils/turnProgress.ts` (`PHASE_LABELS`, `:11`-`:16`),
  `frontend/src/components/ChatPanel/stopGenerationCopy.ts` (`:24`-`:32`), `frontend/src/components/ChatPanel/ChatPanel.tsx`
  (the `stopDialogMessage(...)` call, `:1005`), `frontend/src/components/config/DesignSystemDetailPanel.tsx`
- Test: create `frontend/src/components/AgentConfigBar/AgentConfigBar.htmlit.test.tsx`,
  `frontend/src/contexts/AgentConfigContext.legacy.test.tsx`, and
  `frontend/src/components/config/DesignSystemDetailPanel.test.tsx` (none exists today); extend
  `frontend/src/components/ChatPanel/stopGenerationCopy.test.ts`, `test_stopNeedsConfirmation_by_phase` in
  `frontend/src/components/ChatPanel/ChatPanel.stop.test.tsx` (`:423`), `frontend/src/utils/turnProgress.test.ts`, and
  `frontend/src/utils/turnProgress.conformance.test.ts` (it reads `progress.py` as text; it passes once Task 8's
  enum lines and `TURN_PHASES` agree)

**Interfaces:**
- Consumes: `deck_kind` (Task 2), the slides read's `htmlit` block (Task 11), `TurnPhase` values (Task 8).
- Produces: `stopDialogMessage(done: number, total: number, phase?: string): string`;
  `stopNeedsConfirmation` true for `writing_story` and `building_deck`.

- [ ] **Step 1: Write the failing tests**

```ts
// stopGenerationCopy.test.ts (add)
it('asks before stopping an html-it deck being written', () => {
  expect(stopNeedsConfirmation({ phase: 'writing_story' } as TurnProgress)).toBe(true);
  expect(stopNeedsConfirmation({ phase: 'building_deck' } as TurnProgress)).toBe(true);
  expect(stopDialogMessage(0, 0, 'writing_story')).toBe(
    'Your deck is being written. If you stop now, the deck goes back to how it was before you sent this message.');
  expect(stopDialogMessage(2, 5)).toBe(
    'Your slides are being built (2 of 5 done). If you stop now, every slide built so far is thrown away and the deck goes back to how it was before you sent this message.');
});
```

`frontend/src/utils/turnProgress.test.ts`: `TURN_PHASES` ends with `'writing_story', 'building_deck'`, and the labels
for those phases are `Writing the story…` and `Building the deck…`.

`AgentConfigBar.htmlit.test.tsx`:
- the design-system list shows the `deck_kind: 'htmlit'` entry first;
- on an html-it deck (slides read has `htmlit`), every other design system, every slide style, and "None"
  are disabled with the title `Start a new deck to switch between html-it and Tellr slides.`;
- on a slides deck with slides, the html-it entry is disabled with that title;
- on a Legacy deck (`deck_mode: 'legacy'`), the html-it entry is disabled with the title
  `html-it decks run on Agent mode.`;
- on a new empty session, nothing is disabled.

`AgentConfigContext.legacy.test.tsx`: after the first chat send with `deck_mode: 'legacy'` completes, the
context calls `GET /api/sessions/{id}/agent-config` once and adopts its config, so the next send carries no
html-it design system.

`DesignSystemDetailPanel.test.tsx` (new): for an item with `deck_kind: 'htmlit'`, the panel shows
`Built in. html-it builds these decks with its own Databricks look.` in place of the colors, fonts, and
templates, and still shows Rename, set default, clear default, and delete.

- [ ] **Step 2: Run them to confirm red**

Run: `cd frontend && npx vitest run src/components/AgentConfigBar src/contexts src/components/ChatPanel src/components/config src/utils/turnProgress.conformance.test.ts`
Expected: FAIL.

- [ ] **Step 3: Implement**

`stopGenerationCopy.ts`:

```ts
const HTMLIT_PHASES = new Set(['writing_story', 'building_deck']);
export const HTMLIT_STOP_MESSAGE =
  'Your deck is being written. If you stop now, the deck goes back to how it was before you sent this message.';

export function stopDialogMessage(done: number, total: number, phase?: string): string {
  if (phase && HTMLIT_PHASES.has(phase)) return HTMLIT_STOP_MESSAGE;
  const progress = total > 0 ? ` (${done} of ${total} done)` : '';
  return `Your slides are being built${progress}. ${DIALOG_TAIL}`;
}

export function stopNeedsConfirmation(progress: TurnProgress | null): boolean {
  const phase = progress?.phase;
  return phase === 'building' || phase === 'reviewing_deck' || phase === 'writing_story' || phase === 'building_deck';
}
```

At `ChatPanel.tsx:1005`, pass `turnProgress?.phase` as the third argument. Add the two phases to `TURN_PHASES`
(`types/turnProgress.ts:7`) and to `PHASE_LABELS` (`utils/turnProgress.ts:11`):


```ts
  writing_story: `Writing the story${ELLIPSIS}`,
  building_deck: `Building the deck${ELLIPSIS}`,
```

The selector rules and the
re-read follow the tests; the backend stays the authority, the UI only explains it.

- [ ] **Step 4: Run the tests to confirm green**

Run: `cd frontend && npm run test:unit && npm run typecheck`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add frontend/src
git -c commit.gpgSign=false commit -m "feat(htmlit): selectors, Legacy re-read, story phases, stop copy, and Settings line

Co-authored-by: Isaac <no-reply@databricks.com>"
```

---

### Task 16: Browser checks on the shared headless browser

**Models:** `test=opus impl=sonnet`

**Depends on:** 11, 14.

**Files:**
- Create: `tests/unit/test_htmlit_browser.py`
- Test: the same file

**Interfaces:**
- Consumes: the headers (Task 11), the kit (Task 1).
- Produces: nothing new. This task is its tests; the implementer fixes only defects they expose, in the owning
  code, and reports each one.

**Browser rule.** The tests never launch a browser on a developer machine. The whole module skips unless
`SHARED_BROWSER_CDP` or `CI` is set. With `SHARED_BROWSER_CDP` (Task 18 sets it to `http://127.0.0.1:9555` after
`/Users/morgan.williams/Vibe/bin/vibe-browser.sh start`) they attach with `connect_over_cdp`, open one new context,
and close only that context. With `CI` they launch headless Chromium, as the existing export tests do in CI. So the
chained build writes and commits this task with every test skipped, and Task 18 runs them for real.

The element ids are html-it's own (0.5.3): the deck's buttons are `#btnPresent`, `#btnBuilds`, `#btnPrint`,
`#btnNotes`, `#btnTheme`, `#btnEdit`, `#btnFull` (`DEMO_DECK.html`); the presenter's read-aloud box is `#say`, and its
previews are the frames `#nowFrame` and `#nextFrame` (`template-present-notes.html:156`, `:225`). The export
libraries load on demand from the `EXPORT_LIBS` list (`DEMO_DECK.html:863`-`:866`), each a `<script>` with its
`integrity` hash.

- [ ] **Step 1: Write the tests**

```python
"""html-it decks in a real browser: the CSP, the presenter's previews, and Builds off."""
import json, os, pathlib, re, socket, threading, time
import pytest
import uvicorn
from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from src.api.middleware.security_headers import HTMLIT_DECK_MARKER, SecurityHeadersMiddleware
from src.services import htmlit_deck

CDP = os.environ.get("SHARED_BROWSER_CDP")
pytestmark = [
    pytest.mark.network,
    pytest.mark.skipif(not (CDP or os.environ.get("CI")),
                       reason="browser checks run only on the shared browser (SHARED_BROWSER_CDP) or in CI"),
]
STORY = json.loads((pathlib.Path(__file__).parent / "fixtures/htmlit_stories/demo_example.json").read_text())
SANDBOX = "allow-scripts allow-popups allow-popups-to-escape-sandbox allow-modals allow-downloads"

def _free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close(); return port

@pytest.fixture(scope="module")
def server():
    app = FastAPI()
    app.add_middleware(SecurityHeadersMiddleware)

    @app.get("/s/htmlit/{name}", response_class=HTMLResponse)
    def files(name: str):
        return HTMLResponse(htmlit_deck.render(STORY, name),
                            headers={HTMLIT_DECK_MARKER: "deck" if name == "deck.html" else "page",
                                     "Cache-Control": "no-store"})

    @app.get("/host", response_class=HTMLResponse)
    def host():
        return HTMLResponse(f'<iframe name="htmlit-deck" src="/s/htmlit/deck.html" sandbox="{SANDBOX}" '
                            'allow="clipboard-write" style="width:1360px;height:765px"></iframe>')

    port = _free_port()
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=srv.run, daemon=True).start()
    while not srv.started:
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    srv.should_exit = True

@pytest.fixture
def page():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(CDP) if CDP else p.chromium.launch(headless=True)
        context = browser.new_context()
        try:
            yield context.new_page()
        finally:
            context.close()
            if not CDP:
                browser.close()

def _csp_violations(page):
    seen = []
    page.on("console", lambda m: "Content Security Policy" in m.text and seen.append(m.text))
    return seen

def _open_presenter(server, page):
    """Open the presenter the way a user does: the deck's own Present button, inside the sandboxed frame."""
    page.goto(server + "/host")
    deck = page.frame(name="htmlit-deck")
    deck.wait_for_selector("#btnPresent")
    with page.context.expect_page() as popup:
        deck.click("#btnPresent")
    presenter = popup.value
    presenter.wait_for_load_state("load")
    return deck, presenter

def test_the_deck_csp_lets_the_export_libraries_and_fonts_load(server, page):
    violations = _csp_violations(page)
    page.goto(server + "/s/htmlit/deck.html")
    page.wait_for_load_state("load")
    html = page.content()
    libs = re.findall(r"src:'(https://cdn\.jsdelivr\.net/[^']+)', sri:'([^']+)'", html)
    assert len(libs) == 2
    loaded = page.evaluate("""async (libs) => {
        for (const [src, sri] of libs) {
          await new Promise((ok, fail) => { const s = document.createElement('script');
            s.src = src; s.integrity = sri; s.crossOrigin = 'anonymous'; s.onload = ok; s.onerror = fail;
            document.head.appendChild(s); });
        }
        await document.fonts.ready;
        const css = await fetch('https://fonts.googleapis.com/css2?family=DM+Sans:wght@400&display=swap').then(r => r.ok);
        return { pptx: typeof window.PptxGenJS === 'function', h2i: !!window.htmlToImage, css };
    }""", libs)
    assert loaded == {"pptx": True, "h2i": True, "css": True}
    assert not violations, violations

def test_the_presenter_shows_the_deck_in_its_previews_from_an_opaque_origin(server, page):
    violations = _csp_violations(page)
    _, presenter = _open_presenter(server, page)
    presenter.wait_for_function("document.getElementById('nowFrame').src.includes('deck.html')")
    now = next(f for f in presenter.frames if "embed=1&live=1" in f.url)
    now.wait_for_selector("section.slide")
    assert now.evaluate("document.querySelectorAll('section.slide').length") == htmlit_deck.topic_count(STORY)
    assert not violations, violations

def test_builds_off_reads_each_topic_s_whole_slide_script(server, page):
    deck, presenter = _open_presenter(server, page)
    deck.click("#btnBuilds")                      # Builds off
    assert deck.get_attribute("#btnBuilds", "aria-pressed") == "false"
    topics = htmlit_deck.topics(STORY)
    index = next(i for i, t in enumerate(topics) if t.whole_say)   # the title topic has none
    for _ in range(index):
        deck.press("body", "ArrowDown")           # with Builds off, Down moves one whole topic
    expected = topics[index].whole_say[:40]
    presenter.wait_for_function("(text) => document.getElementById('say').textContent.includes(text)", arg=expected)
```

The deck binds ArrowDown to `moveTopic(1)` (`DEMO_DECK.html:1925` on 0.5.3).

- [ ] **Step 2: Run them (they skip here)**

Run: `uv run --no-sync pytest tests/unit/test_htmlit_browser.py -q -rs`
Expected: 3 skipped, with the reason "browser checks run only on the shared browser (SHARED_BROWSER_CDP) or in CI".
Task 18 runs them against port 9555. If the implementer has the shared browser running already, run Task 18's
command once and fix any real defect (the CSP, the headers, or the frame sandbox) in its owning code. Never relax a
header to make a test pass without recording why in the commit message.

- [ ] **Step 3: Commit**

```bash
git add tests/unit/test_htmlit_browser.py
git -c commit.gpgSign=false commit -m "test(htmlit): browser checks for the CSP, previews, and Builds off

Co-authored-by: Isaac <no-reply@databricks.com>"
```

---

### Task 17: The story-writer eval

**Models:** `test=opus impl=sonnet`

**Depends on:** 8.

**Files:**
- Create: `evals/story_writer/__init__.py`, `evals/story_writer/run.py`, `evals/story_writer/cases/source_with_figures.json`,
  `evals/story_writer/cases/revise_stored.json`, `evals/story_writer/README.md`
- Modify: `evals/run_eval.py` (`main`: hand `story_writer` to `evals.story_writer.run.main`), `evals/README.md` (one line)
- Test: `tests/unit/test_story_writer_eval.py`

**Interfaces:**
- Consumes: `build_prompt`, `check_story`, `StoryAnswer`, `topics` (Tasks 1, 8).
- Produces:
  - `evals.story_writer.run.score(story: dict, case: dict) -> dict` with `builds: bool`, `gaps: int`,
    `unsourced_figures: list[str]`, `size_bytes: int`
  - `evals.story_writer.run.main(argv: list[str]) -> None` (`--profile`, default `tellr-dev`; `--case`)
  - `python -m evals.run_eval story_writer ...` dispatches there, so the shared-browser wrapper runs it.

- [ ] **Step 1: Write the failing tests**

```python
import json, pathlib
from evals.story_writer import run as sw_eval

FIX = pathlib.Path(__file__).parent / "fixtures" / "htmlit_stories"

def test_scores_a_good_story():
    story = json.loads((FIX / "pov_example.json").read_text())
    figures = [str(k["value"]) for k in story.get("key_numbers", [])]
    s = sw_eval.score(story, {"source": json.dumps(story), "analyst_figures": figures})
    assert s["builds"] and s["gaps"] == 0 and s["unsourced_figures"] == [] and s["size_bytes"] > 0

def test_flags_an_invented_figure():
    story = json.loads((FIX / "pov_example.json").read_text())
    story.setdefault("key_numbers", []).append({"label": "Made up", "value": "97%"})
    s = sw_eval.score(story, {"source": "no numbers here", "analyst_figures": []})
    assert "97%" in s["unsourced_figures"]

def test_run_eval_dispatches_story_writer(monkeypatch):
    seen = {}
    monkeypatch.setattr(sw_eval, "main", lambda argv: seen.setdefault("argv", argv))
    from evals import run_eval
    run_eval.main(["story_writer", "--case", "revise_stored"])
    assert seen["argv"] == ["--case", "revise_stored"]

def test_both_cases_exist_and_load():
    cases = sorted(p.stem for p in (pathlib.Path(sw_eval.__file__).parent / "cases").glob("*.json"))
    assert cases == ["revise_stored", "source_with_figures"]
```

- [ ] **Step 2: Run them to confirm red**

Run: `uv run --no-sync pytest tests/unit/test_story_writer_eval.py -q`
Expected: FAIL.

- [ ] **Step 3: Implement**

- Cases. `source_with_figures.json`: `{"request": <a two-paragraph deck request about a fictional
  utility's leakage>, "analyst_synthesis": <a short Genie-style answer>, "analyst_figures": [<three figure
  strings that appear in the synthesis>], "current_story": null}`. `revise_stored.json`: the POV example as
  `current_story`, `"request": "Change topic 3 to lead with the cost of waiting"`, `"changes":
  {"target_positions": [2], "operations": [], "deck_changes": null}`. Every figure in a case is marked
  illustrative in its text.
- `score`: `check_story(story)`; `builds = check.ok`; `gaps = len(check.gaps)`; every `key_numbers[].value`
  and every number-with-unit token (`\d[\d.,]*\s?(%|x|k|M|B)?`) in the story's strings that is not in the
  case's `request`, `analyst_synthesis`, `analyst_figures`, or the current story is listed in
  `unsourced_figures`; `size_bytes = len(json.dumps(story).encode())`.
- `main`: `evals.harness.auth.apply_profile(args.profile)` (`evals/harness/auth.py:33`, default `tellr-dev`, the
  harness's `DEFAULT_PROFILE`), then for each case build the payload and the prompt with `htmlit_deck.build_prompt`,
  take the builder's model settings from the frozen v1 manifest,
  `saved_model_configuration(evals.harness.config.v1_baseline("builder").content.model)`
  (`evals/harness/config.py:59`), and call
  `DatabricksModelAdapter().invoke(agent_key="builder", configuration=..., schema=htmlit_deck.StoryAnswer, prompt=...)`
  (`src/services/agent_runtime.py:609`, `:649`). Print one JSON line per case with the scores, and exit non-zero only
  if a case does not build. `unsourced_figures` is reported for a person to read, never a pass or fail: a live model
  can phrase a sourced figure differently. No judge. Use a token-less (OAuth) profile; if `tellr-dev` turns out to
  be a personal-access-token profile, stop and ask Morgan before running, because `apply_profile` would put that
  token in the environment.
- `run_eval.main`: at the top, `if argv and argv[0] == "story_writer": from evals.story_writer.run import main as sw; return sw(argv[1:])`.

- [ ] **Step 4: Run the tests to confirm green**

Run: `uv run --no-sync pytest tests/unit/test_story_writer_eval.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add evals tests/unit/test_story_writer_eval.py
git -c commit.gpgSign=false commit -m "feat(evals): a deterministic story-writer eval

Co-authored-by: Isaac <no-reply@databricks.com>"
```

---

### Task 18: Full verification and the PR body draft

**Models:** `test=n/a impl=opus`

**Depends on:** 1 to 17.

Run by the final agent, after the whole-branch review (§7). It pushes nothing and opens no PR.

**Files:**
- Create: `docs/superpowers/plans/2026-12-04-htmlit-default-deck.PR_BODY.md`

- [ ] **Step 1: The full backend suite**

Run: `uv run --no-sync pytest tests/unit -n auto -q -p no:cacheprovider 2>&1 | tail -15`
Expected: every failure is in the baseline ledger with the same cause. Any new failure is fixed in its
owning code before Step 2.

- [ ] **Step 2: The frontend unit suite and build**

Run: `cd frontend && npm run test:unit && npm run build`
Expected: PASS (`npm run build` is `tsc -b && vite build`).

- [ ] **Step 3: The browser checks**

Run: `/Users/morgan.williams/Vibe/bin/vibe-browser.sh start && SHARED_BROWSER_CDP=http://127.0.0.1:9555 uv run --no-sync pytest tests/unit/test_htmlit_browser.py -q`
Expected: PASS.

- [ ] **Step 4: The story-writer eval through the shared-browser wrapper**

Run, from the worktree root:
`uv run --no-sync python /Users/morgan.williams/Vibe/tellr_conversation/eval_scripts/run_eval_shared_browser.py story_writer --profile tellr-dev`
Expected: two JSON lines, each with `"builds": true` and `"gaps": 0`, and exit status 0. Record each
`size_bytes` and every `unsourced_figures` entry in the ledger for Morgan to read; a non-empty list is not a
failure. If the profile is not signed in, stop this step and record it as waiting on Morgan:
he runs `! databricks auth login --profile tellr-dev`. Never run a sign-in.

- [ ] **Step 5: Draft the PR body**

Write `docs/superpowers/plans/2026-12-04-htmlit-default-deck.PR_BODY.md` (not committed to the PR's diff
review as code; commit it with the plan docs). Content:

```markdown
## Summary

New Tellr decks are now html-it decks. html-it's own builder turns one JSON story into a whole HTML deck
with step-by-step builds, a presenter view with a read-aloud script, and a talk-track runbook. Tellr keeps
everything before the slides: the architect, the data analyst, and the user's Genie, MCP, and AI Gateway
tools. Tellr's slide builder stays for any other design system or slide style.

- A built-in design system, "html-it deck", is seeded and made the org default **once**. This replaces the
  install's current default design system. An admin can set another default, or clear it, and the choice sticks.
- Existing decks and Legacy decks are unchanged.
- The story writer borrows the builder role's endpoint and limits; its calls are recorded under the builder
  definition with `prompt_owner="htmlit"`. It is not a Graph Release role, so no release or admin step is
  needed after deploy.
- The three html-it files are served sandboxed, in an opaque origin. `deck.html` can be framed by any page,
  because the sandboxed presenter frames it in its previews; the framed deck has no access to Tellr.
- Exports come from the deck's Print menu: one picture per topic, so slide text is not editable in
  PowerPoint or Google Slides. Google Slides: download the .pptx, then open it in Google Slides.
- The presenter's resized panes last until its window closes, because the sandbox has no storage.
- Merging the existing design system's logos and icons into html-it decks is the next PR.
- Vendored html-it 0.5.3 (commit 32c31cf).

## Testing

<the commands from Steps 1 to 4 with their pass counts, and every baseline failure with its cause>

## What's new

- **New decks are html-it decks.** Describe your story in the chat, and Tellr builds a whole deck with step-by-step builds.
- **A presenter view you can read aloud.** Click Present for a script per build, live previews, and panes you can resize.
- **Builds off reads the whole slide.** Turn Builds off, and the presenter reads one script for each whole slide.
- **Export from the deck's Print menu.** Save a PDF or a PowerPoint file; open the PowerPoint file in Google Slides.
- **Tellr slides are still there.** Pick another design system in the Design System menu to build Tellr slides.

This pull request and its description were written by Isaac.
```

Fill the Testing section with the real results from Steps 1 to 4. Do not add a build-metrics block; the
coordinator adds it when opening the PR.

- [ ] **Step 6: Commit and hand over**

```bash
git add docs/superpowers/plans/2026-12-04-htmlit-default-deck.PR_BODY.md
git -c commit.gpgSign=false commit -m "docs: PR body draft for html-it default decks

Co-authored-by: Isaac <no-reply@databricks.com>"
```

Write the handover into the ledger (`{{PUBLISH}}=no`): the branch, the last SHA, every ruling and parked
item, the eval sizes, and what waits on Morgan (the browser check on a devloop deploy, the push, the PR,
`tellr-code-review` before opening it, and his html-it 0.5.4 decision). Then `NEXT: done`.
