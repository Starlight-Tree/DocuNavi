import assert from 'node:assert/strict';
import { test } from 'node:test';
import { databaseUrlProblem } from './nodeDatabase.ts';

const url = (rest: string) => `postgresql://app:${'x'.repeat(12)}@${rest}`;

test('Auth Proxy（127.0.0.1）への接続文字列は問題なし', () => {
  assert.equal(databaseUrlProblem(url('127.0.0.1:5432/docunavi')), null);
  assert.equal(databaseUrlProblem(url('127.0.0.1:5432/docunavi?sslmode=disable')), null);
});

test('Auth Proxy 以外の接続先は通さない（暗号化されない接続になるため）', () => {
  for (const rest of ['10.20.0.9:5432/docunavi', 'localhost:5432/docunavi', 'db.example.test:5432/docunavi']) {
    assert.match(databaseUrlProblem(url(rest)) ?? '', /127\.0\.0\.1/);
  }
});

test('ほかの問い合わせ文字列は通さない', () => {
  for (const query of ['?sslmode=require', '?host=evil.example', '?sslmode=disable&host=evil.example']) {
    assert.match(databaseUrlProblem(url(`127.0.0.1:5432/docunavi${query}`)) ?? '', /query/);
  }
});

test('Postgres の接続文字列でないものは通さず、値を出さない', () => {
  for (const bad of ['', 'not a url', 'mysql://app:secret-value@127.0.0.1/docunavi']) {
    const problem = databaseUrlProblem(bad) ?? '';
    assert.match(problem, /DATABASE_URL/);
    assert.doesNotMatch(problem, /secret-value/);
  }
});
