/**
 * Task 11 review: the Look select keeps the person's choice while a look save is in flight.
 *
 * Contract (task-11-constraints.md "Frame", "Its value"): the select's value starts at `info.look`'s id and "follows
 * `info.look`'s id whenever that changes and no look save is in flight". So a block re-read that brings another look
 * while the person's own save is still running (a chat turn, a collaborator) must not move the select off the choice
 * being saved. Once no save is in flight, it follows `info.look` again.
 *
 * Harness: as HtmlitDeckFrame.look.test.tsx (frame rendered bare, `api.saveHtmlitLook` and
 * `configApi.listDesignSystems` mocked).
 *
 * SABOTAGE (for the reviewer): drop the in-flight guard in the sync effect (`if (!lookSavingRef.current)`), or stop
 * updating `lookSavingRef` -> RED.
 */
import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const saveHtmlitLook = vi.fn();
const listDesignSystems = vi.fn();

vi.mock('../../services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/api')>();
  return {
    ...actual,
    api: { ...actual.api, saveHtmlitLook: (...args: unknown[]) => saveHtmlitLook(...args) },
  };
});

vi.mock('../../api/config', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../api/config')>();
  return { ...actual, configApi: { listDesignSystems: (...args: unknown[]) => listDesignSystems(...args) } };
});

import { HtmlitDeckFrame } from './HtmlitDeckFrame';

type Look = { design_system_id: number; name: string } | null;
const info = (look: Look, version: number) => ({
  version, title: 'Churn story', mode: 'demo', updated_at: '2026-12-07T10:00:00Z', kit_version: '0.5.3', look,
});
const ds = (id: number, name: string) => ({ id, name, is_active: true, deck_kind: null });

function element(frameInfo: ReturnType<typeof info>, onBlockChanged = vi.fn()) {
  const Frame = HtmlitDeckFrame as unknown as React.ComponentType<Record<string, unknown>>;
  return <Frame sessionId="s1" info={frameInfo} onPresent={vi.fn()} onBlockChanged={onBlockChanged} />;
}

async function flush() {
  await act(async () => {
    for (let i = 0; i < 6; i += 1) await Promise.resolve();
  });
}

function look(): HTMLSelectElement {
  const bar = screen.getByRole('toolbar', { name: 'Deck toolbar' });
  return within(bar).getByRole('combobox', { name: 'Look' }) as HTMLSelectElement;
}

beforeEach(() => {
  saveHtmlitLook.mockReset();
  listDesignSystems.mockReset();
  listDesignSystems.mockResolvedValue({ design_systems: [ds(3, 'Acme'), ds(7, 'Zenith')], total: 2 });
});

afterEach(() => {
  vi.restoreAllMocks();
  document.body.innerHTML = '';
});

describe('a look save in flight', () => {
  it("keeps the person's choice when info.look changes during the save, and follows info.look again after", async () => {
    let resolve!: (answer: { design_system_id: number | null; version: number }) => void;
    saveHtmlitLook.mockReturnValue(new Promise((res) => { resolve = res; }));
    const onBlockChanged = vi.fn();
    const { rerender } = render(element(info(null, 3), onBlockChanged));
    await flush();

    await act(async () => {
      fireEvent.change(look(), { target: { value: '3' } });
    });
    expect(look().disabled).toBe(true);
    expect(look().value).toBe('3');

    // Another change lands while the save runs: the block now names Zenith.
    rerender(element(info({ design_system_id: 7, name: 'Zenith' }, 4), onBlockChanged));
    await flush();
    expect(look().value).toBe('3');

    await act(async () => {
      resolve({ design_system_id: 3, version: 5 });
    });
    await flush();
    expect(look().disabled).toBe(false);

    // No save in flight: the select follows info.look again.
    rerender(element(info({ design_system_id: 3, name: 'Acme' }, 5), onBlockChanged));
    await flush();
    expect(look().value).toBe('3');
    rerender(element(info(null, 6), onBlockChanged));
    await flush();
    expect(look().value).toBe('');
  });
});
