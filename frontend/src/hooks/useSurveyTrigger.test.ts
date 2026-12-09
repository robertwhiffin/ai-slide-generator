import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { renderHook, act } from '@testing-library/react';
import { useSurveyTrigger } from './useSurveyTrigger';

const NOW = Date.UTC(2026, 11, 4, 12, 0, 0);
const DAY = 24 * 60 * 60 * 1000;
const SURVEY_KEY = 'tellr_survey_last_shown';
const TIP_KEY = 'tellr-tip-last-shown';

/** Complete a generation, then let `ms` pass. */
function completeAndWait(
  result: { current: ReturnType<typeof useSurveyTrigger> },
  ms: number,
) {
  act(() => {
    result.current.onGenerationComplete();
  });
  act(() => {
    vi.advanceTimersByTime(ms);
  });
}

describe('useSurveyTrigger', () => {
  beforeEach(() => {
    localStorage.clear();
    vi.useFakeTimers();
    vi.setSystemTime(NOW);
  });

  afterEach(() => {
    vi.useRealTimers();
    localStorage.clear();
  });

  it('shows the survey 30 s after a generation and records the time (no keys set)', () => {
    const { result } = renderHook(() => useSurveyTrigger());
    completeAndWait(result, 30000);
    expect(result.current.showSurvey).toBe(true);
    expect(localStorage.getItem(SURVEY_KEY)).toBe(String(NOW + 30000));
  });

  it('does not show before 30 s have passed', () => {
    const { result } = renderHook(() => useSurveyTrigger());
    completeAndWait(result, 29999);
    expect(result.current.showSurvey).toBe(false);
    expect(localStorage.getItem(SURVEY_KEY)).toBeNull();
  });

  it('never shows within 7 days of the last survey', () => {
    localStorage.setItem(SURVEY_KEY, String(NOW - 6 * DAY));
    const { result } = renderHook(() => useSurveyTrigger());
    completeAndWait(result, 5 * 60 * 1000);
    expect(result.current.showSurvey).toBe(false);
    expect(localStorage.getItem(SURVEY_KEY)).toBe(String(NOW - 6 * DAY));
  });

  it('shows exactly 7 days after the last survey', () => {
    localStorage.setItem(SURVEY_KEY, String(NOW - 7 * DAY));
    const { result } = renderHook(() => useSurveyTrigger());
    completeAndWait(result, 30000);
    expect(result.current.showSurvey).toBe(true);
  });

  it('waits when a tip was shown less than 3 days ago', () => {
    localStorage.setItem(TIP_KEY, String(NOW - 3 * DAY + 1));
    const { result } = renderHook(() => useSurveyTrigger());
    completeAndWait(result, 5 * 60 * 1000);
    expect(result.current.showSurvey).toBe(false);
    expect(localStorage.getItem(SURVEY_KEY)).toBeNull();
  });

  it('waits when a tip was shown just now', () => {
    localStorage.setItem(TIP_KEY, String(NOW));
    const { result } = renderHook(() => useSurveyTrigger());
    completeAndWait(result, 5 * 60 * 1000);
    expect(result.current.showSurvey).toBe(false);
    expect(localStorage.getItem(SURVEY_KEY)).toBeNull();
  });

  it('shows once a tip is exactly 3 days old', () => {
    localStorage.setItem(TIP_KEY, String(NOW - 3 * DAY));
    const { result } = renderHook(() => useSurveyTrigger());
    completeAndWait(result, 30000);
    expect(result.current.showSurvey).toBe(true);
    expect(localStorage.getItem(SURVEY_KEY)).toBe(String(NOW + 30000));
  });

  it('treats a garbage tip timestamp as missing', () => {
    localStorage.setItem(TIP_KEY, 'abc');
    const { result } = renderHook(() => useSurveyTrigger());
    completeAndWait(result, 30000);
    expect(result.current.showSurvey).toBe(true);
  });

  it('treats a future tip timestamp as missing', () => {
    localStorage.setItem(TIP_KEY, String(NOW + DAY));
    const { result } = renderHook(() => useSurveyTrigger());
    completeAndWait(result, 30000);
    expect(result.current.showSurvey).toBe(true);
  });

  it('treats a negative tip timestamp as missing', () => {
    localStorage.setItem(TIP_KEY, '-5');
    const { result } = renderHook(() => useSurveyTrigger());
    completeAndWait(result, 30000);
    expect(result.current.showSurvey).toBe(true);
  });

  it('applies both rules: a recent tip blocks even with no survey on record', () => {
    localStorage.setItem(TIP_KEY, String(NOW - 1 * DAY));
    const { result } = renderHook(() => useSurveyTrigger());
    completeAndWait(result, 60000);
    expect(result.current.showSurvey).toBe(false);
    expect(localStorage.getItem(SURVEY_KEY)).toBeNull();
  });

  it('shows when the last survey is 8 days old and the tip is 4 days old', () => {
    localStorage.setItem(SURVEY_KEY, String(NOW - 8 * DAY));
    localStorage.setItem(TIP_KEY, String(NOW - 4 * DAY));
    const { result } = renderHook(() => useSurveyTrigger());
    completeAndWait(result, 30000);
    expect(result.current.showSurvey).toBe(true);
  });

  it('cancels the pending survey when a generation starts', () => {
    const { result } = renderHook(() => useSurveyTrigger());
    act(() => {
      result.current.onGenerationComplete();
    });
    act(() => {
      vi.advanceTimersByTime(10000);
    });
    act(() => {
      result.current.onGenerationStart();
    });
    act(() => {
      vi.advanceTimersByTime(5 * 60 * 1000);
    });
    expect(result.current.showSurvey).toBe(false);
    expect(localStorage.getItem(SURVEY_KEY)).toBeNull();
  });

  it('restarts the 30 s wait when a second generation completes', () => {
    const { result } = renderHook(() => useSurveyTrigger());
    act(() => {
      result.current.onGenerationComplete();
    });
    act(() => {
      vi.advanceTimersByTime(20000);
    });
    act(() => {
      result.current.onGenerationComplete();
    });
    act(() => {
      vi.advanceTimersByTime(20000);
    });
    expect(result.current.showSurvey).toBe(false);
    act(() => {
      vi.advanceTimersByTime(10000);
    });
    expect(result.current.showSurvey).toBe(true);
    expect(localStorage.getItem(SURVEY_KEY)).toBe(String(NOW + 50000));
  });

  it('hides the survey when it is closed', () => {
    const { result } = renderHook(() => useSurveyTrigger());
    completeAndWait(result, 30000);
    expect(result.current.showSurvey).toBe(true);
    act(() => {
      result.current.closeSurvey();
    });
    expect(result.current.showSurvey).toBe(false);
  });
});
