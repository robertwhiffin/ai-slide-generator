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
  recordTipShown,
  startClockIfNeeded,
  type Tip,
} from '@/tips/tipModel';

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
 */
export function useDidYouKnow({ tips = TIPS, delayMs = 800 }: Options = {}): {
  tip: Tip | null;
  close: () => void;
} {
  const { hasCompletedTour, isTourActive, showWelcome } = useTour();
  const { isOpen: whatsNewOpen, autoOpensThisLoad } = useWhatsNew();
  const [tip, setTip] = useState<Tip | null>(null);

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
      const now = Date.now();
      const next = dueTip(m.tips, now);
      if (next === null) return false;
      try {
        recordTipShown(localStorage, next.id, now);
      } catch {
        return false; // non-fatal: no tip this load
      }
      setTip(next);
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
  }, []);

  // The clock starts once the welcome guide or tour is done, for users with no tip record.
  useEffect(() => {
    if (!hasCompletedTour) return;
    try {
      startClockIfNeeded(localStorage, Date.now());
    } catch {
      /* non-fatal: the clock starts on a later load */
    }
  }, [hasCompletedTour]);

  const close = useCallback(() => {
    releaseHeldLock(releaseLockRef);
    setTip(null);
  }, []);

  return { tip, close };
}
