/**
 * The format bar's font-size and colour menus.
 *
 *   - Size: a trigger showing the size at the selection, opening a menu of px presets, a field
 *     for any size (Enter applies) and Default (clears the size).
 *   - Colour: a trigger showing the colour at the selection, opening a picker: a saturation /
 *     brightness square, a hue slider and an opacity slider (each applies when the drag ends),
 *     a hex field and an opacity % field (Enter applies), the deck's swatches, and Default.
 *
 * The menus talk to the stage through onStyle(property, value | null) and the hold protocol:
 * onHold before a menu opens (its fields can take focus from the slide frame), onRelease when
 * it closes for any reason, and onExit first when the user presses outside the bar and its
 * menus (that closes the box being edited). Values are always canonical (textStyle.ts).
 */
import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { FormatBar } from './FormatBar';
import type { TextStyleProperty } from '../../services/editBridgeProtocol';

// jsdom has no PointerEvent, so fireEvent.pointerDown would drop clientX, button and pointerId.
if (!('PointerEvent' in window)) {
  class PointerEventShim extends MouseEvent {
    pointerId: number;
    pointerType: string;
    constructor(type: string, init: PointerEventInit = {}) {
      super(type, init);
      this.pointerId = init.pointerId ?? 0;
      this.pointerType = init.pointerType ?? 'mouse';
    }
  }
  (window as unknown as { PointerEvent: typeof PointerEventShim }).PointerEvent = PointerEventShim;
}

const SWATCHES = ['#ff3621', '#1b3139', '#000000', '#ffffff'];

function renderBar(textStyle: { color: string | null; fontSize: number | null } = { color: '#1b3139', fontSize: 28 }) {
  const calls: string[] = [];
  const onStyle = vi.fn((property: TextStyleProperty, value: string | null) => {
    calls.push(`style:${property}=${value}`);
  });
  const onHold = vi.fn(() => calls.push('hold'));
  const onRelease = vi.fn(() => calls.push('release'));
  const onExit = vi.fn(() => calls.push('exit'));
  const view = render(
    <div>
      <button data-testid="elsewhere" onClick={() => calls.push('elsewhere-click')}>
        elsewhere
      </button>
      <FormatBar
        top={0}
        left={0}
        marks={{ bold: false, italic: false, underline: false }}
        showAddBullet={false}
        onCommand={vi.fn()}
        textStyle={textStyle}
        swatches={SWATCHES}
        onStyle={onStyle}
        onHold={onHold}
        onRelease={onRelease}
        onExit={onExit}
      />
    </div>,
  );
  return { calls, onStyle, onHold, onRelease, onExit, view };
}

/** Radix opens on pointerdown+click; a real click is what users do. */
function click(el: Element) {
  fireEvent.pointerDown(el, { button: 0, pointerType: 'mouse' });
  fireEvent.mouseDown(el);
  fireEvent.pointerUp(el, { button: 0, pointerType: 'mouse' });
  fireEvent.mouseUp(el);
  fireEvent.click(el);
}

function openSize() {
  click(screen.getByTestId('format-size'));
  return screen.getByTestId('format-size-menu');
}

function openColor() {
  click(screen.getByTestId('format-color'));
  return screen.getByTestId('format-color-menu');
}

afterEach(() => vi.restoreAllMocks());

/** Radix starts listening for outside presses on the next tick after a menu opens. */
const tick = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });

describe('FormatBar font size', () => {
  it('the trigger shows the size at the selection, rounded, and is labelled', () => {
    renderBar({ color: '#1b3139', fontSize: 27.6 });
    const trigger = screen.getByTestId('format-size');
    expect(trigger).toHaveAccessibleName('Font size');
    expect(trigger).toHaveTextContent('28');
  });

  it('opening the menu holds the box first', () => {
    const { calls } = renderBar();
    openSize();
    expect(calls).toEqual(['hold']);
  });

  it('a preset applies its px size and closes the menu, releasing the hold', () => {
    const { calls, onStyle } = renderBar();
    const menu = openSize();
    click(menu.querySelector('[data-testid="format-size-option-40"]')!);
    expect(onStyle).toHaveBeenCalledWith('font-size', '40px');
    expect(screen.queryByTestId('format-size-menu')).toBeNull();
    expect(calls).toEqual(['hold', 'style:font-size=40px', 'release']);
  });

  it('a typed size applies on Enter; an out-of-range one is refused and marked invalid', () => {
    const { onStyle } = renderBar();
    openSize();
    const input = screen.getByTestId('format-size-input');
    fireEvent.change(input, { target: { value: '3' } });
    fireEvent.keyDown(input, { key: 'Enter' });
    expect(onStyle).not.toHaveBeenCalled();
    expect(input).toHaveAttribute('aria-invalid', 'true');
    fireEvent.change(input, { target: { value: '33' } });
    fireEvent.keyDown(input, { key: 'Enter' });
    expect(onStyle).toHaveBeenCalledWith('font-size', '33px');
  });

  it('Default clears the size', () => {
    const { onStyle } = renderBar();
    openSize();
    click(screen.getByTestId('format-size-default'));
    expect(onStyle).toHaveBeenCalledWith('font-size', null);
  });
});

describe('FormatBar colour', () => {
  it('the trigger shows the colour at the selection and is labelled', () => {
    renderBar({ color: '#ff3621', fontSize: 28 });
    const trigger = screen.getByTestId('format-color');
    expect(trigger).toHaveAccessibleName('Text colour');
    expect(trigger).toHaveAttribute('data-color', '#ff3621');
  });

  it('opening the picker holds the box first, and shows the current colour in the hex field', () => {
    const { calls } = renderBar({ color: '#ff3621', fontSize: 28 });
    openColor();
    expect(calls).toEqual(['hold']);
    expect(screen.getByTestId('color-hex-input')).toHaveValue('FF3621');
    expect(screen.getByTestId('color-alpha-input')).toHaveValue(100);
  });

  it("offers the deck's swatches; a swatch applies its colour and keeps the picker open", () => {
    const { onStyle } = renderBar();
    openColor();
    for (const hex of SWATCHES) expect(screen.getByTestId(`color-swatch-${hex.slice(1)}`)).toBeInTheDocument();
    click(screen.getByTestId('color-swatch-ff3621'));
    expect(onStyle).toHaveBeenCalledWith('color', '#ff3621');
    expect(screen.getByTestId('format-color-menu')).toBeInTheDocument();
  });

  it('a typed hex applies on Enter, with or without #, in canonical lower case; junk is refused', () => {
    const { onStyle } = renderBar();
    openColor();
    const hex = screen.getByTestId('color-hex-input');
    fireEvent.change(hex, { target: { value: 'zz00' } });
    fireEvent.keyDown(hex, { key: 'Enter' });
    expect(onStyle).not.toHaveBeenCalled();
    expect(hex).toHaveAttribute('aria-invalid', 'true');
    fireEvent.change(hex, { target: { value: '#00A972' } });
    fireEvent.keyDown(hex, { key: 'Enter' });
    expect(onStyle).toHaveBeenLastCalledWith('color', '#00a972');
    fireEvent.change(hex, { target: { value: 'F36' } });
    fireEvent.keyDown(hex, { key: 'Enter' });
    expect(onStyle).toHaveBeenLastCalledWith('color', '#ff3366');
  });

  it('a typed opacity applies the current colour with that alpha', () => {
    const { onStyle } = renderBar({ color: '#ff3621', fontSize: 28 });
    openColor();
    const alpha = screen.getByTestId('color-alpha-input');
    fireEvent.change(alpha, { target: { value: '50' } });
    fireEvent.keyDown(alpha, { key: 'Enter' });
    expect(onStyle).toHaveBeenLastCalledWith('color', '#ff362180');
  });

  it('dragging on the colour square applies one colour, when the drag ends', () => {
    const { onStyle } = renderBar({ color: '#ff0000', fontSize: 28 });
    openColor();
    const square = screen.getByTestId('color-sv');
    vi.spyOn(square, 'getBoundingClientRect').mockReturnValue({
      x: 0, y: 0, left: 0, top: 0, width: 100, height: 100, right: 100, bottom: 100, toJSON: () => ({}),
    } as DOMRect);
    square.setPointerCapture = vi.fn();
    fireEvent.pointerDown(square, { clientX: 10, clientY: 10, pointerId: 1, button: 0 });
    fireEvent.pointerMove(square, { clientX: 100, clientY: 50, pointerId: 1 });
    expect(onStyle).not.toHaveBeenCalled();
    fireEvent.pointerUp(square, { clientX: 100, clientY: 50, pointerId: 1 });
    // hue 0, saturation 1, brightness 0.5
    expect(onStyle).toHaveBeenCalledTimes(1);
    expect(onStyle).toHaveBeenCalledWith('color', '#800000');
  });

  it('dragging the hue slider keeps saturation and brightness and applies on release', () => {
    const { onStyle } = renderBar({ color: '#ff0000', fontSize: 28 });
    openColor();
    const hue = screen.getByTestId('color-hue');
    vi.spyOn(hue, 'getBoundingClientRect').mockReturnValue({
      x: 0, y: 0, left: 0, top: 0, width: 360, height: 10, right: 360, bottom: 10, toJSON: () => ({}),
    } as DOMRect);
    hue.setPointerCapture = vi.fn();
    fireEvent.pointerDown(hue, { clientX: 120, clientY: 5, pointerId: 1, button: 0 });
    fireEvent.pointerUp(hue, { clientX: 120, clientY: 5, pointerId: 1 });
    expect(onStyle).toHaveBeenCalledWith('color', '#00ff00');
  });

  it('Default clears the colour', () => {
    const { onStyle } = renderBar();
    openColor();
    click(screen.getByTestId('format-color-default'));
    expect(onStyle).toHaveBeenCalledWith('color', null);
  });
});

describe('FormatBar menus and the hold', () => {
  it('Escape closes a menu and releases the hold, without closing the box', () => {
    const { calls, onExit } = renderBar();
    openColor();
    fireEvent.keyDown(screen.getByTestId('color-hex-input'), { key: 'Escape' });
    expect(screen.queryByTestId('format-color-menu')).toBeNull();
    expect(onExit).not.toHaveBeenCalled();
    expect(calls).toEqual(['hold', 'release']);
  });

  it('pressing outside the bar and its menus closes the box first (exit), then releases, and that click does not act', async () => {
    const { calls } = renderBar();
    openSize();
    await tick();
    act(() => {
      click(screen.getByTestId('elsewhere'));
    });
    expect(screen.queryByTestId('format-size-menu')).toBeNull();
    expect(calls).toEqual(['hold', 'exit', 'release']);
    // Only that one click is swallowed.
    click(screen.getByTestId('elsewhere'));
    expect(calls).toEqual(['hold', 'exit', 'release', 'elsewhere-click']);
  });

  it('pressing another bar control closes the menu without closing the box', async () => {
    const { calls, onExit } = renderBar();
    openColor();
    await tick();
    act(() => {
      fireEvent.pointerDown(screen.getByTestId('format-bold'), { button: 0, pointerType: 'mouse' });
    });
    expect(onExit).not.toHaveBeenCalled();
    expect(calls).toEqual(['hold', 'release']);
  });

  it('the bar going away with a menu open releases the hold', () => {
    const { calls, view } = renderBar();
    openSize();
    view.unmount();
    expect(calls).toEqual(['hold', 'release']);
  });

  it('a field in a menu can take focus (its mousedown is not cancelled); swatches and the triggers cannot', () => {
    renderBar();
    openColor();
    const ok = (el: Element) => fireEvent.mouseDown(el);
    expect(ok(screen.getByTestId('color-hex-input'))).toBe(true);
    expect(ok(screen.getByTestId('color-alpha-input'))).toBe(true);
    expect(ok(screen.getByTestId('color-swatch-ff3621'))).toBe(false);
    expect(ok(screen.getByTestId('format-color'))).toBe(false);
    expect(ok(screen.getByTestId('format-size'))).toBe(false);
  });

  it('without onStyle the bar has no size or colour controls (the marks-only bar)', () => {
    render(
      <FormatBar
        top={0}
        left={0}
        marks={{ bold: false, italic: false, underline: false }}
        showAddBullet={false}
        onCommand={vi.fn()}
      />,
    );
    expect(screen.queryByTestId('format-size')).toBeNull();
    expect(screen.queryByTestId('format-color')).toBeNull();
  });
});
