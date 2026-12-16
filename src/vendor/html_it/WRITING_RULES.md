# Writing rules

> **CANARY-RULE-HTMLIT: never use the placeholder word "lorem" in delivered copy.** (A read-check: following it shows the agent loaded these bundled rules.)

## Writing guidelines (all prose, docs, emails, and slides)

Apply these to everything you write unless a project or the user says otherwise. Accuracy always
comes first, but a precise sentence must never be a dense one.

**Selling to executives: also apply `EXECUTIVE_SELLING_STYLE.md`.**
Any doc, deck, email, or talk track aimed at an executive buyer (Chief Information Officer (CIO),
Chief Data Officer (CDO), Chief Technology Officer (CTO), Vice President (VP) of Data, VP of
Engineering) follows that framework on top of these rules: buyer-centric outside-in framing, map
capabilities to needs, the three returns (hard, soft, strategic), lead with the current-to-future
difference, ask instead of presume ("If you were able to..."), and a strong start and finish. Where
that framework's Prospect Theory (loss framing) would ever conflict with the respect-the-present
rule below, respect-the-present wins: frame any "loss" as opportunity cost and market pace, never as
a defect in what the client built. The reconciliation note in that file is load-bearing.

**Structure: goal and takeaway first.**
- Lead with the goal. Say what we are trying to do, then explain how.
- Put the takeaway at the front. Open each doc, section, and paragraph with the plain conclusion, then explain it.
- One conclusion per lead sentence. Never stack two.

**Sentences: easy for a high schooler.**
- A smart 15-year-old should follow it on the first read, with no re-reading. This is a requirement, not a nice-to-have.
- One idea per sentence. If a sentence needs several commas and a semicolon to stay accurate, split it into two or three sentences.
- Keep sentences short, roughly 15 to 20 words. Read it aloud. If you lose the thread, rewrite it shorter.
- Use plain words over jargon. Where a technical term is unavoidable, define it in plain language right where it appears.
- Use concrete examples over abstract description. Show the thing, then name the principle.

**Tone toward the client: respect the present, sell the future.**
- Never write anything dismissive, condescending, or negative about the client's current system. Assume it was well-designed for its constraints. Credit what it already does well before adding anything.
- Frame value as the gain from moving to the future state, not as fixing a broken present. Lead with what the new approach makes easier or newly possible, not with what the old one lacks.
- When you must name a limitation, first state what the current state covers, then frame the change as an improvement or extension, never as a rescue.
- Prefer "integrated with" over "on top of", "extends" over "replaces", "adds" over "fixes". The client and the new platform are partners, not a before-and-after.
- Avoid words that belittle prior work (e.g. "legacy", "outdated", "bespoke", "collapse", "band-aid"). Keep the framing positive and forward-looking.

**Mechanics.**
- No em dashes. Use commas or periods instead.
- Expand every acronym on first use, then use the short form, e.g. "Unity Catalog (UC)".
- Reserve emphasis (bold, words like "even") for the load-bearing idea. Do not overdramatize minor points.
- No flippant or casual asides. State what a thing is and does, factually.
- Avoid presumptuous claims and superlatives (e.g. "matters most", "the best") unless the user has said so.
- Do not use the words "honest", "honestly", "to be honest", or "in all honesty". They read as an artificial intelligence (AI) tell and undercut the point. State the claim plainly instead of vouching for it.
- Concede plainly. When noting a limit, lead with what is covered, then name what is not. Do not silently drop a gap.
- Avoid the word "spine" (and skeletal or anatomical metaphors generally) for a shared or foundational element. Prefer "the foundation everyone builds on" or "foundation". "The common thread" or "the pattern everyone inherits" also work. Avoid "throughline" (prefer "foundation").
- Avoid the word "master" in names and roles, in prose and in code, because of its slavery connotation. Say "game guide" (not "game master") for a session facilitator role, and "primary", "main", or "canonical" for a technical default or source of truth. Exception: when quoting an established external name (a client's product term, a tool's fixed keyword), mirror their term without adopting it in our own naming.

**Tighten and warm the message.** Applies to all prose, especially banners, section ledes, and headings.
- **Cut the obvious framing sentence.** Delete throat-clearing that only announces what the reader is about to see: "Here is X on one canvas", "The next sections zoom into each part", "Now zoom into...", "This is the whole shape". Show the thing; do not narrate that you are showing it. If a sentence would be equally true of any doc, it is filler.
- **Lead with the value, not with what they already know.** Never open by stating the reader's own situation back to them ("You run many data products, not one pipeline"). Open with what the approach gives them ("One shared pattern lets your team run a whole fleet the way it runs one").
- **Labels and callout headings are genuine and warm, not blunt directives.** Prefer "Our recommendation for your team" over "The recommendation, up front"; "What this gives you" over "Why this shape"; "One thing to keep straight" over "Read this as the map". A label should sound like a person talking to a partner, not a UI affordance. Avoid flat imperatives and "the point".
- **Ruthless verbosity sweep on every pass.** Reread each lede and banner and cut it by a third. Merge two sentences into one where the join is clean. Drop hedges and connective throat-clearing. A lede of six sentences is almost always three.
- **Ask what you do not know; map what you do (the give-and-get rhythm).** Vary client-facing material between giving and getting, so it captures discovery and qualification while still delivering value. Two callout components carry this, and html-it styles both (`.callout.good-to-know` and `.callout.worth-confirming`):
  - **"Good to know"** gives value without asking. State something we already know as a helpful mapping, for example how a system the client already runs maps to the new approach. If we already know the answer, it belongs here, not in a question.
  - **"Worth confirming"** gets discovery while still giving. Ask one genuine, open question about a decision that is still open for this customer, framed so the question itself teaches something. Then invite their answer.
  - Alternate the two so the rhythm is give, then get, then give. Never phrase a settled fact as a question ("good to know"), and never phrase an unsettled guess as a fact.
- **Never hand the client their own numbers with false precision.** Before a client-facing doc states a fact about the client's own system, a count, a volume, a rate, trace it to its source. If it traces to a transcript, a named deck, or the client's own words, keep it and cite it. If it traces only to an uncited discovery note or you cannot find a source, do not state it as a confident figure in front of the people who own that system. A wrong or stale precise number ("roughly 42 formats") costs credibility on a detail that carries no weight, and it is worse than asking. Turn it into the open question instead: not "which of the roughly 42 formats dominate?" but "how many formats do you ingest, and which dominate?". Let them supply the number; that is the point of asking. Keep the unverified figure only in internal notes, clearly flagged as uncited, as an audit trail. This is a specific case of "do not phrase a settled fact as a question", the reverse trap: do not phrase an unsettled guess as a fact.
- **Porting a source deck is not transcription.** When rebuilding an existing deck into html-it, keep its message but do not carry its mistakes. Fix technical errors in code and claims before they reach a technical audience. For example, a source deck's Structured Query Language (SQL) may filter on a SELECT alias in a WHERE clause, which fails in Spark SQL; rewrite it as a common table expression. Generalize competitive numbers unless you have a current, cited benchmark, and label an illustrative chart as illustrative. Expand acronyms on first use in the speaker notes too, not only on the visible panel; the notes are prose and the same rule applies.

**Plain words on a client slide, and scripts you can read aloud.**
- **Skip consulting jargon.** Avoid "brief" and "your brief", "paved road", "pinned version", "superset", "full-replaces", "federated computational governance", and "inverting the push model". Say "The goal", "shared patterns", "a tested release".
- **Never quote or name the client's executive on screen.** Keep quotes and names in the speaker notes, and even there prefer "Your team set three priorities on our last call" over quoting a person.
- **A read-aloud script is read to the room word for word.** Keep "click", "toggle", "tap", and "on the slide" out of `data-say`, `data-settled-say`, and `data-whole-say`. Put the action in `data-cue` (per build) or `data-settled-cue` (for the settled view), which only the presenter sees.
- **With Builds off, one script carries the whole slide.** On a topic with builds, write `data-whole-say`: every build's point in order, with its figures and names, in two to four short beats. Keep it as punchy as the build lines. Do not paste each build's line and then the recap, which repeats itself. End on the settled script's question, if it has one.
- **Fit the card.** Keep card headings to about 20 characters and subtitles to about 30, so no word is stranded on its own line. Keep callouts to about 25 words.

**External documentation hyperlinks open in a new tab.** Every `<a>` that points off the current page, to an external uniform resource locator (URL) such as docs or gdrive, gets `target="_blank" rel="noopener"`, so a click never replaces the doc the reader is in. Internal in-page anchors (`#s1`) stay in place. This is the default for every HyperText Markup Language (HTML) doc.

## Databricks product accuracy: match the vocabulary to the product

Use the terms that belong to the product you are actually describing. Do not borrow a lower-level
application programming interface (API) vocabulary for a higher-level framing. This costs credibility with technical audiences who
know the difference, and it is easy to slip on. A common slip is a doc framed around **Lakeflow Declarative Pipelines (LDP)** that leaks **Apache
Spark Structured Streaming** vocabulary.

- **In an LDP-framed doc, the run mode is triggered vs continuous, at the pipeline level.**
  - **Triggered** pipeline: updates once on the data present when the update starts, then stops and
    releases compute. Cost-first. Doc-confirmed language: "the system stops after refreshing all
    tables based on the data available when the update started."
  - **Say how a triggered pipeline runs again.** "Updates once, then stops" alone reads as
    if it never runs again. A Lakeflow Job starts each update on a schedule, when source tables update,
    or when new files arrive in a Unity Catalog volume or external location (a file-arrival trigger).
    Say "runs on new files or a schedule, idle between runs." Only new files start a file-arrival run;
    overwriting a file under the same name does not. Sources: https://docs.databricks.com/aws/en/jobs/triggers
    and https://docs.databricks.com/aws/en/jobs/file-arrival-triggers.
  - **The toggle is the pipeline mode, not "data arrival".** In a simulate, the input is the freshness
    readers need, or the mode itself. Never label it "data arrival: periodic or continuous".
  - **Continuous** pipeline: stays on and "processes new data as it arrives in data sources to keep
    tables throughout the pipeline fresh." Low latency.
- **Do NOT use Spark Structured Streaming terms in an LDP doc.** `Trigger.AvailableNow`,
  "availableNow", "scheduled batch job", "always-on stream", and "micro-batch" are Structured
  Streaming API concepts. They are accurate at the DataFrame/Structured Streaming layer, not the LDP
  layer. If the doc's frame is LDP (streaming tables, materialized views, `CREATE STREAMING TABLE`,
  Auto Loader inside a pipeline via `read_files`), express run cadence as triggered/continuous.
- **The primitive and the run mode are separate choices.** A streaming table or a materialized view
  can each run in a triggered or a continuous pipeline. State them as two independent choices, never
  conflate "streaming table" with "always streaming".
- **Auto Loader is not streaming-only.** Say so in LDP terms: the same SQL runs triggered (updates
  once and stops) or continuous. Do not reach for "Auto Loader batch mode / AvailableNow" to make
  this point inside an LDP doc.
- **Materialized views refresh, they are not a "full snapshot each load".** Doc-confirmed: a
  materialized view "attempts to process only the data that must be processed" (incremental refresh),
  and recomputes in full only when it must, always showing the correct result. Never claim it always
  fully recomputes; that undersells it and is inaccurate.
- **Name the release stage the docs name.** Databricks platform features ship as Private Preview,
  Beta, Public Preview, or generally available (GA), and Beta can go straight to GA
  (https://docs.databricks.com/aws/en/release-notes/release-types). Never fold Beta into "preview".
- **A default is not a limit.** Before writing that a feature is "capped at" or "limited to" a number,
  check whether the docs call it a default, a raisable quota, or a hard limit, and say which. A
  horizontally scaled Databricks app runs at most 5 instances unless a Databricks representative
  raises the limit, so "capped at 5" is wrong.
- **One name, two features.** When a term has two Databricks meanings, qualify it every time: an
  Iceberg tag on a snapshot is not a Unity Catalog tag on an object. Tie a roadmap date to the exact
  feature its source describes.
- **Public sources for client assets.** Current public docs and release notes outrank internal FAQs,
  which can lag a release; check an internal page's last-updated date before trusting it. If a
  client-facing claim's only source is internal, leave it out. Never cite or paraphrase internal
  product requirement documents (PRDs), design docs, Slack roadmap answers, internal-only limits, or
  roadmap dates in a client asset.
- **General rule.** Before stating how a Databricks feature behaves, confirm the claim against the
  live Amazon Web Services (AWS) Databricks docs (`https://docs.databricks.com/aws/en/`), and use that product's own terms. When
  two products can do the same thing, name the one whose frame the doc is in.

Project-specific style guides can layer on top of these rules.
