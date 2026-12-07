/**
 * The html-it deck header's Print menu is PDF only. PowerPoint on an html-it deck is Tellr's Export menu
 * (AppLayout), which reads the deck through its own route, so the frame's Print menu does not carry a second one.
 *
 * Contract: Print opens a menu with one item, PDF, which posts `{type:'htmlit:host-cmd', cmd:'pdf'}` to the frame
 * and closes the menu. No menu item posts `slides`.
 *
 * SABOTAGE (for the reviewer):
 *   - restore the PowerPoint item in PrintMenu -> "PDF only" RED.
 */
import { fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { HtmlitDeckFrame } from './HtmlitDeckFrame';

const INFO = { version: 3, title: 'Churn story', mode: 'demo', updated_at: '2026-12-07T10:00:00Z', kit_version: '0.5.3' };

function mount() {
  const view = render(<HtmlitDeckFrame sessionId="s1" info={INFO} onPresent={vi.fn()} />);
  const frame = view.container.querySelector('iframe') as HTMLIFrameElement;
  const post = vi.spyOn(frame.contentWindow!, 'postMessage');
  return { ...view, post };
}

function printButton() {
  return within(screen.getByRole('toolbar', { name: 'Deck toolbar' })).getByRole('button', { name: 'Print' });
}

afterEach(() => {
  vi.restoreAllMocks();
  document.body.innerHTML = '';
});

describe('the Print menu on an html-it deck', () => {
  it('offers one item, PDF, and no PowerPoint', () => {
    mount();
    fireEvent.click(printButton());
    const items = within(screen.getByRole('menu')).getAllByRole('menuitem');
    expect(items.map((i) => i.textContent)).toEqual(['PDF']);
  });

  it('PDF posts the pdf command to the frame, and closes the menu', () => {
    const { post } = mount();
    fireEvent.click(printButton());
    fireEvent.click(within(screen.getByRole('menu')).getByRole('menuitem', { name: 'PDF' }));
    expect(post).toHaveBeenLastCalledWith({ type: 'htmlit:host-cmd', cmd: 'pdf' }, '*');
    expect(screen.queryByRole('menu')).toBeNull();
    expect(post.mock.calls.some(([msg]) => (msg as { cmd?: string }).cmd === 'slides')).toBe(false);
  });
});
