import React from 'react';
import { Bold, Italic, ListPlus, Underline, type LucideIcon } from 'lucide-react';
import { Button } from '@/ui/button';
import type { FormatCommand, TextStyleProperty } from '../../services/editBridgeProtocol';
import { ColorMenu, FontSizeMenu } from './TextStyleMenus';

type Mark = 'bold' | 'italic' | 'underline';

interface FormatBarProps {
  /** px, relative to the stage root. */
  top: number;
  left: number;
  marks: Record<Mark, boolean>;
  showAddBullet: boolean;
  onCommand: (command: FormatCommand) => void;
  /** The colour (canonical hex) and px size at the selection; null when unknown. */
  textStyle?: { color: string | null; fontSize: number | null };
  /** The deck's colours, offered as swatches. */
  swatches?: readonly string[];
  /** Sets (or, with null, clears) a text style. Without it the bar shows no size or colour. */
  onStyle?: (property: TextStyleProperty, value: string | null) => void;
  onHold?: () => void;
  onRelease?: () => void;
  onExit?: () => void;
  /**
   * The slide frame is holding the box, so the menus' text fields may take focus. Until then
   * they are disabled: focus leaving the frame before the hold lands would close the box.
   */
  holdReady?: boolean;
  /** Changes to close any open menu (Escape in the slide frame while a menu holds the box). */
  dismissKey?: number;
}

const MARK_BUTTONS: ReadonlyArray<{ mark: Mark; label: string; testId: string; Icon: LucideIcon }> = [
  { mark: 'bold', label: 'Bold', testId: 'format-bold', Icon: Bold },
  { mark: 'italic', label: 'Italic', testId: 'format-italic', Icon: Italic },
  { mark: 'underline', label: 'Underline', testId: 'format-underline', Icon: Underline },
];

/**
 * A press on the bar must never take focus. A focused button blurs the slide frame, the edit
 * bridge commits and closes the box on that blur, and the format command then arrives with no
 * box open and is ignored. Cancelling mousedown (on the bar, so every button and the gaps
 * between them) keeps focus and the selection in the frame.
 *
 * The size and colour menus render in a portal but their events still bubble here through
 * React. Their text fields are the one exception: they must take focus to be typed in, and the
 * menu holds the box open while they do (tellr:edit-hold).
 */
const keepFrameFocus = (e: React.MouseEvent) => {
  const target = e.target as Element | null;
  if (target?.closest?.('input, textarea')) return;
  e.preventDefault();
};

const noop = () => {};

/**
 * The floating format bar over the box being edited (spec §6.4). It renders at app scale,
 * as a child of the stage root rather than inside the scaled slide, so it stays readable
 * however small the slide is drawn.
 */
export const FormatBar: React.FC<FormatBarProps> = ({
  top,
  left,
  marks,
  showAddBullet,
  onCommand,
  textStyle,
  swatches = [],
  onStyle,
  onHold = noop,
  onRelease = noop,
  onExit = noop,
  holdReady = true,
  dismissKey = 0,
}) => (
  <div
    data-testid="format-bar"
    role="toolbar"
    aria-label="Text formatting"
    className="absolute z-20 flex items-center gap-0.5 rounded-md border bg-background p-0.5 shadow-md"
    style={{ top, left }}
    onMouseDown={keepFrameFocus}
  >
    {MARK_BUTTONS.map(({ mark, label, testId, Icon }) => (
      <Button
        key={mark}
        type="button"
        variant="ghost"
        size="icon"
        aria-label={label}
        aria-pressed={marks[mark]}
        data-testid={testId}
        className={`size-7 ${marks[mark] ? 'bg-accent text-accent-foreground' : ''}`}
        onClick={() => onCommand(mark)}
      >
        <Icon className="size-4" />
      </Button>
    ))}
    {onStyle && (
      <>
        <span aria-hidden className="mx-0.5 h-5 w-px bg-border" />
        <FontSizeMenu
          fontSize={textStyle?.fontSize ?? null}
          onStyle={onStyle}
          onHold={onHold}
          onRelease={onRelease}
          onExit={onExit}
          fieldsEnabled={holdReady}
          dismissKey={dismissKey}
        />
        <ColorMenu
          color={textStyle?.color ?? null}
          swatches={swatches}
          onStyle={onStyle}
          onHold={onHold}
          onRelease={onRelease}
          onExit={onExit}
          fieldsEnabled={holdReady}
          dismissKey={dismissKey}
        />
      </>
    )}
    {showAddBullet && (
      <Button
        type="button"
        variant="ghost"
        size="icon"
        aria-label="Add bullet"
        data-testid="format-add-bullet"
        className="size-7"
        onClick={() => onCommand('addBullet')}
      >
        <ListPlus className="size-4" />
      </Button>
    )}
  </div>
);
