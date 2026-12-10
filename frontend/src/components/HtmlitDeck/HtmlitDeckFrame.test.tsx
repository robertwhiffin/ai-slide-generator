/**
 * Task 14: the html-it deck frame that takes SlideViewer's place on an html-it deck.
 *
 * Contract (binding ruling 3; spec "Viewing, presenting, and editing"):
 *   - The iframe is named `htmlit-deck` (HTMLIT_FRAME_NAME), sandboxed with HTMLIT_FRAME_SANDBOX (no
 *     allow-same-origin, no allow-forms), allows `clipboard-write`, and loads
 *     `htmlitFileUrl(sessionId, 'deck.html') + '?v=' + version + '&builds=off'` (Task 2, Robert point 7: the editor's
 *     deck shows each slide finished; builds follow Present, HtmlitDeckFrame.builds.test.tsx).
 *   - It is keyed on the version: a new version is a new frame element on the new URL.
 *   - Its `ref` is the <iframe> element, so AppLayout can hand it to openHtmlitPresenter.
 *   - The header bar keeps the title, `Version N`, `html-it <kit_version>`, and a `Talk track` link to
 *     `htmlitFileUrl(sessionId, 'runbook.html')` opening in a new tab with rel="noopener".
 *   - There is no version-0 placeholder (ruling 2): the frame renders only for a built deck.
 *   - `htmlitFileUrl` is `${API_BASE_URL}/api/sessions/${encodeURIComponent(sessionId)}/htmlit/${file}`.
 *
 * Props are the prototype's (`sessionId`, `info: HtmlitDeckInfo`), plus a forwarded ref.
 *
 * SABOTAGE (for the reviewer):
 *   - drop `?v=` from src, or drop the version key  -> "reloads on a new version" RED.
 *   - keep the prototype's allow-forms              -> "sandbox" RED.
 *   - not forward the ref                           -> "forwards its ref" RED.
 */
import { createRef } from 'react';
import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { HtmlitDeckFrame } from './HtmlitDeckFrame';
import { HTMLIT_FRAME_NAME, HTMLIT_FRAME_SANDBOX } from './presentBridge';
import { htmlitFileUrl } from '../../services/api';

const INFO = { version: 3, title: 'Churn story', mode: 'demo', updated_at: '2026-12-07T10:00:00Z', kit_version: '0.5.3' };

function iframeIn(container: HTMLElement): HTMLIFrameElement {
  const frames = container.querySelectorAll('iframe');
  expect(frames).toHaveLength(1);
  return frames[0] as HTMLIFrameElement;
}

describe('htmlitFileUrl', () => {
  it('builds the session file route, encoding the session id', () => {
    expect(htmlitFileUrl('s1', 'deck.html')).toMatch(/\/api\/sessions\/s1\/htmlit\/deck\.html$/);
    expect(htmlitFileUrl('a b/c?d', 'runbook.html')).toMatch(/\/api\/sessions\/a%20b%2Fc%3Fd\/htmlit\/runbook\.html$/);
  });
});

describe('HtmlitDeckFrame', () => {
  it('frames the deck named htmlit-deck, sandboxed, with clipboard-write, on the versioned deck URL', () => {
    const { container } = render(<HtmlitDeckFrame sessionId="s1" info={INFO} />);
    const frame = iframeIn(container);

    expect(frame.getAttribute('name')).toBe(HTMLIT_FRAME_NAME);
    expect(frame.getAttribute('name')).toBe('htmlit-deck');
    expect(frame.getAttribute('sandbox')).toBe(HTMLIT_FRAME_SANDBOX);
    expect(frame.getAttribute('sandbox')).not.toContain('allow-same-origin');
    expect(frame.getAttribute('sandbox')).not.toContain('allow-forms');
    expect(frame.getAttribute('allow') ?? '').toContain('clipboard-write');
    expect(frame.getAttribute('src')).toBe(`${htmlitFileUrl('s1', 'deck.html')}?v=3&builds=off`);
  });

  it('reloads on a new version: a new frame element on the new URL', () => {
    const { container, rerender } = render(<HtmlitDeckFrame sessionId="s1" info={INFO} />);
    const first = iframeIn(container);
    expect(first.getAttribute('src')).toBe(`${htmlitFileUrl('s1', 'deck.html')}?v=3&builds=off`);

    rerender(<HtmlitDeckFrame sessionId="s1" info={{ ...INFO, version: 4 }} />);
    const second = iframeIn(container);
    expect(second.getAttribute('src')).toBe(`${htmlitFileUrl('s1', 'deck.html')}?v=4&builds=off`);
    expect(second).not.toBe(first);
    expect(first.isConnected).toBe(false);
  });

  it('keeps the same frame element while the version holds', () => {
    const { container, rerender } = render(<HtmlitDeckFrame sessionId="s1" info={INFO} />);
    const first = iframeIn(container);
    rerender(<HtmlitDeckFrame sessionId="s1" info={{ ...INFO, updated_at: '2026-12-07T11:00:00Z' }} />);
    expect(iframeIn(container)).toBe(first);
  });

  it('forwards its ref to the iframe element', () => {
    const ref = createRef<HTMLIFrameElement>();
    const { container } = render(<HtmlitDeckFrame ref={ref} sessionId="s1" info={INFO} />);
    expect(ref.current).toBeInstanceOf(HTMLIFrameElement);
    expect(ref.current).toBe(iframeIn(container));
  });

  it('shows the title, the version, the kit version, and links the talk track in a new tab', () => {
    render(<HtmlitDeckFrame sessionId="s1" info={INFO} />);
    expect(screen.getByText('Churn story')).toBeInTheDocument();
    expect(screen.getByText('Version 3')).toBeInTheDocument();
    expect(screen.getByText('html-it 0.5.3')).toBeInTheDocument();

    const link = screen.getByRole('link', { name: 'Talk track' });
    expect(link.getAttribute('href')).toBe(htmlitFileUrl('s1', 'runbook.html'));
    expect(link.getAttribute('target')).toBe('_blank');
    expect(link.getAttribute('rel')).toBe('noopener');
  });

  it('encodes the session id in the frame URL', () => {
    const { container } = render(<HtmlitDeckFrame sessionId="a b/c" info={INFO} />);
    const src = iframeIn(container).getAttribute('src') ?? '';
    expect(src).toBe(`${htmlitFileUrl('a b/c', 'deck.html')}?v=3&builds=off`);
    expect(src).toContain('/api/sessions/a%20b%2Fc/htmlit/deck.html?v=3');
  });
});
