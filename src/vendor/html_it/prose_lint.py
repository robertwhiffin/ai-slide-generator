#!/usr/bin/env python3
"""Advisory prose lint for house-style HTML/Markdown. Stdlib only, always exits 0."""
import json, re, sys, pathlib

RES_DIR = pathlib.Path(__file__).resolve().parent
BANNED_FILE = RES_DIR / "banned-words.txt"

def _load_banned():
    hard, context = [], []
    section = "hard"
    for raw in BANNED_FILE.read_text().splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("# context:"):
            section = "context"; continue
        if line.startswith("#"):
            continue
        (hard if section == "hard" else context).append(line.lower())
    return hard, context

def lint_text(text, path=""):
    findings = []
    # em/en dash (prose-level; short label exemption is applied by the caller for HTML nodes)
    if "—" in text:
        findings.append({"rule": "em-dash", "match": "—", "severity": "hard"})
    if "–" in text:
        findings.append({"rule": "en-dash", "match": "–", "severity": "hard"})
    # " + " used for "and". Official Databricks names that contain " + " are exempt (see
    # DATABRICKS_POSITIONING.md), so a deck can use the platform and event names as written.
    plus_scan = re.sub(r"Data \+ AI\s+(Platform|Summit|company)", " ", text)
    if re.search(r"\S\s\+\s\S", plus_scan):
        findings.append({"rule": "plus-for-and", "match": "+", "severity": "hard"})
    # banned words, case-insensitive, word-boundary
    hard, context = _load_banned()
    low = text.lower()
    for term in hard:
        if re.search(r"\b" + re.escape(term) + r"\b", low):
            findings.append({"rule": "banned-word", "match": term, "severity": "hard"})
    for term in context:
        if re.search(r"\b" + re.escape(term) + r"\b", low):
            findings.append({"rule": "banned-word", "match": term, "severity": "context"})
    # first-use unexpanded acronym: 2+ caps not followed by " (Expansion)"
    # Also accepts "Full Name (ACRONYM)" where the acronym is itself inside parens.
    seen = set()
    # Letters may run into digits ("FY27", "HL7"), which a plain \b[A-Z]+\b match misses.
    # A plural ("KPIs") counts as the acronym itself, so it must be expanded on first use too.
    for m in re.finditer(r"\b([A-Z]{2,}\d*)s?\b", text):
        ac = m.group(1)
        # A file name such as MOTION.md or SKILL.md is not prose; skip it.
        if re.match(r"\.(?:md|html|py|json|sh|txt|mjs)\b", text[m.end():]):
            continue
        # A paired acronym such as AI/BI is one term: the second half is skipped, and the pair is judged by what
        # follows the whole pair.
        if m.start() > 0 and text[m.start() - 1] == "/" and re.search(r"[A-Z]{2,}\d*/$", text[:m.start()]):
            continue
        end = m.end()
        pair = re.match(r"/([A-Z]{2,}\d*)\b", text[end:])
        if pair:
            ac, end = ac + "/" + pair.group(1), end + pair.end()
        if ac in seen:
            continue
        seen.add(ac)
        tail = text[end:end + 2]
        prev_char = text[m.start() - 1] if m.start() > 0 else ""
        # expanded if: ACRONYM (Expansion) OR Full Name (ACRONYM)
        if not tail.startswith(" (") and prev_char != "(":
            findings.append({"rule": "unexpanded-acronym", "match": ac, "severity": "hard"})
    # One capital and digits ("S3", "EC2") is an acronym too, but so is a label such as "Q1" or "B1" that a
    # doc may define elsewhere, so it stays a context finding. S3 slipped through unexpanded on the BR wrap-up
    # deck (2026-10-28), and only the tone critic caught it.
    for m in re.finditer(r"(?<![A-Za-z0-9])([A-Z]\d+[A-Z]?)(?![A-Za-z0-9])", text):
        ac = m.group(1)
        if ac in seen:
            continue
        seen.add(ac)
        prev_char = text[m.start() - 1] if m.start() > 0 else ""
        if not text[m.end():m.end() + 2].startswith(" (") and prev_char != "(":
            findings.append({"rule": "unexpanded-acronym", "match": ac, "severity": "context"})
    return findings

# House rule for HTML: sections and topics switch instantly. A scroll animation between them (CSS
# scroll-behavior set to smooth, or a script scroll with the smooth behavior) is a regression.
_SMOOTH = re.compile(r"scroll-behavior\s*:\s*smooth|behavior\s*:[^;,}\n]*[\"']smooth[\"']", re.IGNORECASE)

# Only the doc's own CSS and scripts can animate a scroll: <style> and <script> blocks and style attributes.
# A sample shown in <pre> or <code>, prose, and HTML comments are content, never checked.
LIVE_CODE = re.compile(r"<style\b[^>]*>.*?</style>|<script\b[^>]*>.*?</script>|\sstyle\s*=\s*(?:\"[^\"]*\"|'[^']*')",
                       re.IGNORECASE | re.DOTALL)

def lint_html_behavior(html):
    html = re.sub(r"<!--.*?-->", "", html, flags=re.DOTALL)
    return [{"rule": "smooth-scroll", "match": m.group(0), "severity": "hard"}
            for code in LIVE_CODE.finditer(html) for m in _SMOOTH.finditer(code.group(0))]

# The hook runs after every write once html-it is active, so it checks only html-it documents. It skips
# agent and plugin instruction files, review sidecars, files under .claude, .git, or node_modules, and any
# HTML page without the html-it theme marker on its <html> tag.
_SKIP_NAMES = {"skill.md", "claude.md", "agents.md", "readme.md", "changelog.md", "contributing.md"}

def in_scope(path, text):
    p = pathlib.Path(path)
    if p.name.lower() in _SKIP_NAMES or p.name.endswith("-review.md"):
        return False
    if {".claude", ".git", "node_modules"} & set(p.parts):
        return False
    if p.suffix.lower() == ".html":
        return re.search(r'<html[^>]*\bdata-theme="(?:warm|dark)"', text[:4000]) is not None
    return True

def _strip_html(html):
    # Remove full content of code/style/script blocks so CSS and JS are never
    # scanned as prose (hex colors, font names, identifiers, etc.).
    for tag in ("script", "style", "pre", "code"):
        html = re.sub(rf"<{tag}\b[^>]*>.*?</{tag}>", " ", html, flags=re.DOTALL | re.IGNORECASE)
    # Drop remaining tags so short node labels are not scanned as prose.
    return re.sub(r"<[^>]+>", " ", html)

def main():
    try:
        payload = json.load(sys.stdin)
    except Exception:
        return 0
    path = (payload.get("tool_input", {}) or {}).get("file_path", "")
    if not path or not path.lower().endswith((".html", ".md")):
        return 0
    try:
        text = pathlib.Path(path).read_text()
    except Exception:
        return 0
    if not in_scope(path, text):
        return 0
    scan = _strip_html(text) if path.lower().endswith(".html") else text
    # Markdown front matter is metadata, not prose.
    if path.lower().endswith(".md") and scan.startswith("---"):
        parts = scan.split("---", 2)
        if len(parts) == 3:
            scan = parts[2]
    try:
        findings = lint_text(scan, path)
        if path.lower().endswith(".html"):
            findings += lint_html_behavior(text)
    except Exception:
        return 0
    if findings:
        lines = [f"prose-lint findings in {path}:"]
        for f in findings:
            lines.append(f"  [{f['severity']}] {f['rule']}: {f['match']!r}")
        report = "\n".join(lines)
        if payload.get("hook_event_name") == "PostToolUse":
            # Claude Code shows plain PostToolUse stdout only in the transcript. JSON with
            # additionalContext puts the findings in front of the model.
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse",
                                                     "additionalContext": report}}))
        else:
            # A manual check (no hook_event_name in the payload) prints plain text, one finding per line.
            print(report)
    return 0

if __name__ == "__main__":
    sys.exit(main())
