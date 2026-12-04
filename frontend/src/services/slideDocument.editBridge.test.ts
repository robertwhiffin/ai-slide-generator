/**
 * In-place text editing, Task 2: how buildSlideDocument injects the edit bridge.
 *
 * With `includeEditBridge: true`, two things are added and nothing else changes:
 *   - EDIT_BRIDGE_STYLE goes inside the head <style>, after extraHeadStyle, so it applies
 *     before first paint (PLAN-CORRECTIONS C13: Step 4 wins over the Step 1 wording).
 *   - EDIT_BRIDGE_SCRIPT (`<script id="tellr-edit-bridge">…</script>`) goes after the slide
 *     HTML, after the slide's own <script> and after any key bridge.
 * The CSP meta stays exactly SLIDE_CSP.
 *
 * Without the option the document is byte-identical to the base (76585e45). The GOLDEN_*
 * literals below were captured by running the base buildSlideDocument before any Task 2
 * change (supervisor ruling T2-A5). Every non-editable stage, ribbon tile, presentation frame
 * and export builds its document this way, so a stray `${editBridge}` line would add
 * whitespace to all of them. Those golden tests pass at the base, as they should: they guard
 * against a regression.
 *
 * Sources: the task-2 brief (Step 1, the EDIT_BRIDGE_STYLE rules), PLAN-CORRECTIONS C2 and
 * C13, supervisor ruling T2-A5.
 */
import { describe, expect, it } from 'vitest';
import {
  buildSlideDocument,
  EDIT_BRIDGE_SCRIPT,
  EDIT_BRIDGE_STYLE,
  KEY_BRIDGE_SCRIPT,
  SLIDE_CSP,
  SLIDE_PREVIEW_RESET_STYLE,
  type SlideDocumentOptions,
} from './slideDocument';

const SLIDE = '<div class="slide"><h1>Golden title</h1><p>Body &amp; more</p></div>';
const SLIDE_SCRIPT = 'window.__golden = 1;';
const EXTRA = 'html, body { margin: 0; }';
const FULL: SlideDocumentOptions = {
  css: '.slide { color: #123456; }',
  externalScripts: ['https://cdn.jsdelivr.net/npm/chart.js', 'https://cdn.tailwindcss.com'],
  scripts: SLIDE_SCRIPT,
  extraHeadStyle: EXTRA,
};
const BARE: SlideDocumentOptions = {
  css: '',
  externalScripts: [],
  scripts: '',
  extraHeadStyle: EXTRA,
};

// Captured from the base buildSlideDocument (76585e45) with SLIDE and FULL.
const GOLDEN_FULL =
  "<!DOCTYPE html>\n<html lang=\"en\">\n<head>\n  <meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; script-src 'unsafe-inline' https://cdn.jsdelivr.net https://cdn.tailwindcss.com; style-src 'unsafe-inline' https://fonts.googleapis.com; img-src data:; font-src data: https://cdn.jsdelivr.net https://fonts.gstatic.com; connect-src 'none'; form-action 'none'; base-uri 'none';\">\n  <meta charset=\"UTF-8\">\n  <meta name=\"viewport\" content=\"width=device-width, initial-scale=1.0\">\n  <script src=\"https://cdn.jsdelivr.net/npm/chart.js\"></script>\n<script src=\"https://cdn.tailwindcss.com\"></script>\n  <style>.slide { color: #123456; }\nhtml, body { margin: 0; }</style>\n</head>\n<body>\n  <div class=\"slide\"><h1>Golden title</h1><p>Body &amp; more</p></div>\n  <script>window.__golden = 1;</script>\n  \n</body>\n</html>";

// Captured from the base buildSlideDocument (76585e45) with SLIDE and FULL + includeKeyBridge.
const GOLDEN_FULL_KEY_BRIDGE =
  "<!DOCTYPE html>\n<html lang=\"en\">\n<head>\n  <meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; script-src 'unsafe-inline' https://cdn.jsdelivr.net https://cdn.tailwindcss.com; style-src 'unsafe-inline' https://fonts.googleapis.com; img-src data:; font-src data: https://cdn.jsdelivr.net https://fonts.gstatic.com; connect-src 'none'; form-action 'none'; base-uri 'none';\">\n  <meta charset=\"UTF-8\">\n  <meta name=\"viewport\" content=\"width=device-width, initial-scale=1.0\">\n  <script src=\"https://cdn.jsdelivr.net/npm/chart.js\"></script>\n<script src=\"https://cdn.tailwindcss.com\"></script>\n  <style>.slide { color: #123456; }\nhtml, body { margin: 0; }</style>\n</head>\n<body>\n  <div class=\"slide\"><h1>Golden title</h1><p>Body &amp; more</p></div>\n  <script>window.__golden = 1;</script>\n  \n<script>\n  document.addEventListener('keydown', function (e) {\n    parent.postMessage({\n      type: 'tellr:slide-key',\n      key: e.key, code: e.code, shiftKey: e.shiftKey,\n      ctrlKey: e.ctrlKey, metaKey: e.metaKey, altKey: e.altKey\n    }, '*');\n  }, true);\n</script>\n</body>\n</html>";

// Captured from the base buildSlideDocument (76585e45) with SLIDE and BARE: the stage's own
// call shape for a slide with no scripts (`scripts: slide.scripts || ''`).
const GOLDEN_BARE =
  "<!DOCTYPE html>\n<html lang=\"en\">\n<head>\n  <meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; script-src 'unsafe-inline' https://cdn.jsdelivr.net https://cdn.tailwindcss.com; style-src 'unsafe-inline' https://fonts.googleapis.com; img-src data:; font-src data: https://cdn.jsdelivr.net https://fonts.gstatic.com; connect-src 'none'; form-action 'none'; base-uri 'none';\">\n  <meta charset=\"UTF-8\">\n  <meta name=\"viewport\" content=\"width=device-width, initial-scale=1.0\">\n  \n  <style>\nhtml, body { margin: 0; }</style>\n</head>\n<body>\n  <div class=\"slide\"><h1>Golden title</h1><p>Body &amp; more</p></div>\n  \n  \n</body>\n</html>";

const OPENING_TAG = '<script id="tellr-edit-bridge">';

function parse(html: string): Document {
  return new DOMParser().parseFromString(html, 'text/html');
}

function count(haystack: string, needle: string): number {
  return haystack.split(needle).length - 1;
}

/** Fails loudly (instead of passing vacuously) while the exports do not exist. */
function expectBridgeExports(): void {
  expect(typeof EDIT_BRIDGE_SCRIPT).toBe('string');
  expect(typeof EDIT_BRIDGE_STYLE).toBe('string');
  expect(EDIT_BRIDGE_SCRIPT.trim().length).toBeGreaterThan(OPENING_TAG.length);
  expect(EDIT_BRIDGE_STYLE.trim().length).toBeGreaterThan(0);
}

function bridgeBody(): string {
  const trimmed = EDIT_BRIDGE_SCRIPT.trim();
  return trimmed.slice(OPENING_TAG.length, trimmed.length - '</script>'.length);
}

describe('EDIT_BRIDGE_SCRIPT and EDIT_BRIDGE_STYLE (brief Interfaces)', () => {
  it('the script is one inline <script id="tellr-edit-bridge"> element', () => {
    expectBridgeExports();
    const trimmed = EDIT_BRIDGE_SCRIPT.trim();
    expect(trimmed.startsWith(OPENING_TAG)).toBe(true);
    expect(trimmed.endsWith('</script>')).toBe(true);
    // One element: the body never closes the tag early (a parsed document keeps all of it).
    expect(bridgeBody()).not.toMatch(/<\/script/i);
  });

  it('the bridge never posts tellr:slide-key (C2)', () => {
    expectBridgeExports();
    expect(EDIT_BRIDGE_SCRIPT).not.toContain('tellr:slide-key');
  });

  it('the style only styles units and pointables, and only with cursor and outline (no layout properties)', () => {
    expectBridgeExports();
    const style = document.createElement('style');
    style.textContent = EDIT_BRIDGE_STYLE;
    document.head.appendChild(style);
    try {
      const rules = Array.from(style.sheet?.cssRules ?? []);
      expect(rules.length).toBeGreaterThanOrEqual(3);
      const allowed = [
        'cursor',
        'outline',
        'outline-color',
        'outline-style',
        'outline-width',
        'outline-offset',
      ];
      const selectors: string[] = [];
      for (const rule of rules) {
        const styleRule = rule as CSSStyleRule;
        expect(typeof styleRule.selectorText, `${rule.cssText} is a style rule`).toBe('string');
        selectors.push(styleRule.selectorText);
        for (const part of styleRule.selectorText.split(',')) {
          // Ask Tellr (Task 6, ruling X4): the point outlines style [data-tellr-point] and
          // [data-tellr-pointed-on] too.
          expect(
            part.includes('[data-tellr-edit') || part.includes('[data-tellr-point'),
            `${part} styles a unit or a pointable`,
          ).toBe(true);
        }
        for (let i = 0; i < styleRule.style.length; i++) {
          expect(allowed, `${styleRule.selectorText} sets ${styleRule.style[i]}`).toContain(
            styleRule.style[i],
          );
        }
      }
      // A hover outline and an editing outline (brief: the three EDIT_BRIDGE_STYLE rules).
      expect(selectors.some((s) => s.includes(':hover'))).toBe(true);
      expect(selectors.some((s) => /\[contenteditable=["']?true["']?\]/.test(s))).toBe(true);
      // Task 6 brief: an outline for pointed elements, and a hover outline for pointables.
      expect(selectors.some((s) => s.includes('[data-tellr-pointed-on'))).toBe(true);
      expect(selectors.some((s) => s.includes('[data-tellr-point]') && s.includes(':hover'))).toBe(true);
    } finally {
      style.remove();
    }
  });
});

describe('buildSlideDocument with includeEditBridge: true (brief Step 1, C13)', () => {
  it('puts the bridge script last in <body>: after the slide, its scripts and the key bridge', () => {
    expectBridgeExports();
    const html = buildSlideDocument(SLIDE, {
      ...FULL,
      includeKeyBridge: true,
      includeEditBridge: true,
    });
    expect(count(html, 'id="tellr-edit-bridge"')).toBe(1);
    expect(count(html, EDIT_BRIDGE_SCRIPT)).toBe(1);

    const at = html.indexOf(EDIT_BRIDGE_SCRIPT);
    expect(at).toBeGreaterThan(html.indexOf(SLIDE) + SLIDE.length - 1);
    expect(at).toBeGreaterThan(html.indexOf(`<script>${SLIDE_SCRIPT}</script>`));
    expect(at).toBeGreaterThan(html.indexOf(KEY_BRIDGE_SCRIPT));
    expect(at).toBeLessThan(html.indexOf('</body>'));

    const doc = parse(html);
    const script = doc.getElementById('tellr-edit-bridge');
    expect(script?.localName).toBe('script');
    expect(script?.parentElement).toBe(doc.body);
    expect(doc.body.lastElementChild).toBe(script);
    expect(script?.hasAttribute('src')).toBe(false); // inline: the CSP has no host for it
    expect(script?.textContent).toBe(bridgeBody()); // the whole bridge survives parsing
  });

  it('puts the bridge script after the slide scripts when there is no key bridge', () => {
    expectBridgeExports();
    const doc = parse(buildSlideDocument(SLIDE, { ...FULL, includeEditBridge: true }));
    const scripts = Array.from(doc.body.querySelectorAll('script'));
    expect(scripts.map((s) => s.id)).toEqual(['', 'tellr-edit-bridge']);
    expect(scripts[0].textContent).toBe(SLIDE_SCRIPT);
    expect(doc.body.lastElementChild?.id).toBe('tellr-edit-bridge');
    expect(doc.body.querySelector('.slide h1')?.textContent).toBe('Golden title');
  });

  it('puts the bridge style inside the head <style>, after extraHeadStyle, before the slide', () => {
    expectBridgeExports();
    const html = buildSlideDocument(SLIDE, {
      ...FULL,
      extraHeadStyle: SLIDE_PREVIEW_RESET_STYLE,
      includeEditBridge: true,
    });
    expect(count(html, EDIT_BRIDGE_STYLE)).toBe(1);
    const at = html.indexOf(EDIT_BRIDGE_STYLE);
    expect(at).toBeGreaterThan(html.indexOf(SLIDE_PREVIEW_RESET_STYLE));
    expect(at).toBeLessThan(html.indexOf('</head>'));
    expect(at).toBeLessThan(html.indexOf(SLIDE));

    const doc = parse(html);
    const styles = Array.from(doc.querySelectorAll('style'));
    expect(styles).toHaveLength(1);
    expect(styles[0].parentElement).toBe(doc.head);
    const text = styles[0].textContent ?? '';
    expect(text).toContain(EDIT_BRIDGE_STYLE);
    expect(text.indexOf(EDIT_BRIDGE_STYLE)).toBeGreaterThan(text.indexOf(SLIDE_PREVIEW_RESET_STYLE));
    expect(text.indexOf(SLIDE_PREVIEW_RESET_STYLE)).toBeGreaterThan(text.indexOf(FULL.css!));
  });

  it('keeps exactly one CSP meta, equal to SLIDE_CSP, ahead of every script', () => {
    expectBridgeExports();
    for (const opts of [
      { includeEditBridge: true },
      { ...FULL, includeEditBridge: true },
      { ...FULL, includeKeyBridge: true, includeEditBridge: true },
    ] as SlideDocumentOptions[]) {
      const html = buildSlideDocument(SLIDE, opts);
      const doc = parse(html);
      const metas = doc.querySelectorAll('meta[http-equiv="Content-Security-Policy"]');
      expect(metas).toHaveLength(1);
      expect(metas[0].getAttribute('content')).toBe(SLIDE_CSP);
      expect(count(html, 'Content-Security-Policy')).toBe(1);
      expect(html.indexOf('Content-Security-Policy')).toBeLessThan(html.indexOf('<script'));
    }
  });

  it('adds the bridge style and script and nothing else', () => {
    expectBridgeExports();
    const strip = (s: string) => s.replace(/\s+/g, '');
    const withBridge = buildSlideDocument(SLIDE, { ...FULL, includeEditBridge: true })
      .replace(EDIT_BRIDGE_SCRIPT, '')
      .replace(EDIT_BRIDGE_STYLE, '');
    expect(strip(withBridge)).toBe(strip(GOLDEN_FULL));

    const withBoth = buildSlideDocument(SLIDE, {
      ...FULL,
      includeKeyBridge: true,
      includeEditBridge: true,
    })
      .replace(EDIT_BRIDGE_SCRIPT, '')
      .replace(EDIT_BRIDGE_STYLE, '');
    expect(strip(withBoth)).toBe(strip(GOLDEN_FULL_KEY_BRIDGE));
  });
});

describe('buildSlideDocument without includeEditBridge is unchanged (brief Step 1, T2-A5)', () => {
  it.each([
    ['omitted', {}],
    ['false', { includeEditBridge: false }],
  ] as Array<[string, SlideDocumentOptions]>)(
    'option %s: byte-identical to the base output',
    (_name, flag) => {
      expect(buildSlideDocument(SLIDE, { ...FULL, ...flag })).toBe(GOLDEN_FULL);
      expect(buildSlideDocument(SLIDE, { ...FULL, ...flag, includeKeyBridge: true })).toBe(
        GOLDEN_FULL_KEY_BRIDGE,
      );
      expect(buildSlideDocument(SLIDE, { ...BARE, ...flag })).toBe(GOLDEN_BARE);
    },
  );

  it.each([
    ['no options', {}],
    ['includeEditBridge: false', { includeEditBridge: false }],
    ['includeKeyBridge only', { includeKeyBridge: true }],
    ['the stage call shape', { ...FULL, extraHeadStyle: SLIDE_PREVIEW_RESET_STYLE }],
    ['every option but the edit bridge', { ...FULL, includeKeyBridge: true }],
  ] as Array<[string, SlideDocumentOptions]>)(
    '%s: neither the bridge script nor its style appears',
    (_name, opts) => {
      expectBridgeExports();
      const html = buildSlideDocument(SLIDE, opts);
      expect(html).not.toContain('tellr-edit-bridge');
      expect(html).not.toContain(EDIT_BRIDGE_SCRIPT.trim());
      expect(html).not.toContain(EDIT_BRIDGE_STYLE.trim());
      expect(html).not.toContain('data-tellr-edit');
    },
  );
});
