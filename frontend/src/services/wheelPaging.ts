/**
 * One wheel rule for every deck: a gesture pages one slide or topic. The slide stage and the html-it deck frame share
 * it, so a trackpad gesture that crosses the frame edge still moves one step.
 *
 * One discrete slide change per gesture (spec §4.1). The cooldown is what enforces it: a single trackpad flick fires a
 * burst of events over ~100-300ms. The threshold must NOT be used to filter out small deltas: a mouse wheel reports
 * deltaY of roughly 3-5 per notch, so a threshold of 40 silently ignored every mouse user (measured: notches of 3, 4,
 * 5, 10 and 39 all did nothing). The threshold only needs to reject sub-pixel noise.
 */
export const WHEEL_THRESHOLD = 2;
export const WHEEL_COOLDOWN_MS = 350;

/**
 * A pager for one viewer. It ignores a delta under the threshold, a non-finite delta, and any call within the cooldown
 * of the last page it made, so a burst of trackpad events pages once.
 */
export function createWheelPager(
  onPage: (direction: 1 | -1) => void,
  now: () => number = Date.now,
): (deltaY: number) => void {
  let lastPage = -Infinity;
  return (deltaY: number) => {
    if (!Number.isFinite(deltaY) || Math.abs(deltaY) < WHEEL_THRESHOLD) return;
    const t = now();
    if (t - lastPage < WHEEL_COOLDOWN_MS) return;
    lastPage = t;
    onPage(deltaY > 0 ? 1 : -1);
  };
}
