import { useCallback, useEffect, useRef, useState } from 'react';
import { useTour } from '@/contexts/TourContext';
import { useWhatsNew } from '@/contexts/WhatsNewContext';
import { TIPS } from '@/tips/tips';
import {
  TIP_HISTORY_KEY,
  isTipDue,
  nextTip,
  parseHistory,
  readTipTiming,
  recordTipSeen,
  recordTipShown,
  startClockIfNeeded,
  type Tip,
} from '@/tips/tipModel';
import { BROWSE_TIPS_EVENT } from './browseTips';

interface Options {
  tips?: Tip[];
  delayMs?: number;
}

/** The Web Lock a tab holds while its tip is open, so tabs whose timers fire together show one tip. */
const TIP_LOCK = 'tellr-did-you-know';

/** The tip due now, read fresh from storage; null if none is due or storage fails. */
function dueTip(tips: Tip[], now: number): Tip | null {
  try {
    if (!isTipDue(readTipTiming(localStorage, now), now)) return null;
    return nextTip(tips, parseHistory(localStorage.getItem(TIP_HISTORY_KEY)));
  } catch {
    return null; // non-fatal: no tip this load
  }
}

/** Lets go of the tip lock, if this tab holds it (resolves the promise that holds it). */
function releaseHeldLock(ref: { current: (() => void) | null }): void {
  ref.current?.();
  ref.current = null;
}

/**
 * Decides at mount whether a weekly "Did you know?" tip may open this load, from mount-time
 * values. When the timer fires it reads the live tour / What's new state, so a tip never stacks on
 * another dialog, and reads storage again, so a tip another tab showed meanwhile is not shown twice.
 *
 * Once a tip is open, next() and previous() page through all the tips, and browseTips() (the
 * sidebar's Tips button) opens the first one on demand. A tip paged to counts as seen, so the
 * weekly rotation moves past it, but only the weekly tip moves the weekly clock.
 */
export function useDidYouKnow({ tips = TIPS, delayMs = 800 }: Options = {}): {
  tip: Tip | null;
  /** The open tip's place in the list, counting from 1. */
  position: number;
  count: number;
  close: () => void;
  next: () => void;
  previous: () => void;
} {
  const { hasCompletedTour, isTourActive, showWelcome } = useTour();
  const { isOpen: whatsNewOpen, autoOpensThisLoad } = useWhatsNew();
  // The open tip's index in the mount-time tips, mirrored in a ref for the timer and handlers.
  const [index, setIndex] = useState<number | null>(null);
  const indexRef = useRef<number | null>(null);
  const show = useCallback((i: number | null) => {
    indexRef.current = i;
    setIndex(i);
  }, []);

  // Live values for the one-shot timer, and the mount-time values for the one-shot decision.
  const liveRef = useRef({ isTourActive, showWelcome, whatsNewOpen });
  liveRef.current = { isTourActive, showWelcome, whatsNewOpen };
  const mountRef = useRef({ hasCompletedTour, autoOpensThisLoad, tips, delayMs });
  // Set while this tab's tip is open and it holds the tip lock.
  const releaseLockRef = useRef<(() => void) | null>(null);

  useEffect(() => {
    const m = mountRef.current;
    if (!m.hasCompletedTour || m.autoOpensThisLoad || dueTip(m.tips, Date.now()) === null) return;
    let mounted = true;

    // Re-checks everything at fire time, then records before showing. True if a tip opened.
    const openIfStillDue = (): boolean => {
      const live = liveRef.current;
      if (!mounted || live.isTourActive || live.showWelcome || live.whatsNewOpen) return false;
      // The user opened the tips from the sidebar first: leave them where they are.
      if (indexRef.current !== null) return false;
      const now = Date.now();
      const due = dueTip(m.tips, now);
      if (due === null) return false;
      try {
        recordTipShown(localStorage, due.id, now);
      } catch {
        return false; // non-fatal: no tip this load
      }
      show(m.tips.indexOf(due));
      return true;
    };

    const timer = setTimeout(() => {
      // Without Web Locks (older browsers, jsdom) the storage re-check runs alone.
      const locks: LockManager | undefined = navigator.locks;
      if (!locks) {
        openIfStillDue();
        return;
      }
      let granted = false;
      try {
        locks
          .request(TIP_LOCK, { ifAvailable: true }, (lock) => {
            granted = true;
            // No lock: another tab has a tip open, so this one shows none.
            if (lock === null || !openIfStillDue()) return;
            // Hold the lock until the tip closes or this tab unmounts.
            return new Promise<void>((resolve) => {
              releaseLockRef.current = resolve;
            });
          })
          .catch(() => {
            if (!granted) openIfStillDue();
          });
      } catch {
        openIfStillDue();
      }
    }, m.delayMs);

    return () => {
      mounted = false;
      clearTimeout(timer);
      releaseHeldLock(releaseLockRef);
    };
    // show is stable, so this still runs once per mount.
  }, [show]);

  // The clock starts once the welcome guide or tour is done, for users with no tip record.
  useEffect(() => {
    if (!hasCompletedTour) return;
    try {
      startClockIfNeeded(localStorage, Date.now());
    } catch {
      /* non-fatal: the clock starts on a later load */
    }
  }, [hasCompletedTour]);

  // Opens tip i, recorded as seen. Outside the list it does nothing.
  const goTo = useCallback(
    (i: number) => {
      const all = mountRef.current.tips;
      if (i < 0 || i >= all.length) return;
      try {
        recordTipSeen(localStorage, all[i].id, Date.now());
      } catch {
        /* non-fatal: the user asked for this tip, so it shows unrecorded */
      }
      show(i);
    },
    [show],
  );

  const next = useCallback(() => {
    if (indexRef.current !== null) goTo(indexRef.current + 1);
  }, [goTo]);
  const previous = useCallback(() => {
    if (indexRef.current !== null) goTo(indexRef.current - 1);
  }, [goTo]);

  // The sidebar's Tips button: the first tip, never over the tour, welcome guide or What's new.
  useEffect(() => {
    const onBrowse = () => {
      const live = liveRef.current;
      if (live.isTourActive || live.showWelcome || live.whatsNewOpen) return;
      goTo(0);
    };
    window.addEventListener(BROWSE_TIPS_EVENT, onBrowse);
    return () => window.removeEventListener(BROWSE_TIPS_EVENT, onBrowse);
  }, [goTo]);

  const close = useCallback(() => {
    releaseHeldLock(releaseLockRef);
    show(null);
  }, [show]);

  const all = mountRef.current.tips;
  const tip = index !== null ? all[index] : null;
  return { tip, position: (index ?? 0) + 1, count: all.length, close, next, previous };
}
