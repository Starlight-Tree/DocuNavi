export const MSG_AUTH_UNAVAILABLE = 'ログインの状態を確認できませんでした。';

interface AuthUnavailableScreenProps {
  onRetry: () => void;
}

/** 起動時に、ログインしているかを確かめられなかったとき（通信の失敗・認証サーバーの不調）の画面。ログアウトしたとは限らないので、ログインは促さない。 */
export function AuthUnavailableScreen({ onRetry }: AuthUnavailableScreenProps) {
  return (
    <main className="login-screen">
      <h1 className="app-title">DocuNavi</h1>
      <p className="error-banner login-notice" role="alert">
        {MSG_AUTH_UNAVAILABLE}
      </p>
      <p>通信の状態を確かめて、もう一度お試しください。</p>
      <button type="button" className="btn btn-primary" onClick={onRetry}>
        再試行
      </button>
    </main>
  );
}
