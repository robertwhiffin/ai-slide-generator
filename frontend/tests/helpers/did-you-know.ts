/**
 * Bundled "Did you know?" tips for E2E, read from `src/tips/tips.json` on disk.
 *
 * Node-side only: it does not import `src/tips/tips.ts`, which uses
 * `import.meta.glob` (a Vite feature that does not exist under Node).  It reads
 * the JSON directly and validates it with `parseTips`.
 */
import { readFileSync } from 'node:fs';
import { parseTips, type Tip } from '../../src/tips/tipModel';

const TIPS_JSON = new URL('../../src/tips/tips.json', import.meta.url);

/** Every bundled tip, in file order. */
export function bundledTips(): Tip[] {
  return parseTips(JSON.parse(readFileSync(TIPS_JSON, 'utf-8')));
}
