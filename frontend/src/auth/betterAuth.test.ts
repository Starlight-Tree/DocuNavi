import { afterEach, describe, expect, it, vi } from 'vitest';
import { createAuthClientFromEnv, createBetterAuth, isSessionRejected } from './betterAuth';
import { TokenUnavailableError } from './types';

afterEach(() => {
  vi.unstubAllEnvs();
});

describe('createAuthClientFromEnv', () => {
  it('設定が無ければ null（ログインを使わない）', () => {
    vi.stubEnv('NEXT_PUBLIC_AUTH_ENABLED', '');
    expect(createAuthClientFromEnv()).toBeNull();
  });

  it('偽や 0 では null', () => {
    vi.stubEnv('NEXT_PUBLIC_AUTH_ENABLED', '0');
    expect(createAuthClientFromEnv()).toBeNull();
    vi.stubEnv('NEXT_PUBLIC_AUTH_ENABLED', 'false');
    expect(createAuthClientFromEnv()).toBeNull();
  });

  it('1 / true なら AuthClient を作る（ネットワークには触れない）', () => {
    vi.stubEnv('NEXT_PUBLIC_AUTH_ENABLED', '1');
    const client = createAuthClientFromEnv();
    expect(client).not.toBeNull();
    expect(typeof client?.signInWithGoogle).toBe('function');
  });
});

describe('isSessionRejected', () => {
  it('401・403 などは「セッションが無い」。通信の失敗・5xx・408・429 は一時的な失敗', () => {
    expect(isSessionRejected(401)).toBe(true);
    expect(isSessionRejected(403)).toBe(true);
    expect(isSessionRejected(500)).toBe(false);
    expect(isSessionRejected(503)).toBe(false);
    expect(isSessionRejected(408)).toBe(false);
    expect(isSessionRejected(429)).toBe(false);
    expect(isSessionRejected(undefined)).toBe(false);
  });
});

describe('createBetterAuth: トークンの取得', () => {
  const json = (status: number, body: unknown) =>
    new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } });

  it('通信が失敗したら TokenUnavailableError（null＝未ログイン、とは区別する）', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')));
    await expect(createBetterAuth('http://localhost').getAccessToken()).rejects.toBeInstanceOf(TokenUnavailableError);
  });

  it('503 でも TokenUnavailableError', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json(503, { message: 'unavailable' })));
    await expect(createBetterAuth('http://localhost').getAccessToken()).rejects.toBeInstanceOf(TokenUnavailableError);
  });

  it('401 なら null（セッションが無い）', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json(401, { message: 'Unauthorized' })));
    await expect(createBetterAuth('http://localhost').getAccessToken()).resolves.toBeNull();
  });
});

describe('createBetterAuth: 最初のログイン状態', () => {
  const json = (status: number, body: unknown) =>
    new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } });

  it('通信の失敗と 5xx は「未ログイン」（null）にせず、例外にする', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')));
    await expect(createBetterAuth('http://localhost').getUser()).rejects.toThrow();
    vi.stubGlobal('fetch', vi.fn().mockImplementation(async () => json(503, { message: 'unavailable' })));
    await expect(createBetterAuth('http://localhost').getUser()).rejects.toThrow();
  });

  it('401 と、セッションが無い応答（200 の null）は未ログイン', async () => {
    vi.stubGlobal('fetch', vi.fn().mockImplementation(async () => json(401, { message: 'Unauthorized' })));
    await expect(createBetterAuth('http://localhost').getUser()).resolves.toBeNull();
    vi.stubGlobal('fetch', vi.fn().mockImplementation(async () => json(200, null)));
    await expect(createBetterAuth('http://localhost').getUser()).resolves.toBeNull();
  });

  it('状態の通知も、5xx のときは「ログアウトした」と知らせない（401 は知らせる）', async () => {
    const notified = async (status: number) => {
      const fetchMock = vi.fn().mockImplementation(async () => json(status, { message: 'x' }));
      vi.stubGlobal('fetch', fetchMock);
      const listener = vi.fn();
      const unsubscribe = createBetterAuth('http://localhost').onChange(listener);
      await vi.waitFor(() => expect(fetchMock).toHaveBeenCalled());
      await new Promise((resolve) => setTimeout(resolve, 20));
      unsubscribe();
      return listener.mock.calls;
    };
    expect(await notified(503)).toEqual([]);
    expect(await notified(401)).toEqual([[null]]);
  });
});
