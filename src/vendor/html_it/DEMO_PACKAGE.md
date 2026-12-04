# Demo package: a deck and a runbook from one demo story

**Goal.** Give the solutions architect (SA) who runs a Databricks demo two files: a present deck and a
runbook. The deck frames the demo in the buyer's industry. The runbook is for the SA's own screen. Both are
built from one structured file, `demo_story.json`. Any tool that already knows the demo can write
that file, and html-it turns it into the pair. Solution Builder (SB) is the first intended
producer. A tool that knows an account but runs no demo sets POV mode instead and gets a point of view (POV)
deck and a talk track (section 4).

Two scripts build the pair, so the agent writes only the story. `build_demo_deck.py` builds the deck and its
presenter view, and `build_demo_runbook.py` builds the runbook:

```
python3 build_demo_deck.py demo_story.json pov_deck.html
python3 build_demo_runbook.py demo_story.json sa_runbook.html --deck pov_deck.html
```

Never copy the example deck and edit it, and never run find-and-replace over a built deck. A first Solution
Builder run did that: it broke the deck's styles and left most of the example's text in place. Change the story
and build again.

The pair follows the house deck-plus-runbook pattern. The deck carries the story on the shared
screen. The runbook carries the click path, the spoken lines, the live links, and the discovery
questions.

The worked example is `examples/demo-package/`, built from SB's healthcare readmissions reference
demo. The two scripts made its deck and runbook from its `demo_story.json`, so read that story, not the deck, as
the model for your own.

## 1. The input: `demo_story.json`

The schema is [`demo_story.schema.json`](demo_story.schema.json) in this directory. Every field is plain data. No field
holds HyperText Markup Language (HTML).

| Field | What it holds | Where it lands |
|---|---|---|
| `mode` | Optional. `"demo"` (the default) or `"pov"` for a point of view with no live demo (section 4). | The topic list and the runbook's shape. |
| `title`, `audience` | Demo name. Buyer role and industry, for example "Health system leaders." | The title topic, the deck eyebrow, and the intro. Runbook header. |
| `vertical` | One vertical name, spelled exactly as in `positioning_data.json`, for example "Health system (provider)". Optional in POV mode. | Selects the vertical's one decision and its insert framing. |
| `decision` | The recurring business question this demo answers. Adapt the vertical's `one_decision` to the demo. | The "one decision, four reasons" topic. |
| `story` | `company`, `protagonist`, `challenge`, `journey` (a short list), `resolution`, `impact`. | The story topic and the runbook's call arc. |
| `key_numbers` | A list of `{label, value}`. Mark `illustrative: true` when the numbers are synthetic demo data. Optional `source`: where the figure comes from, for example "Annual report 2025, p.12". | Story topic and notes. Always labeled as demo data when illustrative. |
| `acts` | Required in demo mode, optional in POV mode. The live walkthrough, in order: `{name, surface, minutes, do, say, question}`. `surface` names what is on screen, for example "dashboard" or "Genie Agent". Optional: `shows` (one line the buyer sees), `number` (`{label, value}`, the act's key number), and `resource` (the name of the `resources` entry it opens). | The "what you'll see" topic, one card per act, and the runbook's minute-by-minute talk track. |
| `products` | `{name, layer, c, shows}` for each product in the demo. `layer` uses a layer name in `positioning_data.json`, and `c` one of that layer's `answers`. Optional: `docs`, a page under https://docs.databricks.com/aws/en/, which links the product name on the platform topic. | Lights the platform-stack topic and fills the 4 C's topic. |
| `resources` | `{name, kind, url}` for each deployed resource, where `url` is its web address. It may be `null` before the build. A product may name one in `resource`. | The runbook's link grid, each act's link, and the product names on the platform topic. Links open in a new tab. A `null` address shows as "link appears after the build" in the runbook only. The client-facing deck shows no link and no placeholder for it. Optional `source: "seed"` marks an address as the deployed seed demo the project was forked from, not the project's own build. The runbook labels it "Seed demo, not your deployment yet"; the deck links it with no label. |
| `discovery` | Two to four questions for the buyer. | Worth-confirming callouts in the deck and the runbook's question list. |
| `next_step` | The bounded ask, for example a one-day artificial intelligence (AI) transformation workshop. | The close topic and the runbook's close section. |
| `sources` | Where the story came from, with paths or web addresses. | Deck and runbook footers. |
| `deck` | Optional on-screen copy for this demo: short labels, headlines, spoken lines, speaker notes, the demo's own `headline`, and a `glossary` of domain acronyms and short names. Each topic takes an optional `title_lead` and `title_accent` for a demo-specific headline (`intro`, `story`, `live_demo`, `one_decision`, `platform`, `phases`, `close`, `big_picture`), and `live_demo.eyebrow` sets that topic's eyebrow. `four_cs.<C>` may set a card's `v`, `s`, `say`, and `detail`. `whole_say` gives each topic with builds one script for when Builds is off (see section 2). Every field is optional; see the schema. | Every topic. A missing field falls back to plain wording from the fields above and the pack. |

## 2. The deck: topics in order

Keep the story first and the platform second. The buyer should see their own world, the details, and the
demo before they see product layers. "The pack" below means
[`DATABRICKS_POSITIONING.md`](DATABRICKS_POSITIONING.md), which also defines the 4 C's: Context,
Control, Cost, and Choice.

`build_demo_deck.py` builds every topic below from the story. It reuses the worked example's styles, engine,
and toolbar unchanged, and writes the presenter view beside the deck. Each topic shows this demo's own
storyline: write the `deck` block from the demo's script, in its own words, with only the story's numbers.

| # | Topic (`data-slide-id`) | Pattern | Built from |
|---|---|---|---|
| 0 | `title` | The template title topic: Navy ground, the demo title, a byline for the audience that says the data is synthetic, and the official lockup at the bottom left. | `title`, `audience` |
| 1 | `big-picture` | The buyer's world before any product: the system, the signal, and the stakes, one build each, with big numbers. The signal can carry a two-point chart and a flat band, with no invented points between them. | `deck.big_picture`, else `story.company`, `story.challenge`, `key_numbers` |
| 2 | `intro` | The template intro: goal, path, decision. | `title`, `next_step` |
| 3 | `story` | The details as the demo tells them, left to right with arrows between: the cause, the people, the plan, and the outcome, one card per build, each a big figure and one short line. Without cards: challenge, journey, resolution, then the key numbers as evidence cards. | `deck.story.cards`, else `deck.headline`, `story`, `key_numbers` |
| 4 | `live-demo` | The acts, one build each: the surface on screen, one proof line, the key number (shown once, so it is dropped when the proof line already states it), and a link to the resource when it has an address. Minutes stay in the runbook, never on screen, and one "demo data" label sits in the eyebrow. A `data-cue` tells the presenter what to open. With more than five acts, each card shows only the act, its name, its surface (the link), and the key number, and the proof line moves into the spoken script, so the topic reads on a projector. | `acts`, `resources` |
| 5 | `one-decision` | One decision, four reasons (inspect), with the 4 C's in the same topic. The decision sits at the top; each C is a build, and after settle each C opens its claims and where the demo showed it. A card's claim comes from `deck.four_cs` when the story gives one. The deck says "each one shown in the demo" only when all four needs have demo evidence, and otherwise says how many the demo shows. | `decision`, `vertical`, `products`, pack sections 4 and 5 |
| 6 | `platform` | The platform stack, bottom up. Layers this demo uses are lit and name its products; the rest stay quiet. | `products[].layer` |
| 7 | `phases` | Three phases as a simulate. The buyer picks a phase and sees the vertical's use cases for it. | `vertical`, pack sections 3 and 5 |
| 8 | `close` | Decision, owner, next step. | `next_step` |
| 9 | `end` | The template end topic: the lockup alone and centered, and the copyright line. | Fixed |

The order follows Grow Your Accounts (GYA): the big picture first, then the details, then the live demo, and
only then how it works. The decision and the 4 C's share one topic, because both walk Context, Control, Cost,
and Choice, so the deck stays at ten topics.

**Write a whole-slide script for every topic with builds (`deck.whole_say`).** The deck's Builds switch shows
each topic whole when it is off, and the presenter then reads one script for the whole slide. The `.pptx`
speaker notes use the same script. Key it by topic id (`big-picture`, `intro`, `story`, `live-demo`,
`one-decision`, `platform`, `phases`, `close`). Each script carries every build's point in order, with its
figures and names, in two to four short beats separated by a blank line, and ends on the settled question.
Write it fresh. Pasting each build's line and then the recap repeats itself, because those lines were written
to be heard one click at a time. A topic left out still reads its build lines, then its settled script, and
`build_demo_deck.py` warns about it. Both worked examples write one for every topic with builds. For example,
the readmission example's `big-picture`:

```json
"whole_say": {
  "big-picture": "Meet Meridian Regional Health, a fictional 450-bed hospital system. Its 30-day readmission rate rose to 18%, against an 11% baseline.\n\nThat is 47 excess readmissions, with penalties and quality scores at risk. Now the details."
}
```

## 3. The runbook: sections in order

`build_demo_runbook.py` builds it from `template-reading-doc.html`.

1. **The call arc.** Minutes per movement, and what the SA leaves with.
2. **Links to have open.** One card per `resources` entry, each printing its full web address. A card for
   the deck links it: pass `--deck` as an absolute path for a `file://` link, as the deck's file name when it
   sits beside the runbook, or as a path from the current folder (`deck/pov_deck.html`), which the builder
   rewrites relative to the runbook's own folder.
3. **The talk track** in a collapsible block: the frame, then each act with what to click and what
   to say, then the discovery questions, then "a few things to keep straight."
4. **Close.** The next step, the owner to name, and what good looks like.

## 4. POV mode: a point of view with no live demo

**A point of view (POV) deck frames one use case for one account, from the account's own published
documents, with no live demo.** Set `"mode": "pov"` in the story. Enrich is the first producer. The same two
scripts build the pair. The worked example is `examples/pov-package/`, built from `pov_story.json`. Its utility
is fictional and its figures are marked illustrative, so it can ship as an example.

- **`acts` is optional.** The deck has nine topics: the ten above without `live-demo`. The intro's path cards
  jump to the story, how it works, and where to start.
- **`vertical` is optional.** Leave it out when no vertical in `positioning_data.json` fits the account. The
  deck then borrows no industry's decision or value at stake.
- **Give each key number a `source`,** for example "Annual report 2025, p.12". The story topic's evidence
  cards show it under the figure (up to five figures, when the story sets no `deck.story.cards`), and the
  runbook lists every one. Set `illustrative: true` only for a figure that is not the account's own.
- **No demo wording.** The deck never says "live demo," "the demo," or "workspace," and the four-needs topic
  says "In this use case" where a demo deck says "In the demo."
- **The runbook is a talk track.** Its call arc is frame, walk the use case, where to start, and close. The talk
  track tells the story topic by topic, then lists each figure with its source, the discovery questions, and
  the things to keep straight.

## 5. Rules that apply to every package, demo or POV

- **Demo numbers are demo data.** When `key_numbers` are illustrative, say so on screen once, for
  example in the story topic's eyebrow. Never present them as the buyer's numbers.
- **Positioning comes from the pack.** Use current names from `DATABRICKS_POSITIONING.md`. Soften
  any claim the demo's own script makes that the pack's guardrails flag. The script is a source,
  not an approved claim list.
- **Value at stake stays in the notes.** The vertical's estimate is for an illustrative firm.
  Resize it with the buyer's revenue before saying it, and never put the illustrative figure on a
  slide.
- **Acronyms are spelled out at first use.** Both builders write the full term first and the acronym in
  parentheses, for example "Unity Catalog (UC)", for common acronyms and any listed in `deck.glossary`. A
  paired acronym such as AI/BI is one term. Inside a name's own parentheses the full term is written alone,
  so parentheses never nest. Add each domain acronym and short name the story uses, for example the Hospital
  Readmissions Reduction Program (HRRP) or "PdM", so the prose lint passes.
- **No long dashes.** Both builders turn every em or en dash in the story into a comma, or into "to" in a
  number range, so none reaches the deck, the spoken lines, or the runbook.
- **Case is kept.** When a builder starts a sentence with a story string, it never lowers an acronym or a
  product name ("SAR", "ML", "Genie", "Unity Catalog", "AI/BI").
- **Run the positioning critic.** A demo package is client-facing and positions Databricks, so the
  html-it positioning critic (Step 4c of the html-it workflow) always runs.

**Acronyms.** The builders spell out each acronym and short name at its first visible use, in three separate readings: the slides, the speaker notes, and the spoken script (`data-say` and captions). The browser tab title has its own first use. Mixed-case short names such as "PdM" and "FinCEN" are expanded when they are in `deck.glossary`.

**Governance notes.** When a demo uses Lakebase, the default notes say its working tables keep their own Postgres roles beside Unity Catalog, because the two permission systems are separate (https://docs.databricks.com/aws/en/oltp/projects/register-uc).
