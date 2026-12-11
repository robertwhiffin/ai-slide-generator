# Story-writer eval

Scores the story writer, the agent that writes the html-it JSON story behind a deck, with deterministic checks. There is no judge and no MLflow.

For each case it builds the story writer's prompt, makes one call to the builder model with the frozen v1 settings, and prints one JSON line: `builds` (the story passes `check_story`), `gaps` (whole-slide script gaps), `unsourced_figures`, `size_bytes` and `topics`. The two cases are `source_with_figures` (a new deck from a request plus an analyst answer) and `revise_stored` (a change to topic 3 of a stored story).

## Run

```
python -m evals.run_eval story_writer [--case <stem>] [--profile <name>]
```

The default profile is `tellr-dev`. Use a token-less (OAuth) profile: `apply_profile` puts a personal access token into the environment if the profile has one. The run exits 1 if any case does not build.

## Reading the result

`unsourced_figures` lists figures in the story that appear in none of the case's request, analyst answer, figures or current story. It is for a person to read, never a pass or fail: a live model can phrase a sourced figure differently.

This eval is never run in CI or in a chained build. It calls a real workspace.
