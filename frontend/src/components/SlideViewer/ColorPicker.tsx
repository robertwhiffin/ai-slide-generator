import React, { useEffect, useRef, useState } from 'react';
import { Input } from '@/ui/input';
import { hexToHsva, hsvaToHex, normaliseColor, type Hsva } from '../../services/textStyle';

interface ColorPickerProps {
  /** The colour at the selection (canonical hex), or null when it is not known. */
  value: string | null;
  swatches: readonly string[];
  /** A canonical hex colour (#rrggbb or #rrggbbaa). */
  onPick: (hex: string) => void;
  /** False until the frame holds the box: the hex and opacity fields cannot take focus yet. */
  fieldsEnabled?: boolean;
}

const FALLBACK: Hsva = { h: 0, s: 0, v: 0, a: 1 };

const clamp01 = (n: number) => Math.min(1, Math.max(0, n));

/** "FF3621": the hex field shows the colour without # or alpha (opacity has its own field). */
const hexField = (c: Hsva) => hsvaToHex({ ...c, a: 1 }).slice(1).toUpperCase();

/**
 * A pointer-dragged area: reports the pointer's position inside the element as fractions
 * (0..1) while it moves, and once more when it is released. Cancelling pointerdown keeps focus
 * (and the selection) in the slide frame.
 */
function useDrag(onMove: (fx: number, fy: number) => void, onEnd: () => void) {
  const dragging = useRef(false);
  const at = (e: React.PointerEvent<HTMLElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    onMove(
      clamp01(r.width ? (e.clientX - r.left) / r.width : 0),
      clamp01(r.height ? (e.clientY - r.top) / r.height : 0),
    );
  };
  return {
    onPointerDown: (e: React.PointerEvent<HTMLElement>) => {
      if (e.button !== 0) return;
      e.preventDefault();
      dragging.current = true;
      e.currentTarget.setPointerCapture?.(e.pointerId);
      at(e);
    },
    onPointerMove: (e: React.PointerEvent<HTMLElement>) => {
      if (dragging.current) at(e);
    },
    onPointerUp: (e: React.PointerEvent<HTMLElement>) => {
      if (!dragging.current) return;
      dragging.current = false;
      at(e);
      onEnd();
    },
  };
}

/**
 * The text colour picker (Genie Slides' shape): a saturation / brightness square, a hue slider,
 * an opacity slider, hex and opacity fields, and the deck's swatches. A drag applies the colour
 * when it ends; a field applies on Enter; a swatch applies at once.
 */
export const ColorPicker: React.FC<ColorPickerProps> = ({ value, swatches, onPick, fieldsEnabled = true }) => {
  const [hsva, setHsva] = useState<Hsva>(() => (value && hexToHsva(value)) || FALLBACK);
  const [hex, setHex] = useState(() => hexField(hsva));
  const [alpha, setAlpha] = useState(() => String(Math.round(hsva.a * 100)));
  const [hexBad, setHexBad] = useState(false);
  const [alphaBad, setAlphaBad] = useState(false);
  // The colour the last drag left, read when it ends (state from the last move may not be in
  // this render yet).
  const live = useRef(hsva);

  const show = (c: Hsva) => {
    live.current = c;
    setHsva(c);
    setHex(hexField(c));
    setAlpha(String(Math.round(c.a * 100)));
    setHexBad(false);
    setAlphaBad(false);
  };

  // The selection's colour changes after each apply (and when the selection moves): follow it.
  useEffect(() => {
    const c = value ? hexToHsva(value) : null;
    if (c) show(c);
  }, [value]);

  const pick = (c: Hsva) => {
    show(c);
    onPick(hsvaToHex(c));
  };

  const sv = useDrag(
    (fx, fy) => show({ ...live.current, s: fx, v: 1 - fy }),
    () => pick(live.current),
  );
  const hue = useDrag(
    (fx) => show({ ...live.current, h: Math.min(fx * 360, 359.999) }),
    () => pick(live.current),
  );
  const opacity = useDrag(
    (fx) => show({ ...live.current, a: fx }),
    () => pick(live.current),
  );

  const applyHex = () => {
    const typed = hex.trim().replace(/^#/, '');
    const c = /^[0-9a-f]{3}([0-9a-f]{3})?$/i.test(typed) ? hexToHsva(`#${typed}`) : null;
    if (!c) {
      setHexBad(true);
      return;
    }
    pick({ ...c, a: live.current.a });
  };

  const applyAlpha = () => {
    const n = Number(alpha);
    if (alpha.trim() === '' || !Number.isFinite(n) || n < 0 || n > 100) {
      setAlphaBad(true);
      return;
    }
    pick({ ...live.current, a: n / 100 });
  };

  const onEnter = (apply: () => void) => (e: React.KeyboardEvent) => {
    if (e.key !== 'Enter') return;
    e.preventDefault();
    apply();
  };

  const opaque = hsvaToHex({ ...hsva, a: 1 });

  return (
    <div className="flex w-56 flex-col gap-2">
      <div
        data-testid="color-sv"
        role="slider"
        aria-label="Saturation and brightness"
        aria-valuetext={`${Math.round(hsva.s * 100)}% saturation, ${Math.round(hsva.v * 100)}% brightness`}
        className="relative h-32 w-full cursor-crosshair touch-none rounded"
        style={{
          backgroundColor: `hsl(${hsva.h}, 100%, 50%)`,
          backgroundImage: 'linear-gradient(to top, #000, transparent), linear-gradient(to right, #fff, transparent)',
        }}
        {...sv}
      >
        <span
          className="pointer-events-none absolute size-3 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-white shadow"
          style={{ left: `${hsva.s * 100}%`, top: `${(1 - hsva.v) * 100}%` }}
        />
      </div>
      <div
        data-testid="color-hue"
        role="slider"
        aria-label="Hue"
        aria-valuemin={0}
        aria-valuemax={360}
        aria-valuenow={Math.round(hsva.h)}
        className="relative h-3 w-full cursor-pointer touch-none rounded-full"
        style={{ background: 'linear-gradient(to right, #f00, #ff0, #0f0, #0ff, #00f, #f0f, #f00)' }}
        {...hue}
      >
        <span
          className="pointer-events-none absolute top-1/2 size-3.5 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-white shadow"
          style={{ left: `${(hsva.h / 360) * 100}%`, backgroundColor: `hsl(${hsva.h}, 100%, 50%)` }}
        />
      </div>
      <div
        data-testid="color-alpha"
        role="slider"
        aria-label="Opacity"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={Math.round(hsva.a * 100)}
        className="relative h-3 w-full cursor-pointer touch-none rounded-full"
        style={{
          backgroundImage: `linear-gradient(to right, transparent, ${opaque}), repeating-conic-gradient(#ddd 0 25%, #fff 0 50%)`,
          backgroundSize: '100% 100%, 8px 8px',
        }}
        {...opacity}
      >
        <span
          className="pointer-events-none absolute top-1/2 size-3.5 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-white bg-white shadow"
          style={{ left: `${hsva.a * 100}%` }}
        />
      </div>
      <div className="flex items-center gap-1.5">
        <span
          aria-hidden
          className="size-6 shrink-0 rounded border"
          style={{ backgroundColor: hsvaToHex(hsva) }}
        />
        <label className="flex flex-1 items-center gap-1 text-xs text-muted-foreground">
          Hex
          <Input
            data-testid="color-hex-input"
            aria-label="Hex colour"
            aria-invalid={hexBad}
            disabled={!fieldsEnabled}
            value={hex}
            maxLength={7}
            spellCheck={false}
            onChange={(e) => {
              setHex(e.target.value);
              setHexBad(false);
            }}
            onKeyDown={onEnter(applyHex)}
            className={`h-7 px-1.5 font-mono text-xs ${hexBad ? 'border-destructive' : ''}`}
          />
        </label>
        <label className="flex w-16 items-center gap-0.5 text-xs text-muted-foreground">
          <Input
            data-testid="color-alpha-input"
            aria-label="Opacity percent"
            aria-invalid={alphaBad}
            disabled={!fieldsEnabled}
            type="number"
            min={0}
            max={100}
            value={alpha}
            onChange={(e) => {
              setAlpha(e.target.value);
              setAlphaBad(false);
            }}
            onKeyDown={onEnter(applyAlpha)}
            className={`h-7 px-1 text-xs ${alphaBad ? 'border-destructive' : ''}`}
          />
          %
        </label>
      </div>
      {swatches.length > 0 && (
        <div className="flex flex-wrap gap-1.5" role="group" aria-label="Deck colours">
          {swatches.map((s) => (
            <button
              key={s}
              type="button"
              data-testid={`color-swatch-${s.slice(1)}`}
              aria-label={`Colour ${s}`}
              title={s}
              className={`size-6 rounded border ${normaliseColor(s) === hsvaToHex(hsva) ? 'ring-2 ring-ring ring-offset-1' : ''}`}
              style={{ backgroundColor: s }}
              onClick={() => {
                const c = hexToHsva(s);
                if (c) pick(c);
              }}
            />
          ))}
        </div>
      )}
    </div>
  );
};
