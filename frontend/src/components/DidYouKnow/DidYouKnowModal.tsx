import { useEffect, useRef } from 'react';
import { ChevronLeft, ChevronRight, Lightbulb, X } from 'lucide-react';
import type { Tip } from '@/tips/tipModel';

interface DidYouKnowModalProps {
  tip: Tip;
  imageUrl: string | null;
  /** Where this tip sits among all of them, counting from 1. */
  position: number;
  count: number;
  onPrevious: () => void;
  onNext: () => void;
  onClose: () => void;
}

const PAGE_BUTTON =
  'flex items-center gap-1 px-2 py-1.5 text-sm font-medium text-gray-600 rounded-lg hover:bg-gray-100 ' +
  'disabled:text-gray-300 disabled:hover:bg-transparent transition-colors';

export function DidYouKnowModal({
  tip,
  imageUrl,
  position,
  count,
  onPrevious,
  onNext,
  onClose,
}: DidYouKnowModalProps) {
  const gotItRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    gotItRef.current?.focus();
  }, []);

  useEffect(() => {
    const handleKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        // Mark it handled so useEscapeToStop does not also stop a running generation.
        e.preventDefault();
        onClose();
      }
    };
    window.addEventListener('keydown', handleKey);
    return () => window.removeEventListener('keydown', handleKey);
  }, [onClose]);

  return (
    <div
      className="fixed inset-0 z-[10001] flex items-center justify-center bg-black/40 backdrop-blur-sm"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Did you know?"
        className="flex flex-col w-full max-w-md max-h-[calc(100vh-2rem)] mx-4 rounded-2xl bg-white shadow-2xl overflow-hidden"
      >
        {/* Capped to the window: the header and Got it stay on screen, and the body scrolls. */}
        <div className="flex shrink-0 items-center justify-between px-6 py-5 border-b border-gray-100">
          <div className="flex items-center gap-3">
            <div className="flex items-center justify-center w-10 h-10 rounded-xl bg-amber-500 text-white">
              <Lightbulb className="w-5 h-5" />
            </div>
            <h2 className="text-lg font-bold text-gray-900">Did you know?</h2>
          </div>
          <button
            type="button"
            aria-label="Close"
            onClick={onClose}
            className="p-1.5 text-gray-400 hover:text-gray-600 hover:bg-gray-100 rounded-lg transition-colors"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        <div className="min-h-0 overflow-y-auto px-6 py-5 space-y-4">
          <div>
            <strong className="block text-base font-semibold text-gray-900">{tip.title}</strong>
            <p className="mt-2 text-sm leading-relaxed text-gray-700">{tip.body}</p>
          </div>
          {imageUrl !== null && (
            <img
              src={imageUrl}
              alt={tip.title}
              className="w-full rounded-lg border border-gray-200"
            />
          )}
        </div>

        <div className="flex shrink-0 items-center justify-between gap-3 px-6 py-4 border-t border-gray-100 bg-gray-50/50">
          <div className="flex items-center gap-1">
            <button type="button" onClick={onPrevious} disabled={position <= 1} className={PAGE_BUTTON}>
              <ChevronLeft className="w-4 h-4" aria-hidden="true" />
              Previous
            </button>
            <span aria-live="polite" className="px-1 text-sm text-gray-500 tabular-nums">
              {position} of {count}
            </span>
            <button type="button" onClick={onNext} disabled={position >= count} className={PAGE_BUTTON}>
              Next
              <ChevronRight className="w-4 h-4" aria-hidden="true" />
            </button>
          </div>
          <button
            ref={gotItRef}
            type="button"
            onClick={onClose}
            className="px-5 py-2 text-sm font-medium text-white bg-blue-600 rounded-lg hover:bg-blue-700 transition-colors"
          >
            Got it
          </button>
        </div>
      </div>
    </div>
  );
}
