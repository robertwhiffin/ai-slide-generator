import React, { useEffect, useRef, useState } from 'react';
import { Button } from '@/ui/button';

interface AskTellrProps {
  /** px, relative to the stage root. */
  top: number;
  left: number;
  /** True shows the input (with the chip and Send) in place of the button. */
  open: boolean;
  /** The chip copy ("Slide 4 · “Drukhari”"). */
  chip: string;
  /** The chip's hover text: every pointed element by its name or label. */
  chipTitle?: string;
  placeholder: string;
  onOpen: () => void;
  /** The input lost focus to somewhere outside this control: drop the draft. */
  onClose: () => void;
  /** Escape in the input: drop the draft and hand focus back to the stage. */
  onEscape: () => void;
  /** A non-blank message, already trimmed by the caller. */
  onSend: (message: string) => void;
}

/**
 * The "✦ Ask Tellr" button over the pointed elements, and the one-line input it opens (spec §7).
 * Presentational: the stage owns the pointed set and the bridge messages. It renders at app scale
 * as a child of the stage root, like the format bar. The draft lives only while the input is open.
 */
export const AskTellr: React.FC<AskTellrProps> = ({
  top,
  left,
  open,
  chip,
  chipTitle,
  placeholder,
  onOpen,
  onClose,
  onEscape,
  onSend,
}) => {
  const [draft, setDraft] = useState('');
  const inputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (open) inputRef.current?.focus();
    else setDraft('');
  }, [open]);

  const send = () => {
    const message = draft.trim();
    if (message !== '') onSend(message);
  };

  return (
    <div
      data-testid="ask-tellr"
      className="absolute z-20"
      style={{ top, left }}
      onBlur={(e) => {
        // Only the input losing focus to somewhere outside this control is a click away. Its own
        // Send button is not.
        if (open && e.target === inputRef.current && !e.currentTarget.contains(e.relatedTarget as Node | null)) {
          onClose();
        }
      }}
    >
      {open ? (
        <div className="flex items-center gap-2 rounded-md border bg-background p-1 shadow-md">
          <span
            data-testid="ask-tellr-chip"
            title={chipTitle || chip}
            className="max-w-[16rem] truncate rounded bg-muted px-2 py-1 text-xs text-muted-foreground"
          >
            {chip}
          </span>
          <input
            ref={inputRef}
            data-testid="ask-tellr-input"
            aria-label="Ask Tellr"
            type="text"
            value={draft}
            placeholder={placeholder}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Escape') {
                e.preventDefault();
                e.stopPropagation();
                onEscape();
              } else if (e.key === 'Enter' && !e.nativeEvent.isComposing && e.keyCode !== 229) {
                e.preventDefault();
                send();
              }
            }}
            className="h-7 w-72 rounded border bg-background px-2 text-sm outline-none focus:ring-1 focus:ring-ring"
          />
          <Button
            type="button"
            size="sm"
            data-testid="ask-tellr-send"
            // Keep focus in the input: a press that blurred it would count as clicking away.
            onMouseDown={(e) => e.preventDefault()}
            onClick={send}
          >
            Send
          </Button>
        </div>
      ) : (
        <Button
          type="button"
          variant="outline"
          size="sm"
          data-testid="ask-tellr-button"
          className="bg-background shadow-md"
          onClick={onOpen}
        >
          ✦ Ask Tellr
        </Button>
      )}
    </div>
  );
};
