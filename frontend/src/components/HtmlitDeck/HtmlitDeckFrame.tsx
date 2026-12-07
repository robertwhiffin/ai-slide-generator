import React from 'react';
import { htmlitFileUrl, type HtmlitDeckInfo } from '../../services/api';
import { HTMLIT_FRAME_NAME, HTMLIT_FRAME_SANDBOX } from './presentBridge';

/**
 * An html-it deck, shown whole in one frame.
 *
 * html-it's own engine runs inside: builds step on Right, T flips the theme, and Present starts
 * html-it's presenter window. Tellr writes none of that HTML. The page is served from
 * `/api/sessions/{id}/htmlit/deck.html` with a CSP `sandbox`, and this frame adds the same sandbox
 * (no `allow-same-origin`), so the deck runs in an opaque origin and cannot reach Tellr.
 */
interface HtmlitDeckFrameProps {
  sessionId: string;
  info: HtmlitDeckInfo;
}

export const HtmlitDeckFrame = React.forwardRef<HTMLIFrameElement, HtmlitDeckFrameProps>(
  ({ sessionId, info }, ref) => (
    <div className="flex h-full min-h-0 flex-col" data-testid="htmlit-deck">
      <div className="flex items-center gap-3 border-b px-3 py-1.5 text-xs text-muted-foreground">
        <span className="font-medium text-foreground">{info.title || 'html-it deck'}</span>
        <span>Version {info.version}</span>
        {info.kit_version && <span>html-it {info.kit_version}</span>}
        <a
          className="ml-auto underline"
          href={htmlitFileUrl(sessionId, 'runbook.html')}
          target="_blank"
          rel="noopener"
        >
          Talk track
        </a>
      </div>
      <iframe
        // A new version reloads the frame; the server sends Cache-Control: no-store.
        key={info.version}
        ref={ref}
        name={HTMLIT_FRAME_NAME}
        data-testid="htmlit-deck-frame"
        title={info.title || 'html-it deck'}
        src={`${htmlitFileUrl(sessionId, 'deck.html')}?v=${info.version}`}
        sandbox={HTMLIT_FRAME_SANDBOX}
        allow="fullscreen; clipboard-write"
        className="min-h-0 w-full flex-1 border-0 bg-white"
      />
    </div>
  ),
);
HtmlitDeckFrame.displayName = 'HtmlitDeckFrame';
