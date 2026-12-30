// Better Auth を Node（Cloud Run のサービス `docunavi-auth`）で動かす入口。
// Worker（index.ts）と同じ設定（auth.ts の createAuth）を使い、違いは接続だけ:
//   - Pool は起動時に 1 つ作って使い回す（Worker はリクエストごと）。waitUntil は無い。
//   - DB へは、同じインスタンスの中の AlloyDB Auth Proxy（127.0.0.1:5432）を通す（nodeDatabase.ts。docs/decisions/0018）。
// 値はすべて環境変数（Secret Manager から渡す）。足りなければ、値を出さずに、変数名だけ示して起動を失敗させる。
import { serve } from '@hono/node-server';
import { Hono } from 'hono';
import pg from 'pg';
import { createAuth, type AuthConfig } from './auth';
import { databaseUrlProblem } from './nodeDatabase';

// pg は CommonJS なので、ESM からは既定の import で受ける
const { Pool } = pg;

function required(name: string): string {
  const value = (process.env[name] ?? '').trim();
  if (value === '') {
    console.error(`missing environment variable: ${name}`);
    process.exit(1);
  }
  return value;
}

const config: AuthConfig = {
  BETTER_AUTH_SECRET: required('BETTER_AUTH_SECRET'),
  BETTER_AUTH_URL: required('BETTER_AUTH_URL'),
  GOOGLE_CLIENT_ID: required('GOOGLE_CLIENT_ID'),
  GOOGLE_CLIENT_SECRET: required('GOOGLE_CLIENT_SECRET'),
  JWT_AUDIENCE: process.env.JWT_AUDIENCE,
  TEST_LOGIN_TOKEN: process.env.TEST_LOGIN_TOKEN,
  TEST_LOGIN_EMAIL: process.env.TEST_LOGIN_EMAIL,
};

const databaseUrl = required('DATABASE_URL');
const problem = databaseUrlProblem(databaseUrl);
if (problem !== null) {
  console.error(problem);
  process.exit(1);
}

const pool = new Pool({
  connectionString: databaseUrl,
  max: Number(process.env.DATABASE_POOL_MAX_SIZE ?? '2'),
  // AlloyDB Express は停止から再開するまで待つことがある
  connectionTimeoutMillis: 30_000,
  idleTimeoutMillis: 30_000,
});
// 接続が切れても（DB の自動停止など）プロセスを落とさない。次のクエリで張り直す。本文は出さない
pool.on('error', (err) => console.error(`database pool error: ${err.name}`));

const auth = createAuth(config, pool);
const app = new Hono();

app.get('/health', (c) => c.json({ ok: true }));
app.on(['GET', 'POST'], '/api/auth/*', (c) => auth.handler(c.req.raw));

const server = serve({ fetch: app.fetch, port: Number(process.env.PORT ?? '8080') });

process.on('SIGTERM', () => {
  server.close(() => {
    void pool.end().finally(() => process.exit(0));
  });
});
