/**
 * 会話の質問の範囲。権限（collection）と対象（target）は別のもの: 検索は「見える資料 ∩ 範囲」で絞る。
 * - `all`: 絞らない
 * - `target`: 対象で絞る（新しい会話で選べるのはこれだけ）
 * - `collection`: 旧グループで固定された過去の会話（新しくは選べない。保存済みの会話から復元するときだけ）
 */
export type ChatScope =
  | { kind: 'all' }
  | { kind: 'target'; name: string }
  | { kind: 'collection'; name: string };

export const ALL_SCOPE: ChatScope = { kind: 'all' };

export function sameScope(a: ChatScope, b: ChatScope): boolean {
  return a.kind === b.kind && (a.kind === 'all' || (b.kind !== 'all' && a.name === b.name));
}

/** サーバーが返した対象と旧グループの名前から、範囲を作る。対象が先。どちらの名前も無ければ「すべて」。 */
export function scopeFromNames(target: string | null | undefined, collection: string | null | undefined): ChatScope {
  return typeof target === 'string'
    ? { kind: 'target', name: target }
    : typeof collection === 'string'
      ? { kind: 'collection', name: collection }
      : ALL_SCOPE;
}
