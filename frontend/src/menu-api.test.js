import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { restockItem } from './menu-api.js';
import { getSupabase } from './supabase.js';

vi.mock('./supabase.js', () => ({ getSupabase: vi.fn() }));

const response = (body, status = 200) => ({
  ok: status >= 200 && status < 300,
  status,
  json: async () => body,
});

beforeEach(() => {
  getSupabase.mockReturnValue({ auth: {
    getSession: vi.fn().mockResolvedValue({ data: { session: { access_token: 'staff-token' } } }),
  } });
  vi.stubGlobal('fetch', vi.fn());
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe('restockItem', () => {
  it('asks the kitchen endpoint to reset an item to 10', async () => {
    fetch.mockResolvedValue(response({ id: 'pub-burger', available: true, stockCount: 10 }));

    await expect(restockItem('pub-burger')).resolves.toEqual({
      item: { id: 'pub-burger', available: true, stockCount: 10 },
    });
    expect(fetch).toHaveBeenCalledWith('/api/menu/pub-burger/restock', {
      method: 'POST', headers: { Authorization: 'Bearer staff-token' },
    });
  });

  it.each([[401, { signInRequired: true }], [403, { forbidden: true }], [404, { notFound: true }]])(
    'reports a %i without pretending the stock changed', async (status, expected) => {
      fetch.mockResolvedValue(response({}, status));
      await expect(restockItem('pub-burger')).resolves.toEqual(expected);
    },
  );

  it('rejects a response that does not confirm the default stock', async () => {
    fetch.mockResolvedValue(response({ id: 'pub-burger', available: true, stockCount: 9 }));
    await expect(restockItem('pub-burger')).rejects.toThrow('Could not restock this item');
  });
});
