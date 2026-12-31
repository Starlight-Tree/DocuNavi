/**
 * AI SDK の発言（`UIMessage`）を、画面に出す発言（`ChatMessage`）に直す。React にも通信にも依存しない。
 */
import type { UIMessage } from 'ai';
import type { ChatMetadata } from '../api/chat';
import { CLASSIFICATION_NAME_PATTERN } from '../api/classifications';
import { COLLECTION_NAME_PATTERN } from '../api/collections';
import { parseSentAt } from './sentAt';
import { parseSourceRefs } from './sources';
import type { SourceRef } from './sources';

export type ChatUIMessage = UIMessage<ChatMetadata>;

export interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  text: string;
  /** assistant のみ。そのターンで検索された設定資料（未検索なら空文字）。回答の完了の直前に届く。 */
  context?: string;
  /** assistant のみ。context の出典と同じ順のページ。届かなかった（古いサーバー）・形が違うときは無い。 */
  sources?: SourceRef[];
  /** assistant のみ。この会話の旧グループの範囲（資料グループの名前。null は絞らない）。届かなかった（古いサーバー）ときは無い。 */
  collection?: string | null;
  /** assistant のみ。この会話の質問の対象（対象の識別名。null は絞らない）。届かなかった（古いサーバー）ときは無い。 */
  target?: string | null;
  /** assistant のみ。そのターンの検索で拾ったチャンクの数（null は検索していない）。届かなかったときは無い。 */
  hitCount?: number | null;
  /** user のみ。質問の時刻（ISO 8601）。履歴は API の値、送信直後は端末の時計。無ければ時刻の区切りを出さない。 */
  sentAt?: string;
}

function userText(message: ChatUIMessage): string {
  return message.parts.map((part) => (part.type === 'text' ? part.text : '')).join('');
}

/** assistant の本文は「最後のテキスト部分」。ツール呼び出しの前置きや、ガードが止める前の部分は無視する。 */
function assistantText(message: ChatUIMessage): string {
  for (let i = message.parts.length - 1; i >= 0; i--) {
    const part = message.parts[i];
    if (part?.type === 'text' && part.text.length > 0) return part.text;
  }
  return '';
}

/** サーバーの検索範囲（信用しない入力）。資料グループの名前か null（すべて）。それ以外・届いていないときは undefined。 */
export function parseCollection(value: unknown): string | null | undefined {
  if (value === null) return null;
  return typeof value === 'string' && COLLECTION_NAME_PATTERN.test(value) ? value : undefined;
}

/** サーバーの質問の対象（信用しない入力）。対象の識別名か null（絞らない）。それ以外・届いていないときは undefined。 */
export function parseTarget(value: unknown): string | null | undefined {
  if (value === null) return null;
  return typeof value === 'string' && CLASSIFICATION_NAME_PATTERN.test(value) ? value : undefined;
}

function parseHitCount(value: unknown): number | null | undefined {
  if (value === null) return null;
  return typeof value === 'number' && Number.isInteger(value) && value >= 0 ? value : undefined;
}

function toChatMessage(message: ChatUIMessage): ChatMessage | null {
  if (message.role === 'user') {
    const item: ChatMessage = { id: message.id, role: 'user', text: userText(message) };
    const sentAt = parseSentAt(message.metadata?.sent_at);
    if (sentAt) item.sentAt = sentAt;
    return item;
  }
  if (message.role !== 'assistant') return null;
  const text = assistantText(message);
  // 本文がまだ 1 文字も届いていない assistant は、空の吹き出しにせず、待機表示に任せる
  if (!text) return null;
  const item: ChatMessage = { id: message.id, role: 'assistant', text };
  if (message.metadata?.context !== undefined) item.context = message.metadata.context;
  const sources = parseSourceRefs(message.metadata?.sources);
  if (sources) item.sources = sources;
  const collection = parseCollection(message.metadata?.collection);
  if (collection !== undefined) item.collection = collection;
  const target = parseTarget(message.metadata?.target);
  if (target !== undefined) item.target = target;
  const hitCount = parseHitCount(message.metadata?.hit_count);
  if (hitCount !== undefined) item.hitCount = hitCount;
  return item;
}

/**
 * 変換した結果。生成中は、AI SDK が最後の発言だけを新しいオブジェクトに置き換えるので、過去の発言は同じ結果を使い回す
 * （`sources` などの参照が変わらず、過去の回答を組み直さずに済む）。結果が null の発言は、まだ途中のことがあるので覚えない。
 */
const converted = new WeakMap<ChatUIMessage, ChatMessage>();

export function toChatMessages(messages: ChatUIMessage[]): ChatMessage[] {
  const result: ChatMessage[] = [];
  for (const message of messages) {
    const item = converted.get(message) ?? toChatMessage(message);
    if (!item) continue;
    converted.set(message, item);
    result.push(item);
  }
  return result;
}

export function lastUserText(messages: ChatUIMessage[]): string {
  for (let i = messages.length - 1; i >= 0; i--) {
    const message = messages[i];
    if (message?.role === 'user') return userText(message);
  }
  return '';
}
