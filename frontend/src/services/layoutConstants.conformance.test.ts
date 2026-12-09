/**
 * Hand-layout constants written in two places, pinned against each other.
 *
 * 1. The layout bridge runs inside the slide frame, so its caps are literals in the
 *    LAYOUT_BRIDGE_CHUNK text (`var MAX_TARGETS = 20;` and so on), while the stage's parser
 *    (editBridgeProtocol.ts) keeps its own module-private bounds. A bridge cap above the parser's
 *    drops a whole move or measure answer at the parse, silently; a position the parser does not
 *    know refuses the measure answer, so duplicate, delete, stacking and border silently do nothing.
 *    The bridge's values are read from the chunk text (a reader that fails loudly when a constant
 *    is missing); the parser's are read from what it accepts at the boundary.
 * 2. stageLayout.ts places a new text box or box (addedRect) with its own copy of the size
 *    addHandElement writes (handLayout.ts). If they drift, the new element's selection rect is
 *    wrong until a re-measure: the Ask control and the bar are misplaced and the nudge clamp misjudges
 *    the slide edge. The size addHandElement writes is read from the element it adds.
 */
import { describe, expect, it } from 'vitest';
import { LAYOUT_BRIDGE_CHUNK } from './layoutBridge';
import { parseBridgeMessage } from './editBridgeProtocol';
import { addHandElement, readHandStyles, type DeckLook, type RootMeasured } from './handLayout';
import { addedRect } from '../components/SlideViewer/stageLayout';

/** `var NAME = <integer>;` in the bridge chunk; throws when it is absent. */
function chunkInt(name: string): number {
  const m = new RegExp(`\\bvar ${name} = (\\d+);`).exec(LAYOUT_BRIDGE_CHUNK);
  if (!m) throw new Error(`var ${name} = <integer>; not found in LAYOUT_BRIDGE_CHUNK`);
  return Number(m[1]);
}

/** `var NAME = ['a', 'b'];` in the bridge chunk, every item a single-quoted literal; throws otherwise. */
function chunkStrings(name: string): string[] {
  const m = new RegExp(`\\bvar ${name} = \\[([^\\]]*)\\];`).exec(LAYOUT_BRIDGE_CHUNK);
  if (!m) throw new Error(`var ${name} = [...]; not found in LAYOUT_BRIDGE_CHUNK`);
  const items = m[1].split(',').map((raw) => {
    const literal = /^\s*'([^']*)'\s*$/.exec(raw);
    if (!literal) throw new Error(`${name} holds ${raw.trim()}, which is not a string literal`);
    return literal[1];
  });
  if (items.length === 0) throw new Error(`${name} is empty`);
  return items;
}

const moveItems = (n: number) =>
  Array.from({ length: n }, (_, i) => ({
    pointId: String(i),
    rect: { x: i, y: 0, width: 10, height: 10 },
    styles: { translate: `${i}px 0px` },
  }));

const measuredItem = (pointId: string, position = 'static') => ({
  pointId,
  rect: { x: 88, y: 177, width: 209, height: 151 },
  offset: { left: 88, top: 177 },
  size: { width: 209, height: 151 },
  margin: { top: 0, right: 0, bottom: 0, left: 0 },
  border: { width: 1, style: 'solid' },
  position,
  inFlow: position !== 'absolute' && position !== 'fixed',
  translate: [0, 0],
});

const ROOT = { rect: { x: 0, y: 0, width: 1280, height: 720 }, positioned: true };
const measured = (items: unknown[]) => ({ type: 'tellr:edit-measured', seq: 1, items, root: ROOT });

describe('the layout bridge caps equal the parser bounds', () => {
  it('MAX_TARGETS: a move of that many items parses, one more is refused', () => {
    const cap = chunkInt('MAX_TARGETS');
    const change = (n: number) => ({ type: 'tellr:edit-layout-change', kind: 'move', items: moveItems(n) });
    expect(parseBridgeMessage(change(cap))).not.toBeNull();
    expect(parseBridgeMessage(change(cap + 1))).toBeNull();
  });

  it('MAX_MARQUEE_IDS: a rectangle naming that many ids parses, one more is refused', () => {
    const cap = chunkInt('MAX_MARQUEE_IDS');
    const marquee = (n: number) => ({
      type: 'tellr:edit-marquee',
      ids: Array.from({ length: n }, (_, i) => String(i)),
      additive: false,
    });
    expect(parseBridgeMessage(marquee(cap))).not.toBeNull();
    expect(parseBridgeMessage(marquee(cap + 1))).toBeNull();
  });

  it('MAX_MEASURED: a measure answer of that many items parses, one more is refused', () => {
    const cap = chunkInt('MAX_MEASURED');
    const answer = (n: number) => measured(Array.from({ length: n }, (_, i) => measuredItem(String(i))));
    expect(parseBridgeMessage(answer(cap))).not.toBeNull();
    expect(parseBridgeMessage(answer(cap + 1))).toBeNull();
  });

  it('POSITIONS: the parser accepts exactly the positions the bridge reports, among every CSS value', () => {
    const positions = chunkStrings('POSITIONS');
    const css = ['static', 'relative', 'absolute', 'fixed', 'sticky', '-webkit-sticky', 'inherit', 'initial', 'unset', 'revert', ''];
    const accepted = css.filter((p) => parseBridgeMessage(measured([measuredItem('3', p)])) !== null);
    expect(accepted).toEqual(positions);
  });
});

describe("addedRect places a new element at the size and centre addHandElement writes", () => {
  const SLIDE = '<div class="slide"><h1>Title</h1></div>';
  const LOOK: DeckLook = { textClass: null, cardClass: null, line: '#e5e7eb' };

  it.each(['text', 'box'] as const)('a new %s', (kind) => {
    const root: RootMeasured = { rect: { x: 0, y: 0, width: 1280, height: 720 }, positioned: true };
    const { html, added } = addHandElement(SLIDE, kind, LOOK, root);
    const styles = readHandStyles(html, added);
    const px = (value: string | null | undefined) => {
      const m = /^(-?\d+)px$/.exec(value ?? '');
      if (!m) throw new Error(`not a px length: ${String(value)}`);
      return Number(m[1]);
    };

    // A root at the slide's origin: left and top are slide coordinates.
    expect(addedRect(kind)).toEqual({
      x: px(styles.left),
      y: px(styles.top),
      width: px(styles.width),
      height: px(styles.height),
    });
  });
});
