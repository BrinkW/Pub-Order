import { afterEach, expect, it, vi } from 'vitest';
import { loadQueue } from './queue-api.js';

const snapshot = { ordersInQueue: 3, estimatedWaitMinutes: 15 };
const response = (body, status = 200) => ({
  ok: status >= 200 && status < 300,
  json: async () => body,
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

it('loads the public queue estimate without browser caching', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => response(snapshot)));

  await expect(loadQueue()).resolves.toEqual(snapshot);

  expect(fetch).toHaveBeenCalledWith('/api/queue', { signal: undefined, cache: 'no-store' });
});

it.each([
  null,
  {},
  { ordersInQueue: -1, estimatedWaitMinutes: 0 },
  { ordersInQueue: 2, estimatedWaitMinutes: 10.5 },
])('rejects an invalid queue snapshot', async (body) => {
  vi.stubGlobal('fetch', vi.fn(async () => response(body)));

  await expect(loadQueue()).rejects.toThrow('Queue estimate is temporarily unavailable.');
});

it('reports a failed queue request', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => response({}, 503)));

  await expect(loadQueue()).rejects.toThrow('Queue estimate is temporarily unavailable.');
});
