/**
 * JSON を返す GET の取得と、応答の形の検査の共通部品（`src/api/` の中だけで使う）。
 * 接続先（API・読み取り API・一覧の読み取り API）は呼び出し側が選び、URL を渡す。
 */
import { ChatApiError, MSG_BAD_BODY } from './chat';
import type { chatFetch } from './chat';

/** 認証のために呼び出し側から受け取る fetch（createAuthedFetch で包んだもの）。 */
export type Fetcher = typeof chatFetch;

/** 応答の形が違うときのエラー。 */
export function bad(status: number): ChatApiError {
  return new ChatApiError(status, MSG_BAD_BODY);
}

/** null・項目なしは null。型が違えば undefined（形が違う）。 */
export function nullableNumber(value: unknown): number | null | undefined {
  if (value === null || value === undefined) return null;
  return typeof value === 'number' ? value : undefined;
}

/** null・項目なしは null。型が違えば undefined（形が違う）。 */
export function nullableString(value: unknown): string | null | undefined {
  if (value === null || value === undefined) return null;
  return typeof value === 'string' ? value : undefined;
}

export const isCount = (value: unknown): value is number =>
  typeof value === 'number' && Number.isInteger(value) && value >= 0;

/** url を取得して、[ステータス, 本文] を返す。JSON として読めない本文は null。 */
export async function getJson(fetcher: Fetcher, url: string, signal?: AbortSignal): Promise<[number, unknown]> {
  const init: RequestInit = { headers: { Accept: 'application/json' } };
  if (signal) init.signal = signal;
  const response = await fetcher(url, init);
  const body: unknown = await response.json().catch(() => null);
  return [response.status, body];
}
