/**
 * Did you know? popup, Task 3: DidYouKnowModal({ tip, imageUrl, onClose }).
 *
 * Contract pinned here:
 *   - It always renders when mounted. A panel with the role="dialog" ATTRIBUTE and aria-modal="true",
 *     named "Did you know?", showing that header, tip.title, tip.body and a "Got it" button that has
 *     focus on mount. The attribute matters: useEscapeToStop queries [role="dialog"], which a native
 *     <dialog> does not match.
 *   - "Got it", the "Close" button and a click on the backdrop each call onClose once. A click inside
 *     the panel does not.
 *   - Esc on window calls onClose once AND is defaultPrevented, so a running generation is not also
 *     stopped (Review Focus 4). Other keys do nothing. After unmount a later Esc is not swallowed.
 *   - imageUrl set: one <img> with that src and non-empty alt. null: no <img>. If the image fails to
 *     load, the heading, sentence and "Got it" stay (Review Focus 5).
 *   - The icon tile is amber (bg-amber-500).
 *   - Paging (owner, 2026-12-09: people can see all tips): a "<position> of <count>" counter,
 *     and Previous / Next buttons that call onPrevious / onNext once. Previous is disabled on
 *     the first tip and Next on the last; a disabled one calls nothing. Sabotage: drop a
 *     disabled rule, swap the handlers, or show position - 1.
 *
 * Run: cd frontend && NODE_OPTIONS=--no-experimental-webstorage npx vitest run src/components/DidYouKnow/DidYouKnowModal.test.tsx
 */
import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import type { Tip } from '@/tips/tipModel';
import { DidYouKnowModal } from './DidYouKnowModal';

const TIP: Tip = {
  id: 'zebra-tip',
  title: 'Zebra striping quokka',
  body: 'Pressing the walrus key juggles your pineapples.',
  screenshot: false,
};

const OTHER: Tip = {
  id: 'other-tip',
  title: 'Marmalade orbit',
  body: 'Whistle twice to summon the lighthouse.',
  screenshot: false,
};

function setup(
  overrides: { tip?: Tip; imageUrl?: string | null; position?: number; count?: number } = {},
) {
  const onClose = vi.fn();
  const onPrevious = vi.fn();
  const onNext = vi.fn();
  const utils = render(
    <DidYouKnowModal
      tip={overrides.tip ?? TIP}
      imageUrl={overrides.imageUrl ?? null}
      // The middle of three by default, so both paging buttons are live.
      position={overrides.position ?? 2}
      count={overrides.count ?? 3}
      onPrevious={onPrevious}
      onNext={onNext}
      onClose={onClose}
    />,
  );
  const dialog = screen.getByRole('dialog', { name: 'Did you know?' });
  return { onClose, onPrevious, onNext, dialog, ...utils };
}

const previousButton = () => screen.getByRole('button', { name: 'Previous' });
const nextButton = () => screen.getByRole('button', { name: 'Next' });

describe('DidYouKnowModal', () => {
  it('is a named modal dialog carrying the role attribute', () => {
    const { dialog } = setup();
    expect(dialog).toHaveAttribute('role', 'dialog');
    expect(dialog).toHaveAttribute('aria-modal', 'true');
    expect(document.querySelectorAll('[role="dialog"]')).toHaveLength(1);
  });

  it('shows the header, the title and the body from the tip', () => {
    const { dialog } = setup();
    expect(dialog).toHaveTextContent('Did you know?');
    const title = screen.getByText(TIP.title);
    expect(title.tagName).toMatch(/^(STRONG|H[1-6])$/);
    expect(screen.getByText(TIP.body)).toBeInTheDocument();
  });

  it('takes its text from props: a different tip shows different text', () => {
    setup({ tip: OTHER });
    expect(screen.getByText(OTHER.title)).toBeInTheDocument();
    expect(screen.getByText(OTHER.body)).toBeInTheDocument();
    expect(screen.queryByText(TIP.title)).not.toBeInTheDocument();
    expect(screen.queryByText(TIP.body)).not.toBeInTheDocument();
  });

  it('puts focus on Got it', () => {
    setup();
    expect(screen.getByRole('button', { name: 'Got it' })).toHaveFocus();
  });

  it('shows the lightbulb on an amber tile', () => {
    const { dialog } = setup();
    expect(dialog.querySelector('.bg-amber-500')).not.toBeNull();
  });

  it('Got it calls onClose once', () => {
    const { onClose } = setup();
    fireEvent.click(screen.getByRole('button', { name: 'Got it' }));
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('the Close button calls onClose once', () => {
    const { onClose } = setup();
    fireEvent.click(screen.getByRole('button', { name: 'Close' }));
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('a click on the backdrop calls onClose once', () => {
    const { onClose, dialog } = setup();
    const backdrop = dialog.parentElement as HTMLElement;
    expect(backdrop).not.toBe(document.body);
    fireEvent.click(backdrop);
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('a click inside the panel does not close it', () => {
    const { onClose, dialog } = setup();
    fireEvent.click(dialog);
    fireEvent.click(screen.getByText(TIP.body));
    fireEvent.click(screen.getByText(TIP.title));
    expect(onClose).not.toHaveBeenCalled();
  });

  it('Esc on window closes it and marks the event handled', () => {
    const { onClose } = setup();
    let seenPrevented: boolean | null = null;
    const probe = (e: KeyboardEvent) => {
      seenPrevented = e.defaultPrevented;
    };
    window.addEventListener('keydown', probe);
    try {
      fireEvent.keyDown(window, { key: 'Escape' });
    } finally {
      window.removeEventListener('keydown', probe);
    }
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(seenPrevented).toBe(true);
  });

  it('other keys neither close it nor are marked handled', () => {
    const { onClose } = setup();
    for (const key of ['Enter', 'a']) {
      const notPrevented = fireEvent.keyDown(window, { key });
      expect(notPrevented).toBe(true);
    }
    expect(onClose).not.toHaveBeenCalled();
  });

  it('after unmount, Esc is not swallowed and does not call onClose', () => {
    const { onClose, unmount } = setup();
    unmount();
    const notPrevented = fireEvent.keyDown(window, { key: 'Escape' });
    expect(notPrevented).toBe(true);
    expect(onClose).not.toHaveBeenCalled();
  });

  it('renders one image with the given src and alt text when imageUrl is set', () => {
    const { container } = setup({ imageUrl: '/x.png' });
    const imgs = container.ownerDocument.querySelectorAll('img');
    expect(imgs).toHaveLength(1);
    expect(imgs[0].getAttribute('src') ?? '').toMatch(/\/x\.png$/);
    expect((imgs[0].getAttribute('alt') ?? '').trim()).not.toBe('');
  });

  it('renders no image when imageUrl is null', () => {
    const { container } = setup({ imageUrl: null });
    expect(container.ownerDocument.querySelector('img')).toBeNull();
  });

  it('keeps the heading, sentence and Got it when the image fails to load', () => {
    const { container, dialog } = setup({ imageUrl: '/missing.png' });
    const img = container.ownerDocument.querySelector('img') as HTMLImageElement;
    expect(img).not.toBeNull();
    fireEvent.error(img);
    expect(dialog).toHaveTextContent('Did you know?');
    expect(screen.getByText(TIP.title)).toBeVisible();
    expect(screen.getByText(TIP.body)).toBeVisible();
    expect(screen.getByRole('button', { name: 'Got it' })).toBeVisible();
  });
});

describe('DidYouKnowModal paging', () => {
  it('shows where this tip sits among all of them', () => {
    const { dialog } = setup({ position: 3, count: 7 });
    expect(dialog).toHaveTextContent('3 of 7');
  });

  it('Previous calls onPrevious once and Next calls onNext once', () => {
    const { onPrevious, onNext, onClose } = setup({ position: 2, count: 3 });
    fireEvent.click(previousButton());
    expect(onPrevious).toHaveBeenCalledTimes(1);
    expect(onNext).not.toHaveBeenCalled();
    fireEvent.click(nextButton());
    expect(onNext).toHaveBeenCalledTimes(1);
    expect(onPrevious).toHaveBeenCalledTimes(1);
    expect(onClose).not.toHaveBeenCalled();
  });

  it('on the first tip, Previous is disabled and does nothing; Next still works', () => {
    const { onPrevious, onNext } = setup({ position: 1, count: 3 });
    expect(previousButton()).toBeDisabled();
    fireEvent.click(previousButton());
    expect(onPrevious).not.toHaveBeenCalled();
    expect(nextButton()).toBeEnabled();
    fireEvent.click(nextButton());
    expect(onNext).toHaveBeenCalledTimes(1);
  });

  it('on the last tip, Next is disabled and does nothing; Previous still works', () => {
    const { onPrevious, onNext } = setup({ position: 3, count: 3 });
    expect(nextButton()).toBeDisabled();
    fireEvent.click(nextButton());
    expect(onNext).not.toHaveBeenCalled();
    expect(previousButton()).toBeEnabled();
    fireEvent.click(previousButton());
    expect(onPrevious).toHaveBeenCalledTimes(1);
  });

  it('in the middle, both are enabled', () => {
    setup({ position: 2, count: 3 });
    expect(previousButton()).toBeEnabled();
    expect(nextButton()).toBeEnabled();
  });

  it('focus still starts on Got it', () => {
    setup({ position: 1, count: 7 });
    expect(screen.getByRole('button', { name: 'Got it' })).toHaveFocus();
  });
});
