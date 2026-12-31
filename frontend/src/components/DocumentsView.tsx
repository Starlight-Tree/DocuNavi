import { useEffect, useRef, useState } from 'react';
import type { ReactNode } from 'react';
import { useCollectionCatalog } from '../hooks/useCollections';
import { classificationItems, useClassificationCatalog } from '../hooks/useClassifications';
import type { DocumentList, DocumentSummary } from '../api/documents';
import { collectionLabel } from '../lib/collections';
import { classificationLabel } from '../lib/classifications';
import { EMPTY_FILTER, facetOptions, filterDocuments, isFiltered, nextSort, sortDocuments } from '../lib/documentFilter';
import type { DocumentFilter, FilterContext } from '../lib/documentFilter';
import type { Loaded } from '../hooks/useLoaded';
import type { NavigateMode, UrlState } from '../lib/urlState';
import { useUrlState } from '../lib/urlState';
import { PAGE_SIZE, paginate } from '../lib/pagination';
import { signalPanelOpen } from '../lib/panelSignal';
import { DocumentFilterBar } from './DocumentFilterBar';
import { DocumentRows } from './DocumentRows';
import type { DocumentSelection } from './DocumentRows';
import { statusName } from './documentDisplay';
import { Status } from './Status';

export const MSG_NOT_CONFIGURED = '資料のデータベースが設定されていません。';
export const MSG_NO_DOCUMENTS = '登録された資料はありません。資料を取り込むと、ここに表示され、チャットで検索できます。';
export const MSG_NO_MATCH = '条件を減らすか、クリアしてください。';
export const MSG_NO_MATCH_LEGACY =
  '旧フィルターと、ほかの条件の両方に当てはまる資料はありません。旧フィルターを解除するか、条件を変えてください。';
export const MSG_NOTHING_SELECTED = '回答に使う資料が 1 件も選ばれていないため、質問は送れません。';

interface DocumentTableProps {
  state: Loaded<DocumentList>;
  /** URL で指定された旧フィルター（資料グループの名前）。対象・資料種別と AND で重ねる。一覧に無い名前でも黙って捨てない。 */
  collection: string | null;
  onClearCollection: () => void;
  /** URL で指定された、一覧の対象・資料種別・検索・絞り込み・並び替え。 */
  filter: DocumentFilter;
  onFilterChange: (next: Partial<DocumentFilter>, mode?: NavigateMode) => void;
  /** 回答に使う資料の選択（チェックボックスと「すべて選択」）。渡さなければ、選択の操作は出さない。 */
  selection?: DocumentSelection | undefined;
  onRetry: () => void;
  /** 開いている資料（右のパネル）の ID。その行を示す。 */
  openId: number | null;
  onOpen: (document: DocumentSummary, opener: Element | null) => void;
  /** 画面の見出し。読み込み中・エラーのときも出す（件数は、一覧が読めてから、見出しの横に添える）。 */
  title: ReactNode;
}

function DocumentTable({
  state,
  collection,
  onClearCollection,
  filter,
  onFilterChange,
  selection,
  onRetry,
  openId,
  onOpen,
  title,
}: DocumentTableProps) {
  const { state: catalogState } = useCollectionCatalog();
  const { targets: targetState, docTypes: docTypeState } = useClassificationCatalog();
  // ページ番号は、検索・絞り込み・並び替えの条件（key）とともに持つ。条件が変わったら 1 ページ目に戻す（選択は変えない）
  const [paging, setPaging] = useState<{ key: string; page: number }>({ key: '', page: 1 });
  const key = JSON.stringify([collection, filter]);
  // 条件が変わると、見える（有効な）ページは 1 に戻る。保存しているページ番号でなく、見えているページを見張る
  const visiblePage = paging.key === key ? paging.page : 1;
  // 表だけがスクロールする（ページ送りは下端に固定）。ページ移動・絞り込みの変更では、表のスクロールを先頭へ戻す（選択は変えない）
  const wrapRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (wrapRef.current) wrapRef.current.scrollTop = 0;
  }, [key, visiblePage]);
  const head = (summary?: ReactNode) => (
    <div className="docs-head">
      {title}
      {summary}
    </div>
  );
  if (state.status !== 'ready') return <>{head()}<Status state={state} onRetry={onRetry} /></>;
  if (!state.data.configured) return <>{head()}<p>{MSG_NOT_CONFIGURED}</p></>;
  if (state.data.documents.length === 0) return <>{head()}<p>{MSG_NO_DOCUMENTS}</p></>;

  const labelGroups = catalogState.status === 'ready' ? catalogState.data.collections : undefined;
  const targetItems = classificationItems(targetState);
  const docTypeItems = classificationItems(docTypeState);
  // 旧フィルターは先に適用する。選択肢の件数も、旧フィルターで絞った資料の中で数える
  const documents = collection === null ? state.data.documents : state.data.documents.filter((d) => d.collection === collection);
  const context: FilterContext = {
    now: new Date(),
    targetLabel: (name) => classificationLabel(name, targetItems),
    docTypeLabel: (name) => classificationLabel(name, docTypeItems),
    ...(targetItems ? { targetOrder: targetItems.map((t) => t.name) } : {}),
    ...(docTypeItems ? { docTypeOrder: docTypeItems.map((t) => t.name) } : {}),
  };
  const shown = sortDocuments(filterDocuments(documents, filter, context), filter.sort, context);

  // 一覧の検索・絞り込みは表示を絞るだけで、選択は変えない。全選択・解除は、表示している資料だけに効く
  const allDocuments = state.data.documents;
  const pageData = paginate(shown, visiblePage, PAGE_SIZE);
  // 件数と回答対象は 1 行にまとめる。選択の操作は、行のチェックと見出しのチェック（このページ）だけ。「すべて選択」は、一部だけ選んでいるときに限って出す
  const searching = isFiltered(filter) || collection !== null;
  const answerCount = selection?.selected.size ?? 0;
  const partial = selection !== undefined && !selection.isAll;
  const summary = (
    <>
      <p role="status" className="docs-summary">
        {/* 全選択（初期。絞り込みなし）は「全80件」。一部だけ選んでいるときは「79件選択中」（全体の数は並べない。「すべて選択」が出る）。絞り込み中は「検索結果 N件」（すぐ近くの「全N件」「N件選択中」と、何の件数かを区別するため。利用者が 2026-11-19 に選んだ）。一部だけ選んでいるときに限り、後ろに「· N件選択中」を足す（全選択のときの「80件選択中」は、絞り込んだ件数と食い違って見えるので出さない） */}
        {searching ? `検索結果 ${shown.length}件` : selection && partial ? `${answerCount}件選択中` : `全${allDocuments.length}件`}
        {selection && searching && partial && ` · ${answerCount}件選択中`}
      </p>
      {selection && partial && (
        <button type="button" className="docs-reset" onClick={(event) => selection.onReset(event.currentTarget)}>
          すべて選択
        </button>
      )}
    </>
  );
  const goTo = (page: number) => setPaging({ key, page });

  return (
    <>
      {head(summary)}
      <DocumentFilterBar
        filter={filter}
        options={facetOptions(documents, filter, context, statusName)}
        onChange={onFilterChange}
        onClear={() => onFilterChange({ ...EMPTY_FILTER, sort: filter.sort })}
      />
      {/* 表の包み。ここだけがスクロールし、列見出しは上に残る。旧フィルターの知らせと「選ばれていない」の警告は、固定の領域に置かず、表と一緒にスクロールさせる */}
      <div className="documents-table-wrap" ref={wrapRef}>
        {collection !== null && (
          <div className="legacy-filter" role="status">
            <p>
              <strong>旧フィルターが有効です:</strong> 旧グループ「{collectionLabel(collection, labelGroups)}」の資料だけを表示しています
              （URL の <code>collection={collection}</code>）。
              {(filter.target !== null || filter.docType !== null) && ' 対象・種類の選択とあわせて、すべてに当てはまる資料だけが出ます。'}
            </p>
            <button type="button" className="btn btn-secondary btn-small" onClick={onClearCollection}>
              旧フィルターを解除
            </button>
          </div>
        )}
        {selection && selection.selected.size === 0 && (
          <div className="docs-ask" role="group" aria-label="回答に使う資料">
            <span className="docs-ask-warning" role="status">
              {MSG_NOTHING_SELECTED}
            </span>
          </div>
        )}
        {shown.length === 0 ? (
          <p className="document-filter-empty">{collection !== null ? MSG_NO_MATCH_LEGACY : MSG_NO_MATCH}</p>
        ) : (
          <DocumentRows documents={pageData.rows} sort={filter.sort} onSort={(column) => onFilterChange({ sort: nextSort(filter.sort, column) })} showTarget={filter.target === null} openId={openId} onOpen={onOpen} selection={selection} />
        )}
      </div>
      {shown.length > 0 && (
        <nav className="docs-pager" aria-label="ページ移動">
          <span className="docs-pager-range">
            {pageData.from}–{pageData.to} / {pageData.total} 件
          </span>
          <span className="docs-pager-nav">
            <button type="button" className="docs-pager-btn" aria-label="前のページ" disabled={pageData.page <= 1} onClick={() => goTo(pageData.page - 1)}>
              ‹
            </button>
            <span aria-live="polite">
              {pageData.page} / {pageData.pageCount}
            </span>
            <button
              type="button"
              className="docs-pager-btn"
              aria-label="次のページ"
              disabled={pageData.page >= pageData.pageCount}
              onClick={() => goTo(pageData.page + 1)}
            >
              ›
            </button>
          </span>
        </nav>
      )}
    </>
  );
}

interface DocumentsViewProps {
  /** 資料の一覧（GET /documents）。右のパネルと共有するので、呼び出し側が取る。 */
  state: Loaded<DocumentList>;
  onReload: () => void;
  /** 回答に使う資料の選択。渡さなければ、選択の操作は出さない。 */
  selection?: DocumentSelection | undefined;
}

/**
 * 資料ライブラリ（読み取り専用）。資料を押すと、右のパネルに開く（一覧は残る）。
 * 開いている資料・絞り込み・並び替えは、URL が決める（戻る・再読み込み・共有で戻れる）。
 * 一覧の絞り込み（表示する資料を絞る）と、チャットの回答対象（回答に使う資料の選択）は、別のもの。
 */
export function DocumentsView({ state, onReload, selection }: DocumentsViewProps) {
  const { doc, target, docType, collection, query, status, pageBand, updatedBand, sort, navigate } = useUrlState();
  const filter: DocumentFilter = {
    query: query ?? '',
    target,
    docType,
    status,
    pages: pageBand,
    updated: updatedBand,
    sort: sort ?? 'default',
  };
  // 画面の条件（DocumentFilter）を、URL の状態（UrlState）に直して書く。空のキーワードと既定の並び順は、URL から外す
  const onFilterChange = (next: Partial<DocumentFilter>, mode?: NavigateMode) => {
    const patch: Partial<UrlState> = {};
    if (next.query !== undefined) patch.query = next.query.trim() === '' ? null : next.query;
    if (next.target !== undefined) patch.target = next.target;
    if (next.docType !== undefined) patch.docType = next.docType;
    if (next.status !== undefined) patch.status = next.status;
    if (next.pages !== undefined) patch.pageBand = next.pages;
    if (next.updated !== undefined) patch.updatedBand = next.updated;
    if (next.sort !== undefined) patch.sort = next.sort === 'default' ? null : next.sort;
    navigate(patch, mode);
  };

  return (
    <main className="documents" aria-label="ナレッジ">
      <DocumentTable
        title={<h2 className="docs-title">ナレッジ</h2>}
        state={state}
        collection={collection}
        onClearCollection={() => navigate({ collection: null })}
        filter={filter}
        onFilterChange={onFilterChange}
        selection={selection}
        onRetry={onReload}
        openId={doc}
        onOpen={(d, opener) => {
          signalPanelOpen(opener);
          navigate({ doc: d.id });
        }}
      />
    </main>
  );
}
