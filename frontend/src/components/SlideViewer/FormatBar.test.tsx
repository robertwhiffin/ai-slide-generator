/**
 * Task 3: the floating format bar's own contract (task-3-brief.md "Interfaces"; spec §6.4).
 *
 *   FormatBar: { top, left (px, relative to the stage root), marks, showAddBullet, onCommand }
 *   Test ids format-bar / format-bold / format-italic / format-underline / format-add-bullet;
 *   aria-label Bold / Italic / Underline / Add bullet; aria-pressed from marks.
 *
 * Its mousedown must be default-prevented (Task 2 addendum): a button that takes focus blurs the
 * slide frame, the bridge commits and closes the box, and the format command then arrives too late.
 * The stage-level behaviour (placement formula, posting to the frame) is in SlideStage.edit.test.tsx.
 */
import { createEvent, fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { FormatBar } from './FormatBar';
import type { FormatCommand } from '../../services/editBridgeProtocol';

interface BarProps {
  top: number;
  left: number;
  marks: { bold: boolean; italic: boolean; underline: boolean };
  showAddBullet: boolean;
}

function renderBar(over: Partial<BarProps> = {}) {
  const onCommand = vi.fn<(command: FormatCommand) => void>();
  const props: BarProps = {
    top: 12,
    left: 34,
    marks: { bold: true, italic: false, underline: true },
    showAddBullet: false,
    ...over,
  };
  render(<FormatBar {...props} onCommand={onCommand} />);
  return { onCommand };
}

/** A full click: a command may be wired to mousedown or click, but must fire once. */
function press(el: HTMLElement) {
  fireEvent.mouseDown(el);
  fireEvent.mouseUp(el);
  fireEvent.click(el);
}

describe('FormatBar', () => {
  it('labels Bold, Italic and Underline and reports the marks with aria-pressed', () => {
    renderBar({ marks: { bold: true, italic: false, underline: true } });
    const bold = screen.getByRole('button', { name: 'Bold' });
    const italic = screen.getByRole('button', { name: 'Italic' });
    const underline = screen.getByRole('button', { name: 'Underline' });
    expect(bold).toBe(screen.getByTestId('format-bold'));
    expect(italic).toBe(screen.getByTestId('format-italic'));
    expect(underline).toBe(screen.getByTestId('format-underline'));
    expect(bold).toHaveAttribute('aria-pressed', 'true');
    expect(italic).toHaveAttribute('aria-pressed', 'false');
    expect(underline).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByTestId('format-bar')).toContainElement(bold);
  });

  it('aria-pressed follows each mark independently', () => {
    renderBar({ marks: { bold: false, italic: true, underline: false } });
    expect(screen.getByTestId('format-bold')).toHaveAttribute('aria-pressed', 'false');
    expect(screen.getByTestId('format-italic')).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByTestId('format-underline')).toHaveAttribute('aria-pressed', 'false');
  });

  it('hides Add bullet when showAddBullet is false', () => {
    renderBar({ showAddBullet: false });
    expect(screen.getByTestId('format-bar')).toContainElement(
      screen.getByRole('button', { name: 'Bold' }),
    );
    expect(screen.queryByTestId('format-add-bullet')).toBeNull();
    expect(screen.queryByRole('button', { name: 'Add bullet' })).toBeNull();
  });

  it('shows Add bullet, labelled, when showAddBullet is set', () => {
    renderBar({ showAddBullet: true });
    expect(screen.getByRole('button', { name: 'Add bullet' })).toBe(
      screen.getByTestId('format-add-bullet'),
    );
  });

  it.each([
    ['Bold', 'bold'],
    ['Italic', 'italic'],
    ['Underline', 'underline'],
    ['Add bullet', 'addBullet'],
  ] as const)('a click on %s sends %s once', (name, command) => {
    const { onCommand } = renderBar({ showAddBullet: true });
    press(screen.getByRole('button', { name }));
    expect(onCommand.mock.calls).toEqual([[command]]);
  });

  it('mousedown on every button is default-prevented, so the slide frame keeps focus', () => {
    renderBar({ showAddBullet: true });
    for (const id of ['format-bold', 'format-italic', 'format-underline', 'format-add-bullet']) {
      const button = screen.getByTestId(id);
      const ev = createEvent.mouseDown(button);
      fireEvent(button, ev);
      expect(ev.defaultPrevented, id).toBe(true);
    }
  });

  it('sits at the given top and left, in px', () => {
    renderBar({ top: 130, left: 180 });
    const bar = screen.getByTestId('format-bar');
    expect(bar.style.top).toBe('130px');
    expect(bar.style.left).toBe('180px');
  });
});
