import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ChatApiError, isAbortError, jsonFetch } from '../api/chat';
import type { chatFetch } from '../api/chat';
import { useAuth } from '../auth/AuthContext';
import { createAuthedFetch } from '../auth/authFetch';

const MSG_FAILED = '資料を取得できませんでした。しばらく待ってから再試行してください。';

export type Loaded<T> =
  | { status: 'loading' }
  | { status: 'error'; message: string }
  | { status: 'ready'; data: T };

/**
 * ログイン中なら、送る直前にアクセストークンを付け（期限が近ければ更新し）、401 なら 1 回だけ更新して送り直す fetch。
 * `baseFetch` はモジュールの関数を渡す（描画のたびに作ると、返す fetch も変わる）。
 */
export function useAuthedFetch(baseFetch: typeof chatFetch): typeof chatFetch {
  const { client, expire, denyAccess } = useAuth();
  const clientRef = useRef(client);
  const expireRef = useRef(expire);
  const denyRef = useRef(denyAccess);
  clientRef.current = client;
  expireRef.current = expire;
  denyRef.current = denyAccess;
  return useMemo(
    () =>
      createAuthedFetch(
        () => clientRef.current,
        () => expireRef.current(),
        baseFetch,
        () => denyRef.current(),
      ),
    [baseFetch],
  );
}

/** 上の fetch の、JSON を読むもの（チャット以外の API に使う）。 */
export const useAuthedJsonFetch = () => useAuthedFetch(jsonFetch);

/** load を実行して結果を状態にする。reload で取り直す。画面を離れる・取り直すときは前の取得を中断する。 */
export function useLoaded<T>(load: ((signal: AbortSignal) => Promise<T>) | null): [Loaded<T>, () => void] {
  const [state, setState] = useState<Loaded<T>>({ status: 'loading' });
  const [round, setRound] = useState(0);

  useEffect(() => {
    if (!load) return;
    const controller = new AbortController();
    setState({ status: 'loading' });
    load(controller.signal).then(
      (data) => {
        if (!controller.signal.aborted) setState({ status: 'ready', data });
      },
      (error: unknown) => {
        if (controller.signal.aborted || isAbortError(error)) return;
        setState({
          status: 'error',
          message: error instanceof ChatApiError ? error.message : MSG_FAILED,
        });
      },
    );
    return () => controller.abort();
  }, [load, round]);

  const reload = useCallback(() => setRound((n) => n + 1), []);
  return [state, reload];
}
