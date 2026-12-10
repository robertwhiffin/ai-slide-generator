/**
 * One wheel rule for every deck: a gesture pages one slide or topic. The slide stage and the html-it deck frame share
 * it, so a trackpad gesture that crosses the frame edge still moves one step.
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
