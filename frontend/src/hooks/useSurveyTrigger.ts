/**
 * Hook to trigger the satisfaction survey popup.
 *
 * Logic:
 * - After a successful generation, checks localStorage for cooldown (7 days)
 * - The survey also waits until 3 days after the last "Did you know?" tip
 * - If eligible, starts a 30-second timer
 * - If another generation starts during the timer, resets it
 * - After 30s idle, triggers the survey
 * - Writes timestamp to localStorage immediately (dismiss or complete both count)
 */
import { useState, useEffect, useRef, useCallback } from 'react';
import {
  SURVEY_LAST_SHOWN_KEY,
  TIP_LAST_SHOWN_KEY,
  readTimestamp,
  surveyBlockedByTip,
} from '../tips/tipModel';

const COOLDOWN_MS = 7 * 24 * 60 * 60 * 1000; // 7 days
const DELAY_MS = 30 * 1000; // 30 seconds

export const useSurveyTrigger = () => {
  const [showSurvey, setShowSurvey] = useState(false);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const clearTimer = useCallback(() => {
    if (timerRef.current) {
      clearTimeout(timerRef.current);
      timerRef.current = null;
    }
  }, []);

  const isEligible = useCallback((): boolean => {
    const now = Date.now();
    const lastShown = localStorage.getItem(SURVEY_LAST_SHOWN_KEY);
    const surveyClear = !lastShown || now - parseInt(lastShown, 10) >= COOLDOWN_MS;
    const tipClear = !surveyBlockedByTip(
      readTimestamp(localStorage.getItem(TIP_LAST_SHOWN_KEY), now),
      now,
    );
    return surveyClear && tipClear;
  }, []);

  const markShown = useCallback(() => {
    localStorage.setItem(SURVEY_LAST_SHOWN_KEY, Date.now().toString());
  }, []);

  const onGenerationComplete = useCallback(() => {
    if (!isEligible()) return;
    clearTimer();
    timerRef.current = setTimeout(() => {
      markShown();
      setShowSurvey(true);
    }, DELAY_MS);
  }, [isEligible, clearTimer, markShown]);

  const onGenerationStart = useCallback(() => {
    clearTimer();
  }, [clearTimer]);

  const closeSurvey = useCallback(() => {
    setShowSurvey(false);
  }, []);

  useEffect(() => {
    return () => clearTimer();
  }, [clearTimer]);

  return { showSurvey, closeSurvey, onGenerationComplete, onGenerationStart };
};
