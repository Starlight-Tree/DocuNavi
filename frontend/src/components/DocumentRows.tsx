import type { ReactNode } from 'react';
import { classificationItems, useClassificationCatalog } from '../hooks/useClassifications';
import type { DocumentSummary } from '../api/documents';
import { classificationLabel } from '../lib/classifications';
import { UNCLASSIFIED_LABEL, nextSort, sortState } from '../lib/documentFilter';
import type { SortColumn, SortKey } from '../lib/documentFilter';
import { isSelectable, setShown, shownState, toggleOne } from '../lib/documentSelection';
import { DocumentName, UpdatedAt, displayName, statusName } from './documentDisplay';

/** 回答に使う資料の選択（資料単位）。選択は呼び出し側（チャット）が持つ。一覧の検索・絞り込みでは変わらない。 */
export interface DocumentSelection {
  /** いま回答に使われる資料の ID（検索できる資料だけ）。 */
  selected: ReadonlySet<number>;
  /** チェックを付け外しして、選択が変わった（新しい集合全体）。質問は送らない。 */
  onChange: (next: ReadonlySet<number>) => void;
  /** 「すべて選択」（`trigger` は、確認を閉じたあとにフォーカスを戻す先）。 */
  onReset: (trigger: HTMLElement) => void;
  /** すでに全資料が対象（「すべて選択」を押せない）。 */
  isAll: boolean;
}

/** 取り込みの状態の見た目。`ready` と `failed` 以外（取り込み中など）は、待ちの見た目にする。 */
function statusKind(status: string): 'ready' | 'failed' | 'processing' {
  return status === 'ready' ? 'ready' : status === 'failed' ? 'failed' : 'processing';
}

/** 取り込み済みは出さない（全件が取り込み済みの一覧に、同じ印を並べない）。取り込み中・失敗のときだけ、資料名の横に出す。 */
function DocumentStatus({ document }: { document: DocumentSummary }) {
  const kind = statusKind(document.status);
  if (kind === 'ready') return null;
  const glyph = kind === 'failed' ? '!' : '…';
  return (
    <>
      <span className={`ws-status ws-status-${kind}`} data-status={document.status}>
        <span aria-hidden="true">{glyph}</span>
        {statusName(document.status)}
      </span>
      {document.failureReason && <span className="doc-status-reason">{document.failureReason}</span>}
    </>
  );
}

interface DocumentRowsProps {
  /** いまの並び順と、列名を押したときの変更。 */
  sort: SortKey;
  onSort: (column: SortColumn) => void;
  documents: DocumentSummary[];
  /** 対象の列を出すか。対象を 1 つ選んでいる間は、全行が同じ対象なので出さない（対象名は、上の見出しにある）。 */
  showTarget: boolean;
  openId: number | null;
  onOpen: (document: DocumentSummary, opener: Element | null) => void;
  selection?: DocumentSelection | undefined;
}

/** 並び替えができる列名。押すと「最初の向き → 逆向き → 既定」。並べている列だけ矢印を出す（`aria-sort` も付ける）。 */
function SortableHeader({ column, sort, onSort, className, children }: { column: SortColumn; sort: SortKey; onSort: (column: SortColumn) => void; className?: string; children: ReactNode }) {
  const state = sortState(sort);
  const current = state?.column === column ? state.direction : undefined;
  // 並べていない列は、触れたとき・フォーカスしたときだけ、最初に押したときの向きの薄い矢印を出す（押せると分かる）。矢印は CSS（::after）で描くので、文字として読まれない。`aria-sort` は並べている列だけに付ける
  const arrowOf = (direction: 'ascending' | 'descending') => (direction === 'ascending' ? '↑' : '↓');
  const first = sortState(nextSort('default', column))?.direction ?? 'descending';
  return (
    <th scope="col" className={className} aria-sort={current}>
      <button type="button" className="th-sort" onClick={() => onSort(column)}>
        {children}
        <span className="th-sort-arrow" aria-hidden="true" data-arrow={arrowOf(current ?? first)} data-on={current !== undefined} />
      </button>
    </th>
  );
}

/**
 * 資料のテーブル。列は、API が返す情報だけ（資料名・対象・資料種別・ページ数・取り込み日）。資料名を押すと、右のパネルに詳細を開く。
 * 取り込み済みの印は出さず、取り込み中・失敗だけを資料名の横に出す。ファイル名は、同じ題名の資料を見分けるときだけ出す（ふだんは詳細のパネルで見る）。
 */
export function DocumentRows({ documents, sort, onSort, showTarget, openId, onOpen, selection }: DocumentRowsProps) {
  const { targets, docTypes } = useClassificationCatalog();
  const targetItems = classificationItems(targets);
  const docTypeItems = classificationItems(docTypes);
  const names = new Map<string, number>();
  for (const d of documents) names.set(displayName(d), (names.get(displayName(d)) ?? 0) + 1);
  const state = selection ? shownState(documents, selection.selected) : null;
  const allChecked = state !== null && state.selectable > 0 && state.checked === state.selectable;
  return (
    <table className="documents-table">
      <thead>
        <tr>
          {selection && state && (
            <th scope="col" className="col-check">
              <input
                type="checkbox"
                aria-label={`このページの ${state.selectable} 件を全選択・解除`}
                title="このページの資料だけが対象です"
                checked={allChecked}
                disabled={state.selectable === 0}
                ref={(input) => {
                  if (input) input.indeterminate = state.checked > 0 && !allChecked;
                }}
                onChange={() => selection.onChange(setShown(selection.selected, documents, !allChecked))}
              />
            </th>
          )}
          <SortableHeader column="name" sort={sort} onSort={onSort}>
            資料名
          </SortableHeader>
          {showTarget && (
            <SortableHeader column="target" sort={sort} onSort={onSort}>
              対象
            </SortableHeader>
          )}
          <SortableHeader column="type" sort={sort} onSort={onSort}>
            種類
          </SortableHeader>
          <SortableHeader column="pages" sort={sort} onSort={onSort} className="col-num">
            ページ数
          </SortableHeader>
          <SortableHeader column="updated" sort={sort} onSort={onSort}>
            取り込み日
          </SortableHeader>
        </tr>
      </thead>
      <tbody>
        {documents.map((document) => (
          // 行のどこを押しても開く（マウス用）。キーボードと読み上げには、資料名のボタンを使う
          <tr
            key={document.id}
            className="documents-row"
            aria-current={document.id === openId ? 'true' : undefined}
            onClick={(event) => onOpen(document, event.currentTarget.querySelector('.document-open'))}
          >
            {selection && (
              // チェックは資料を開かない（行のクリックに伝えない）
              <td className="col-check" onClick={(event) => event.stopPropagation()}>
                <input
                  type="checkbox"
                  aria-label={`${displayName(document)} を回答に使う`}
                  title={isSelectable(document) ? undefined : '取り込みが終わると選べます'}
                  checked={selection.selected.has(document.id)}
                  disabled={!isSelectable(document)}
                  onChange={() => selection.onChange(toggleOne(selection.selected, document.id))}
                />
              </td>
            )}
            <th scope="row">
              <button
                type="button"
                className="document-open"
                aria-label={`${displayName(document)} を開く`}
                // 長い名前は「…」で省略するので、全文は吹き出しで読めるようにする
                title={displayName(document)}
                onClick={(event) => {
                  event.stopPropagation();
                  onOpen(document, event.currentTarget);
                }}
              >
                <DocumentName document={document} showFile={(names.get(displayName(document)) ?? 0) > 1} />
              </button>
              <DocumentStatus document={document} />
            </th>
            {showTarget && (
              <td data-target={document.target ?? undefined}>
                {document.target ? classificationLabel(document.target, targetItems) : <span className="doc-missing">{UNCLASSIFIED_LABEL}</span>}
              </td>
            )}
            <td data-doc-type={document.docType ?? undefined}>
              {document.docType ? classificationLabel(document.docType, docTypeItems) : <span className="doc-missing">{UNCLASSIFIED_LABEL}</span>}
            </td>
            <td className="col-num">
              {document.pages ?? (
                <span className="doc-missing" title="ページ数の記録がありません">
                  —
                </span>
              )}
            </td>
            <td>
              <UpdatedAt value={document.updatedAt} />
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
