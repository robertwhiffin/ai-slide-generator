/**
 * The html-it deck's PowerPoint export: useDeckExport.handleExportHtmlitPPTX -> api.exportPptxHuashu(sessionId,
 * 'htmlit') -> POST /api/export/pptx/editable/huashu/htmlit.
 *
 * Contract: the export asks the html-it route only (never the Tellr deck routes, and never the records fallback),
 * downloads the file named for the deck, and on a 503 (the pipeline is not installed here) shows the message as an
 * alert instead of falling back.
 *
 * The REAL hook and the REAL api client run; fetch is a stub that records every request.
 *
 * SABOTAGE (for the reviewer):
 *   - post to from-html instead of htmlit                 -> "asks the html-it route only" RED.
 *   - fall back to the records route on a 503             -> "no fallback" RED.
 *   - name the download after the Tellr deck, not the title -> "named for the deck" RED.
 */
import { act, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ToastProvider } from '../contexts/ToastContext';
import { useDeckExport } from './useDeckExport';

vi.mock('../services/domWalker', () => ({ extractSlideRecordsForExport: vi.fn(async () => []) }));

const HTMLIT_ROUTE = '/api/export/pptx/editable/huashu/htmlit';
const TELLR_ROUTES = ['/api/export/pptx/editable/huashu/from-html', '/api/export/pptx/editable/from-html', '/api/export/pptx/editable'];

type Call = { method: string; path: string; body: unknown };

function server(status: number) {
  const calls: Call[] = [];
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const path = new URL(String(input), 'http://x').pathname;
      calls.push({
        method: (init?.method ?? 'GET').toUpperCase(),
        path,
        body: init?.body ? JSON.parse(String(init.body)) : null,
      });
      if (status !== 200) {
        return new Response(JSON.stringify({ detail: 'huashu pipeline not available' }), {
          status,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      return new Response(new Blob(['pptx']), {
        status: 200,
        headers: { 'X-Huashu-Total-Slides': '3', 'X-Huashu-Succeeded': '3' },
      });
    }),
  );
  return calls;
}

describe('the html-it PowerPoint export', () => {
  let anchors: HTMLAnchorElement[];

  beforeEach(() => {
    anchors = [];
    vi.stubGlobal('URL', Object.assign(URL, { createObjectURL: vi.fn(() => 'blob:deck'), revokeObjectURL: vi.fn() }));
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
      anchors.push(this);
    });
    vi.spyOn(window, 'alert').mockImplementation(() => {});
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it('asks the html-it route only, with the session, and downloads the file named for the deck', async () => {
    const calls = server(200);
    const { result } = renderHook(
      () => useDeckExport({ slideDeck: null, sessionId: 'sess-h' }),
      { wrapper: ToastProvider },
    );
    await act(async () => { await result.current.handleExportHtmlitPPTX('Churn story'); });

    expect(calls).toHaveLength(1);
    expect(calls[0]).toEqual({ method: 'POST', path: HTMLIT_ROUTE, body: { session_id: 'sess-h' } });
    expect(calls.some((c) => TELLR_ROUTES.includes(c.path))).toBe(false);
    expect(anchors).toHaveLength(1);
    expect(anchors[0].download).toMatch(/^Churn story_\d{4}-\d{2}-\d{2}\.pptx$/);
  });

  it('a 503 shows the message and does not fall back to the records route', async () => {
    const calls = server(503);
    const { result } = renderHook(
      () => useDeckExport({ slideDeck: null, sessionId: 'sess-h' }),
      { wrapper: ToastProvider },
    );
    await act(async () => { await result.current.handleExportHtmlitPPTX('Churn story'); });

    expect(calls.map((c) => c.path)).toEqual([HTMLIT_ROUTE]);
    expect(window.alert).toHaveBeenCalledWith('huashu pipeline not available');
    expect(anchors).toHaveLength(0);
  });
});
