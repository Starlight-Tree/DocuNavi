import { useCallback, useState } from 'react';
import type { DocumentList } from '../api/documents';
import { ALL_SCOPE, sameScope } from '../lib/chatScope';
import type { ChatScope } from '../lib/chatScope';
import { classificationLabel, isPreparing } from '../lib/classifications';
import { collectionLabel } from '../lib/collections';
import { effectiveSelection, normalizeSelection } from '../lib/documentSelection';
import type { Tab } from '../lib/urlState';
import type { UseChat } from './useChat';
import { classificationItems, useClassificationCatalog, usableClassifications } from './useClassifications';
import { useCollectionCatalog, usableCollections } from './useCollections';
import type { Loaded } from './useLoaded';

const ALL_LABEL = 'すべての資料';
const UNKNOWN_LABEL = 'この会話の対象';
const SELECTED_LABEL = '選択した資料';

/** メニューの 1 項目。 */
export interface TargetMenuItem {
  key: string;
  scope: ChatScope;
  title: string;
  /** 見える資料の数。分からないときは渡さない。 */
  count?: number | undefined;
  note?: string | undefined;
  checked: boolean;
  /** 旧グループの会話の項目（いまの範囲を示すだけで、選べない）。 */
  disabled?: boolean | undefined;
}

/** 回答対象を変える確認の待ち。切り替え先と、確認を閉じたあとにフォーカスを戻す要素。 */
interface PendingScope {
  scope: ChatScope;
  trigger: HTMLElement | null;
}

interface AnswerScopeOptions {
  chat: UseChat;
  /** いま開いている画面（チャットか資料一覧）。 */
  view: Tab;
  /** 資料の一覧（GET /documents）。右のパネル・資料一覧と共有するので、呼び出し側が取る。 */
  documentList: Loaded<DocumentList>;
  /** 入力欄へフォーカスを移す依頼（チャットの画面が見えてから移す）。描画のたびに変わらない関数を渡す。 */
  requestFocus: () => void;
}

/** 回答対象（会話の範囲）と、回答に使う資料の選択。切り替えの確認、チップとメニューに出す名前・件数を組み立てる。 */
export function useAnswerScope({ chat, view, documentList, requestFocus }: AnswerScopeOptions) {
  const catalog = useCollectionCatalog();
  const groups = usableCollections(catalog.state);
  const classifications = useClassificationCatalog();
  const targets = usableClassifications(classifications.targets);
  const targetItems = classificationItems(classifications.targets);
  const [pendingScope, setPendingScope] = useState<PendingScope | null>(null);

  // 回答対象（会話の範囲）を変える。会話が無ければそのまま切り替え、会話があれば（会話ごとに固定なので）確認して新しい会話にする。
  // 入力欄のチップのメニューと、資料一覧の「すべて選択」は、どちらもここを通る。資料一覧の絞り込みとは別のもの。
  // 資料一覧から変えても、資料一覧に留まる（質問は自動で送らない）。範囲を選び直すと、資料の選択は外れる（setScope / startNew）
  const requestScope = (scope: ChatScope, trigger: HTMLElement | null) => {
    if (!chat.scopeUnknown && sameScope(scope, chat.scope)) return;
    if (chat.setScope(scope)) {
      if (view === 'chat') requestFocus();
      return;
    }
    setPendingScope({ scope, trigger });
  };

  // 範囲を選ぶ操作。いまの範囲と同じでも、資料の選択が残っていれば外す（範囲が変わらないと、requestScope では何も起きないため）
  const chooseScope = (scope: ChatScope, trigger: HTMLElement | null) => {
    if (!chat.scopeUnknown && sameScope(scope, chat.scope) && chat.documentIds !== null) {
      chat.setDocumentIds(null);
      return;
    }
    requestScope(scope, trigger);
  };

  const cancelScope = useCallback(() => {
    const trigger = pendingScope?.trigger ?? null;
    setPendingScope(null);
    // 閉じたら、開く前の位置へ戻す。その要素が無くなっていれば、入力欄へ
    if (trigger?.isConnected) trigger.focus();
    else requestFocus();
  }, [pendingScope, requestFocus]);

  const confirmScope = () => {
    if (!pendingScope) return;
    chat.startNew(pendingScope.scope);
    setPendingScope(null);
    // 資料一覧から変えたときは、資料一覧に留まる。チャットにいるときだけ、入力欄へフォーカスを移す
    if (view === 'chat') requestFocus();
  };

  const scopeLabel = (scope: ChatScope) =>
    scope.kind === 'all'
      ? ALL_LABEL
      : scope.kind === 'target'
        ? classificationLabel(scope.name, targetItems)
        : `旧グループ: ${collectionLabel(scope.name, groups ?? undefined)}`;
  // 画面で資料を選んでいる間は、会話の範囲より選んだ資料が優先される（ターンごとに送る）
  const selecting = chat.documentIds !== null;
  const nothingSelected = chat.documentIds?.length === 0;
  const currentLabel = selecting ? SELECTED_LABEL : chat.scopeUnknown ? UNKNOWN_LABEL : scopeLabel(chat.scope);
  const current = chat.scope;
  const currentTarget = current.kind === 'target' ? targets?.find((t) => t.name === current.name) : undefined;
  const currentGroup = current.kind === 'collection' ? groups?.find((g) => g.name === current.name) : undefined;
  const allCount = groups?.reduce((sum, g) => sum + g.documentCount, 0);
  // チップに出す対象の資料数。範囲が分からない間・一覧を読めなかったときは出さない
  const contextCount = chat.documentIds
    ? chat.documentIds.length
    : chat.scopeUnknown
    ? undefined
    : chat.scope.kind === 'all'
      ? allCount
      : chat.scope.kind === 'target'
        ? currentTarget?.documentCount
        : currentGroup?.documentCount;
  // 回答対象を選べるときだけ、メニューを出す。旧グループの会話は、いまの範囲を示す項目（選べない）を先頭に足す
  const menuItems: TargetMenuItem[] | null = targets
    ? [
        ...(chat.scope.kind === 'collection' && !chat.scopeUnknown
          ? [
              {
                key: 'legacy',
                scope: chat.scope,
                title: scopeLabel(chat.scope),
                count: currentGroup?.documentCount,
                note: 'この会話で固定（新しくは選べません）',
                checked: true,
                disabled: true,
              },
            ]
          : []),
        { key: 'all', scope: ALL_SCOPE, title: ALL_LABEL, count: allCount, checked: !selecting && !chat.scopeUnknown && chat.scope.kind === 'all' },
        ...targets.map((t) => ({
          key: t.name,
          scope: { kind: 'target', name: t.name } as ChatScope,
          title: t.label,
          count: t.documentCount,
          note: isPreparing(t) ? '準備中（取り込み中の資料だけ）' : undefined,
          checked: !selecting && !chat.scopeUnknown && chat.scope.kind === 'target' && chat.scope.name === t.name,
        })),
      ]
    : null;
  const targetEmpty = !selecting && !chat.scopeUnknown && chat.scope.kind === 'target' && currentTarget !== undefined && isPreparing(currentTarget);

  // 回答に使う資料の選択（資料一覧のチェックボックス）。資料の一覧を読めている間だけ出す
  const listedDocuments = documentList.status === 'ready' ? documentList.data.documents : null;
  const selection =
    listedDocuments === null
      ? undefined
      : {
          selected: effectiveSelection(listedDocuments, chat.scope, chat.scopeUnknown, chat.documentIds),
          onChange: (next: ReadonlySet<number>) =>
            chat.setDocumentIds(normalizeSelection(next, listedDocuments, chat.scope, chat.scopeUnknown)),
          onReset: (trigger: HTMLElement) => chooseScope(ALL_SCOPE, trigger),
          isAll: !selecting && !chat.scopeUnknown && chat.scope.kind === 'all',
        };

  return {
    groups,
    classifications,
    targets,
    pendingScope,
    chooseScope,
    cancelScope,
    confirmScope,
    scopeLabel,
    selecting,
    nothingSelected,
    currentLabel,
    contextCount,
    menuItems,
    targetEmpty,
    selection,
  };
}
