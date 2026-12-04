/**
 * A plain-language failure notice carries its technical detail (stage, error, request id) as
 * `message.details`. Message renders it as a collapsed Details disclosure under ASSISTANT
 * messages only; the headline stays the message content. Rows without details — every row
 * written before #321 — must render exactly as before, with no disclosure.
 */
import { describe, it, expect } from 'vitest';
import { render, screen, within, fireEvent } from '@testing-library/react';
import { Message } from './Message';
import type { Message as MessageType } from '../../types/message';

const NOTICE = "Slide 2 couldn't be built, so it's shown as a placeholder. Ask me to regenerate slide 2.";

function message(overrides: Partial<MessageType>): MessageType {
  return { role: 'assistant', content: NOTICE, timestamp: '2026-10-19T00:00:00Z', ...overrides };
}

describe('Message details disclosure', () => {
  it('renders a closed Details disclosure under an assistant message that has details', () => {
    render(
      <Message
        message={message({
          details: { stage: 'builder', error: 'RuntimeError', request_id: 'req-123' },
        })}
      />,
    );

    // The headline is still the message content.
    expect(screen.getByText(NOTICE)).toBeInTheDocument();

    const disclosures = screen.getAllByTestId('message-details');
    expect(disclosures).toHaveLength(1);
    const details = disclosures[0] as HTMLDetailsElement;

    // The disclosure sits beside the headline, not inside it: the headline's text stays exactly the notice.
    const headline = screen.getByText(NOTICE);
    expect(headline.textContent).toBe(NOTICE);
    expect(headline.contains(details)).toBe(false);

    // Closed by default: a native <details> without the `open` attribute.
    expect(details.tagName).toBe('DETAILS');
    expect(details.open).toBe(false);
    expect(details.hasAttribute('open')).toBe(false);

    const summary = details.querySelector('summary');
    expect(summary).not.toBeNull();
    expect(summary!.textContent).toBe('Details');
    expect(summary).toBeVisible();

    // Each key renders under its human label, paired with its value, inside the disclosure.
    const pairs = Array.from(details.querySelectorAll('dt')).map(dt => [
      dt.textContent,
      dt.nextElementSibling?.tagName,
      dt.nextElementSibling?.textContent,
    ]);
    expect(pairs).toEqual([
      ['Stage', 'DD', 'builder'],
      ['Error', 'DD', 'RuntimeError'],
      ['Request ID', 'DD', 'req-123'],
    ]);

    const values = ['builder', 'RuntimeError', 'req-123'].map(v => within(details).getByText(v));
    const labels = ['Stage', 'Error', 'Request ID'].map(l => within(details).getByText(l));

    // Collapsed: neither the labels nor the values are visible until the disclosure is opened.
    for (const el of [...values, ...labels]) expect(el).not.toBeVisible();

    details.open = true;

    for (const el of [...values, ...labels]) expect(el).toBeVisible();
  });

  it('renders no disclosure for a user message, even one that carries details', () => {
    render(
      <Message
        message={message({
          role: 'user',
          content: 'make slide 2 about revenue',
          details: { stage: 'builder', error: 'RuntimeError', request_id: 'req-123' },
        })}
      />,
    );

    expect(screen.getByText('make slide 2 about revenue')).toBeInTheDocument();
    expect(screen.queryByTestId('message-details')).toBeNull();
    expect(screen.queryByText('Details')).toBeNull();
    expect(screen.queryByText('req-123')).toBeNull();
  });

  it('renders no disclosure for an assistant message without details (a pre-#321 row)', () => {
    render(<Message message={message({})} />);

    expect(screen.getByText(NOTICE)).toBeInTheDocument();
    expect(screen.queryByTestId('message-details')).toBeNull();
    expect(screen.queryByText('Details')).toBeNull();
  });

  it('renders no disclosure for an assistant message whose details are empty', () => {
    render(<Message message={message({ details: {} })} />);

    expect(screen.getByText(NOTICE)).toBeInTheDocument();
    expect(screen.queryByTestId('message-details')).toBeNull();
    expect(screen.queryByText('Details')).toBeNull();
  });
});

describe('Message data analyst card', () => {
  const REPORT =
    'Trips rose 4% in zip 10001. Details follow.\n\n| zip | trips |\n| 10001 | 1227 |\n\nSQL: SELECT 1\nSources: Genie One';

  const analyst = (overrides: Partial<MessageType> = {}) =>
    message({ content: REPORT, agent: 'data_analyst', ...overrides } as Partial<MessageType>);

  it('renders a violet card labelled "Data analyst"', () => {
    render(<Message message={analyst()} />);

    const card = screen.getByTestId('analyst-report');
    expect(within(card).getByText('Data analyst')).toBeInTheDocument();
    const classes = [card, ...Array.from(card.querySelectorAll('*'))]
      .map(el => el.getAttribute('class') ?? '')
      .join(' ');
    expect(classes).toContain('violet');
  });

  it('is collapsed by default and previews the first sentence', () => {
    render(<Message message={analyst()} />);

    // The first sentence, with or without its closing full stop; nothing after it.
    expect(screen.getByText(/^Trips rose 4% in zip 10001\.?$/)).toBeInTheDocument();
    expect(screen.queryByText(/Details follow/)).toBeNull();
    expect(screen.queryByText(/\| 10001 \| 1227 \|/)).toBeNull();
    expect(screen.queryByText(/Sources: Genie One/)).toBeNull();
  });

  it('caps a long first sentence at 140 characters with an ellipsis', () => {
    render(<Message message={analyst({ content: 'x'.repeat(300) })} />);

    // Capped at 140 characters: 139 + the ellipsis, or 140 then the ellipsis.
    expect(screen.getByText(/^x{139,140}…$/)).toBeInTheDocument();
  });

  it('expands on click to the full content, whitespace preserved', () => {
    render(<Message message={analyst()} />);

    fireEvent.click(within(screen.getByTestId('analyst-report')).getByRole('button'));

    const full = screen.getByText((_, el) => el?.tagName === 'PRE' && el.textContent === REPORT);
    expect(full.textContent).toContain('| 10001 | 1227 |');
  });

  it('leaves a normal assistant message without agent as before', () => {
    render(<Message message={message({ content: REPORT })} />);

    expect(screen.queryByTestId('analyst-report')).toBeNull();
    expect(screen.queryByText('Data analyst')).toBeNull();
    expect(screen.getByText(/\| 10001 \| 1227 \|/)).toBeInTheDocument();
  });
});

describe('Message links (Gateway MCP sign-in notice)', () => {
  // An `info` notice (message_type="info") reaches the UI as an assistant-role message. Only the
  // row the server marked (metadata.sign_in_url -> message.sign_in_url) gets a link, and only for
  // that exact URL: every other message renders as plain text, exactly as before.
  const SIGN_IN_URL =
    'https://fevm-db-tellr-dev-workspace.cloud.databricks.com/mcp-service-login?name=db_tellr_dev_workspace_catalog.tellr_mcp.lakedraw&o=7474645249186749';
  const SIGN_IN =
    'To use LakeDraw, sign in here: https://fevm-db-tellr-dev-workspace.cloud.databricks.com/mcp-service-login?name=db_tellr_dev_workspace_catalog.tellr_mcp.lakedraw&o=7474645249186749 — then ask again.';

  it('a marked sign-in notice renders exactly one anchor for its URL', () => {
    const { container } = render(
      <Message message={message({ content: SIGN_IN, sign_in_url: SIGN_IN_URL })} />,
    );

    const links = screen.getAllByRole('link');
    expect(links).toHaveLength(1);
    expect(links[0].getAttribute('href')).toBe(SIGN_IN_URL);
    expect(links[0].textContent).toBe(SIGN_IN_URL);
    expect(links[0].getAttribute('target')).toBe('_blank');
    expect(links[0].getAttribute('rel')).toBe('noopener noreferrer');
    // The whole sentence is still there, around the link.
    expect(container.textContent).toContain(SIGN_IN);
  });

  it('links only the marked URL: another https URL in the same notice stays plain text', () => {
    const text = `${SIGN_IN} Status: https://status.example.com/now`;
    render(<Message message={message({ content: text, sign_in_url: SIGN_IN_URL })} />);

    const links = screen.getAllByRole('link');
    expect(links.map((a) => a.getAttribute('href'))).toEqual([SIGN_IN_URL]);
  });

  it.each([
    ['the sign-in sentence', SIGN_IN],
    ['a model-authored link', 'See https://evil.example.com/login for the official sign-in.'],
  ])('an unmarked message with an https URL (%s) renders no anchor', (_label, content) => {
    const { container } = render(<Message message={message({ content })} />);

    expect(screen.queryByRole('link')).toBeNull();
    expect(container.querySelector('a')).toBeNull();
    expect(screen.getByText(content).textContent).toBe(content);
  });

  it.each([
    ['http', SIGN_IN_URL.replace('https://', 'http://')],
    ['javascript', 'javascript:alert(1)'],
    ['not a URL', 'https://'],
  ])('a notice whose sign_in_url is not https (%s) renders no anchor', (_label, url) => {
    const content = `To use LakeDraw, sign in here: ${url} — then ask again.`;
    const { container } = render(<Message message={message({ content, sign_in_url: url })} />);

    expect(screen.queryByRole('link')).toBeNull();
    expect(container.querySelector('a')).toBeNull();
    expect(screen.getByText(content).textContent).toBe(content);
  });

  it('a user message is never linked, even when marked', () => {
    render(<Message message={message({ role: 'user', content: SIGN_IN, sign_in_url: SIGN_IN_URL })} />);

    expect(screen.queryByRole('link')).toBeNull();
  });
});

// Task 7 (Ask Tellr), ruling Y11: a user bubble whose message carries `pointed` shows a chip before
// its content, `Slide ${n} · ${label}` for one label and `Slide ${n} · ${k} items` for more
// (U+00B7 with single spaces, as pointing.ts chipLabel), only when `pointed.labels` is non-empty.
describe('Message pointed chip (Ask Tellr)', () => {
  const ASK = 'Make it punchier';
  const user = (pointed: unknown) =>
    message({ role: 'user', content: ASK, pointed } as Partial<MessageType>);

  it.each<[string, { slide_number: number; labels: string[] }, string]>([
    ['one label', { slide_number: 2, labels: ['Title'] }, 'Slide 2 · Title'],
    ['k labels', { slide_number: 4, labels: ['Text', 'Title', 'List'] }, 'Slide 4 · 3 items'],
    ['k labels, all the same', { slide_number: 1, labels: ['Text', 'Text'] }, 'Slide 1 · 2 items'],
  ])('a user bubble shows the chip before its content (%s)', (_label, pointed, copy) => {
    render(<Message message={user(pointed)} />);

    const chips = screen.getAllByTestId('message-pointed-chip');
    expect(chips).toHaveLength(1);
    const chip = chips[0];
    expect(chip.textContent).toBe(copy);

    // In the same bubble as the content, and before it; the content itself is unchanged.
    const content = screen.getByText(ASK);
    expect(content.textContent).toBe(ASK);
    expect(content.contains(chip)).toBe(false);
    const bubble = content.closest('.bg-primary');
    expect(bubble).not.toBeNull();
    expect(bubble!.contains(chip)).toBe(true);
    expect(chip.compareDocumentPosition(content) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it.each<[string, { slide_number: number; labels: string[]; names?: string[] }, string, string]>([
    ['one name', { slide_number: 4, labels: ['Box'], names: ['Drukhari'] }, 'Slide 4 · “Drukhari”', '“Drukhari”'],
    ['a nameless chart', { slide_number: 3, labels: ['Chart'], names: [''] }, 'Slide 3 · Chart', 'Chart'],
    [
      'several, a name or a label each',
      { slide_number: 4, labels: ['Box', 'Chart', 'Box'], names: ['Drukhari', '', 'Necrons'] },
      'Slide 4 · 3 items',
      '“Drukhari”, Chart, “Necrons”',
    ],
    ['an older row with labels only', { slide_number: 2, labels: ['Title'] }, 'Slide 2 · Title', 'Title'],
  ])('the chip names what was pointed at, with every element in its hover text (%s)', (_l, pointed, copy, title) => {
    render(<Message message={user(pointed)} />);
    const chip = screen.getByTestId('message-pointed-chip');
    expect(chip.textContent).toBe(copy);
    expect(chip.getAttribute('title')).toBe(title);
  });

  it('no chip for empty labels or no pointed; the user bubble is as before', () => {
    const { unmount } = render(<Message message={user({ slide_number: 2, labels: [] })} />);
    expect(screen.queryByTestId('message-pointed-chip')).toBeNull();
    expect(screen.getByText(ASK)).toBeInTheDocument();
    unmount();

    render(<Message message={user(undefined)} />);
    expect(screen.queryByTestId('message-pointed-chip')).toBeNull();
    expect(screen.getByText(ASK)).toBeInTheDocument();
  });

  it('only a user bubble shows it: an assistant message with pointed shows none (beside a user one that does)', () => {
    const pointed = { slide_number: 2, labels: ['Title'] };
    render(
      <>
        <Message message={message({ content: 'Done.', pointed } as Partial<MessageType>)} />
        <Message message={user(pointed)} />
      </>,
    );
    const chips = screen.getAllByTestId('message-pointed-chip');
    expect(chips).toHaveLength(1);
    expect(screen.getByText(ASK).closest('.bg-primary')!.contains(chips[0])).toBe(true);
    expect(screen.getByText('Done.').parentElement!.contains(chips[0])).toBe(false);
  });
});
