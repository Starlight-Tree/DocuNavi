import { describe, expect, it } from 'vitest';
import type { CollectionInfo } from '../api/collections';
import { collectionLabel, isPreparing } from './collections';

const catalog: CollectionInfo[] = [
  { name: 'zahard', label: '設定資料', description: '', sortOrder: 10, registered: true, documentCount: 3, readyCount: 3 },
  { name: 'draft', label: '準備中の資料', description: '', sortOrder: 40, registered: true, documentCount: 0, readyCount: 0 },
];

describe('collectionLabel', () => {
  it('グループの一覧にある名前は、その label を出す', () => {
    expect(collectionLabel('zahard', catalog)).toBe('設定資料');
  });

  it('一覧に無い名前と、一覧を読めなかったとき（catalog なし）は、名前をそのまま出す（固定の表示名は持たない）', () => {
    expect(collectionLabel('manuals', catalog)).toBe('manuals');
    expect(collectionLabel('zahard')).toBe('zahard');
    expect(collectionLabel('cafe', [])).toBe('cafe');
  });

  it('prototype のキー（toString など）を表示名として引かない', () => {
    expect(collectionLabel('toString', catalog)).toBe('toString');
    expect(collectionLabel('constructor')).toBe('constructor');
  });
});

describe('isPreparing', () => {
  it('検索できる資料が 0 件のグループは、準備中', () => {
    expect(isPreparing(catalog[0] as CollectionInfo)).toBe(false);
    expect(isPreparing(catalog[1] as CollectionInfo)).toBe(true);
  });
});
