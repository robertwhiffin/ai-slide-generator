/**
 * The sidebar's Tips button and the "Did you know?" popup are siblings with no shared parent
 * below the app's providers, so the button sends this window event and useDidYouKnow, mounted
 * only on editor pages, opens the popup on the first tip.
 */
export const BROWSE_TIPS_EVENT = 'tellr:browse-tips';

/** Opens the "Did you know?" popup on the first tip, so the user can page through all of them. */
export function browseTips(): void {
  window.dispatchEvent(new Event(BROWSE_TIPS_EVENT));
}
