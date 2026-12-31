import { useCallback, useEffect, useRef, useState } from 'react';
import type { ReactNode } from 'react';
import { useAuth } from './auth/AuthContext';
import { AppSidebar, SidebarIcon } from './components/AppSidebar';
import { AuthUnavailableScreen } from './components/AuthUnavailableScreen';
import { useWideScreen } from './hooks/useWideScreen';
import { Composer } from './components/Composer';
import { DisplayNameDialog } from './components/DisplayNameDialog';
import { DocumentsView, MSG_NOTHING_SELECTED } from './components/DocumentsView';
import { ErrorBanner } from './components/ErrorBanner';
import { LoginScreen } from './components/LoginScreen';
import { NoAccessScreen } from './components/NoAccessScreen';
import { MessageList } from './components/MessageList';
import { PanelHost } from './components/PanelHost';
import { ScopeConfirm } from './components/ScopeConfirm';
import { ScopePicker } from './components/ScopePicker';
import { ThreadSidebar } from './components/ThreadSidebar';
import { useAnswerScope } from './hooks/useAnswerScope';
import { useBackendMode } from './hooks/useBackendMode';
import { useChat } from './hooks/useChat';
import { ClassificationCatalogContext, useClassificationLoader } from './hooks/useClassifications';
import { useDocumentList } from './hooks/useDocuments';
import { CollectionCatalogContext, useCollectionCatalogLoader } from './hooks/useCollections';
import { useThreads } from './hooks/useThreads';
import { useUrlState } from './lib/urlState';

const MSG_SCOPE_MISMATCH =
  '回答対象が、サーバーに反映されなかった可能性があります。この回答は、すべての資料から探したものかもしれません。';
const MSG_SCOPE_UNAVAILABLE =
  'この会話の対象は、いま利用できません（資料が別の対象へ移った、または閲覧できなくなった可能性があります）。続きを送っても、保存された対象のまま探します。新しい会話で、対象を選び直せます。';
const MSG_TARGET_EMPTY = 'この対象には、いま検索できる資料がありません（取り込みが終わると使えます）。';

/** 資料グループの一覧（GET /collections）を、画面全体で 1 回だけ取って配る。 */
function CollectionsProvider({ children }: { children: ReactNode }) {
  const catalog = useCollectionCatalogLoader();
  return <CollectionCatalogContext.Provider value={catalog}>{children}</CollectionCatalogContext.Provider>;
}

/** 対象と資料種別の一覧（GET /targets・GET /doc-types）を、画面全体で 1 回ずつだけ取って配る。 */
function ClassificationProvider({ children }: { children: ReactNode }) {
  const catalog = useClassificationLoader();
  return <ClassificationCatalogContext.Provider value={catalog}>{children}</ClassificationCatalogContext.Provider>;
}

function ChatScreen() {
  const chat = useChat();
  const healthMode = useBackendMode();
  const { state, signOut, updateName } = useAuth();
  const [nameDialogOpen, setNameDialogOpen] = useState(false);
  const signedIn = state.status === 'signedIn';
  // 開いている画面は URL が決める（戻る・再読み込み・共有で戻れる）
  const { tab: view, doc, navigate } = useUrlState();
  // 資料の一覧は、資料一覧のタブと右のパネル（どちらも資料を出す）が共有する。どちらも出ていない間は取らない
  const panelOpen = doc !== null;
  const [documentList, reloadDocuments] = useDocumentList(view === 'documents' || panelOpen);
  // 右のパネルの拡大（CSS だけ。パネルもチャットも作り直さない）。閉じたら戻す
  const [expanded, setExpanded] = useState(false);
  // 左サイドバーの開閉。閉じても隠すだけで、会話・入力途中の文・回答対象・スクロール位置は変えない
  const [sideOpen, setSideOpen] = useState(true);
  // 閉じたとき、PC 幅はアイコンだけのレールを残し（開くボタンもレールに置く）、狭い幅は完全に隠す（開くボタンはメインの左上）
  const wide = useWideScreen();
  const rail = !sideOpen && wide;
  const collapseRef = useRef<HTMLButtonElement>(null);
  const reopenRef = useRef<HTMLButtonElement>(null);
  const sideToggled = useRef(false);
  // 開閉したら、フォーカスを、いま押せる側のボタンへ移す（隠した側にフォーカスを残さない）
  useEffect(() => {
    if (!sideToggled.current) return;
    (sideOpen ? collapseRef.current : reopenRef.current)?.focus();
  }, [sideOpen]);
  const toggleSide = (open: boolean) => {
    sideToggled.current = true;
    setSideOpen(open);
  };
  // 範囲を切り替えたあと、入力欄へフォーカスを移す依頼（チャットの画面が見えてから移す）
  const [focusRequest, setFocusRequest] = useState(0);
  const focusedRequest = useRef(0);
  useEffect(() => {
    if (view !== 'chat' || focusRequest === focusedRequest.current) return;
    focusedRequest.current = focusRequest;
    document.getElementById('message-input')?.focus();
  }, [focusRequest, view]);
  const requestFocus = useCallback(() => setFocusRequest((n) => n + 1), []);
  const {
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
  } = useAnswerScope({ chat, view, documentList, requestFocus });
  // 会話の一覧は、ログイン中（バックエンドが本人の会話を区別できるとき）だけ出す
  const threads = useThreads(signedIn);
  const { reload: reloadThreads } = threads;
  // 回答が最後まで届いた（または止まった）あと、新しい会話・更新された順を一覧に反映する。
  // 生成中は null。終わると発言の数に変わる（送るたびに数が変わるので、取り直しが走る）
  const settledCount = chat.pending ? null : chat.messages.length;
  useEffect(() => {
    if (settledCount) reloadThreads();
  }, [settledCount, reloadThreads]);

  // 削除を待つ間に別の会話へ移れるので、消し終わった時点で開いている会話を見る
  const openThreadId = useRef(chat.threadId);
  useEffect(() => {
    openThreadId.current = chat.threadId;
  }, [chat.threadId]);
  const removeThread = async (threadId: string) => {
    const failure = await threads.remove(threadId);
    // 開いている会話を消したら、画面も最初の状態に戻す
    if (failure === null && threadId === openThreadId.current) chat.reset();
    return failure;
  };

  const goChat = () => {
    navigate({ tab: 'chat' });
    requestFocus();
  };

  return (
    <>
    <div
      className={panelOpen ? 'ws-shell ws-shell-panel' : 'ws-shell'}
      data-expanded={panelOpen && expanded ? 'true' : undefined}
      data-side={sideOpen ? undefined : 'closed'}
      inert={nameDialogOpen}
    >
      <AppSidebar
        view={view}
        mode={chat.mode ?? healthMode}
        userLabel={state.status === 'signedIn' ? (state.user.name?.trim() || state.user.email || 'ログイン中') : undefined}
        userEmail={state.status === 'signedIn' ? state.user.email : undefined}
        userImage={state.status === 'signedIn' ? state.user.image : undefined}
        onChangeName={signedIn ? () => setNameDialogOpen(true) : undefined}
        onSignOut={signedIn ? () => void signOut() : undefined}
        onNewConversation={() => {
          // いまの会話と検索範囲を閉じて、チャットで新しく始める
          chat.reset();
          goChat();
        }}
        onCollapse={() => toggleSide(false)}
        collapseRef={collapseRef}
        rail={rail}
        railToggleRef={reopenRef}
        onExpand={() => toggleSide(true)}
        // 確認は出さない。いまの会話と回答対象のまま、チャットへ移る（回答対象を変えるのは、資料一覧のボタンと入力欄のチップ）
        onGoChat={goChat}
        onGoDocuments={() => navigate({ tab: 'documents' })}
        knowledgeInMenu
        history={
          // ログインを使わない構成でも、欄は出す（出せない理由を示す。何も無いのと区別がつかないため）
          <ThreadSidebar
            state={threads.state}
            currentId={chat.threadId}
            busy={chat.pending}
            onSelect={(threadId) => {
              // 資料一覧を見ていても、選んだ会話はチャットで開く
              if (view !== 'chat') navigate({ tab: 'chat' });
              // 生成中に、いまの会話を開き直さない（resume は生成を止め、途中の回答を捨てる）
              if (chat.pending && threadId === chat.threadId) return;
              chat.resume(threadId);
            }}
            onDelete={removeThread}
            onRetry={threads.reload}
          />
        }
      />
      {/* 拡大中は、パネルが上に重なる。下のチャット・資料一覧は作り直さず、操作と読み上げだけ外す */}
      <div className="ws-main" inert={panelOpen && expanded}>
        {/* サイドバーを閉じている間も、再表示のボタンは残す（チャットでも資料一覧でも、同じ場所） */}
        {/* 帯は常設。左に再表示のボタン（閉じている間だけ）。テーマの切り替えは、サイドバー下部のアカウントメニューの中 */}
        <div className="ws-main-bar">
          {!sideOpen && !rail && (
            <button ref={reopenRef} type="button" className="ws-icon-btn" aria-label="サイドバーを開く" onClick={() => toggleSide(true)}>
              <SidebarIcon />
            </button>
          )}
        </div>
        {pendingScope && (
          <ScopeConfirm
            targetLabel={scopeLabel(pendingScope.scope)}
            generating={chat.pending}
            onConfirm={confirmScope}
            onCancel={cancelScope}
          />
        )}
        {/* 資料一覧を開いている間も、チャットは隠すだけで残す（生成中の回答・入力途中の文・スクロール位置を失わない） */}
        <div className="chat-layout" hidden={view !== 'chat'}>
          <div className="chat-pane">
            {chat.scopeUnavailable && (
              <p className="scope-warning" role="status">
                {MSG_SCOPE_UNAVAILABLE}
              </p>
            )}
            {targetEmpty && !chat.hasConversation && (
              <p className="scope-warning" role="status">
                {MSG_TARGET_EMPTY}
              </p>
            )}
            <MessageList
              messages={chat.messages}
              waiting={chat.waiting}
              phase={chat.phase}
              busy={chat.pending}
              history={chat.history}
              onRetryHistory={chat.retryHistory}
              onNewConversation={chat.reset}
              onExample={chat.pending ? undefined : chat.send}
              onAskAll={targets || groups ? chat.askAgainInAll : undefined}
            />
            {chat.error && (
              <ErrorBanner
                error={chat.error}
                disabled={chat.pending}
                onRetry={chat.retry}
                onNewConversation={targets || groups ? chat.reset : undefined}
              />
            )}
            {chat.scopeMismatch && (
              <p className="scope-warning" role="status">
                {MSG_SCOPE_MISMATCH}
              </p>
            )}
            {nothingSelected && (
              <p className="scope-warning" role="status">
                {MSG_NOTHING_SELECTED}
              </p>
            )}
            <Composer
              pending={chat.pending}
              sendBlocked={nothingSelected}
              onSend={chat.send}
              onStop={chat.stop}
              scopeControl={
                <ScopePicker
                  targetLabel={currentLabel}
                  documentCount={contextCount}
                  items={menuItems}
                  failed={classifications.targets.status === 'error'}
                  onRetry={classifications.reloadTargets}
                  fixed={chat.hasConversation}
                  selecting={selecting}
                  disabled={chat.pending}
                  onSelect={chooseScope}
                />
              }
            />
          </div>
        </div>
        {view === 'documents' && (
          <DocumentsView
            state={documentList}
            onReload={reloadDocuments}
            selection={selection}
          />
        )}
      </div>
      <PanelHost
        list={documentList}
        onReload={reloadDocuments}
        expanded={expanded}
        onToggleExpand={() => setExpanded((v) => !v)}
        onClosed={() => setExpanded(false)}
      />
    </div>
    {nameDialogOpen && state.status === 'signedIn' && (
      <DisplayNameDialog initial={state.user.name?.trim() ?? ''} onSave={updateName} onClose={() => setNameDialogOpen(false)} />
    )}
    </>
  );
}

export default function App() {
  const { state, retry, signIn, signOut } = useAuth();

  if (state.status === 'loading') {
    return (
      <main className="login-screen">
        <p role="status">読み込み中…</p>
      </main>
    );
  }
  if (state.status === 'unavailable') {
    return <AuthUnavailableScreen onRetry={retry} />;
  }
  if (state.status === 'signedOut') {
    return <LoginScreen notice={state.notice} onSignIn={() => void signIn()} />;
  }
  if (state.status === 'noAccess') {
    return <NoAccessScreen email={state.user.email} onSignOut={() => void signOut()} />;
  }
  // 'disabled'（ログインを使わない構成）と 'signedIn'
  return (
    <CollectionsProvider>
      <ClassificationProvider>
        <ChatScreen />
      </ClassificationProvider>
    </CollectionsProvider>
  );
}
