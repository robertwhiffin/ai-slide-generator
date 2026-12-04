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

**Spec:** `docs/superpowers/specs/2026-12-04-htmlit-default-deck-design.md` (commit `483ba3a4`; its last technical change was `7bf5dd91`). Read it in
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
  - Reply: `Wrote the story and built the html-it deck: N topics.` / `Revised the story and rebuilt the html-it deck: N topics.`
  - Pasted story: `Building the deck from the story you gave.`
  - Failure prefix: `html-it's builder reported:` (up to 8 errors, each cut to 300 characters)
  - Kit fallback page: `This deck was made with an earlier html-it. Send any message in the chat to rebuild it.`
  - Phase labels: `Writing the story`, `Building the deck`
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
2. **A numeric key number** (`"value": 42` where the schema allows it). `architect_view` must still
   validate. Pinned by `test_architect_view_accepts_a_numeric_key_number` in Task 5.
3. **A contributor's turn on an html-it deck.** The kind, the story read, and the save all resolve to
   the deck owner, and the save is attributed to the contributor. Pinned by
   `test_contributor_session_reads_the_owner_kind` (Task 3) and
   `test_contributor_save_lands_on_the_owner_and_is_attributed` (Task 7).
4. **A file request with no story, or an unknown file name.** `GET /htmlit/deck.html` on a session
   with no story is a 404 under the html-it headers, and `/htmlit/../x` is a 404, never a 500. Pinned by
   `test_htmlit_route_404s_without_a_story_or_for_an_unknown_file` in Task 11.
5. **Restoring a save point that has no `htmlit_story`** on an html-it deck (one minted by
   `POST /versions/create` before any story). The current story stays, and nothing raises. Pinned by
   `test_restore_without_story_keeps_the_current_story` in Task 10.

## File map

| File | Responsibility | Task |
|---|---|---|
| `src/vendor/html_it/**`, `scripts/sync_html_it_kit.sh` | The vendored kit and its sync | 1 |
| `src/database/models/htmlit_deck.py` | `HtmlitDeck` (`session_htmlit_decks`) | 1 |
| `src/services/htmlit_deck.py` | Kit loading, build cache, checks, topics, storage, kind, prompt | 1, 3, 5, 7, 8 |
| `src/core/database.py` | `_migrate_session_htmlit_decks`, `_migrate_generation_snapshot_htmlit`, `_seed_htmlit_design_system` | 1, 2, 7 |
| `src/api/routes/settings/design_systems.py`, `src/core/settings_db.py` | Built-in row guards, `deck_kind` | 2 |
| `src/api/services/session_manager.py`, `src/api/routes/chat.py`, `src/api/routes/agent_config.py`, `src/api/routes/profiles.py` | `strip_for_legacy` writers; save points; duplicate | 3, 10 |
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
| 18 Full verification and PR body | `test=— impl=opus` | Run by the final agent |

---

### Task 1: Vendor html-it 0.5.3, the story table, and the build core

**Models:** `test=opus impl=sonnet`

**Files:**
- Create: `scripts/sync_html_it_kit.sh` (copy from the prototype), `src/vendor/html_it/` (by running the
  script), `src/database/models/htmlit_deck.py`, `src/services/htmlit_deck.py`,
  `tests/unit/test_htmlit_deck.py`, `tests/unit/fixtures/htmlit_stories/` (four JSON fixtures)
- Modify: `src/database/models/__init__.py` (export `HtmlitDeck`), `src/core/database.py` (add
  `_migrate_session_htmlit_decks`, called from `_run_migrations` after `_migrate_session_slide_speaker_notes`,
  `:1574`), `pyproject.toml` and `packages/databricks-tellr-app/pyproject.toml` (`jsonschema`, only if absent)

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

def test_htmlit_table_exists_after_migrations(sqlite_engine_with_decks):
    from sqlalchemy import inspect
    cols = {c["name"] for c in inspect(sqlite_engine_with_decks).get_columns("session_htmlit_decks")}
    assert {"session_id", "story_json", "version"} <= cols and "kit_version" not in cols
```

- [ ] **Step 4: Run them to confirm red**

Run: `uv run --no-sync pytest tests/unit/test_htmlit_deck.py -q`
Expected: FAIL (`ModuleNotFoundError: src.services.htmlit_deck` or missing attributes).

- [ ] **Step 5: Implement**

Copy the prototype's `src/services/htmlit_deck.py` and `src/database/models/htmlit_deck.py`, then:

1. Model: delete `kit_version`; make `session_id` unique with `ondelete="CASCADE"`.
2. Migration in `src/core/database.py`, following `_migrate_session_slide_speaker_notes`:

```python
def _migrate_session_htmlit_decks(conn) -> None:
    """Create session_htmlit_decks on installs that predate it (create_all makes it on fresh ones)."""
    from src.database.models.htmlit_deck import HtmlitDeck
    if "session_htmlit_decks" not in sa_inspect(conn).get_table_names():
        HtmlitDeck.__table__.create(bind=conn, checkfirst=True)
```

3. In the service, replace the prototype's `render`, `check_story`, and `topic_count`, and add the rest:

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
_SCHEME = re.compile(r"^\s*([A-Za-z][A-Za-z0-9+.\-]*):")   # "scheme:" at the very start, no space before ':'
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
        m = _SCHEME.match(value)
        if m and m.group(1).lower() not in ("http", "https"):
            return [f"{'/'.join(map(str, path))}: only https: and http: links are allowed, not {m.group(1)}:"]
        if m and not re.match(r"^\s*https?://[^\s/]+", value, re.I):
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

The `_SCHEME` pattern needs no space before the colon, so "Ratio: 3 to 1" (a space after the word, then
text) still matches `Ratio:`. Tighten it: a value is a URL candidate only when the text after the colon
starts with `//` or has no spaces before the next whitespace-free run, i.e. use
`re.compile(r"^\s*([A-Za-z][A-Za-z0-9+.\-]*):(?!\s)")`. That refuses `javascript:alert(1)` and
`data:text/html,...` and passes `Ratio: 3 to 1`. Use that form.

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

**Files:**
- Modify: `src/core/database.py` (`_seed_htmlit_design_system`, called from `_run_migrations` right after
  `_migrate_design_system_partial_name_index`, `:596`), `src/api/routes/settings/design_systems.py`
  (`PUT /{ds_id}` guard at `:694`; `deck_kind` in the list response at `:494`), `src/core/settings_db.py`
  (`get_default_design_system_id` docstring at `:116`)
- Test: `tests/unit/test_htmlit_seed.py`

**Interfaces:**
- Consumes: `htmlit_deck.CREATED_BY`, `DECK_KIND_KEY`, `DECK_KIND` (Task 1).
- Produces:
  - `src.core.database._seed_htmlit_design_system(conn) -> None` (never raises)
  - `src.services.htmlit_deck.SEED_MIGRATION = "seed_htmlit_design_system_v1"`
  - `src.services.htmlit_deck.SEED_NAMES = ("html-it deck", "html-it deck (built in)", "html-it deck (built in 2)")`
  - The list response item gains `deck_kind: "htmlit" | None`.

- [ ] **Step 1: Write the failing tests**

```python
"""The built-in html-it design system: seeded once as the org default, and guarded."""
import pytest
from sqlalchemy import text
from src.core import database as db_mod
from src.services import htmlit_deck
from tests.unit.conftest import _make_in_memory_engine, _make_factory, _make_fake_db

def _rows(engine):
    with engine.connect() as c:
        return c.execute(text(
            "select id, name, is_default, created_by, is_deleted from design_system order by id")).mappings().all()

def _htmlit(engine):
    return [r for r in _rows(engine) if r["created_by"] == htmlit_deck.CREATED_BY]

def test_seed_runs_once_and_sets_the_default():
    engine = _make_in_memory_engine()   # runs _run_migrations, so the seed already ran
    [row] = _htmlit(engine)
    assert row["is_default"] and row["name"] == "html-it deck"
    assert sum(r["is_default"] for r in _rows(engine)) == 1
    db_mod._run_migrations(engine)
    assert len(_htmlit(engine)) == 1

def test_the_manifest_is_minimal_and_marks_the_kind():
    engine = _make_in_memory_engine()
    with engine.connect() as c:
        manifest = c.execute(text("select manifest_json from design_system where created_by=:c"),
                             {"c": htmlit_deck.CREATED_BY}).scalar_one()
    import json
    m = json.loads(manifest) if isinstance(manifest, str) else manifest
    assert m == {"name": "html-it deck", "x-tellr-deck-kind": "htmlit"}

@pytest.mark.parametrize("action", ["set_other_default", "clear_default", "soft_delete"])
def test_the_seed_never_undoes_an_admin_choice(action):
    engine = _make_in_memory_engine()
    with engine.begin() as c:
        if action == "set_other_default":
            c.execute(text("update design_system set is_default=0"))
            c.execute(text("insert into design_system (name, manifest_json, is_default, published, created_by) "
                           "values ('Brand', '{\"name\": \"Brand\"}', 1, 1, 'admin@x')"))
        elif action == "clear_default":
            c.execute(text("update design_system set is_default=0"))
        else:
            c.execute(text("update design_system set is_deleted=1, is_default=0 where created_by=:c"),
                      {"c": htmlit_deck.CREATED_BY})
    before = _rows(engine)
    db_mod._run_migrations(engine)
    assert _rows(engine) == before

def test_a_name_clash_takes_a_suffixed_name():
    engine = _make_in_memory_engine()
    with engine.begin() as c:
        c.execute(text("delete from design_system where created_by=:c"), {"c": htmlit_deck.CREATED_BY})
        c.execute(text("delete from data_migrations where name=:n"), {"n": htmlit_deck.SEED_MIGRATION})
        c.execute(text("insert into design_system (name, manifest_json, published, created_by) "
                       "values ('html-it deck', '{\"name\": \"html-it deck\"}', 1, 'someone')"))
    db_mod._run_migrations(engine)
    assert _htmlit(engine)[0]["name"] == "html-it deck (built in)"

def test_a_failed_seed_never_aborts_startup(monkeypatch, caplog):
    engine = _make_in_memory_engine()
    with engine.begin() as c:
        c.execute(text("delete from design_system where created_by=:c"), {"c": htmlit_deck.CREATED_BY})
        c.execute(text("delete from data_migrations where name=:n"), {"n": htmlit_deck.SEED_MIGRATION})
    monkeypatch.setattr(htmlit_deck, "SEED_NAMES", ())   # every name "clashes": nothing to try
    db_mod._run_migrations(engine)                        # must not raise
    assert _htmlit(engine) == []
    monkeypatch.undo()
    db_mod._run_migrations(engine)                        # the next boot tries again
    assert len(_htmlit(engine)) == 1

def test_without_data_migrations_a_hard_delete_reseeds(monkeypatch):
    engine = _make_in_memory_engine()
    with engine.begin() as c:
        c.execute(text("drop table data_migrations"))
        c.execute(text("delete from design_system where created_by=:c"), {"c": htmlit_deck.CREATED_BY})
    # If _run_migrations recreates data_migrations before the seed runs, this test must instead call
    # the seed directly inside engine.begin(); the pre-pass checks the order in _run_migrations.
    with engine.begin() as c:
        db_mod._seed_htmlit_design_system(c)
    assert len(_htmlit(engine)) == 1 and _htmlit(engine)[0]["is_default"]

def test_the_seeded_row_survives_the_compiler_and_the_list_endpoint(client_with_engine):
    client, engine = client_with_engine
    r = client.get("/api/settings/design-systems")
    assert r.status_code == 200
    items = r.json()["design_systems"] if "design_systems" in r.json() else r.json()
    [item] = [i for i in items if i.get("deck_kind") == "htmlit"]
    from src.services.agent_resolution import ensure_compiled_style_content_current  # :144 path
    ensure_compiled_style_content_current(item["id"])   # must not raise

def test_put_on_the_built_in_row_accepts_only_name_and_description(client_with_engine):
    client, engine = client_with_engine
    ds_id = _htmlit(engine)[0]["id"]
    assert client.put(f"/api/settings/design-systems/{ds_id}", json={"name": "Decks"}).status_code == 200
    assert client.put(f"/api/settings/design-systems/{ds_id}", json={"description": "x"}).status_code == 200
    r = client.put(f"/api/settings/design-systems/{ds_id}", json={"manifest_json": {"name": "x"}})
    assert r.status_code == 409 and "The html-it design system is built in" in r.text
    assert client.put(f"/api/settings/design-systems/{ds_id}", json={"tokens": {}}).status_code == 409
```

`client_with_engine` is a fixture in this file: build `_make_in_memory_engine()`, patch
`src.core.database.get_db_session` and every route module's `get_db_session` import with
`_make_fake_db(_make_factory(engine))`, give the app an admin user the way
`tests/unit/test_design_systems_routes.py` (or the nearest existing design-system route test; the
pre-pass names it) does, and yield `(TestClient(app), engine)`. Copy that existing test's admin setup
rather than inventing one. If `ensure_compiled_style_content_current` takes a different argument, call
it the way `agent_resolution.py:144` does.

- [ ] **Step 2: Run them to confirm red**

Run: `uv run --no-sync pytest tests/unit/test_htmlit_seed.py -q`
Expected: FAIL (no html-it row; `SEED_MIGRATION` missing).

- [ ] **Step 3: Implement the seed**

```python
def _seed_htmlit_design_system(conn) -> None:
    """Seed the built-in html-it design system and make it the org default, once.

    This REPLACES the install's current default design system, once. An admin can make
    another design system the default again, or clear the default; the seed never runs
    again after it has run (data_migrations), and never while any row it made exists,
    active or soft-deleted. With no data_migrations table, a HARD delete of the row means
    the next boot seeds it again.
    """
    from src.services import htmlit_deck as h
    try:
        if _data_migration_applied(conn, h.SEED_MIGRATION):
            return
        exists = conn.execute(text("select 1 from design_system where created_by = :c limit 1"),
                              {"c": h.CREATED_BY}).first()
        if exists:
            _record_data_migration(conn, h.SEED_MIGRATION)
            return
        for name in h.SEED_NAMES:
            sp = conn.begin_nested()
            try:
                manifest = json.dumps({"name": name, h.DECK_KIND_KEY: h.DECK_KIND})
                new_id = conn.execute(text(
                    "insert into design_system (name, description, manifest_json, published, created_by, is_default) "
                    "values (:n, :d, :m, :p, :c, :f) returning id"),
                    {"n": name, "d": "html-it decks: whole HTML decks with builds, a presenter, and a runbook.",
                     "m": manifest, "p": True, "c": h.CREATED_BY, "f": False}).scalar_one()
                conn.execute(text("update design_system set is_default = :f where id <> :i"), {"f": False, "i": new_id})
                conn.execute(text("update design_system set is_default = :t where id = :i"), {"t": True, "i": new_id})
                sp.commit()
                _record_data_migration(conn, h.SEED_MIGRATION)
                return
            except IntegrityError:
                sp.rollback()
                continue
        logger.warning("html-it design system not seeded: every name is taken; will try again next boot")
    except Exception:
        logger.exception("html-it design system seed failed; startup continues, next boot tries again")
```

Match the table and column names to `src/database/models/design_system.py:109` (the pre-pass confirms
them; use the ORM `DesignSystem.__table__` insert if the raw names differ, and drop `returning` if the
test SQLite build lacks it, reading `lastrowid` instead). Wrap the whole body in its own
`conn.begin_nested()` so any non-integrity error rolls back only the seed and never `_run_migrations`'
transaction (`:462`). `_record_data_migration` must be a no-op when the table is missing, as
`_data_migration_applied` returns None then; check and keep that contract.

- [ ] **Step 4: Implement the guards and the docstring**

In `update_design_system` (`design_systems.py:694`), before any write:

```python
if row.created_by == htmlit_deck.CREATED_BY:
    changed = {k for k, v in body.model_dump(exclude_unset=True).items() if v is not None}
    if changed - {"name", "description"}:
        raise HTTPException(status_code=409, detail="The html-it design system is built in")
```

In the list serializer (`:494`), add `"deck_kind": "htmlit" if row.created_by == htmlit_deck.CREATED_BY else None`,
and the same field on the detail response model if one exists. Update
`get_default_design_system_id`'s docstring (`settings_db.py:116`) from "are all user-uploaded" to say
every design system is user-uploaded except the one built-in html-it row; no logic change.

- [ ] **Step 5: Run the tests to confirm green**

Run: `uv run --no-sync pytest tests/unit/test_htmlit_seed.py tests/unit -k "design_system" -q`
Expected: PASS. Existing design-system tests that counted rows or asserted "no default" on a fresh
engine now see the seeded row: fix each such test by excluding `created_by = "system:htmlit"` from its
count, never by disabling the seed, and list every test you touched in the commit message.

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

**Files:**
- Modify: `src/services/htmlit_deck.py` (`session_kind`, `session_kind_quietly`, `htmlit_design_system_id`,
  `strip_for_legacy`), `src/api/services/session_manager.py` (`add_user_message` lock, `:2156`-`:2171`),
  `src/api/routes/chat.py` (`_maybe_create_session`, `:537`-`:548`), `src/api/routes/agent_config.py`
  (PUT, `:270`), `src/api/routes/profiles.py` (load-profile, write at `:272`)
- Test: `tests/unit/test_htmlit_session_kind.py`

**Interfaces:**
- Consumes: `HtmlitDeck` (Task 1), the seeded row (Task 2).
- Produces:
  - `htmlit_deck.session_kind(session_id: str) -> Literal["htmlit", "slides"]` (raises on a lookup error)
  - `htmlit_deck.session_kind_quietly(session_id: str | None) -> Literal["htmlit", "slides"]` (logs, answers `"slides"`)
  - `htmlit_deck.htmlit_design_system_id(db=None) -> int | None` (the active built-in row's id)
  - `htmlit_deck.strip_for_legacy(agent_config: dict | None, deck_mode: str | None, db=None) -> dict | None`
    (returns a new dict; unchanged when `deck_mode != "legacy"` or the config names no html-it row)

- [ ] **Step 1: Write the failing tests**

```python
"""session_kind's four rules, fail closed on turns, and the four Legacy writers."""
import json
import pytest
from sqlalchemy import text
from src.services import htmlit_deck
from tests.unit.conftest import _make_in_memory_engine, _make_factory, _make_fake_db, _new_session_id

@pytest.fixture
def env(monkeypatch):
    engine = _make_in_memory_engine()
    factory = _make_factory(engine)
    fake = _make_fake_db(factory)
    for target in ("src.core.database.get_db_session", "src.api.services.session_manager.get_db_session"):
        monkeypatch.setattr(target, fake)
    with engine.connect() as c:
        ds_id = c.execute(text("select id from design_system where created_by=:c"),
                          {"c": htmlit_deck.CREATED_BY}).scalar_one()
    return engine, factory, ds_id

def _session(factory, *, config=None, deck_mode=None):
    from src.database.models import UserSession
    db = factory(); sid = _new_session_id()
    db.add(UserSession(session_id=sid, created_by="u@x", agent_config=config, deck_mode=deck_mode))
    db.commit(); pk = db.query(UserSession).filter_by(session_id=sid).one().id; db.close()
    return sid, pk

def test_rule1_a_story_row_means_htmlit(env):
    engine, factory, _ = env
    sid, pk = _session(factory, config={"design_system_id": None, "slide_style_id": 3})
    with engine.begin() as c:
        c.execute(text("insert into session_htmlit_decks (session_id, story_json, version) values (:p, '{}', 1)"), {"p": pk})
    assert htmlit_deck.session_kind(sid) == "htmlit"

def test_rule2_slide_rows_mean_slides_even_with_the_htmlit_row_selected(env, deck_fixture):
    # deck_fixture gives a session with session_slides rows; point its config at the html-it row
    _, _, ds_id = env
    sid = deck_fixture.session_id_with_slides(config={"design_system_id": ds_id})
    assert htmlit_deck.session_kind(sid) == "slides"

def test_rule3_the_active_row_on_agent_mode_means_htmlit(env):
    _, factory, ds_id = env
    sid, _ = _session(factory, config={"design_system_id": ds_id}, deck_mode="agent")
    assert htmlit_deck.session_kind(sid) == "htmlit"
    sid2, _ = _session(factory, config={"design_system_id": ds_id}, deck_mode=None)
    assert htmlit_deck.session_kind(sid2) == "htmlit"

def test_rule3_needs_an_active_row_and_not_legacy(env):
    engine, factory, ds_id = env
    sid, _ = _session(factory, config={"design_system_id": ds_id}, deck_mode="legacy")
    assert htmlit_deck.session_kind(sid) == "slides"
    with engine.begin() as c:
        c.execute(text("update design_system set is_deleted=1 where id=:i"), {"i": ds_id})
    sid2, _ = _session(factory, config={"design_system_id": ds_id}, deck_mode="agent")
    assert htmlit_deck.session_kind(sid2) == "slides"

def test_an_imported_row_with_the_marker_is_ordinary(env):
    engine, factory, _ = env
    with engine.begin() as c:
        c.execute(text("insert into design_system (name, manifest_json, published, created_by) values "
                       "('Look-alike', :m, 1, 'admin@x')"), {"m": json.dumps({"name": "x", "x-tellr-deck-kind": "htmlit"})})
        other = c.execute(text("select id from design_system where name='Look-alike'")).scalar_one()
    sid, _ = _session(factory, config={"design_system_id": other}, deck_mode="agent")
    assert htmlit_deck.session_kind(sid) == "slides"

def test_rule4_otherwise_slides(env):
    _, factory, _ = env
    sid, _ = _session(factory, config={"slide_style_id": 1})
    assert htmlit_deck.session_kind(sid) == "slides"

def test_contributor_session_reads_the_owner_kind(env, contributor_session):
    """Review Focus 3: the kind is the deck owner's, read through _get_deck_owner_session."""
    _, _, ds_id = env
    owner_sid, contrib_sid = contributor_session.make(owner_config={"design_system_id": ds_id}, owner_deck_mode="agent")
    assert htmlit_deck.session_kind(contrib_sid) == htmlit_deck.session_kind(owner_sid) == "htmlit"

def test_lookup_errors_fail_closed_on_turns_and_quietly_elsewhere(monkeypatch, caplog):
    def boom(*a, **k):
        raise RuntimeError("database unavailable")
    monkeypatch.setattr(htmlit_deck, "_owner", boom)
    with pytest.raises(RuntimeError):
        htmlit_deck.session_kind("s1")
    assert htmlit_deck.session_kind_quietly("s1") == "slides"
    assert "html-it" in caplog.text

def test_strip_for_legacy(env):
    _, _, ds_id = env
    stripped = htmlit_deck.strip_for_legacy({"design_system_id": ds_id, "tools": [1]}, "legacy")
    assert stripped["design_system_id"] is None and stripped["tools"] == [1]
    assert stripped["slide_style_id"] is not None          # seeded default slide style
    same = {"design_system_id": ds_id}
    assert htmlit_deck.strip_for_legacy(same, "agent") == same
    assert htmlit_deck.strip_for_legacy({"design_system_id": 999999}, "legacy") == {"design_system_id": 999999}

def test_two_legacy_messages_never_keep_the_htmlit_row(chat_client, env):
    """The lock, then the chat sync: the browser keeps resending the html-it row."""
    _, factory, ds_id = env
    sid = chat_client.new_session()
    for text_ in ("first", "second"):
        chat_client.send(sid, text_, agent_config={"design_system_id": ds_id}, deck_mode="legacy")
        stored = chat_client.stored_config(sid)
        assert stored.get("design_system_id") != ds_id
        assert stored.get("slide_style_id") is not None

def test_agent_config_put_on_a_legacy_session_strips(chat_client, env):
    _, _, ds_id = env
    sid = chat_client.new_session(); chat_client.send(sid, "hi", agent_config={}, deck_mode="legacy")
    r = chat_client.client.put(f"/api/sessions/{sid}/agent-config", json={"design_system_id": ds_id})
    assert r.status_code == 200
    assert chat_client.stored_config(sid).get("design_system_id") != ds_id

def test_load_profile_into_a_legacy_session_strips(chat_client, env):
    _, _, ds_id = env
    sid = chat_client.new_session(); chat_client.send(sid, "hi", agent_config={}, deck_mode="legacy")
    profile_id = chat_client.make_profile(agent_config={"design_system_id": ds_id})
    assert chat_client.client.post(f"/api/sessions/{sid}/load-profile/{profile_id}").status_code == 200
    assert chat_client.stored_config(sid).get("design_system_id") != ds_id
```

`chat_client` is a fixture in this file built on the existing chat-route test harness (the pre-pass names
the nearest one, for example the tests that exercise `_maybe_create_session`). It patches the graph run
to a no-op so `send` only drives the lock and the config sync. `deck_fixture.session_id_with_slides` and
`contributor_session.make` wrap the existing `deck_fixture` and `contributor_session` fixtures in
`tests/unit/conftest.py`; add the two helper methods there if they do not exist, as thin wrappers over
what those fixtures already build.

- [ ] **Step 2: Run them to confirm red**

Run: `uv run --no-sync pytest tests/unit/test_htmlit_session_kind.py -q`
Expected: FAIL (`AttributeError: session_kind`).

- [ ] **Step 3: Implement**

```python
def htmlit_design_system_id(db=None):
    from src.database.models import DesignSystem
    def q(s):
        row = (s.query(DesignSystem.id)
                .filter(DesignSystem.created_by == CREATED_BY, DesignSystem.is_deleted.is_(False)).first())
        return row[0] if row else None
    if db is not None:
        return q(db)
    from src.core.database import get_db_session
    with get_db_session() as s:
        return q(s)


def session_kind(session_id: str) -> str:
    from src.core.database import get_db_session
    from src.database.models import HtmlitDeck, SessionSlide
    with get_db_session() as db:
        owner = _owner(db, session_id)
        if owner is None:
            return "slides"
        if db.query(HtmlitDeck.id).filter(HtmlitDeck.session_id == owner.id).first():
            return "htmlit"
        if _owner_has_slide_rows(db, owner.id):
            return "slides"
        ds_id = ((owner.agent_config or {}).get("design_system_id"))
        if ds_id and ds_id == htmlit_design_system_id(db) and owner.deck_mode != "legacy":
            return "htmlit"
        return "slides"


def session_kind_quietly(session_id):
    if not session_id:
        return "slides"
    try:
        return session_kind(session_id)
    except Exception:
        logger.warning("html-it kind lookup failed; treating it as a Tellr slides deck", exc_info=True)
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
        from src.core.settings_db import get_default_slide_style_id
        out["slide_style_id"] = get_default_slide_style_id()
    return out
```

`_owner_has_slide_rows(db, owner_pk)` is a one-query helper: any `SessionSlide` row joined to the owner's
`session_slide_decks` row (match the existing join in `session_manager.py`; the pre-pass names it).
`deck_mode` and `agent_config` must be read from the **owner** row, the same hop
`resolve_engine_mode` uses (`chat_service.py:152`).

Apply `strip_for_legacy` at the four writers, each inside its existing transaction, with the owner's
`deck_mode`:

1. `add_user_message` lock (`session_manager.py:2156`-`:2171`): right after it sets `deck_mode = 'legacy'`,
   `owner.agent_config = htmlit_deck.strip_for_legacy(owner.agent_config, "legacy", db)`.
2. `_maybe_create_session` (`chat.py:537`-`:548`): `config = htmlit_deck.strip_for_legacy(config, owner_deck_mode)`
   before the write. A NULL `deck_mode` with a request `deck_mode == "legacy"` counts as legacy, because the
   lock in (1) runs later in the same request; pass `owner_deck_mode or request.deck_mode`.
3. Agent-config PUT (`agent_config.py:270`): the same, before the write.
4. Load profile (`profiles.py:246`, write `:272`): the same, before the write.

- [ ] **Step 4: Run the tests to confirm green**

Run: `uv run --no-sync pytest tests/unit/test_htmlit_session_kind.py tests/unit -k "agent_config or profile or deck_mode" -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/services/htmlit_deck.py src/api tests/unit
git -c commit.gpgSign=false commit -m "feat(htmlit): session_kind and strip_for_legacy at the four config writers

Co-authored-by: Isaac <no-reply@databricks.com>"
```

---

### Task 4: Turn state keys and the analyst's synthesis

**Models:** `test=opus impl=sonnet`

**Files:**
- Modify: `src/services/graph/state.py` (`_EMPTY_FOR` at `:59`; `GraphState` fields),
  `src/services/graph/builder.py` (`invoke_graph`, next to `describe_only` at `:369`),
  `src/services/graph/nodes.py` (`data_analyst_node` updates at `:6488`; rounds-cap return at `:6309`)
- Test: `tests/unit/test_htmlit_graph_state.py`

**Interfaces:**
- Consumes: `htmlit_deck.session_kind` (Task 3).
- Produces: state keys `htmlit_deck` (bool), `user_request` (str), `htmlit_saved` (bool | None),
  `analyst_synthesis` (list[str], `turn_scoped_concat`), `htmlit_changes` (dict | None), each read only
  through `scoped_vals`.

- [ ] **Step 1: Write the failing tests**

```python
import pytest
from src.services.graph import state as st
from src.services.graph.state import scoped, scoped_vals, turn_scoped_concat

NEW = {"htmlit_deck": False, "user_request": "", "htmlit_saved": None, "analyst_synthesis": [], "htmlit_changes": None}

def test_the_five_keys_are_registered_with_their_empty_values():
    for key, empty in NEW.items():
        assert key in st._EMPTY_FOR and st._EMPTY_FOR[key] == empty
        assert scoped_vals({"turn_id": "t"}, key) == empty

def test_graph_state_declares_them_and_synthesis_concatenates():
    hints = st.GraphState.__annotations__
    for key in NEW:
        assert key in hints
    a = scoped("t", ["one"]); b = scoped("t", ["two"])
    assert scoped_vals({"turn_id": "t", "analyst_synthesis": turn_scoped_concat(a, b)}, "analyst_synthesis") == ["one", "two"]

def test_invoke_graph_seeds_the_keys_from_the_turn(fake_graph_invocation, monkeypatch):
    monkeypatch.setattr("src.services.htmlit_deck.session_kind", lambda sid: "htmlit")
    seen = fake_graph_invocation(initial={"architect_message": "Build a churn deck"})
    assert scoped_vals(seen, "htmlit_deck") is True
    assert scoped_vals(seen, "user_request") == "Build a churn deck"
    assert scoped_vals(seen, "htmlit_saved") is None

def test_invoke_graph_fails_closed_when_the_kind_lookup_fails(fake_graph_invocation, monkeypatch):
    def boom(sid):
        raise RuntimeError("db down")
    monkeypatch.setattr("src.services.htmlit_deck.session_kind", boom)
    with pytest.raises(RuntimeError):
        fake_graph_invocation(initial={"architect_message": "x"})

def test_analyst_writes_the_spotlighted_message_not_raw_synthesis(run_data_analyst):
    out = run_data_analyst(raw_synthesis="RAW <<GENIE>> text")
    [entry] = scoped_vals({"turn_id": out["turn_id"], **out["updates"]}, "analyst_synthesis")
    assert entry == out["updates"]["architect_message"]
    assert entry != "RAW <<GENIE>> text"

def test_rounds_cap_writes_no_synthesis(run_data_analyst):
    out = run_data_analyst(at_rounds_cap=True)
    assert scoped_vals({"turn_id": out["turn_id"], **out["updates"]}, "analyst_synthesis") == []
```

`fake_graph_invocation` and `run_data_analyst` are fixtures in this file. Build them from the existing
`invoke_graph` and `data_analyst_node` tests (`tests/unit/test_graph_builder.py` and
`tests/unit/test_graph_nodes.py`; the pre-pass names the exact helpers): `fake_graph_invocation` patches the
compiled graph's `invoke` to capture its input state and returns it; `run_data_analyst` drives
`data_analyst_node` with a fake Genie answer, as the existing analyst tests do, and returns
`{"turn_id", "updates"}`.

- [ ] **Step 2: Run them to confirm red**

Run: `uv run --no-sync pytest tests/unit/test_htmlit_graph_state.py -q`
Expected: FAIL (`KeyError` / missing keys).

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

`builder.py`, in `invoke_graph`'s dict next to `describe_only`:

```python
            "htmlit_deck": scoped(turn_id, htmlit_deck.session_kind(session_id) == "htmlit"),
            "user_request": scoped(turn_id, (initial or {}).get("architect_message") or ""),
            "htmlit_saved": scoped(turn_id, None),
```

`session_kind` is called before the dict is built, after the pin load (`:345`), so its exception
propagates out of `invoke_graph` (fail closed).

`nodes.py`, in `data_analyst_node`'s `updates` (`:6488`):
`"analyst_synthesis": scoped(turn_id, [architect_message]),`; at the rounds-cap return (`:6309`), add
`"analyst_synthesis": scoped(turn_id, []),` to the returned updates.

- [ ] **Step 4: Run the tests to confirm green**

Run: `uv run --no-sync pytest tests/unit/test_htmlit_graph_state.py tests/unit/test_graph_state.py tests/unit/test_graph_builder.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/services/graph tests/unit/test_htmlit_graph_state.py
git -c commit.gpgSign=false commit -m "feat(htmlit): turn-scoped html-it keys and the analyst synthesis

Co-authored-by: Isaac <no-reply@databricks.com>"
```

---

### Task 5: The architect on an html-it deck

**Models:** `test=opus impl=opus`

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

def test_architect_view_accepts_a_numeric_key_number():
    """Review Focus 2."""
    story = json.loads((FIX / "pov_example.json").read_text())
    story.setdefault("key_numbers", [{"label": "Sites", "value": "3"}])
    story["key_numbers"][0]["value"] = 42
    if htmlit_deck.check_story(story).ok:   # only if the schema allows a number
        spec = htmlit_deck.architect_view(story, 7)
        assert spec.resolved_data.figures[0].value in (42, "42")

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
    assert any(f["key"] == "Churn" for f in run.updates["deck_spec"]["resolved_data"]["figures"])

def test_a_pasted_story_makes_no_model_call(architect_harness):
    story = json.loads((FIX / "pov_example.json").read_text())
    run = architect_harness(htmlit=True, story=None, message="```json\n" + json.dumps(story) + "\n```")
    assert run.model_calls == 0
    assert run.updates["architect_intent"] == "build"
    assert run.said == ["Building the deck from the story you gave."]

def test_slides_decks_are_unchanged_and_never_see_the_htmlit_row(architect_harness):
    run = architect_harness(htmlit=False, story=None, answer={"intent": "build"})
    assert all(d.get("created_by") != "system:htmlit" for d in run.payload["design_system_library"])
    assert run.went_through_full_build_path
```

`architect_harness` is a fixture in this file built on the existing `architect_node` test machinery
(`tests/unit/test_graph_nodes.py`; the pre-pass names the helpers that fake the runtime, the conversation,
`read_deck_spec`, and the say). It seeds `htmlit_deck` and `user_request` through `scoped`, stores the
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
    figures = [ResolvedFigure(key=str(k.get("label", "")), value=k.get("value") if isinstance(k.get("value"), str) else str(k.get("value")),
                              source=str(k.get("source") or "html-it story"))
               for k in (story.get("key_numbers") or []) if isinstance(k, dict)]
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

Match the field and class names to `src/domain/deck_spec.py:75`-`:110` and `:158`-`:178`; the
pre-pass corrects any name that differs. `audience` and `next_step` may be strings or objects in the
schema; if either is an object, use its text field the schema names. `ResolvedFigure.value` takes a
string, so a number is stringified (Review Focus 2).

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
- `"design_system_library": [] if htmlit else [d for d in _design_system_library() if d.get("created_by") != htmlit_deck.CREATED_BY]`
  (make `_design_system_library` carry `created_by`, or filter by id against `htmlit_design_system_id()`,
  whichever its current shape supports);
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
                spec_out = _with_genie_figures(spec_out, _code_owned_genie_figures(state))
                updates["deck_spec"] = spec_out.model_dump()
            if intent == "edit":
                updates["htmlit_changes"] = scoped(turn_id, {
                    "target_positions": list(out.target_positions or []),
                    "operations": [o.model_dump() if hasattr(o, "model_dump") else o for o in (out.operations or [])],
                    "deck_changes": (out.deck_changes.model_dump() if hasattr(out.deck_changes, "model_dump") else out.deck_changes),
                })
```

Use the same helper call shapes `nodes.py:5221` uses for `_with_genie_figures` and
`_code_owned_genie_figures` (`:3581`); the snippet's argument order is the intent, the existing call is
the truth. `deck_spec` must be a declared `GraphState` key already (it is read as `state["deck_spec"]`);
if it is not, the pre-pass flags it. The existing `ask_data` handling inside the branch stays as it is.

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

**Files:**
- Modify: `src/services/agent_runtime.py` (new method beside `run`, `:1061`), `src/services/agent_runtime_identity.py`
  (`AgentInvocationIdentity`, `:14`)
- Test: `tests/unit/test_agent_runtime.py` (extend `test_run_published_baseline_resolves_exactly_as_run_does`,
  `:1679`), `tests/unit/test_htmlit_runtime.py`

**Interfaces:**
- Consumes: nothing from earlier tasks.
- Produces:
  - `AgentInvocationIdentity.prompt_owner: str | None = None` (last field, defaulted)
  - `AgentRuntime.run_code_owned_prompt(self, agent_key: str, graph_release_id: int, prompt: str, schema: type[BaseModel], assembly_context: AgentAssemblyContext) -> AgentInvocationResult`

- [ ] **Step 1: Write the failing tests**

In `tests/unit/test_agent_runtime.py`, extend the AST test at `:1679`: it already extracts `run`'s
resolution statements and compares them with the baseline's. Add `run_code_owned_prompt` to the set it
compares, so the resolution prefix of `run_code_owned_prompt` (role check through the loader try/except,
`:1061`-`:1087`) must equal `run`'s statement for statement.

`tests/unit/test_htmlit_runtime.py`:

```python
import pytest
from pydantic import BaseModel
from typing import Any
from src.services.agent_runtime import AgentAssemblyContext, UnknownAgentKeyError
from src.services.persisted_graph_release import PinnedInvocationEndpointError

class StoryAnswer(BaseModel):
    story: dict[str, Any]

def test_it_uses_the_pinned_builder_config_and_records_prompt_owner(runtime_with_fakes):
    rt, adapter, sink = runtime_with_fakes(answer={"story": {"title": "x"}})
    ctx = AgentAssemblyContext(design_system_active=False, root_session_id="owner", actor_session_id="actor")
    result = rt.run_code_owned_prompt("builder", 11, "PROMPT", StoryAnswer, ctx)
    assert adapter.last_prompt == "PROMPT" and adapter.last_schema is StoryAnswer
    assert adapter.last_config.endpoint == rt.pinned_builder_config(11).endpoint
    assert adapter.last_config.max_tokens == rt.pinned_builder_config(11).max_tokens
    [identity] = sink.identities
    assert identity.agent_key == "builder" and identity.graph_release_id == 11
    assert identity.prompt_owner == "htmlit"
    assert identity.root_session_id == "owner" and identity.actor_session_id == "actor"
    assert result.output["story"] == {"title": "x"}

def test_every_other_call_records_no_prompt_owner(runtime_with_fakes):
    rt, adapter, sink = runtime_with_fakes(answer={})
    rt.run("builder", 11, {}, AgentAssemblyContext(design_system_active=False))
    assert sink.identities[-1].prompt_owner is None

def test_an_unknown_key_is_refused_before_resolution(runtime_with_fakes):
    rt, *_ = runtime_with_fakes(answer={})
    with pytest.raises(UnknownAgentKeyError):
        rt.run_code_owned_prompt("story_writer", 11, "P", StoryAnswer, AgentAssemblyContext(design_system_active=False))

def test_provider_unavailable_maps_to_pinned_endpoint_error(runtime_with_fakes):
    rt, adapter, _ = runtime_with_fakes(answer={}, provider_unavailable=True)
    with pytest.raises(PinnedInvocationEndpointError):
        rt.run_code_owned_prompt("builder", 11, "P", StoryAnswer, AgentAssemblyContext(design_system_active=False))
```

`runtime_with_fakes` builds an `AgentRuntime` with the fake loader, fake adapter, and fake identity sink
the existing `test_agent_runtime.py` suite uses (the pre-pass names them). `result.output` and
`pinned_builder_config` stand for however that suite reads a result's validated output and the pinned
definition's saved model configuration (`saved_model_configuration`, `:228`); use the suite's own access.

- [ ] **Step 2: Run them to confirm red**

Run: `uv run --no-sync pytest tests/unit/test_htmlit_runtime.py tests/unit/test_agent_runtime.py -q -k "code_owned or resolves_exactly or prompt_owner"`
Expected: FAIL (`AttributeError: run_code_owned_prompt`).

- [ ] **Step 3: Implement**

Add `prompt_owner: str | None = None` as the last field of `AgentInvocationIdentity`, with a comment:
"Set only by `run_code_owned_prompt`: the prompt was not the definition's, so the revision and hash name the
definition whose endpoint and limits the call used, and this names whose prompt it was."

`run_code_owned_prompt`: copy `run`'s body from the role check through the loader try/except verbatim
(the AST test holds it there). Then follow `_run_resolved` (`:1238`) with three differences: the prompt is
the argument (no `PromptAssembler`), the schema is the argument, and the identity is built with
`prompt_owner="htmlit"`. Keep its `ModelProviderUnavailableError` → `PinnedInvocationEndpointError`
mapping (`:1353`). The model configuration is the definition's own `saved_model_configuration` with no
override. If `_run_resolved` can take an optional `prompt_override` and `schema_override` and an
`identity_extra` cleanly, add those as keyword-only parameters instead of copying it, and have
`run_code_owned_prompt` call it; either shape passes the tests.

Check `TestNoCallSiteMayTraceBlank` (`tests/unit/test_graph_nodes.py`) and #265's
`test_every_production_runtime_call_passes_all_four_pinned_arguments`: if either scans for runtime method
calls by name, add `run_code_owned_prompt` to what they check (five arguments, with a real assembly
context), not to an exemption list.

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

**Files:**
- Modify: `src/services/htmlit_deck.py` (`save_story`), `src/database/models/generation_snapshot.py`
  (`htmlit_deck_json`, beside `:24`-`:38`), `src/core/database.py` (`_migrate_generation_snapshot_htmlit`,
  beside `_migrate_generation_snapshots`, `:1526`), `src/services/generation_rollback.py`
  (`take_generation_snapshot` `:183`; `_restore_deck` `:436`, before the early return `:453`-`:460`)
- Test: `tests/unit/test_htmlit_storage.py`

**Interfaces:**
- Consumes: `HtmlitDeck`, `_owner`, `topic_count` (Task 1).
- Produces:
  - `htmlit_deck.save_story(session_id: str, story: dict, *, actor_session_id: str) -> int` (new version;
    one transaction: `fence_turn_write(db)`, story upsert, deck row create-or-update with `title` and
    `slide_count`, `record_shared_deck_mutation(operation="save_deck", object_type="deck")`)
  - `GenerationSnapshot.htmlit_deck_json: JSON | None` (`{"story_json", "version"}` or NULL)

- [ ] **Step 1: Write the failing tests**

```python
import json, pathlib
import pytest
from src.services import htmlit_deck

FIX = pathlib.Path(__file__).parent / "fixtures" / "htmlit_stories"
POV = json.loads((FIX / "pov_example.json").read_text())

def test_save_story_writes_story_deck_row_and_mutation_in_one_transaction(storage_env):
    sid = storage_env.new_session()
    with storage_env.turn(sid):
        v = htmlit_deck.save_story(sid, POV, actor_session_id=sid)
    assert v == 1
    deck = storage_env.deck_row(sid)
    assert deck.title == POV["title"] and deck.slide_count == htmlit_deck.topic_count(POV)
    assert storage_env.slide_rows(sid) == 0
    [m] = storage_env.mutations(sid)
    assert (m.operation, m.object_type) == ("save_deck", "deck")

def test_a_stopped_turn_cannot_save(storage_env):
    sid = storage_env.new_session()
    with storage_env.turn(sid, stopped=True):
        with pytest.raises(Exception):
            htmlit_deck.save_story(sid, POV, actor_session_id=sid)
    assert htmlit_deck.load(sid) is None and storage_env.deck_row(sid) is None

def test_contributor_save_lands_on_the_owner_and_is_attributed(storage_env):
    """Review Focus 3."""
    owner, contrib = storage_env.owner_and_contributor()
    with storage_env.turn(contrib):
        htmlit_deck.save_story(contrib, POV, actor_session_id=contrib)
    assert htmlit_deck.load(owner)["version"] == 1
    assert storage_env.mutations(owner)[-1].actor_session_id == contrib   # the field _foreign_change_since reads

def test_stop_after_save_on_a_first_build_removes_story_and_deck_row(storage_env):
    sid = storage_env.new_session()
    snap = storage_env.take_snapshot(sid)
    with storage_env.turn(sid):
        htmlit_deck.save_story(sid, POV, actor_session_id=sid)
    storage_env.rollback(snap)
    assert htmlit_deck.load(sid) is None
    assert storage_env.deck_row(sid) is None

def test_stop_after_save_on_an_edit_returns_the_previous_story(storage_env):
    sid = storage_env.new_session()
    with storage_env.turn(sid):
        htmlit_deck.save_story(sid, POV, actor_session_id=sid)
    snap = storage_env.take_snapshot(sid)
    revised = dict(POV, title="Revised title")
    with storage_env.turn(sid):
        htmlit_deck.save_story(sid, revised, actor_session_id=sid)
    storage_env.rollback(snap)
    back = htmlit_deck.load(sid)
    assert back["story"]["title"] == POV["title"] and back["version"] == 1

def test_a_foreign_contributor_save_refuses_the_stop(storage_env):
    owner, contrib = storage_env.owner_and_contributor()
    snap = storage_env.take_snapshot(owner)
    with storage_env.turn(owner):
        htmlit_deck.save_story(owner, POV, actor_session_id=owner)
    with storage_env.turn(contrib):
        htmlit_deck.save_story(contrib, dict(POV, title="theirs"), actor_session_id=contrib)
    assert storage_env.rollback(snap, expect_refused=True) == "refused"
```

`storage_env` is a fixture in this file on `_make_in_memory_engine`, patching `get_db_session` in every
module these paths import it from. `turn(sid, stopped=False)` opens a generation the way
`tests/unit/test_generation_rollback.py` does (the pre-pass names its helpers) and, when `stopped`,
marks it stopped so `fence_turn_write` refuses. `take_snapshot` calls `take_generation_snapshot`;
`rollback` calls the same restore path a Stop uses and returns its outcome. `owner_and_contributor`
wraps the `contributor_session` fixture.

- [ ] **Step 2: Run them to confirm red**

Run: `uv run --no-sync pytest tests/unit/test_htmlit_storage.py -q`
Expected: FAIL.

- [ ] **Step 3: Implement**

`save_story`:

```python
def save_story(session_id: str, story: dict, *, actor_session_id: str) -> int:
    from src.core.database import get_db_session
    from src.services.generation_fence import fence_turn_write
    from src.services.shared_deck_attribution import record_shared_deck_mutation
    with get_db_session() as db:
        fence_turn_write(db)
        owner = _owner(db, session_id)
        if owner is None:
            raise ValueError(f"no session {session_id!r}")
        version = _write(db, owner.id, story)
        deck = _ensure_deck_row(db, owner.id)
        deck.title = story.get("title") or deck.title
        deck.slide_count = topic_count(story)
        db.flush()
        record_shared_deck_mutation(db, deck=deck, actor_session_id=actor_session_id,
                                    operation="save_deck", object_type="deck")
        return version
```

`_ensure_deck_row` creates the owner's `session_slide_decks` row with the minimum the model requires if
none exists. Call `record_shared_deck_mutation` and `fence_turn_write` with their real signatures
(`shared_deck_attribution.py:64`, `generation_fence.py:63`), the way `SlideWriter` does
(`slide_repository.py:214`, `:279`).

Snapshot: add `htmlit_deck_json = Column(JSON, nullable=True)` and the migration:

```python
def _migrate_generation_snapshot_htmlit(conn) -> None:
    cols = {c["name"] for c in sa_inspect(conn).get_columns("generation_snapshots")}
    if "htmlit_deck_json" not in cols:
        conn.execute(text("ALTER TABLE generation_snapshots ADD COLUMN htmlit_deck_json JSON"))
```

Use the table name the model declares, and the JSON column type the neighbouring migrations use for
Postgres and SQLite.

`take_generation_snapshot`: read the owner's `HtmlitDeck` row and set
`htmlit_deck_json = {"story_json": row.story_json, "version": row.version}` or None.

`_restore_deck`: as its **first** step, before `if not snapshot.deck_present:`:

```python
    row = db.query(HtmlitDeck).filter(HtmlitDeck.session_id == owner_pk).first()
    saved = snapshot.htmlit_deck_json
    if saved is None:
        if row is not None:
            db.delete(row)
    else:
        if row is None:
            row = HtmlitDeck(session_id=owner_pk); db.add(row)
        row.story_json, row.version = saved["story_json"], saved["version"]
```

The existing deck restore then removes the deck row the turn created (snapshot had no deck), as it does
for a slides deck. Confirm `_foreign_change_since` (`:384`) sees the `save_deck` mutation; if it filters
by operation, add `save_deck`.

- [ ] **Step 4: Run the tests to confirm green**

Run: `uv run --no-sync pytest tests/unit/test_htmlit_storage.py tests/unit/test_generation_rollback.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src tests/unit/test_htmlit_storage.py
git -c commit.gpgSign=false commit -m "feat(htmlit): fenced story save, snapshot column, and rollback restore

Co-authored-by: Isaac <no-reply@databricks.com>"
```

---

### Task 8: The story writer node, its routing, and its progress phases

**Models:** `test=opus impl=opus`

**Files:**
- Create: `src/services/graph/story_writer.py`
- Modify: `src/services/htmlit_deck.py` (`build_prompt(payload, errors)`, `WRITE_RULES`, `REVISE_RULES`,
  `StoryAnswer`), `src/services/graph/routers.py` (`architect_router`), `src/services/graph/builder.py`
  (`build_graph`: node, edge map, `story_writer → END`; module docstring "Six nodes" → seven, `:18`),
  `src/services/graph/progress.py` (`TurnPhase`, `PHASE_RANK`)
- Test: `tests/unit/test_htmlit_story_writer.py`, `tests/unit/test_graph_routers.py` (extend)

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
    g = build_graph()
    assert "story_writer" in g.nodes
    assert ("story_writer", END) in {(e.source, e.target) for e in g.get_graph().edges}
```

Use the router test file's own imports and the destination names `_INTENT_ROUTES` uses (the analyst's node
name may differ from `"data_analyst"`; take it from the map). `writer_env` is a fixture in the story-writer
test file: a storage env as in Task 7, a fake `get_agent_runtime()` whose `run_code_owned_prompt` returns
the queued answers in order and records `(agent_key, graph_release_id, prompt, schema)`, a patched
`report_phase` that records phases, a patched message writer that records replies, and patched rename and
`create_version` that count calls. `payloads` are the dicts `story_payload` produced for each call (patch
`build_prompt` to record its `payload` argument and call through).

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
    outline = state.get("deck_spec") if isinstance(state.get("deck_spec"), dict) else None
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


def _call(state, prompt):
    from src.services.agent_runtime import get_agent_runtime
    from src.services.graph.nodes import _assembly_context
    ctx = _assembly_context(False, state.get("root_session_id"), state.get("actor_session_id"))
    result = get_agent_runtime().run_code_owned_prompt(
        "builder", state["graph_release_id"], prompt, htmlit_deck.StoryAnswer, ctx)
    return _story_from(result)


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
        check = htmlit_deck.check_story(story)
        if check.errors or check.gaps:
            story = _call(state, htmlit_deck.build_prompt(payload, check.errors + check.gaps))
            check = htmlit_deck.check_story(story)
        verb = "Revised the story and rebuilt" if current is not None else "Wrote the story and built"
    if check.errors:
        raise htmlit_deck.HtmlitStoryNotBuiltError(check.errors)
    report_phase(TurnPhase.BUILDING_DECK)
    htmlit_deck.save_story(session_id, story, actor_session_id=session_id)
    n = htmlit_deck.topic_count(story)
    reply = f"{verb} the html-it deck: {n} topics."
    if check.gaps:
        reply += "\n\nThese topics read their build lines with Builds off, because they have no whole-slide script yet:\n" + \
                 "\n".join(f"- {g}" for g in check.gaps)
    _persist_reply(state, reply)
    return {"htmlit_saved": scoped(turn_id, True)}
```

`_story_from(result)` reads the validated output's `story` dict (or returns `None` when absent, which
`check_story` reports as "the story must be one JSON object"). `_persist_reply` writes an assistant
`llm_response` message tagged with the turn's request id, after the architect's message, through the same
writer `_say_architect_message` uses (`nodes.py:2866`); pass a type of `llm_response`. The session id key
names (`actor_session_id`, `graph_release_id`) are the ones `invoke_graph` writes (`builder.py:360`-`:368`).
`save_story` already goes to the owner through `_owner`.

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

**Files:**
- Modify: `src/api/services/chat_service.py` (`_send_message_streaming_graph` failure branch, `:2060`-`:2081`)
- Test: `tests/unit/test_htmlit_failure.py`, and extend the ChatPanel rollback test in
  `frontend/src/components/ChatPanel/` (the one that asserts `FAILED_NOTICE`; the pre-pass names it)

**Interfaces:**
- Consumes: `HtmlitStoryNotBuiltError` (Task 1); the node raising it (Task 8).
- Produces: an `ERROR` event whose message is `str(HtmlitStoryNotBuiltError)`; the request in `error` with
  that `error_message`; MCP `get_deck_status` `"status": "failed"` with that message.

- [ ] **Step 1: Write the failing tests**

```python
import pytest
from src.services import htmlit_deck

ERR = htmlit_deck.HtmlitStoryNotBuiltError(["build: the story is missing topics"])

def test_the_chat_error_event_carries_the_html_it_message(stream_with_failing_graph):
    events = stream_with_failing_graph(ERR)
    [error] = [e for e in events if e.type == "error"]
    assert error.message.startswith("html-it's builder reported:")
    from src.api.services.chat_service import GRAPH_TURN_FAILED_MESSAGE
    assert error.message != GRAPH_TURN_FAILED_MESSAGE

def test_the_job_queue_request_ends_in_error_with_that_message(queued_request_with_failing_graph):
    request = queued_request_with_failing_graph(ERR)
    assert request.status == "error" and request.error_message == str(ERR)

def test_mcp_reports_failed(mcp_status_for_failed_request):
    body = mcp_status_for_failed_request(str(ERR))
    assert body["status"] == "failed" and str(ERR) in body["message"]
```

Build the three fixtures from the existing failure tests for `_send_message_streaming_graph`
(`SessionNotFoundError` kept unwrapped, `:2070`), the job queue rollback (`job_queue.py:392`-`:407`), and
MCP `get_deck_status`; the pre-pass names each.

Frontend (extend the existing ChatPanel rollback test):

```tsx
it('shows FAILED_NOTICE with the html-it message as its detail', async () => {
  // drive the same failed-request path the existing test drives, with this server message
  const message = "html-it's builder reported: build: the story is missing topics";
  // ...existing arrange/act with `message` as the server error...
  expect(screen.getByText(FAILED_NOTICE)).toBeInTheDocument();
  expect(screen.getByText(message)).toBeInTheDocument();
});
```

Write the arrange and act as copies of the existing test's lines, with the server message replaced.

- [ ] **Step 2: Run them to confirm red**

Run: `uv run --no-sync pytest tests/unit/test_htmlit_failure.py -q`
Expected: the chat event test FAILS (it carries `GRAPH_TURN_FAILED_MESSAGE`). The job-queue and MCP tests
may already pass; that is expected, because those paths need no change. Keep them as pins.

- [ ] **Step 3: Implement**

In the failure branch, beside the `SessionNotFoundError` case:

```python
        except htmlit_deck.HtmlitStoryNotBuiltError as exc:
            yield StreamEvent(type=StreamEventType.ERROR, message=str(exc))   # the event shape this branch already emits
            raise
```

Keep it unwrapped (re-raise the same exception, not `GraphTurnFailedError`), in the same order as the
existing case, and emit through the same helper the branch uses today.

- [ ] **Step 4: Run the tests to confirm green**

Run: `uv run --no-sync pytest tests/unit/test_htmlit_failure.py tests/unit -k "chat_service or job_queue" -q && (cd frontend && npx vitest run src/components/ChatPanel)`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/api/services/chat_service.py tests/unit/test_htmlit_failure.py frontend/src/components/ChatPanel
git -c commit.gpgSign=false commit -m "feat(htmlit): a story that cannot be built fails the turn with html-it's errors

Co-authored-by: Isaac <no-reply@databricks.com>"
```

---

### Task 10: Save points, restore, duplicate, and `deck_changed`

**Models:** `test=opus impl=sonnet`

**Files:**
- Modify: `src/api/services/chat_service.py` (save-point minting, `:2187`-`:2229`; `COMPLETE` metadata),
  `src/api/services/session_manager.py` (`create_version` `:3529`, its count at `:3647`; `restore_version`
  `:3816`; `duplicate_session` `:1693`, deck dict copy `:1746`), `src/api/mcp_server.py` (`deck_changed`, `:941`)
- Test: `tests/unit/test_htmlit_versions.py`

**Interfaces:**
- Consumes: `load`, `restore_from_save_point`, `topic_count`, `STORY_KEY`, `_write` (Task 1); `htmlit_saved` (Task 8).
- Produces: save point `deck_json` gains `htmlit_story` and `slide_count`; `COMPLETE` metadata gains
  `htmlit_saved: bool`.

- [ ] **Step 1: Write the failing tests**

```python
import json, pathlib
from src.services import htmlit_deck
FIX = pathlib.Path(__file__).parent / "fixtures" / "htmlit_stories"
POV = json.loads((FIX / "pov_example.json").read_text())

def test_one_save_point_per_saving_turn_and_none_on_discuss(turn_env):
    turn_env.complete_turn(intent="build", htmlit_saved=True, story=POV)
    turn_env.complete_turn(intent="discuss", htmlit_saved=None)
    [sp] = turn_env.save_points()
    assert sp.description == "html-it deck: wrote the story"
    assert sp.deck_json["htmlit_story"] == POV
    assert sp.slide_count == htmlit_deck.topic_count(POV)
    turn_env.complete_turn(intent="edit", htmlit_saved=True, story=dict(POV, title="x"))
    assert turn_env.save_points()[-1].description == "html-it deck: revised the story"

def test_versions_create_and_restore_round_trip_the_story(turn_env):
    turn_env.store(POV)
    n = turn_env.client.post(f"/api/sessions/{turn_env.sid}/versions/create", json={"description": "mine"}).json()["version_number"]
    turn_env.store(dict(POV, title="later"))
    assert turn_env.client.post(f"/api/sessions/{turn_env.sid}/versions/{n}/restore").status_code == 200
    assert htmlit_deck.load(turn_env.sid)["story"]["title"] == POV["title"]

def test_restore_without_story_keeps_the_current_story(turn_env):
    """Review Focus 5: a save point minted before any story."""
    n = turn_env.client.post(f"/api/sessions/{turn_env.sid}/versions/create", json={"description": "empty"}).json()["version_number"]
    turn_env.store(POV)
    assert turn_env.client.post(f"/api/sessions/{turn_env.sid}/versions/{n}/restore").status_code == 200
    assert htmlit_deck.load(turn_env.sid)["story"] == POV

def test_duplicate_live_and_from_a_version(turn_env):
    turn_env.store(POV)
    live = turn_env.duplicate()
    assert htmlit_deck.load(live)["story"] == POV and htmlit_deck.load(live)["version"] == 1
    assert turn_env.deck_row(live).slide_count == htmlit_deck.topic_count(POV)
    n = turn_env.mint_version()
    turn_env.store(dict(POV, title="later"))
    old = turn_env.duplicate(version_number=n)
    assert htmlit_deck.load(old)["story"]["title"] == POV["title"]
    assert htmlit_deck.session_kind(old) == "htmlit"

def test_mcp_deck_changed_follows_htmlit_saved(mcp_complete):
    assert mcp_complete(intent="build", htmlit_saved=True)["deck_changed"] is True
    assert mcp_complete(intent="build", htmlit_saved=None, htmlit=True)["deck_changed"] is False
    assert mcp_complete(intent="discuss", htmlit_saved=None, htmlit=True)["deck_changed"] is False
```

`turn_env` and `mcp_complete` are fixtures in this file built on the existing save-point tests (the
`create_version` and duplicate tests in `tests/unit/`; the pre-pass names them). `complete_turn` drives the
post-seal minting code at `chat_service.py:2187`-`:2229` with a faked graph result carrying the intent and
`htmlit_saved`.

- [ ] **Step 2: Run them to confirm red**

Run: `uv run --no-sync pytest tests/unit/test_htmlit_versions.py -q`
Expected: FAIL.

- [ ] **Step 3: Implement**

- Minting (`chat_service.py:2187`-`:2229`): when the session's kind is `htmlit`, mint only when the final
  state's `scoped_vals(state, "htmlit_saved")` is true, with the description
  `"html-it deck: wrote the story"` when the turn's story version is 1, else `"html-it deck: revised the story"`.
  Put `htmlit_saved` in the `COMPLETE` metadata.
- `create_version`: after `deck_dict` is built, if `htmlit_deck.load(session_id)` returns a story, set
  `deck_dict[htmlit_deck.STORY_KEY] = story` and `deck_dict["slide_count"] = htmlit_deck.topic_count(story)`.
- `restore_version`: inside its transaction, `htmlit_deck.restore_from_save_point(db, owner.id, deck_dict)`
  (already a no-op without the key, which Review Focus 5 pins).
- `duplicate_session`: after the new session and its deck row exist, copy the story (live, or the save
  point's `htmlit_story` when `version_number` is given) with a direct `HtmlitDeck` insert at `version=1`,
  and set the new deck row's `slide_count` to the topic count.
- `mcp_server.py:941`: `deck_changed = intent in ("build", "edit") and (not is_htmlit or metadata.get("htmlit_saved") is True)`,
  where `is_htmlit` is `session_kind_quietly(session_id) == "htmlit"`.

- [ ] **Step 4: Run the tests to confirm green**

Run: `uv run --no-sync pytest tests/unit/test_htmlit_versions.py tests/unit -k "version or duplicate or save_point" -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src tests/unit/test_htmlit_versions.py
git -c commit.gpgSign=false commit -m "feat(htmlit): save points, restore, and duplicate carry the story

Co-authored-by: Isaac <no-reply@databricks.com>"
```

---

### Task 11: The three file routes, their headers, and the deck view block

**Models:** `test=opus impl=opus`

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

def test_view_permission_is_required(app_client):
    app_client.store(POV)
    assert app_client.get_file("deck.html", as_user="stranger@x").status_code in (403, 404)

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

`app_client` is a fixture in this file: the real FastAPI app (with `SecurityHeadersMiddleware`) on an
in-memory engine, an owner user, and helpers `store` (direct `_write`), `store_via_save_story` (Task 7's
`save_story` inside a fake turn), `get_file(name, as_user=owner)`, and `list_item` (from `GET /api/sessions`).
Copy the auth patching from the existing sessions route tests.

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
def get_htmlit_file(session_id: str, file_name: str, user=Depends(current_user)):
    if file_name not in htmlit_deck.FILES:
        raise HTTPException(status_code=404)
    _check_deck_permission_for_session(session_id, user, PermissionLevel.CAN_VIEW)
    loaded = htmlit_deck.load(session_id)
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
sentence. Use the permission helper's real signature (`_authz.py:187`). The 404 for a missing story must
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

**Files:**
- Create: `src/api/routes/_htmlit_guard.py`
- Modify: `src/api/routes/slides.py` (`:190`, `:278`, `:348`, `:418`, `:476`, `:546`, `:623`, `:787`, `:842`),
  `src/api/routes/verification.py` (`:111`, `:298`), `src/api/routes/export.py` (`:541`, `:725`, `:948`,
  `:1015`, `:1065`, `:1399`), `src/api/routes/google_slides.py` (`:361`, `:547`, `:619`)
- Test: `tests/unit/test_htmlit_refused_routes.py`

**Interfaces:**
- Consumes: `session_kind_quietly` (Task 3).
- Produces: `refuse_if_htmlit(session_id: str | None, *, export: bool = False) -> None` (raises
  `HTTPException(409, ...)` with the exact strings).

- [ ] **Step 1: Write the failing tests**

```python
import pytest

EDIT = "This is an html-it deck. Change it through the chat."
EXPORT = "This is an html-it deck. Export it from the deck's Print menu."

ROUTES = [
    ("post", "/api/sessions/{sid}/slides", EDIT),
    ("put", "/api/sessions/{sid}/slides/reorder", EDIT),
    ("patch", "/api/sessions/{sid}/slides/0", EDIT),
    ("patch", "/api/sessions/{sid}/slides/0/notes", EDIT),
    ("post", "/api/sessions/{sid}/slides/0/duplicate", EDIT),
    ("delete", "/api/sessions/{sid}/slides/0", EDIT),
    ("patch", "/api/sessions/{sid}/slides/0/verification", EDIT),
    ("patch", "/api/sessions/{sid}/slides/versions/1/verification", EDIT),
    ("post", "/api/sessions/{sid}/slides/versions/sync-verification", EDIT),
    ("post", "/api/verification/0", EDIT),
    ("post", "/api/verification/0/feedback", EDIT),
    ("post", "/api/export/pptx", EXPORT),
    ("post", "/api/export/pptx/async", EXPORT),
    ("post", "/api/export/pptx/editable/from-records", EXPORT),
    ("post", "/api/export/pptx/editable", EXPORT),
    ("post", "/api/export/pptx/editable/huashu/from-html", EXPORT),
    ("post", "/api/export/pptx/editable/from-images", EXPORT),
    ("post", "/api/export/google-slides", EXPORT),
    ("post", "/api/export/google-slides/from-records", EXPORT),
    ("post", "/api/export/google-slides/from-huashu", EXPORT),
]

@pytest.mark.parametrize("method,path,detail", ROUTES)
def test_every_refused_route_returns_its_409(htmlit_client, method, path, detail):
    r = htmlit_client.call(method, path.format(sid=htmlit_client.sid))
    assert r.status_code == 409 and r.json()["detail"] == detail

def test_from_images_refuses_only_with_an_htmlit_session_id(htmlit_client):
    assert htmlit_client.call("post", "/api/export/pptx/editable/from-images", with_session=False).status_code != 409

@pytest.mark.parametrize("method,path", [
    ("post", "/api/sessions/{sid}/slides/versions/create"), ("get", "/api/sessions/{sid}/slides/versions"),
    ("get", "/api/sessions/{sid}/slides/versions/current"),
])
def test_version_routes_keep_working(htmlit_client, method, path):
    assert htmlit_client.call(method, path.format(sid=htmlit_client.sid)).status_code != 409

def test_a_slides_deck_is_never_refused(slides_client):
    assert slides_client.call("patch", f"/api/sessions/{slides_client.sid}/slides/0/notes").status_code != 409
```

`htmlit_client.call` sends each route the minimal valid body it needs (the session id goes in the path or
in the body, whichever that route reads; for the export routes, the body field the route already uses).
Take each body from the route's request model. Copy the prefixes from how the routers are mounted
(`src/api/main.py` or the app factory); the paths above are the spec's, and the pre-pass corrects any
mounted prefix that differs.

- [ ] **Step 2: Run them to confirm red**

Run: `uv run --no-sync pytest tests/unit/test_htmlit_refused_routes.py -q`
Expected: FAIL.

- [ ] **Step 3: Implement**

```python
"""One refusal for every per-slide and export route on an html-it deck."""
from fastapi import HTTPException
from src.services import htmlit_deck

EDIT_DETAIL = "This is an html-it deck. Change it through the chat."
EXPORT_DETAIL = "This is an html-it deck. Export it from the deck's Print menu."


def refuse_if_htmlit(session_id, *, export: bool = False) -> None:
    if session_id and htmlit_deck.session_kind_quietly(session_id) == "htmlit":
        raise HTTPException(status_code=409, detail=EXPORT_DETAIL if export else EDIT_DETAIL)
```

Call it first in each listed handler, after the permission check, with the session id that handler
already reads. For `from-images` (`:1015`), call it only when `session_id` is given (`:1020`).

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

**Files:**
- Modify: `src/api/mcp_server.py` (`_build_deck_reply`, `:624`), `src/services/mcp_deck_preview.py`
  (`build_htmlit_preview`)
- Test: `tests/unit/test_mcp_server.py` (add beside `test_get_deck_reply_keeps_speaker_notes_out`, `:4039`)

**Interfaces:**
- Consumes: `topics`, `render`, `load_quietly`, `session_kind_quietly`.
- Produces: `build_htmlit_preview(deck_html: str, deck_url: str) -> str`; html-it replies with
  `slide_count` = topic count.

- [ ] **Step 1: Write the failing tests**

```python
def test_htmlit_preview_lists_topics_and_links_the_deck():
    from src.services.mcp_deck_preview import build_htmlit_preview, MCP_RESULT_BUDGET_BYTES
    from src.services import htmlit_deck
    import json, pathlib
    story = json.loads((pathlib.Path(__file__).parent / "fixtures/htmlit_stories/pov_example.json").read_text())
    deck = htmlit_deck.render(story, "deck.html")
    out = build_htmlit_preview(deck, "https://tellr.example/sessions/s1")
    labels = [t.label for t in htmlit_deck.topics(story)]
    positions = [out.index(l) for l in labels]
    assert positions == sorted(positions)
    assert "Preview: open the full html-it deck in tellr" in out and "https://tellr.example/sessions/s1" in out
    assert len(out.encode()) < MCP_RESULT_BUDGET_BYTES

def test_get_deck_reply_keeps_scripts_out_for_an_htmlit_deck(mcp_htmlit_deck):
    reply = mcp_htmlit_deck.get_deck()
    text = json.dumps(reply)
    for t in mcp_htmlit_deck.topics:
        for script in (t.whole_say, t.settled_say):
            if script:
                assert script not in text
    assert reply["slide_count"] == len(mcp_htmlit_deck.topics)
```

`mcp_htmlit_deck` mirrors the fixture `test_get_deck_reply_keeps_speaker_notes_out` uses, with a stored
html-it story in place of slide rows.

- [ ] **Step 2: Run them to confirm red**

Run: `uv run --no-sync pytest tests/unit/test_mcp_server.py -q -k htmlit`
Expected: FAIL.

- [ ] **Step 3: Implement**

```python
def build_htmlit_preview(deck_html: str, deck_url: str) -> str:
    import html as _h, re
    title = re.search(r"<title>(.*?)</title>", deck_html, re.S)
    labels = [_h.unescape(m.group(1)) for m in re.finditer(r'<section\b[^>]*\saria-label="([^"]*)"', deck_html)]
    items = "".join(f"<li>{_h.escape(l)}</li>" for l in labels)
    return (f"<h1>{_h.escape(_h.unescape(title.group(1).strip())) if title else 'html-it deck'}</h1>"
            f"<ol>{items}</ol><p><a href=\"{_h.escape(deck_url)}\">Preview: open the full html-it deck in tellr</a></p>")
```

Match the output format the existing preview builder returns (HTML or Markdown); if it is Markdown, emit
`# title`, a numbered list, and `[Preview: open the full html-it deck in tellr](url)` instead. In
`_build_deck_reply`, when `session_kind_quietly(session_id) == "htmlit"` and a story loads, set
`slide_count = topic_count(story)` and the preview to `build_htmlit_preview(render(story, "deck.html"), deck_url)`,
keeping the JSON part's shape.

- [ ] **Step 4: Run the tests to confirm green**

Run: `uv run --no-sync pytest tests/unit/test_mcp_server.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/api/mcp_server.py src/services/mcp_deck_preview.py tests/unit/test_mcp_server.py
git -c commit.gpgSign=false commit -m "feat(htmlit): MCP replies and previews for html-it decks

Co-authored-by: Isaac <no-reply@databricks.com>"
```

---

### Task 14: The deck frame, Present, hidden tools, and the Export lines

**Models:** `test=opus impl=sonnet`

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

Read the field name the deck uses for the presenter link in `htmlit:host-state` from the vendored
`src/vendor/html_it/examples/demo-package/DEMO_DECK.html` (around `:2490`); if it is not `presenter`, use
the real name in both the code and the test.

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

**Files:**
- Modify: `frontend/src/components/AgentConfigBar/AgentConfigBar.tsx` (list `:785`; mutual clear `:826`),
  `frontend/src/contexts/AgentConfigContext.tsx` (re-read after the first Legacy send), `frontend/src/services/api.ts`
  (`deck_kind` on design-system items), `frontend/src/types/turnProgress.ts` (`TURN_PHASES` and labels),
  `frontend/src/components/ChatPanel/stopGenerationCopy.ts`, `frontend/src/components/config/DesignSystemDetailPanel.tsx`
- Test: `AgentConfigBar.htmlit.test.tsx`, `AgentConfigContext.legacy.test.tsx`, `stopGenerationCopy.test.ts`
  (extend), `turnProgress.conformance.test.ts` (it reads `progress.py`; update its expectations),
  `DesignSystemDetailPanel.test.tsx` (extend)

**Interfaces:**
- Consumes: `deck_kind` (Task 2), the slides read's `htmlit` block (Task 11), `TurnPhase` values (Task 8).
- Produces: `stopDialogMessage(done: number, total: number, phase?: TurnPhase): string`;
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

`turnProgress` test: `TURN_PHASES` ends with `'writing_story', 'building_deck'`, and the labels are
`Writing the story` and `Building the deck`.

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

`DesignSystemDetailPanel.test.tsx`: for an item with `deck_kind: 'htmlit'`, the panel shows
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

Pass `progress?.phase` to `stopDialogMessage` at its call site in `ChatPanel.tsx`. `turnProgress.ts`: add
the two phases to `TURN_PHASES` and their labels where the existing labels live. The selector rules and the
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

**Files:**
- Create: `tests/unit/test_htmlit_browser.py`
- Test: the same file

**Interfaces:**
- Consumes: the route and headers (Task 11), the kit (Task 1).
- Produces: nothing new. This task is its tests; the implementer fixes only defects they expose, in the
  owning code, and reports each one.

**Browser rule.** The tests never launch a browser on a developer machine. When `SHARED_BROWSER_CDP` is
set (run `/Users/morgan.williams/Vibe/bin/vibe-browser.sh start`, then
`export SHARED_BROWSER_CDP=http://127.0.0.1:9555`), they attach with `connect_over_cdp`, open one new
context, and close only that context. Without it, they launch headless Chromium, which is what CI does.
They open no tab, window, or viewer outside that context.

- [ ] **Step 1: Write the tests**

```python
"""html-it decks in a real browser: the CSP, the presenter's previews, and Builds off."""
import json, os, pathlib, socket, threading, time
import pytest
import uvicorn
from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from src.api.middleware.security_headers import SecurityHeadersMiddleware, HTMLIT_DECK_MARKER
from src.services import htmlit_deck

pytestmark = pytest.mark.network
FIX = pathlib.Path(__file__).parent / "fixtures" / "htmlit_stories"
STORY = json.loads((FIX / "demo_example.json").read_text())

def _free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p

@pytest.fixture(scope="module")
def server():
    app = FastAPI(); app.add_middleware(SecurityHeadersMiddleware)
    @app.get("/s/htmlit/{name}", response_class=HTMLResponse)
    def f(name: str):
        return HTMLResponse(htmlit_deck.render(STORY, name),
                            headers={HTMLIT_DECK_MARKER: "deck" if name == "deck.html" else "page", "Cache-Control": "no-store"})
    @app.get("/host", response_class=HTMLResponse)
    def host():
        return HTMLResponse('<iframe name="htmlit-deck" src="/s/htmlit/deck.html" sandbox="allow-scripts allow-popups '
                            'allow-popups-to-escape-sandbox allow-modals allow-downloads" style="width:1360px;height:765px"></iframe>')
    port = _free_port()
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    t = threading.Thread(target=srv.run, daemon=True); t.start()
    while not srv.started: time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    srv.should_exit = True

@pytest.fixture
def page():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        cdp = os.environ.get("SHARED_BROWSER_CDP")
        browser = p.chromium.connect_over_cdp(cdp) if cdp else p.chromium.launch(headless=True)
        context = browser.new_context()
        try:
            yield context.new_page()
        finally:
            context.close()
            if not cdp:
                browser.close()

def test_the_deck_csp_lets_the_export_libraries_and_fonts_load(server, page):
    violations = []
    page.on("console", lambda m: "Content Security Policy" in m.text and violations.append(m.text))
    page.goto(server + "/s/htmlit/deck.html")
    page.wait_for_load_state("networkidle")
    # open the Print menu's PowerPoint export far enough to load its libraries
    loaded = page.evaluate("""async () => {
        const btn = [...document.querySelectorAll('button')].find(b => /print/i.test(b.textContent || ''));
        if (btn) btn.click();
        await new Promise(r => setTimeout(r, 1500));
        return { fonts: document.fonts.status, pptx: typeof window.PptxGenJS !== 'undefined' || !!document.querySelector('script[src*="pptxgenjs"]') };
    }""")
    assert not violations, violations
    assert loaded["fonts"] == "loaded"

def test_the_presenter_shows_the_deck_in_its_previews_from_an_opaque_origin(server, page):
    page.goto(server + "/s/htmlit/deck_presenter.html")
    page.wait_for_load_state("networkidle")
    frames = page.frames
    assert any(f.url.endswith("/s/htmlit/deck.html") or "deck.html" in f.url for f in frames)
    preview = next(f for f in frames if "deck.html" in f.url)
    assert preview.evaluate("document.querySelectorAll('section').length") > 0

def test_builds_off_reads_each_topics_whole_slide_script(server, page):
    page.goto(server + "/host")
    page.wait_for_load_state("networkidle")
    with page.expect_popup() as pop:
        page.frame(name="htmlit-deck").evaluate("""() => {
            const b = [...document.querySelectorAll('button')].find(x => /present/i.test(x.textContent || ''));
            b && b.click();
        }""")
    presenter = pop.value
    presenter.wait_for_load_state("networkidle")
    scripts = presenter.evaluate("""async () => {
        const toggle = [...document.querySelectorAll('button,input')].find(x => /builds/i.test(x.textContent || x.getAttribute('aria-label') || ''));
        toggle && toggle.click();
        await new Promise(r => setTimeout(r, 300));
        return document.querySelector('[data-role="say"], .say, #say')?.textContent || '';
    }""")
    whole = STORY["deck"]["whole_say"]
    assert any(v[:40] in scripts for v in whole.values())
```

The selectors above (the Print and Present buttons, the Builds toggle, the read-aloud box) are guesses at
html-it's markup. Before running, read the vendored `template-present-notes.html` and
`examples/demo-package/DEMO_DECK.html` and replace each with the element html-it really uses (its ids or
`data-` hooks). The assertions stay: no CSP violation and fonts loaded; a preview frame showing the deck's
sections; with Builds off, the read-aloud box shows a topic's `deck.whole_say` text.

- [ ] **Step 2: Run them**

Run: `/Users/morgan.williams/Vibe/bin/vibe-browser.sh start && SHARED_BROWSER_CDP=http://127.0.0.1:9555 uv run --no-sync pytest tests/unit/test_htmlit_browser.py -q`
Expected: PASS. A failure is a real defect in the CSP, the headers, or the frame sandbox: fix it in the
owning code (Task 11 or 14), rerun, and report it. Never relax a header to make a test pass without
recording why in the commit message.

- [ ] **Step 3: Commit**

```bash
git add tests/unit/test_htmlit_browser.py
git -c commit.gpgSign=false commit -m "test(htmlit): browser checks for the CSP, previews, and Builds off

Co-authored-by: Isaac <no-reply@databricks.com>"
```

---

### Task 17: The story-writer eval

**Models:** `test=opus impl=sonnet`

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
- `main`: for each case, build the payload, call the real model through the Databricks profile the way
  `evals/harness/auth.py` sets up a live call (its `DEFAULT_PROFILE`), using the builder endpoint from the
  v1 baseline config, with `StoryAnswer` as the structured output; print one JSON line per case with the
  scores; exit non-zero if any case does not build. No judge.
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

**Models:** `test=— impl=opus`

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
Expected: two JSON lines, each with `"builds": true`, `"gaps": 0`, and `"unsourced_figures": []`. Record each
`size_bytes` in the ledger. If the profile is not signed in, stop this step and record it as waiting on Morgan:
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
