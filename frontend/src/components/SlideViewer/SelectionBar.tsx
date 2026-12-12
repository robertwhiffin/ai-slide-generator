import React, { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { BringToFront, Copy, PaintBucket, SendToBack, Square, Trash2, type LucideIcon } from 'lucide-react';
import { Button } from '@/ui/button';
import { ColorPicker } from './ColorPicker';

export interface SelectionBarProps {
  /** px in the stage root, app scale. Ignored when `inline`. */
  top?: number;
  left?: number;
  /**
   * Sit in the flow of a toolbar row (the html-it deck bar) instead of floating over the stage: no absolute position,
   * no top or left, no shadow.
   */
  inline?: boolean;
  swatches: readonly string[];
  /** The hand value every selected element carries, else null. */
  fill: string | null;
  border: string | null;
  canDuplicate: boolean;
  /** Canonical hex or 'transparent'. */
  onFill(value: string): void;
  /** Canonical hex, or 'none'. */
  onBorder(value: string | 'none'): void;
  onDuplicate(): void;
  onFront(): void;
  onBack(): void;
  onDelete(): void;
}

const GAP = 6;
const MARGIN = 8;
const CHART_DUPLICATE_TITLE = "Charts can't be duplicated.";

/**
 * B2a: every bar button is a small icon button whose accessible name and tooltip are its copy, so
 * the bar stays compact at app scale and covers little of the slide beside the Ask Tellr control.
 */
const ICON_BUTTON = { type: 'button', variant: 'ghost', size: 'icon', className: 'size-8' } as const;
/** Inline in a toolbar row: smaller buttons, so the row keeps its height while the bar shows. */
const COMPACT_BUTTON = { ...ICON_BUTTON, className: 'size-6' } as const;

const BarIcon: React.FC<{ icon: LucideIcon }> = ({ icon: Icon }) => <Icon aria-hidden="true" className="size-4" />;

interface PickerProps {
  open: boolean;
  setOpen: (open: boolean) => void;
  testId: string;
  label: string;
  icon: LucideIcon;
  buttonTestId: string;
  value: string | null;
  swatches: readonly string[];
  noneLabel: string;
  noneTestId: string;
  onPick: (hex: string) => void;
  onNone: () => void;
  /** Render the panel in place (still fixed below its trigger) instead of portalled to <body>. */
  inPlace?: boolean;
}

/**
 * A bar button that opens a colour popover. B3: portalled and fixed below its trigger (above when
 * there is no room), as the format bar's menus are, but with no hold protocol and no click
 * swallowing: no box is open while the bar shows. B4: keys typed in the panel stay in it, and
 * Escape closes only the picker.
 */
const Picker: React.FC<PickerProps> = ({
  open,
  setOpen,
  testId,
  label,
  icon,
  buttonTestId,
  value,
  swatches,
  noneLabel,
  noneTestId,
  onPick,
  onNone,
  inPlace = false,
}) => {
  const anchorRef = useRef<HTMLSpanElement | null>(null);
  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const panelRef = useRef<HTMLDivElement | null>(null);
  const [pos, setPos] = useState<{ top: number; left: number } | null>(null);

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

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (e: Event) => {
      const target = e.target as Node | null;
      if (!target || panelRef.current?.contains(target) || anchorRef.current?.contains(target)) return;
      setOpen(false);
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return;
      e.preventDefault();
      e.stopPropagation();
      // The panel is about to go. Focus inside it would fall to the page, where the stage root
      // never sees the next key (an armed arrow would page, ⌘Z would undo nothing): hand it back
      // to the trigger, inside the stage root.
      if (panelRef.current?.contains(document.activeElement)) triggerRef.current?.focus();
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
      <Button
        {...(inPlace ? COMPACT_BUTTON : ICON_BUTTON)}
        ref={triggerRef}
        data-testid={buttonTestId}
        aria-label={label}
        title={label}
        aria-haspopup="dialog"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
      >
        <BarIcon icon={icon} />
      </Button>
      {open &&
        (inPlace ? (panel: React.ReactElement) => panel : (panel: React.ReactElement) => createPortal(panel, document.body))(
          <div
            ref={panelRef}
            role="dialog"
            aria-label={label}
            data-testid={testId}
            className="fixed z-50 rounded-md border bg-popover p-2 text-popover-foreground shadow-md"
            style={{ top: pos?.top ?? 0, left: pos?.left ?? 0, visibility: pos ? 'visible' : 'hidden' }}
            // B4: nothing typed here reaches the stage's key handler or the viewer's paging.
            onKeyDown={(e) => e.stopPropagation()}
          >
            <ColorPicker value={value} swatches={swatches} onPick={onPick} fieldsEnabled />
            <Button
              type="button"
              variant="outline"
              size="sm"
              data-testid={noneTestId}
              className="mt-2 w-full"
              onClick={onNone}
            >
              {noneLabel}
            </Button>
          </div>,
        )}
    </span>
  );
};

/** The selection bar: fill, border, duplicate, stacking and delete for the selected elements. */
export const SelectionBar: React.FC<SelectionBarProps> = ({
  top,
  left,
  inline = false,
  swatches,
  fill,
  border,
  canDuplicate,
  onFill,
  onBorder,
  onDuplicate,
  onFront,
  onBack,
  onDelete,
}) => {
  // At most one picker is open at a time.
  const [open, setOpen] = useState<'fill' | 'border' | null>(null);
  const button = inline ? COMPACT_BUTTON : ICON_BUTTON;

  return (
    <div
      data-testid="selection-bar"
      className={
        inline
          ? '-my-1 flex items-center gap-0.5 rounded-md border bg-background'
          : 'absolute z-20 flex items-center gap-0.5 rounded-md border bg-background p-0.5 shadow-md'
      }
      style={inline ? undefined : { top, left }}
    >
      <Picker
        open={open === 'fill'}
        setOpen={(o) => setOpen(o ? 'fill' : null)}
        testId="selection-fill-menu"
        label="Fill"
        icon={PaintBucket}
        buttonTestId="selection-fill"
        value={fill}
        swatches={swatches}
        noneLabel="No fill"
        noneTestId="selection-no-fill"
        onPick={onFill}
        onNone={() => onFill('transparent')}
        inPlace={inline}
      />
      <Picker
        open={open === 'border'}
        setOpen={(o) => setOpen(o ? 'border' : null)}
        testId="selection-border-menu"
        label="Border"
        icon={Square}
        buttonTestId="selection-border"
        value={border}
        swatches={swatches}
        noneLabel="No border"
        noneTestId="selection-no-border"
        onPick={onBorder}
        onNone={() => onBorder('none')}
        inPlace={inline}
      />
      <Button
        {...button}
        // A disabled button takes no pointer by default; this one does, so its title (the why) shows.
        className={`${button.className} disabled:pointer-events-auto disabled:cursor-not-allowed`}
        data-testid="selection-duplicate"
        aria-label="Duplicate"
        title={canDuplicate ? 'Duplicate' : CHART_DUPLICATE_TITLE}
        disabled={!canDuplicate}
        onClick={() => onDuplicate()}
      >
        <BarIcon icon={Copy} />
      </Button>
      <Button
        {...button}
        data-testid="selection-front"
        aria-label="Bring to front"
        title="Bring to front"
        onClick={() => onFront()}
      >
        <BarIcon icon={BringToFront} />
      </Button>
      <Button
        {...button}
        data-testid="selection-back"
        aria-label="Send to back"
        title="Send to back"
        onClick={() => onBack()}
      >
        <BarIcon icon={SendToBack} />
      </Button>
      <Button
        {...button}
        data-testid="selection-delete"
        aria-label="Delete"
        title="Delete"
        onClick={() => onDelete()}
      >
        <BarIcon icon={Trash2} />
      </Button>
    </div>
  );
};
