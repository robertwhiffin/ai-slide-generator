import React from 'react';
import { Bold, Italic, ListPlus, Underline, type LucideIcon } from 'lucide-react';
import { Button } from '@/ui/button';
import type { FormatCommand } from '../../services/editBridgeProtocol';

type Mark = 'bold' | 'italic' | 'underline';

interface FormatBarProps {
  /** px, relative to the stage root. */
  top: number;
  left: number;
  marks: Record<Mark, boolean>;
  showAddBullet: boolean;
  onCommand: (command: FormatCommand) => void;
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
 */
const keepFrameFocus = (e: React.MouseEvent) => e.preventDefault();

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
