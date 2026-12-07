import React, { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { ChevronDown } from 'lucide-react';
import { Button } from '@/ui/button';
import { Input } from '@/ui/input';
import { FONT_SIZE_PRESETS, normaliseFontSize } from '../../services/textStyle';
import type { TextStyleProperty } from '../../services/editBridgeProtocol';
import { ColorPicker } from './ColorPicker';

/** How a menu tells the stage about the box being edited (see editBridgeProtocol.ts). */
export interface HoldCallbacks {
  /** Changes to close the menu (Escape in the slide frame while it holds the box). */
  dismissKey?: number;
  /** Before the menu opens: its fields may take focus from the slide frame. */
  onHold: () => void;
  /** After it closes, for any reason (including the bar going away). */
  onRelease: () => void;
  /** A press outside the bar and its menus: close the box being edited (before onRelease). */
  onExit: () => void;
}

const BAR_SELECTOR = '[data-testid="format-bar"]';
const GAP = 6;
const MARGIN = 8;

interface HeldMenuProps extends HoldCallbacks {
  open: boolean;
  setOpen: (open: boolean) => void;
  testId: string;
  label: string;
  trigger: (props: { onClick: () => void; 'aria-expanded': boolean; 'aria-haspopup': 'dialog' }) => React.ReactNode;
  children: React.ReactNode;
  /** Changes to close the menu (Escape in the slide frame while it holds the box). */
  dismissKey?: number;
}

const NAV_KEYS = new Set(['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight', 'PageUp', 'PageDown', 'Home', 'End']);

/** How long a press may take to become a click before the swallow below gives up. */
const SWALLOW_CLICK_MS = 1500;

/** Stops the next click anywhere on the page from reaching its target (capture phase). */
function swallowNextClick(): void {
  const stop = (e: Event) => {
    e.stopPropagation();
    e.preventDefault();
    done();
  };
  const timer = window.setTimeout(() => done(), SWALLOW_CLICK_MS);
  function done() {
    window.clearTimeout(timer);
    window.removeEventListener('click', stop, true);
  }
  window.addEventListener('click', stop, true);
}

/**
 * A menu under a format-bar button that holds the box being edited while it is open.
 *
 * It renders in a portal, fixed below its trigger (above it when there is no room), so the
 * stage's overflow never clips it. Focus never moves on open or close: the slide frame keeps
 * it until the user clicks one of the menu's fields. A press outside the menu closes it; a
 * press outside the format bar too closes the box (onExit, before onRelease). Escape closes
 * the menu and leaves the box open. Navigation keys pressed in the menu stay in the menu: the
 * viewer must never page a slide away from a box a menu holds.
 */
const HeldMenu: React.FC<HeldMenuProps> = ({
  open,
  setOpen,
  testId,
  label,
  trigger,
  children,
  onHold,
  onRelease,
  onExit,
  dismissKey = 0,
}) => {
  const cb = useRef({ onHold, onRelease, onExit });
  cb.current = { onHold, onRelease, onExit };
  const held = useRef(false);
  const anchorRef = useRef<HTMLSpanElement | null>(null);
  const panelRef = useRef<HTMLDivElement | null>(null);
  const [pos, setPos] = useState<{ top: number; left: number } | null>(null);

  const lastDismiss = useRef(dismissKey);
  useEffect(() => {
    if (dismissKey === lastDismiss.current) return;
    lastDismiss.current = dismissKey;
    setOpen(false);
  }, [dismissKey, setOpen]);

  const toggle = () => {
    if (!open && !held.current) {
      held.current = true;
      cb.current.onHold();
    }
    setOpen(!open);
  };

  // Release once the menu has closed, and when the bar unmounts with it open.
  useEffect(() => {
    if (open || !held.current) return;
    held.current = false;
    cb.current.onRelease();
  }, [open]);
  useEffect(
    () => () => {
      if (held.current) cb.current.onRelease();
    },
    [],
  );

  // Place the panel against its trigger, after it has a size.
  useLayoutEffect(() => {
    if (!open) {
      setPos(null);
      return;
    }
    const place = () => {
      const a = anchorRef.current?.getBoundingClientRect();
      const p = panelRef.current?.getBoundingClientRect();
      if (!a) return;
      const h = p?.height ?? 0;
      const w = p?.width ?? 0;
      const below = a.bottom + GAP;
      const top = below + h + MARGIN > window.innerHeight && a.top - GAP - h >= MARGIN ? a.top - GAP - h : below;
      const left = Math.max(MARGIN, Math.min(a.left, window.innerWidth - w - MARGIN));
      setPos((old) => (old && old.top === top && old.left === left ? old : { top, left }));
    };
    place();
    window.addEventListener('resize', place);
    return () => window.removeEventListener('resize', place);
  }, [open]);

  // Outside presses and Escape, only while open.
  useEffect(() => {
    if (!open) return;
    const onPointerDown = (e: Event) => {
      const target = e.target as Node | null;
      if (!target || panelRef.current?.contains(target) || anchorRef.current?.contains(target)) return;
      if (!(target as Element).closest?.(BAR_SELECTOR)) {
        cb.current.onExit();
        // This press only closes the menu and the box. Its click must not act: Next, a
        // thumbnail or a toolbar action would replace the slide's frame before the box has
        // committed (a held box ignores the blur that would otherwise make it commit).
        swallowNextClick();
      }
      setOpen(false);
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return;
      e.preventDefault();
      setOpen(false);
    };
    document.addEventListener('pointerdown', onPointerDown, true);
    document.addEventListener('keydown', onKeyDown, true);
    return () => {
      document.removeEventListener('pointerdown', onPointerDown, true);
      document.removeEventListener('keydown', onKeyDown, true);
    };
  }, [open, setOpen]);

  return (
    <span ref={anchorRef} className="inline-flex">
      {trigger({ onClick: toggle, 'aria-expanded': open, 'aria-haspopup': 'dialog' })}
      {open &&
        createPortal(
          <div
            ref={panelRef}
            role="dialog"
            aria-label={label}
            data-testid={testId}
            className="fixed z-50 rounded-md border bg-popover p-2 text-popover-foreground shadow-md"
            style={{ top: pos?.top ?? 0, left: pos?.left ?? 0, visibility: pos ? 'visible' : 'hidden' }}
            onKeyDown={(e) => {
              if (NAV_KEYS.has(e.key)) e.stopPropagation();
            }}
          >
            {children}
          </div>,
          document.body,
        )}
    </span>
  );
};

interface FontSizeMenuProps extends HoldCallbacks {
  /** px at the selection, or null when unknown. */
  fontSize: number | null;
  /** False until the frame holds the box (see FormatBar's holdReady). */
  fieldsEnabled?: boolean;
  onStyle: (property: TextStyleProperty, value: string | null) => void;
}

export const FontSizeMenu: React.FC<FontSizeMenuProps> = ({ fontSize, onStyle, fieldsEnabled = true, ...hold }) => {
  const [open, setOpen] = useState(false);
  const shown = fontSize ? String(Math.round(fontSize)) : '';
  const [typed, setTyped] = useState(shown);
  const [bad, setBad] = useState(false);

  useEffect(() => {
    if (!open) return;
    setTyped(shown);
    setBad(false);
    // Only when the menu opens: a selection update must not overwrite what is being typed.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const choose = (value: string | null) => {
    onStyle('font-size', value);
    setOpen(false);
  };

  return (
    <HeldMenu
      {...hold}
      open={open}
      setOpen={setOpen}
      testId="format-size-menu"
      label="Font size"
      trigger={(t) => (
        <Button
          type="button"
          variant="ghost"
          aria-label="Font size"
          data-testid="format-size"
          className="h-7 gap-0.5 px-1.5 text-xs tabular-nums"
          {...t}
        >
          {shown || '–'}
          <ChevronDown className="size-3" />
        </Button>
      )}
    >
      <div className="flex w-28 flex-col gap-1">
        <Input
          data-testid="format-size-input"
          aria-label="Font size in px"
          aria-invalid={bad}
          disabled={!fieldsEnabled}
          type="number"
          min={6}
          max={200}
          value={typed}
          onChange={(e) => {
            setTyped(e.target.value);
            setBad(false);
          }}
          onKeyDown={(e) => {
            if (e.key !== 'Enter') return;
            e.preventDefault();
            const value = normaliseFontSize(`${typed.trim()}px`);
            if (value) choose(value);
            else setBad(true);
          }}
          className={`h-7 px-1.5 text-xs ${bad ? 'border-destructive' : ''}`}
        />
        <div
          className="max-h-56 overflow-y-auto"
          role="listbox"
          aria-label="Sizes"
          onKeyDown={(e) => {
            // Up and Down move between sizes once one has focus (Tab from the field).
            if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return;
            const options = Array.from(e.currentTarget.querySelectorAll<HTMLButtonElement>('[role="option"]'));
            const at = options.indexOf(document.activeElement as HTMLButtonElement);
            if (at < 0) return;
            e.preventDefault();
            options[Math.max(0, Math.min(options.length - 1, at + (e.key === 'ArrowDown' ? 1 : -1)))].focus();
          }}
        >
          {FONT_SIZE_PRESETS.map((n) => (
            <button
              key={n}
              type="button"
              role="option"
              aria-selected={Math.round(fontSize ?? 0) === n}
              data-testid={`format-size-option-${n}`}
              className="w-full rounded px-2 py-0.5 text-left text-xs tabular-nums hover:bg-accent aria-selected:font-semibold"
              onClick={() => choose(`${n}px`)}
            >
              {n}
            </button>
          ))}
        </div>
        <button
          type="button"
          data-testid="format-size-default"
          className="w-full rounded border-t px-2 pt-1 text-left text-xs text-muted-foreground hover:bg-accent"
          onClick={() => choose(null)}
        >
          Default
        </button>
      </div>
    </HeldMenu>
  );
};

interface ColorMenuProps extends HoldCallbacks {
  /** Canonical hex at the selection, or null when unknown. */
  color: string | null;
  /** False until the frame holds the box (see FormatBar's holdReady). */
  fieldsEnabled?: boolean;
  swatches: readonly string[];
  onStyle: (property: TextStyleProperty, value: string | null) => void;
}

export const ColorMenu: React.FC<ColorMenuProps> = ({ color, swatches, onStyle, fieldsEnabled = true, ...hold }) => {
  const [open, setOpen] = useState(false);
  return (
    <HeldMenu
      {...hold}
      open={open}
      setOpen={setOpen}
      testId="format-color-menu"
      label="Text colour"
      trigger={(t) => (
        <Button
          type="button"
          variant="ghost"
          size="icon"
          aria-label="Text colour"
          data-testid="format-color"
          data-color={color ?? ''}
          className="size-7 flex-col gap-0"
          {...t}
        >
          <span className="text-sm font-semibold leading-none">A</span>
          <span
            aria-hidden
            className="mt-0.5 h-1 w-4 rounded-sm border border-black/10"
            style={{ backgroundColor: color ?? 'transparent' }}
          />
        </Button>
      )}
    >
      <ColorPicker
        value={color}
        swatches={swatches}
        fieldsEnabled={fieldsEnabled}
        onPick={(hex) => onStyle('color', hex)}
      />
      <button
        type="button"
        data-testid="format-color-default"
        className="mt-2 w-full rounded border-t px-2 pt-1 text-left text-xs text-muted-foreground hover:bg-accent"
        onClick={() => {
          onStyle('color', null);
          setOpen(false);
        }}
      >
        Default
      </button>
    </HeldMenu>
  );
};
