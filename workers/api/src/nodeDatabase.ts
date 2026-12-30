// Node（Cloud Run）版の認証が使う DATABASE_URL の検査。依存を持たない（node:test で単体に試せる）。
// DB へは、同じインスタンスの中の AlloyDB Auth Proxy（127.0.0.1）を通す。暗号化とサーバーの確認は Auth Proxy が行うので、
// ここでの接続は平文になる。ほかの接続先を許すと、暗号化されない接続を外へ張ってしまうため、起動の前に止める。

const PROXY_HOST = '127.0.0.1';

/** 問題があれば、値を含まない説明を返す。問題が無ければ null。 */
export function databaseUrlProblem(databaseUrl: string): string | null {
  let url: URL;
  try {
    url = new URL(databaseUrl);
  } catch {
    return 'DATABASE_URL is not a URL';
  }
  if (url.protocol !== 'postgresql:' && url.protocol !== 'postgres:') return 'DATABASE_URL is not a postgres URL';
  if (url.hostname !== PROXY_HOST) return `DATABASE_URL must point at the AlloyDB Auth Proxy (${PROXY_HOST})`;
  if (url.search !== '' && url.search !== '?sslmode=disable') return 'DATABASE_URL has a query parameter other than sslmode=disable';
  return null;
}
