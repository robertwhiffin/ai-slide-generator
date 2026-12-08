/**
 * Movable boxes, Task 9: the selection bar (SelectionBar.tsx) and the two pure helpers the stage
 * places and feeds it with (stageLayout.ts).
 *
 * Contract, later sources overriding earlier ones: spec §6.7 (docs/superpowers/specs/
 * 2026-12-07-movable-boxes-design.md); PLAN-CORRECTIONS (Addendum (Task 3), (Task 7), (Task 8));
 * task-9-brief.md (exact copy, test ids, props); the Task 9 supervisor rulings B1–B16
 * (task-9-context.md), here B2 and B2a (the bar: a compact icon bar, each button named and titled
 * by its copy, no visible text), B3 (the pickers), B4 (keys), B6 (placement) and B10 (the shared
 * colour). How the stage uses all of it is in SlideStage.layout.test.tsx.
 *
 * The helper interfaces this file fixes for the implementer:
 *   placeSelectionBar(ask, stage, bar, anchor): { top: number; left: number }
 *     each argument a viewport rect given as { left, top, width, height } only; anchor is the
 *     element the Ask control is placed against (B6, B6a);
 *   sharedHandColor(html, targets, property): string | null
 *     html: the slide (annotated or not), targets: readonly ElementRef[],
 *     property: 'background-color' | 'border-color' (B10).
 *
 * Harness: jsdom. getBoundingClientRect returns zeros unless a test stubs it, and jsdom has no
 * PointerEvent, so fireEvent.pointerDown dispatches a plain 'pointerdown' Event, which is all the
 * pickers' outside-press rule needs.
 */
import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { SelectionBar, type SelectionBarProps } from './SelectionBar';
import { placeSelectionBar, sharedHandColor } from './stageLayout';
import { annotateEditableUnits } from '../../services/inlineEdit';
import { annotatePointables } from '../../services/pointing';
import type { ElementRef } from '../../services/handLayout';

const SWATCHES = ['#ff3621', '#1b3139', '#000000', '#ffffff'];
/** The bar's buttons, in order: test id and exact copy, their accessible name and title (brief, B2, B2a). */
const BUTTONS = [
  ['selection-fill', 'Fill'],
  ['selection-border', 'Border'],
  ['selection-duplicate', 'Duplicate'],
  ['selection-front', 'Bring to front'],
  ['selection-back', 'Send to back'],
  ['selection-delete', 'Delete'],
] as const;
const CHART_TITLE = "Charts can't be duplicated.";
const HANDLERS = ['onFill', 'onBorder', 'onDuplicate', 'onFront', 'onBack', 'onDelete'] as const;

type Which = 'fill' | 'border';

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

/**
 * The bar inside a host whose onKeyDown records every key that reaches it (as the stage root's
 * handler would), beside a button outside the bar that records its clicks.
 */
function renderBar(over: Partial<SelectionBarProps> = {}) {
  const handlers = {
    onFill: vi.fn<(value: string) => void>(),
    onBorder: vi.fn<(value: string) => void>(),
    onDuplicate: vi.fn<() => void>(),
    onFront: vi.fn<() => void>(),
    onBack: vi.fn<() => void>(),
    onDelete: vi.fn<() => void>(),
  };
  const hostKeys = vi.fn<(key: string) => void>();
  const elsewhere = vi.fn<() => void>();
  let current: SelectionBarProps = {
    top: 12,
    left: 34,
    swatches: SWATCHES,
    fill: null,
    border: null,
    canDuplicate: true,
    ...handlers,
    ...over,
  };
  const ui = (p: SelectionBarProps) => (
    <div>
      <button type="button" data-testid="elsewhere" onClick={() => elsewhere()}>
        elsewhere
      </button>
      <div data-testid="host" onKeyDown={(e) => hostKeys(e.key)}>
        <SelectionBar {...p} />
      </div>
    </div>
  );
  const view = render(ui(current));
  return {
    ...handlers,
    hostKeys,
    elsewhere,
    view,
    rerender(patch: Partial<SelectionBarProps>) {
      current = { ...current, ...patch };
      view.rerender(ui(current));
    },
  };
}

const barEl = () => screen.getByTestId('selection-bar');
const button = (testId: string) => screen.getByTestId(testId) as HTMLButtonElement;
const menu = (which: Which) => screen.queryByTestId(`selection-${which}-menu`);

/** A full pointer click, as a user makes it. */
function tap(el: Element) {
  fireEvent.pointerDown(el, { button: 0 });
  fireEvent.mouseDown(el);
  fireEvent.pointerUp(el, { button: 0 });
  fireEvent.mouseUp(el);
  fireEvent.click(el);
}

/** Opens a picker with its button and returns its panel. */
function open(which: Which): HTMLElement {
  tap(button(`selection-${which}`));
  const m = menu(which);
  if (!m) throw new Error(`the ${which} button opened no picker`);
  return m;
}

function inPanel(panel: HTMLElement, testId: string): HTMLElement {
  const el = panel.querySelector<HTMLElement>(`[data-testid="${testId}"]`);
  if (!el) throw new Error(`no ${testId} in the picker`);
  return el;
}
const field = (panel: HTMLElement) => inPanel(panel, 'color-hex-input') as HTMLInputElement;
const swatch = (panel: HTMLElement, hex: string) => inPanel(panel, `color-swatch-${hex.slice(1)}`);

// ── the bar (B2) ──────────────────────────────────────────────────────────────

describe('SelectionBar: the bar (brief, B2, B2a)', () => {
  it('six icon buttons, in order, each with its test id, type button, and accessible name and title exactly its copy; no visible text in the bar (B2a)', () => {
    renderBar();
    const buttons = Array.from(barEl().querySelectorAll('button'));
    expect(buttons.map((b) => b.getAttribute('data-testid'))).toEqual(BUTTONS.map(([id]) => id));
    buttons.forEach((b, i) => {
      const copy = BUTTONS[i][1];
      expect(b, copy).toHaveAccessibleName(copy);
      expect(screen.getByRole('button', { name: copy }), copy).toBe(b);
      expect(b, copy).toHaveAttribute('title', copy);
      expect(b.textContent?.trim(), copy).toBe('');
      expect(b, copy).toHaveAttribute('type', 'button');
    });
    expect(barEl().textContent?.trim()).toBe('');
  });

  it('the bar is the selection-bar element, at the top and left it is given (px in the stage root)', () => {
    const bar = renderBar({ top: 12, left: 34 });
    expect(barEl().style.top).toBe('12px');
    expect(barEl().style.left).toBe('34px');
    bar.rerender({ top: 100, left: 7 });
    expect(barEl().style.top).toBe('100px');
    expect(barEl().style.left).toBe('7px');
  });

  it('a disabled Duplicate is titled exactly the chart copy, still named Duplicate, and calls nothing; an enabled one is titled Duplicate and calls onDuplicate (B2a)', () => {
    const bar = renderBar({ canDuplicate: false });
    expect(button('selection-duplicate')).toBeDisabled();
    expect(button('selection-duplicate')).toHaveAttribute('title', CHART_TITLE);
    expect(button('selection-duplicate')).toHaveAccessibleName('Duplicate');
    tap(button('selection-duplicate'));
    expect(bar.onDuplicate).not.toHaveBeenCalled();
    // canDuplicate disables Duplicate only, and changes no other title.
    for (const [id, copy] of BUTTONS) {
      if (id === 'selection-duplicate') continue;
      expect(button(id), id).toBeEnabled();
      expect(button(id), id).toHaveAttribute('title', copy);
    }

    bar.rerender({ canDuplicate: true });
    expect(button('selection-duplicate')).toBeEnabled();
    expect(button('selection-duplicate')).toHaveAttribute('title', 'Duplicate');
    expect(button('selection-duplicate')).toHaveAccessibleName('Duplicate');
    tap(button('selection-duplicate'));
    expect(bar.onDuplicate).toHaveBeenCalledTimes(1);
  });

  it.each([
    ['selection-duplicate', 'onDuplicate'],
    ['selection-front', 'onFront'],
    ['selection-back', 'onBack'],
    ['selection-delete', 'onDelete'],
  ] as const)('%s calls %s once, nothing else, and opens no picker', (testId, handler) => {
    const bar = renderBar();
    tap(button(testId));
    for (const name of HANDLERS) expect(bar[name], name).toHaveBeenCalledTimes(name === handler ? 1 : 0);
    expect(bar[handler]).toHaveBeenCalledWith();
    expect(menu('fill')).toBeNull();
    expect(menu('border')).toBeNull();
  });
});

// ── the pickers (B3) ──────────────────────────────────────────────────────────

describe('SelectionBar: the Fill and Border pickers (brief, B3)', () => {
  it.each([
    ['fill', 'Fill'],
    ['border', 'Border'],
  ] as const)('%s opens a dialog named %s, portalled to the body (not inside the bar), fixed, with the swatches and fields enabled', (which, name) => {
    renderBar();
    expect(menu(which)).toBeNull();
    const panel = open(which);
    expect(panel).toHaveAttribute('role', 'dialog');
    expect(panel).toHaveAccessibleName(name);
    expect(panel.parentElement).toBe(document.body);
    expect(barEl().contains(panel)).toBe(false);
    expect(panel.classList.contains('fixed') || panel.style.position === 'fixed').toBe(true);
    for (const hex of SWATCHES) expect(swatch(panel, hex)).toBeTruthy();
    expect(field(panel)).toBeEnabled();
    expect(inPanel(panel, 'color-alpha-input')).toBeEnabled();
  });

  it('a Fill swatch calls onFill with its hex and the picker stays open; a typed hex applies on Enter; No fill calls onFill("transparent")', () => {
    const bar = renderBar();
    open('fill');
    tap(swatch(menu('fill')!, '#ff3621'));
    expect(bar.onFill).toHaveBeenLastCalledWith('#ff3621');
    expect(menu('fill')).not.toBeNull();

    const hex = field(menu('fill')!);
    fireEvent.change(hex, { target: { value: '00A972' } });
    fireEvent.keyDown(hex, { key: 'Enter' });
    expect(bar.onFill).toHaveBeenLastCalledWith('#00a972');
    expect(menu('fill')).not.toBeNull();

    const none = inPanel(menu('fill')!, 'selection-no-fill');
    expect(none).toHaveAccessibleName('No fill');
    expect(none.textContent?.trim()).toBe('No fill');
    expect(menu('fill')!.querySelector('[data-testid="selection-no-border"]')).toBeNull();
    tap(none);
    expect(bar.onFill).toHaveBeenLastCalledWith('transparent');
    expect(bar.onFill).toHaveBeenCalledTimes(3);
    expect(bar.onBorder).not.toHaveBeenCalled();
  });

  it('a Border swatch calls onBorder with its hex and the picker stays open; No border calls onBorder("none")', () => {
    const bar = renderBar();
    open('border');
    tap(swatch(menu('border')!, '#1b3139'));
    expect(bar.onBorder).toHaveBeenLastCalledWith('#1b3139');
    expect(menu('border')).not.toBeNull();

    const none = inPanel(menu('border')!, 'selection-no-border');
    expect(none).toHaveAccessibleName('No border');
    expect(none.textContent?.trim()).toBe('No border');
    expect(menu('border')!.querySelector('[data-testid="selection-no-fill"]')).toBeNull();
    tap(none);
    expect(bar.onBorder).toHaveBeenLastCalledWith('none');
    expect(bar.onBorder).toHaveBeenCalledTimes(2);
    expect(bar.onFill).not.toHaveBeenCalled();
  });

  it('each picker shows its colour (fill, border) as its value, black when that is null, and follows a new value', () => {
    const bar = renderBar({ fill: '#ff3621', border: '#1b3139' });
    expect(field(open('fill')).value).toBe('FF3621');
    expect(field(open('border')).value).toBe('1B3139');
    bar.rerender({ border: '#00a972' });
    expect(field(menu('border')!).value).toBe('00A972');

    bar.rerender({ fill: null, border: null });
    expect(field(open('fill')).value).toBe('000000');
    expect(field(open('border')).value).toBe('000000');
  });

  it('one picker at a time: opening Border closes Fill, and the reverse', () => {
    renderBar();
    open('fill');
    open('border');
    expect(menu('fill')).toBeNull();
    expect(menu('border')).not.toBeNull();
    open('fill');
    expect(menu('border')).toBeNull();
    expect(menu('fill')).not.toBeNull();
  });

  it("a picker's button toggles it", () => {
    renderBar();
    open('fill');
    tap(button('selection-fill'));
    expect(menu('fill')).toBeNull();
    open('fill');
    expect(menu('fill')).not.toBeNull();
  });

  it('a press outside the picker and its button closes it, and that press still acts; a press inside it keeps it open', () => {
    const bar = renderBar();
    const panel = open('fill');
    fireEvent.pointerDown(panel);
    fireEvent.pointerDown(field(panel));
    fireEvent.pointerDown(swatch(panel, '#ffffff'));
    expect(menu('fill')).not.toBeNull();

    tap(screen.getByTestId('elsewhere'));
    expect(menu('fill')).toBeNull();
    // No box is held, so no click is swallowed.
    expect(bar.elsewhere).toHaveBeenCalledTimes(1);

    // Another bar control: the picker closes and the control acts.
    open('border');
    tap(button('selection-delete'));
    expect(menu('border')).toBeNull();
    expect(bar.onDelete).toHaveBeenCalledTimes(1);
    expect(bar.onFill).not.toHaveBeenCalled();
    expect(bar.onBorder).not.toHaveBeenCalled();
  });

  it('unmounting the bar with a picker open removes the picker, and Escape is no longer taken', () => {
    const bar = renderBar();
    open('fill');
    bar.view.unmount();
    expect(document.querySelector('[data-testid="selection-fill-menu"]')).toBeNull();
    expect(fireEvent.keyDown(document.body, { key: 'Escape' })).toBe(true);
  });
});

// ── keys (B4) ─────────────────────────────────────────────────────────────────

describe('SelectionBar: keys in a picker stay in the picker (B4)', () => {
  /** Keys that mean something to the stage or the viewer: delete, undo, redo, duplicate, nudge, page. */
  const KEYS: KeyboardEventInit[] = [
    { key: 'Backspace' },
    { key: 'Delete' },
    { key: 'ArrowLeft' },
    { key: 'ArrowRight' },
    { key: 'ArrowUp', shiftKey: true },
    { key: 'ArrowDown' },
    { key: 'PageDown' },
    { key: 'Home' },
    { key: 'End' },
    { key: 'z', metaKey: true },
    { key: 'z', ctrlKey: true },
    { key: 'Z', metaKey: true, shiftKey: true },
    { key: 'y', ctrlKey: true },
    { key: 'd', metaKey: true },
    { key: 'a' },
  ];

  it.each(['fill', 'border'] as const)(
    'keys typed anywhere in the %s picker reach neither the bar\'s host nor the window, and the field keeps its own default action',
    (which) => {
      const bar = renderBar();
      const windowKeys = vi.fn();
      window.addEventListener('keydown', windowKeys);
      try {
        const panel = open(which);
        for (const init of KEYS) {
          expect(fireEvent.keyDown(field(panel), init), `${JSON.stringify(init)} in the hex field`).toBe(true);
        }
        for (const el of [
          inPanel(panel, 'color-alpha-input'),
          swatch(panel, '#ff3621'),
          inPanel(panel, `selection-no-${which}`),
          panel,
        ]) {
          for (const init of KEYS) fireEvent.keyDown(el, init);
        }
        expect(bar.hostKeys).not.toHaveBeenCalled();
        expect(windowKeys).not.toHaveBeenCalled();
        expect(menu(which)).not.toBeNull();
        for (const name of HANDLERS) expect(bar[name], name).not.toHaveBeenCalled();

        // Control: the same key on a bar button, picker closed, reaches the host.
        tap(button(`selection-${which}`));
        expect(menu(which)).toBeNull();
        fireEvent.keyDown(button('selection-front'), { key: 'ArrowRight' });
        expect(bar.hostKeys).toHaveBeenCalledWith('ArrowRight');
      } finally {
        window.removeEventListener('keydown', windowKeys);
      }
    },
  );

  it('Escape closes the open picker wherever focus is (its field, a bar button, the page), is default-prevented and goes no further; with no picker open it passes', () => {
    const bar = renderBar();
    const windowKeys = vi.fn();
    window.addEventListener('keydown', windowKeys);
    try {
      expect(fireEvent.keyDown(field(open('fill')), { key: 'Escape' })).toBe(false);
      expect(menu('fill')).toBeNull();

      open('border');
      const trigger = button('selection-border');
      act(() => trigger.focus());
      expect(fireEvent.keyDown(trigger, { key: 'Escape' })).toBe(false);
      expect(menu('border')).toBeNull();

      open('fill');
      expect(fireEvent.keyDown(document.body, { key: 'Escape' })).toBe(false);
      expect(menu('fill')).toBeNull();

      expect(bar.hostKeys).not.toHaveBeenCalled();
      expect(windowKeys).not.toHaveBeenCalled();
      for (const name of HANDLERS) expect(bar[name], name).not.toHaveBeenCalled();

      // No picker open: Escape is not the bar's.
      expect(fireEvent.keyDown(trigger, { key: 'Escape' })).toBe(true);
      expect(bar.hostKeys).toHaveBeenCalledWith('Escape');
      expect(windowKeys).toHaveBeenCalledTimes(1);
    } finally {
      window.removeEventListener('keydown', windowKeys);
    }
  });
});

// ── where a picker opens (B3: HeldMenu's placement) ───────────────────────────

describe("SelectionBar: where a picker opens (B3, HeldMenu's math: gap 6, margin 8)", () => {
  type Box = { left: number; top: number; width: number; height: number };

  /**
   * Viewport rects: the picker's panel has `panel`'s size; its button (or a wrapper holding that
   * button and no other bar button) is at `trigger`; everything else is zero.
   */
  function stubRects(which: Which, trigger: Box, panel: { width: number; height: number }) {
    vi.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(function (this: Element) {
      const mine = document.querySelector(`[data-testid="selection-${which}"]`);
      const other = document.querySelector(`[data-testid="selection-${which === 'fill' ? 'border' : 'fill'}"]`);
      let r: Box = { left: 0, top: 0, width: 0, height: 0 };
      if (this.getAttribute('data-testid') === `selection-${which}-menu`) r = { left: 0, top: 0, ...panel };
      else if (mine !== null && (this === mine || (this.contains(mine) && !(other !== null && this.contains(other))))) {
        r = trigger;
      }
      return { ...r, x: r.left, y: r.top, right: r.left + r.width, bottom: r.top + r.height, toJSON: () => r } as DOMRect;
    });
  }

  function windowSize(width: number, height: number) {
    vi.stubGlobal('innerWidth', width);
    vi.stubGlobal('innerHeight', height);
  }

  it.each([
    ['below its button, at its left', 'fill', { left: 100, top: 200, width: 60, height: 28 }, { width: 240, height: 300 }, { top: 234, left: 100 }],
    ['below when it ends exactly 8 px above the window bottom', 'fill', { left: 100, top: 458, width: 60, height: 28 }, { width: 240, height: 300 }, { top: 492, left: 100 }],
    ['above when below would pass the window bottom and above fits', 'fill', { left: 100, top: 600, width: 60, height: 28 }, { width: 240, height: 300 }, { top: 294, left: 100 }],
    ['below when neither fits', 'border', { left: 100, top: 200, width: 70, height: 28 }, { width: 240, height: 700 }, { top: 234, left: 100 }],
    ["left kept 8 px inside the window's right edge", 'border', { left: 900, top: 200, width: 70, height: 28 }, { width: 240, height: 300 }, { top: 234, left: 776 }],
    ["left kept 8 px inside the window's left edge", 'fill', { left: 2, top: 200, width: 60, height: 28 }, { width: 240, height: 300 }, { top: 234, left: 8 }],
  ] as const)('%s (%s)', (_label, which, trigger, panel, want) => {
    windowSize(1024, 800);
    stubRects(which, trigger, panel);
    renderBar();
    const m = open(which);
    expect(m.style.top).toBe(`${want.top}px`);
    expect(m.style.left).toBe(`${want.left}px`);
    expect(m.style.visibility).not.toBe('hidden');
  });

  it('is placed again when the window is resized', () => {
    windowSize(1024, 800);
    stubRects('fill', { left: 100, top: 400, width: 60, height: 28 }, { width: 240, height: 300 });
    renderBar();
    expect(open('fill').style.top).toBe('434px');
    vi.stubGlobal('innerHeight', 700);
    act(() => {
      window.dispatchEvent(new Event('resize'));
    });
    expect(menu('fill')!.style.top).toBe('94px');
  });
});

// ── placeSelectionBar (B6, B6a) ───────────────────────────────────────────────

describe("placeSelectionBar: on the Ask Tellr control's far side from the selection, else beside it (B6a, B6)", () => {
  /** Viewport rects as plain { left, top, width, height } (no right/bottom, B6, B6a). */
  const STAGE = { left: 50, top: 40, width: 1000, height: 600 };
  /** The bar's own left and top play no part: only its size does. */
  const BAR = { left: 900, top: 900, width: 208, height: 38 };
  const ask = (left: number, top: number, width = 110, height = 32) => ({ left, top, width, height });
  /** The element the Ask control is placed against: only its top plays a part. */
  const anchor = (left: number, top: number, width = 300, height = 30) => ({ left, top, width, height });

  it('Ask control below the selection: the bar goes 8 px under it, at its left', () => {
    // (338 + 32) - 40 + 8; 250 - 50.
    expect(placeSelectionBar(ask(250, 338), STAGE, BAR, anchor(250, 300))).toEqual({ top: 338, left: 200 });
    // The same top as the anchor counts as below.
    expect(placeSelectionBar(ask(250, 300), STAGE, BAR, anchor(250, 300))).toEqual({ top: 300, left: 200 });
    // The anchor's left, width and height play no part.
    expect(placeSelectionBar(ask(250, 338), STAGE, BAR, anchor(600, 300, 50, 10))).toEqual({ top: 338, left: 200 });
    // Under it means under its whole height.
    expect(placeSelectionBar(ask(250, 338, 110, 60), STAGE, BAR, anchor(250, 300))).toEqual({ top: 366, left: 200 });
  });

  it('Ask control above the selection: the bar goes 8 px over it, at its left', () => {
    // 350 - 40 - 8 - 38.
    expect(placeSelectionBar(ask(250, 350), STAGE, BAR, anchor(250, 400))).toEqual({ top: 264, left: 200 });
    expect(placeSelectionBar(ask(250, 350, 110, 60), STAGE, BAR, anchor(250, 400))).toEqual({ top: 264, left: 200 });
  });

  it('the far side fits exactly at the stage edge; one px further and B6 applies (the Ask control\'s top, 8 px right of it)', () => {
    // Under: 562 + 38 = the stage's 600.
    expect(placeSelectionBar(ask(250, 562), STAGE, BAR, anchor(250, 500))).toEqual({ top: 562, left: 200 });
    expect(placeSelectionBar(ask(250, 563), STAGE, BAR, anchor(250, 500))).toEqual({ top: 523, left: 318 });
    // Over: 86 - 86 = 0.
    expect(placeSelectionBar(ask(250, 86), STAGE, BAR, anchor(250, 200))).toEqual({ top: 0, left: 200 });
    expect(placeSelectionBar(ask(250, 85), STAGE, BAR, anchor(250, 200))).toEqual({ top: 45, left: 318 });
  });

  it("B6's fallback in full: right of the control, flipped left when the right has no room, each axis clamped", () => {
    // No room under: right is 900 + 110 - 50 + 8 = 968, and 968 + 208 > 1000, so 900 - 50 - 8 - 208.
    expect(placeSelectionBar(ask(900, 600), STAGE, BAR, anchor(900, 560))).toEqual({ top: 560, left: 634 });
    // Right ends exactly at the stage edge (792 + 208): it stays; one px further, it flips.
    expect(placeSelectionBar(ask(724, 600), STAGE, BAR, anchor(724, 560))).toEqual({ top: 560, left: 792 });
    expect(placeSelectionBar(ask(725, 600), STAGE, BAR, anchor(725, 560))).toEqual({ top: 560, left: 459 });
    // The fallback's top kept inside: 700 - 40 at most 600 - 38; 20 - 40 at least 0.
    expect(placeSelectionBar(ask(250, 700), STAGE, BAR, anchor(250, 650))).toEqual({ top: 562, left: 318 });
    expect(placeSelectionBar(ask(250, 20), STAGE, BAR, anchor(250, 100))).toEqual({ top: 0, left: 318 });
    // No room either side: the flipped left (100 - 50 - 8 - 208) is kept at 0.
    expect(placeSelectionBar(ask(100, 600, 900), STAGE, BAR, anchor(100, 560))).toEqual({ top: 560, left: 0 });
  });

  it("on the far side, left is the Ask control's left kept inside the stage", () => {
    expect(placeSelectionBar(ask(1000, 338), STAGE, BAR, anchor(1000, 300))).toEqual({ top: 338, left: 792 });
    expect(placeSelectionBar(ask(30, 338), STAGE, BAR, anchor(30, 300))).toEqual({ top: 338, left: 0 });
  });

  it('a bar wider than the stage sits at left 0; one larger than the stage both ways at the origin', () => {
    expect(placeSelectionBar(ask(250, 338), STAGE, { left: 0, top: 0, width: 1200, height: 38 }, anchor(250, 300))).toEqual({
      top: 338,
      left: 0,
    });
    expect(placeSelectionBar(ask(250, 338), STAGE, { left: 0, top: 0, width: 2000, height: 900 }, anchor(250, 300))).toEqual({
      top: 0,
      left: 0,
    });
  });

  it('zero rects (nothing measured yet) give the origin', () => {
    const zero = { left: 0, top: 0, width: 0, height: 0 };
    expect(placeSelectionBar(zero, zero, zero, zero)).toEqual({ top: 0, left: 0 });
  });

  it('the ask-tellr e2e geometry: the bar no longer covers the centre of the line under the selection', () => {
    // Measured on the e2e stage (scale ≈ 0.39): the pointed p, the Ask control below it, the 208 x 38 bar,
    // and li "Two" clicked at its centre. The stage's own rect was not measured; this one holds the slide.
    const stage = { left: 740, top: 40, width: 540, height: 640 };
    const pos = placeSelectionBar(
      { left: 759.7, top: 226.2, width: 97.1, height: 36 },
      stage,
      { left: 0, top: 0, width: 208, height: 38 },
      { left: 759.7, top: 211.1, width: 504.3, height: 7.1 },
    );
    expect(pos.top).toBeCloseTo(230.2, 6);
    expect(pos.left).toBeCloseTo(19.7, 6);
    const [x, y] = [1019.7, 235.2];
    const covers =
      x >= stage.left + pos.left && x <= stage.left + pos.left + 208 && y >= stage.top + pos.top && y <= stage.top + pos.top + 38;
    expect(covers).toBe(false);
  });
});

// ── sharedHandColor (B10) ─────────────────────────────────────────────────────

describe('sharedHandColor: the hand colour every target carries, canonical, or null (B10)', () => {
  /**
   * Boxes 0.0 to 0.7 (an image each, so no text unit). Hand-marked: a, b, c, d, f, h. The deck's own
   * unmarked declaration: e. None: g.
   */
  const SLIDE =
    '<div class="slide">' +
    '<div class="a" style="padding:4px; background-color: #ff3621; border-color: #1b3139" data-tellr-hand="background-color border-color"><img src="a.png"></div>' +
    '<div class="b" style="background-color: #FF3621" data-tellr-hand="background-color"><img src="b.png"></div>' +
    '<div class="c" style="background-color: rgb(255, 54, 33); border-color: #1B3139" data-tellr-hand="background-color border-color"><img src="c.png"></div>' +
    '<div class="d" style="background-color: #00a972" data-tellr-hand="background-color"><img src="d.png"></div>' +
    '<div class="e" style="background-color: #ff3621; border-color: #1b3139"><img src="e.png"></div>' +
    '<div class="f" style="background-color: transparent; border-color: transparent" data-tellr-hand="background-color border-color"><img src="f.png"></div>' +
    '<div class="g"><img src="g.png"></div>' +
    '<div class="h" style="background-color: red" data-tellr-hand="background-color"><img src="h.png"></div>' +
    '</div>';
  const box = (i: number): ElementRef => ({ path: `0.${i}`, tag: 'div' });
  const [a, b, c, d, e, f, g, h] = [0, 1, 2, 3, 4, 5, 6, 7].map(box);
  const fill = (...targets: ElementRef[]) => sharedHandColor(SLIDE, targets, 'background-color');
  const border = (...targets: ElementRef[]) => sharedHandColor(SLIDE, targets, 'border-color');

  it('the value one target carries, or many share, written as canonical hex (normaliseColor)', () => {
    expect(fill(a)).toBe('#ff3621');
    expect(fill(b)).toBe('#ff3621');
    expect(fill(a, b, c)).toBe('#ff3621');
    expect(fill(d)).toBe('#00a972');
    expect(border(a)).toBe('#1b3139');
    expect(border(a, c)).toBe('#1b3139');
  });

  it('null when the targets differ, or when any has none', () => {
    expect(fill(a, d)).toBeNull();
    expect(fill(a, b, d)).toBeNull();
    expect(fill(a, g)).toBeNull();
    expect(fill(g)).toBeNull();
    expect(border(a, b)).toBeNull();
  });

  it("the deck's own (unmarked) declaration is not a hand value", () => {
    expect(fill(e)).toBeNull();
    expect(fill(a, e)).toBeNull();
    expect(border(e)).toBeNull();
  });

  it('null for transparent, for a value normaliseColor refuses, for no targets, and for a target not found', () => {
    expect(fill(f)).toBeNull();
    expect(border(f)).toBeNull();
    expect(fill(h)).toBeNull();
    expect(fill(a, h)).toBeNull();
    expect(fill()).toBeNull();
    expect(fill(a, { path: '0.99', tag: 'div' })).toBeNull();
    expect(fill(a, { path: '0.0', tag: 'p' })).toBeNull();
  });

  it('reads the slide the stage holds (unit and point annotations) the same way', () => {
    const annotated = annotateEditableUnits(SLIDE).html;
    const pointed = annotatePointables(annotated).html;
    for (const html of [annotated, pointed]) {
      expect(sharedHandColor(html, [a, b, c], 'background-color')).toBe('#ff3621');
      expect(sharedHandColor(html, [a, d], 'background-color')).toBeNull();
      expect(sharedHandColor(html, [a, c], 'border-color')).toBe('#1b3139');
    }
  });
});
