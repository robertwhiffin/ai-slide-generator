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

/**
 * Decides once, at mount, whether a weekly "Did you know?" tip opens this load. The decision uses
 * mount-time values; when the timer fires the live tour / What's new state is read, so a tip never
 * stacks on another dialog.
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

  // Must run before the clock effect below, so a fresh clock is not read as "due" data at mount.
  useEffect(() => {
    const m = mountRef.current;
    if (!m.hasCompletedTour || m.autoOpensThisLoad) return;
    const now = Date.now();
    if (!isTipDue(readTipTiming(localStorage, now), now)) return;
    const next = nextTip(m.tips, parseHistory(localStorage.getItem(TIP_HISTORY_KEY)));
    if (next === null) return;
    const timer = setTimeout(() => {
      const live = liveRef.current;
      if (live.isTourActive || live.showWelcome || live.whatsNewOpen) return;
      recordTipShown(localStorage, next.id, Date.now());
      setTip(next);
    }, m.delayMs);
    return () => clearTimeout(timer);
  }, []);

  // The clock starts once the welcome guide or tour is done, for users with no tip record.
  useEffect(() => {
    if (hasCompletedTour) startClockIfNeeded(localStorage, Date.now());
  }, [hasCompletedTour]);

  const close = useCallback(() => setTip(null), []);

  return { tip, close };
}
