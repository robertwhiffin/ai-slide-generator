import { useEffect, useRef } from 'react';
import { htmlitTopicUrl } from '../../services/api';

/**
 * The topic ribbon beside an html-it deck: one finished-view thumbnail per topic, in the look of ThumbnailRibbon.
 *
 * No drag reorder and no insert gaps: topic order comes from the story, not from this list. No `onWheel` either:
 * a wheel over the ribbon scrolls the list only and never changes the current topic (slide-viewer.md, Scroll
 * Semantics rule 2). The current thumb scrolls into view when it changes (rule 3).
 *
 * Each thumbnail frames its topic at `version`, or at `topicVersions[id]` once the person's own save has changed that
 * topic, so a typed text, a moved box or a saved line shows in its thumbnail while the deck frame keeps its page.
 */
const PREVIEW_SCALE = 134 / 1280;

interface Topic {
  id: string;
  label: string;
}

interface HtmlitTopicRibbonProps {
  sessionId: string;
  version: number;
  /** A topic's own version after the person's save into it; a topic not listed shows `version`. */
  topicVersions?: Record<string, number>;
  topics: Topic[];
  currentId: string | null;
  onSelect: (id: string) => void;
}

interface ThumbProps {
  sessionId: string;
  version: number;
  topic: Topic;
  index: number;
  isCurrent: boolean;
  onSelect: (id: string) => void;
}

function Thumb({ sessionId, version, topic, index, isCurrent, onSelect }: ThumbProps) {
  const ref = useRef<HTMLButtonElement | null>(null);
  useEffect(() => {
    if (isCurrent) ref.current?.scrollIntoView({ block: 'nearest' });
  }, [isCurrent]);

  return (
    <button
      ref={ref}
      type="button"
      title={topic.label}
      aria-current={isCurrent ? 'true' : undefined}
      onClick={() => onSelect(topic.id)}
      className={[
        'relative flex w-full flex-col gap-1 rounded-md border p-1 text-left transition',
        isCurrent ? 'border-[#3b82f6] bg-[#3b82f6]/10 shadow-sm' : 'border-border hover:bg-muted/50',
        isCurrent ? 'ring-1 ring-[#3b82f6]' : '',
      ].join(' ')}
    >
      <div className="relative w-full overflow-hidden rounded-sm bg-white" style={{ paddingTop: '56.25%' }}>
        <iframe
          title={`Slide ${index + 1} preview`}
          src={`${htmlitTopicUrl(sessionId, topic.id)}?v=${version}`}
          scrolling="no"
          sandbox="allow-scripts"
          loading="lazy"
          tabIndex={-1}
          style={{
            position: 'absolute',
            top: 0,
            left: 0,
            width: '1280px',
            height: '720px',
            border: 0,
            background: '#ffffff',
            transform: `scale(${PREVIEW_SCALE})`,
            transformOrigin: 'top left',
            pointerEvents: 'none',
          }}
        />
      </div>
      <div className="flex items-center gap-1 px-1">
        <span className="truncate text-xs text-muted-foreground">Slide {index + 1}</span>
      </div>
    </button>
  );
}

export function HtmlitTopicRibbon({
  sessionId,
  version,
  topicVersions,
  topics,
  currentId,
  onSelect,
}: HtmlitTopicRibbonProps) {
  if (topics.length === 0) return null;
  return (
    <div
      data-testid="htmlit-topic-ribbon"
      className="flex h-full w-40 shrink-0 flex-col gap-2 overflow-y-auto border-r border-border bg-card p-2"
    >
      {topics.map((topic, i) => (
        <Thumb
          key={topic.id}
          sessionId={sessionId}
          version={topicVersions?.[topic.id] ?? version}
          topic={topic}
          index={i}
          isCurrent={topic.id === currentId}
          onSelect={onSelect}
        />
      ))}
    </div>
  );
}
