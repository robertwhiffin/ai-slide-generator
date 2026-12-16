/**
 * An html-it deck's header bar carries no export and no Present of its own (Morgan, 2026-12-09: one export and one
 * Present, Tellr's). PowerPoint, PDF, HTML and Google Slides are Tellr's Export menu, and Present is Tellr's page header
 * (AppLayout), so the deck's bar keeps only the deck's own view controls.
 *
 * Contract: the bar has no Print button, no menu, and no Present button, with or without `onPresent`. The deck's own
 * Present (its P key, `htmlit:present`) still calls `onPresent` (HtmlitDeckFrame.toolbar.test.tsx).
 *
 * SABOTAGE (for the reviewer):
 *   - put <PrintMenu> back in the bar     -> "no Print" RED.
 *   - put the Present BarButton back       -> "no Present" RED.
 */
import { render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { HtmlitDeckFrame } from './HtmlitDeckFrame';

const INFO = { version: 3, title: 'Churn story', mode: 'demo', updated_at: '2026-12-07T10:00:00Z', kit_version: '0.5.3' };

function bar() {
  return within(screen.getByRole('toolbar', { name: 'Deck toolbar' }));
}

afterEach(() => {
  vi.restoreAllMocks();
  document.body.innerHTML = '';
});

describe("an html-it deck's header bar", () => {
  it('has no Print button and no menu: exports are Tellr\'s Export menu', () => {
    render(<HtmlitDeckFrame sessionId="s1" info={INFO} onPresent={vi.fn()} />);
    expect(bar().queryByRole('button', { name: /Print/ })).toBeNull();
    expect(screen.queryByRole('menu')).toBeNull();
  });

  it("has no Present button, even with onPresent: Present is Tellr's page header", () => {
    render(<HtmlitDeckFrame sessionId="s1" info={INFO} onPresent={vi.fn()} />);
    expect(bar().queryByRole('button', { name: 'Present' })).toBeNull();
  });
});
