import { parseTips, type Tip } from './tipModel';
import raw from './tips.json';

const IMAGES = import.meta.glob<string>('./images/*.png', {
  eager: true,
  query: '?url',
  import: 'default',
});

/** Every bundled tip, validated at import, in file order (the order they were added). */
export const TIPS: Tip[] = parseTips(raw);

/** URL of `images/<id>.png` when the tip has a screenshot and the file exists, else null. */
export function tipImageUrl(tip: Tip): string | null {
  if (!tip.screenshot) return null;
  return IMAGES[`./images/${tip.id}.png`] ?? null;
}
