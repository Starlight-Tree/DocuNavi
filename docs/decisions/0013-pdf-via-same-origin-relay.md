# 0013 PDF は、画面の Worker の同一オリジンの中継で iframe に渡す（保存名を資料名にするため）

- 状態: 一部置き換え済み（2026-11-19 に [0014](0014-pdfjs-viewer.md) が表示の方式〔iframe〕を置き換えた。中継は有効で、PDF.js がこの URL を取る）。配備済み（実装は 1ac0573。本番は 2026-12-25 に `6184c12` を配備した）
- 今と違う点（2026-12-26）: 承認も実装も済み、提案と違う点は「決定」の各項の「実装での違い」にある。本番で PDF が表示されることは確かめた（2026-12-25）。保存名・`#page=N`・Workers の CPU 時間は未確認。Worker の名前は `docunavi`。
- 日付と決めた人: 2026-11-18 起案（実験と調査）。利用者が同日に承認（「例外の追加と ADR を進めて、保存名は `?name=` で」）

## 背景（起案時）

- 困っていたこと: Chrome 内蔵ビューアの保存ボタンで保存すると、名前が Blob URL の ID（UUID）になる。ヘッダー右上のアイコンは、`<a download>` で資料名にできている（`DocumentPanel.tsx` のヘッダー、`pdfDownloadName`）。ビューア内蔵の保存ボタンは直せない。
- 原因: `<iframe src>` は `Authorization` を送れない。そのため画面は、PDF を認証付きの `fetch`（`Authorization: Bearer`）で取り、Blob URL にして iframe に渡している（`frontend/src/api/documents.ts` の `fetchDocumentPdf`、`hooks/useDocuments.ts` の `useDocumentPdf`、`components/DocumentPanel.tsx` の `OriginalPdf`）。
- API のヘッダーでは直らない: API はすでに `Content-Disposition: inline; filename="document-{id}.pdf"; filename*=UTF-8''…` を返す（`app/api/documents.py` の `_content_disposition`）。しかし、Blob URL ではヘッダー自体が使われない。`filename*` に入るのも、題名ではなく `source`（ファイル名）。
- 認証: セッションは Cookie（Better Auth。`docunavi-web` のオリジンに置かれる）で持つ。API には JWT（ES256・15 分。`GET /api/auth/token`）を Bearer で送る。FastAPI は Bearer だけを読む（`app/auth.py` の `_bearer_token`）。
- 制約: `frontend/CLAUDE.md` は、Route Handlers を足さないと定める（例外は `app/api/auth/[...all]/route.ts` だけ）。署名付き URL は作らない方針（[roadmap.md](../roadmap.md) の「条件待ち」）。

## 決定

`frontend` に Route Handler を 1 本足し、PDF を同一オリジンの URL で渡す。

2026-11-20 に、実装（1ac0573）を読んで提案と照らした。違う点は「実装での違い」に書く。提案どおりと確かめたのは、流れ・JWT を保存しないこと・`?name=` の扱い・失敗時の本文。

- URL: `GET /api/documents/{id}/file`（`frontend/app/api/documents/[id]/file/route.ts`）。`/documents/:path*` の rewrites（ローカルの `API_PROXY_TARGET`）と重ならない名前にする。
- 流れ:
  1. ブラウザーの iframe が、この URL を `GET` する（Cookie が付く）。
  2. ハンドラーが、**Cookie だけ**を付けて `${AUTH_PROXY_TARGET}/api/auth/token` から JWT を取る。
  3. ハンドラーが、**Bearer だけ**を付けて Cloud Run の `GET /documents/{id}/file` を呼ぶ。
  4. 本文を読まずに流す。応答に `Content-Disposition: inline; filename*=UTF-8''<資料名>.pdf` と `Cache-Control: no-store` を付ける。
  - 実装での違い: 中継先の API の URL は、ビルド時に埋め込む環境変数 `FILE_PROXY_TARGET`（`frontend/next.config.ts` の `env`、`frontend/deploy-web.sh`。既定は `NEXT_PUBLIC_API_BASE_URL` と同じ値）。空なら 404。
  - 実装での違い: `Range` を API に渡さない（`route.ts` は `Accept` と `Authorization` だけを送る）。
- 認証と権限:
  - API の認証は Bearer のみのまま変えない。
  - 資料グループの権限は、これまでどおり API（`request_access`）が毎回決める。ハンドラーは権限を判断しない。
  - 署名付き URL・Cookie で通る API・長い期間のトークンは作らない。
  - JWT は要求ごとに取り直し、保存・共有キャッシュしない。
- 保存名: 画面が `?name=`（`pdfDownloadName(document)` の結果）を付け、ハンドラーが再検査して使う（利用者が決定）。
  - 理由: 規則を 1 か所に保てる。API は変えない。規則は、画面の保存アイコンと同じ（`frontend/src/lib/pdfFileName.ts`）。
  - 受け入れる点: 資料名が URL に載り、Worker のログ（`observability` 有効）に残る。
  - 採らない案: API が題名で `filename*` を作る。
- 失敗時の応答: ステータスを保ったまま、固定の日本語だけの短い HTML を返す。API の本文は通さない（`frontend/CLAUDE.md` の「Never show server error bodies in the UI」を守る）。
  - 実装での違い: ステータスは、そのままではなく固定の対応にした。API の 404・409 は 404、401 は 401、403 は 403、それ以外（200 でない、PDF でない）は 502。Cookie が無い・トークンを取れないときは 401 または 502。
- フレームの制限: フレームに入れてよいのは同一オリジンだけにする（`frame-ancestors 'self'` と `X-Frame-Options: SAMEORIGIN` を応答に付ける案。実験で内蔵ビューアが動くかの確認が要る）。
  - 実装での違い: この 2 つは付けていない。リポジトリのほかの場所にも設定は無い（grep、2026-11-20）。応答ヘッダーは `Content-Type`・`Content-Disposition`・`Cache-Control`・`X-Content-Type-Options: nosniff` だけ。代わりに、`Sec-Fetch-Site: cross-site` の要求は 403 で断る。

## 検討した代案

| 案 | 退けた（または後回しの）理由 |
|---|---|
| 署名付き URL（短命トークンを URL に載せる） | roadmap の方針（作らない）に反する。URL が漏れると、期限内は誰でも取れる。トークンの発行と検証を API に足す変更も要る |
| Cookie で通る API（FastAPI が Cookie を読む） | 「API は Bearer のみ」を崩す。Cloud Run と画面は別オリジンで、Cookie は `docunavi-web` のオリジンにしかない。CSRF の検討が API 全体に及ぶ |
| PDF.js で自前の表示（Blob のまま） | 保存名は直るが、保存ボタンも自前になる。依存の追加（承認が要る）、バンドルの増加、表示・検索・日本語フォントの再検証が要る。ブラウザー内蔵の表示を使う利点を捨てる。**2026-11-19 に、根拠の強調のために採用した**（[0014](0014-pdfjs-viewer.md)） |
| 今のまま（Blob URL） | 変更は要らないが、ビューア内蔵の保存は UUID 名のまま。ヘッダーのアイコンは資料名で保存できる（`docs/features.md`）。起案時は、下の「起案時の予想」の費用と比べて、この案を選んでもよいとした |

## 実験の証拠（2026-11-18、Chrome 157、ローカル、証拠等級 A）

ローカルの静的サーバーから、同一オリジンの iframe に PDF を返した。回数は各 1 回。実験のファイルは、リポジトリに入れていない。

- 1 回目: 応答に `Content-Disposition: inline; filename*=UTF-8''<資料名>.pdf` を付けた。内蔵ビューアの保存名は資料名になった。`Cache-Control: no-store` を付けた場合も同じ。ダウンロード履歴に `資料名テスト.pdf`（118 KB・完了）が 1 件あり、全体が保存できていた。
- 2 回目（Chrome の Claude プロファイル）: 本番と同じ形の応答を、`?name=x#page=2` 付きの iframe で返した。
  - 応答の形: `Content-Disposition` に `filename` と `filename*`、`Cache-Control: no-store`、`X-Content-Type-Options: nosniff`、chunked で Content-Length なし。
  - 結果: 内蔵ビューアは 2 ページ目で開いた。保存ダイアログの名前欄は、`filename*` の資料名だった（拡張子は macOS が隠す）。ユーザーが画面で確認し、ダイアログはキャンセルした（保存していない）。
- **この実験が確かめていないこと:** 実際の Worker・Cloud Run 経由の挙動、4xx/5xx のときの iframe の挙動、Range の扱い、Chrome 以外のブラウザー。

## 結果と限界

### 起案時の予想と、その後

予想は実装の前のもので、測っていない。「その後」は、2026-11-20 に分かったこと。

- 保存名: 内蔵ビューアの保存名が資料名になる。API の変更は要らない。
- エラー表示: `Status` の「読み込み中／固定文／再試行」から、iframe 内の固定 HTML に変わる（再試行ボタンは使えない）。`original_pdf` の事前確認（`/chunks`）があるので、404・409・20 MiB 超は通常 iframe に届かない。残るのは競合・503・401・ネットワーク断。
  - その後: PDF.js 側の固定の文（読み込み中・再試行）に戻った（[0014](0014-pdfjs-viewer.md)）。
- 取得の回数: Blob は 1 回の取得で何度も使えた。素の URL は、iframe を作り直すたび（出典を押し直す・ページが変わる）に取得が走る。`Cache-Control: no-store` のままではキャッシュも効かない。1 回ごとに、API で SQL 1 回と、原本の読み出し・ハッシュ確認が要る。[0012](0012-accept-prisma-free-limit-and-cut-operations.md) の操作数の削減に逆行しうる（要測定）。
  - その後: 中継は `Range`・`Content-Length` を返さず、PDF.js は毎回 PDF の全体を取る（[0014](0014-pdfjs-viewer.md)）。
- Worker のサブリクエスト: 要求ごとに 2 本（`/token`、Cloud Run）。
- 資料を取れる経路: Cookie だけで取れる経路が 1 本できる（副作用のない `GET`）。

### 未確認のまま

2026-11-20 の時点。その後に確かめたことは、冒頭の「今と違う点」にある。

- 本番の Worker・Cloud Run 経由での実際の挙動: Cookie が付くか、保存名、`#page=N`、Workers の CPU 時間と 1102、4xx/5xx、Chrome 以外のブラウザー。上の「この実験が確かめていないこと」も、確かめたものは無い。
- Workers の制限に収まるか:
  - Free の上限は、CPU 10 ms（待ち時間は数えない）と 128 MB（公式の Limits、2026-11-13 の更新を要約で読んだ。証拠等級 B）。契約が Free かも未確認（[configuration.md](../configuration.md)）。
  - 本文を読まずに流せば、20 MiB でもメモリには載らない（公式の Streams、B）。OpenNext 越しに本当にバッファされないか、Free で CPU に収まるかは、実測が要る。
  - 既存の素の Worker で、5 MB のバイナリが届いた記録はある（[target-architecture.md](../target-architecture.md)、等級 A）。OpenNext の `docunavi-web` の記録ではない。

### 戻し方

ハンドラーと画面の変更を戻せば、Blob URL に戻る。データ・API・認証には変更がない。デプロイは、ユーザーが手動で実行する `deploy.yml` だけ。

## 出典

- 実験: 2026-11-18 の会話（Chrome 157。ローカル。上の「実験の証拠」）
- コード: `frontend/app/api/auth/[...all]/route.ts`、`frontend/src/api/documents.ts`、`frontend/src/hooks/useDocuments.ts`、`frontend/src/components/DocumentPanel.tsx`、`frontend/src/components/documentDisplay.tsx`、`app/api/documents.py`、`app/auth.py`、`workers/api/src/auth.ts`
- 文書: [roadmap.md](../roadmap.md)、[architecture.md](../architecture.md)、[api.md](../api.md)、[0012](0012-accept-prisma-free-limit-and-cut-operations.md)
- Cloudflare 公式（Workers の Limits・Streams・Pricing。2026-11-13・2026-06-15 の更新。要約経由で読んだ、証拠等級 B）

## 追記（2026-11-20）: 中継の配備

手動の `deploy.yml` の実行（2026-11-18 12:46 UTC = 21:46 JST に開始）で、`a3474e8`（1ac0573 を含む）の `Deploy the web Worker (OpenNext)` が成功した（`gh run list` と `gh run view`、2026-11-20、証拠等級 A）。この時点で、PDF.js の画面（2026-11-19 以降のコミット）はこの経路では未配備だった。その後の巻き戻しと、ほかの経路での配備は、当時は未確認。
