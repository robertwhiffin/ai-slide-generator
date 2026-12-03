import { describe, expect, it } from 'vitest';
import {
  FONT_SIZE_MAX,
  FONT_SIZE_MIN,
  FONT_SIZE_PRESETS,
  deckSwatches,
  hexToHsva,
  hsvaToHex,
  normaliseColor,
  normaliseFontSize,
  parseColor,
} from './textStyle';

describe('parseColor / normaliseColor', () => {
  it('reads hex in every length and writes lower-case #rrggbb, or #rrggbbaa below full opacity', () => {
    expect(normaliseColor('#F36')).toBe('#ff3366');
    expect(normaliseColor('#f368')).toBe('#ff336688');
    expect(normaliseColor('#FF3621')).toBe('#ff3621');
    expect(normaliseColor('#ff362180')).toBe('#ff362180');
    expect(normaliseColor('#ff3621ff')).toBe('#ff3621');
  });

  it('reads rgb() and rgba() the way Chrome serialises an inline colour', () => {
    expect(normaliseColor('rgb(255, 54, 33)')).toBe('#ff3621');
    expect(normaliseColor('rgba(255, 54, 33, 0.5)')).toBe('#ff362180');
    expect(normaliseColor('rgba(255, 54, 33, 1)')).toBe('#ff3621');
    expect(normaliseColor('rgb(255 54 33)')).toBe('#ff3621');
    expect(normaliseColor('rgb(255 54 33 / 50%)')).toBe('#ff362180');
    expect(normaliseColor('  RGB( 0 , 0 , 0 )  ')).toBe('#000000');
  });

  it('refuses anything that is not a literal colour', () => {
    for (const bad of [
      '',
      'red',
      'transparent',
      'currentColor',
      'var(--accent)',
      '#12',
      '#12345',
      '#ggg',
      'rgb(256, 0, 0)',
      'rgb(-1, 0, 0)',
      'rgba(0, 0, 0, 2)',
      'rgb(0, 0)',
      'url(https://x.test/a.png)',
      'expression(alert(1))',
      'rgb(0,0,0);background:red',
    ]) {
      expect(normaliseColor(bad), bad).toBeNull();
      expect(parseColor(bad), bad).toBeNull();
    }
  });

  it('parseColor returns channels and alpha', () => {
    expect(parseColor('#ff362180')).toEqual({ r: 255, g: 54, b: 33, a: 128 / 255 });
    expect(parseColor('rgb(1, 2, 3)')).toEqual({ r: 1, g: 2, b: 3, a: 1 });
  });
});

describe('normaliseFontSize', () => {
  it('keeps px sizes in range, written with at most one decimal', () => {
    expect(normaliseFontSize('28px')).toBe('28px');
    expect(normaliseFontSize(' 28PX ')).toBe('28px');
    expect(normaliseFontSize('13.25px')).toBe('13.3px');
    expect(normaliseFontSize(`${FONT_SIZE_MIN}px`)).toBe(`${FONT_SIZE_MIN}px`);
    expect(normaliseFontSize(`${FONT_SIZE_MAX}px`)).toBe(`${FONT_SIZE_MAX}px`);
  });

  it('refuses other units, out-of-range sizes and anything else', () => {
    for (const bad of [
      '',
      '28',
      '11pt',
      '2em',
      '150%',
      'large',
      `${FONT_SIZE_MIN - 1}px`,
      `${FONT_SIZE_MAX + 1}px`,
      '-12px',
      'calc(10px + 2px)',
      '12px;color:red',
    ]) {
      expect(normaliseFontSize(bad), bad).toBeNull();
    }
  });

  it('the presets are ascending, in range and include the common slide sizes', () => {
    expect([...FONT_SIZE_PRESETS].sort((a, b) => a - b)).toEqual([...FONT_SIZE_PRESETS]);
    for (const n of FONT_SIZE_PRESETS) {
      expect(n).toBeGreaterThanOrEqual(FONT_SIZE_MIN);
      expect(n).toBeLessThanOrEqual(FONT_SIZE_MAX);
    }
    for (const n of [12, 16, 24, 32, 48]) expect(FONT_SIZE_PRESETS).toContain(n);
  });
});

describe('hex <-> hsva', () => {
  it('round-trips colours through hsva', () => {
    for (const hex of ['#ff3621', '#000000', '#ffffff', '#1b3139', '#00a972', '#ff362180']) {
      expect(hsvaToHex(hexToHsva(hex)!)).toBe(hex);
    }
  });

  it('pure hues land where a hue slider expects them', () => {
    expect(hexToHsva('#ff0000')).toEqual({ h: 0, s: 1, v: 1, a: 1 });
    expect(hexToHsva('#00ff00')!.h).toBeCloseTo(120);
    expect(hexToHsva('#0000ff')!.h).toBeCloseTo(240);
    expect(hsvaToHex({ h: 120, s: 1, v: 1, a: 1 })).toBe('#00ff00');
    expect(hsvaToHex({ h: 0, s: 0, v: 0.5, a: 0.5 })).toBe('#80808080');
  });

  it('hexToHsva refuses what normaliseColor refuses', () => {
    expect(hexToHsva('red')).toBeNull();
  });
});

describe('deckSwatches', () => {
  const CSS = `
    :root { --accent: #FF3621; --ink: #1B3139; --mint: rgb(0, 169, 114); }
    .slide { color: var(--ink); background: #ffffff; }
    .kpi { color: #ff3621; border-color: #FF3621; }
    .muted { color: rgba(27, 49, 57, 0.6); }
    .clear { background: rgba(0, 0, 0, 0); }
  `;

  it("lists the deck's own colours, most used first, normalised and de-duplicated", () => {
    const swatches = deckSwatches(CSS, '');
    expect(swatches[0]).toBe('#ff3621'); // 3 uses
    expect(swatches).toContain('#1b3139');
    expect(swatches).toContain('#00a972');
    expect(swatches).toContain('#1b313999');
    expect(new Set(swatches).size).toBe(swatches.length);
  });

  it('counts colours in the slide html too, and never offers a fully transparent one', () => {
    const swatches = deckSwatches(CSS, '<p style="color:#123456">a</p><p style="color:#123456">b</p>');
    expect(swatches).toContain('#123456');
    expect(swatches).not.toContain('#00000000');
  });

  it('does not read HTML character references as colours', () => {
    const swatches = deckSwatches('.a{color:#ff3621}', '<p>It&#8217;s &#169; 2026 &#x2014; done</p>');
    expect(swatches).toEqual(['#ff3621', '#000000', '#ffffff']);
  });

  it('always offers black and white, and stops at max', () => {
    const swatches = deckSwatches('', '');
    expect(swatches).toEqual(['#000000', '#ffffff']);
    const many = Array.from({ length: 30 }, (_, i) => `.c${i}{color:#${(i + 16).toString(16).padStart(2, '0')}0000}`).join('');
    expect(deckSwatches(many, '', 10)).toHaveLength(10);
    expect(deckSwatches(many, '', 10)).toContain('#000000');
    expect(deckSwatches(many, '', 10)).toContain('#ffffff');
  });
});
