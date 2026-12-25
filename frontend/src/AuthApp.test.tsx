import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import App from './App';
import { AuthProvider, MSG_SESSION_EXPIRED } from './auth/AuthContext';
import { RETURN_TO_STORAGE_KEY, THREAD_ID_STORAGE_KEY, saveReturnTo } from './lib/storage';
import { fakeAuth } from './test/auth';
import type { FakeAuth } from './test/auth';
import { DEFAULT_REPLY, errorResponse, installFetch, jsonResponse, replyResponse } from './test/helpers';

const UNAUTHORIZED = 'ログインが必要です。ログインし直してください。';

function setup(auth: FakeAuth | null) {
  const user = userEvent.setup();
  render(
    <AuthProvider client={auth}>
      <App />
    </AuthProvider>,
  );
  return { user };
}

async function ask(user: ReturnType<typeof userEvent.setup>, text: string) {
  await user.type(await screen.findByRole('textbox', { name: 'メッセージ' }), text);
  await user.click(screen.getByRole('button', { name: '送信' }));
}

function authorization(init: RequestInit): string | null {
  return new Headers(init.headers).get('Authorization');
}

describe('ログイン: 画面', () => {
  it('ログインを使わない構成では、ログイン画面もログアウトも出さず、トークンも付けない', async () => {
    const { chatInits } = installFetch(() => replyResponse());
    const { user } = setup(null);

    await ask(user, '質問');

    await screen.findByText(DEFAULT_REPLY);
    expect(screen.queryByRole('button', { name: 'Google でログイン' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'ログアウト' })).not.toBeInTheDocument();
    expect(authorization(chatInits()[0]!)).toBeNull();
  });

  it('ログインしていなければログイン画面を出し、チャットは出さない', async () => {
    installFetch(() => replyResponse());
    setup(fakeAuth({ user: null }));

    expect(await screen.findByRole('button', { name: 'Google でログイン' })).toBeInTheDocument();
    expect(screen.queryByRole('textbox', { name: 'メッセージ' })).not.toBeInTheDocument();
  });

  it('「Google でログイン」で Google のログインを始める', async () => {
    installFetch(() => replyResponse());
    const auth = fakeAuth({ user: null });
    const { user } = setup(auth);

    await user.click(await screen.findByRole('button', { name: 'Google でログイン' }));

    expect(auth.signInWithGoogle).toHaveBeenCalledTimes(1);
  });

  it('ログインを始められなかったら、案内を出す', async () => {
    installFetch(() => replyResponse());
    const auth = fakeAuth({ user: null });
    auth.signInWithGoogle.mockRejectedValueOnce(new Error('secret detail'));
    const { user } = setup(auth);

    await user.click(await screen.findByRole('button', { name: 'Google でログイン' }));

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('ログインを始められませんでした');
    expect(alert).not.toHaveTextContent('secret detail');
  });

  it('ログイン中は、メールアドレスのボタンを出し、押すとメニューにログアウトが出る。チャットの要求にトークンを付ける', async () => {
    const { chatInits } = installFetch(() => replyResponse());
    const { user } = setup(fakeAuth());

    const account = await screen.findByRole('button', { name: 'アカウントメニュー' });
    expect(account).toHaveAttribute('title', 'アカウントメニュー'); // ホバーの表示
    expect(account.querySelector('.ws-account-avatar svg')).not.toBeNull(); // イニシャルではなく人型アイコン
    expect(account.querySelector('.ws-account-avatar')?.textContent).toBe(''); // 文字は入れない
    expect(screen.queryByRole('menuitem', { name: 'ログアウト' })).not.toBeInTheDocument();
    await user.click(account);
    expect(screen.getByRole('menuitem', { name: 'ログアウト' })).toBeInTheDocument();
    expect(screen.getAllByRole('menuitem').map((item) => item.textContent)).toEqual(['ナレッジ', '表示名を変更', 'ログアウト']); // ログイン中は、ナレッジ・表示名の変更・ログアウトの順
    await user.keyboard('{Escape}');
    expect(screen.queryByRole('menuitem', { name: 'ログアウト' })).not.toBeInTheDocument();
    expect(account).toHaveFocus();
    await ask(user, '質問');

    await screen.findByText(DEFAULT_REPLY);
    expect(authorization(chatInits()[0]!)).toBe('Bearer tok-1');
  });

  it('プロフィール画像があれば、アバターに表示する。https 以外は使わず、読み込めなければ人型アイコンに戻す', async () => {
    installFetch(() => replyResponse());
    const { unmount } = render(
      <AuthProvider client={fakeAuth({ user: { email: 'a@example.com', image: 'https://lh3.googleusercontent.com/a/x=s96-c' } })}>
        <App />
      </AuthProvider>,
    );
    const account = await screen.findByRole('button', { name: 'アカウントメニュー' });
    const img = account.querySelector<HTMLImageElement>('.ws-account-avatar img');
    expect(img).toHaveAttribute('src', 'https://lh3.googleusercontent.com/a/x=s96-c');
    expect(img).toHaveAttribute('referrerpolicy', 'no-referrer');
    expect(account.querySelector('.ws-account-avatar svg')).toBeNull();
    fireEvent.error(img!);
    expect(account.querySelector('.ws-account-avatar img')).toBeNull();
    expect(account.querySelector('.ws-account-avatar svg')).not.toBeNull();
    unmount();

    render(
      <AuthProvider client={fakeAuth({ user: { email: 'a@example.com', image: 'http://example.com/a.png' } })}>
        <App />
      </AuthProvider>,
    );
    const plain = await screen.findByRole('button', { name: 'アカウントメニュー' });
    expect(plain.querySelector('.ws-account-avatar img')).toBeNull();
    expect(plain.querySelector('.ws-account-avatar svg')).not.toBeNull();
  });

  it('名前があればボタンに名前を出し、メニューの先頭にメールアドレスを出す', async () => {
    installFetch(() => replyResponse());
    const { user } = setup(fakeAuth({ user: { email: 'a@example.com', name: '山田 太郎' } }));

    const account = await screen.findByRole('button', { name: 'アカウントメニュー' });
    expect(account).toHaveTextContent('山田 太郎');
    expect(account).not.toHaveTextContent('a@example.com');
    await user.click(account);
    expect(within(screen.getByRole('menu')).getByText('a@example.com')).toBeInTheDocument();
  });

  it('メニューの「表示名を変更」から、表示名を保存できる。保存するとボタンの名前がすぐ変わる', async () => {
    installFetch(() => replyResponse());
    const auth = fakeAuth({ user: { email: 'a@example.com', name: '山田 太郎' } });
    const { user } = setup(auth);

    await user.click(await screen.findByRole('button', { name: 'アカウントメニュー' }));
    expect(screen.getAllByRole('menuitem').map((item) => item.textContent)).toEqual(['ナレッジ', '表示名を変更', 'ログアウト']);
    await user.click(screen.getByRole('menuitem', { name: '表示名を変更' }));

    const dialog = await screen.findByRole('dialog', { name: '表示名を変更' });
    const input = within(dialog).getByRole('textbox', { name: '表示名' });
    expect(input).toHaveValue('山田 太郎');
    expect(input).toHaveFocus();
    await user.clear(input);
    await user.type(input, '  たろう  ');
    await user.click(within(dialog).getByRole('button', { name: '保存' }));

    expect(auth.updateName).toHaveBeenCalledWith('たろう'); // 前後の空白は除く
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(screen.getByRole('button', { name: 'アカウントメニュー' })).toHaveTextContent('たろう');
  });

  it('表示名が不正なら保存せず、理由を出す。キャンセルでも保存しない', async () => {
    installFetch(() => replyResponse());
    const auth = fakeAuth({ user: { email: 'a@example.com', name: '山田 太郎' } });
    const { user } = setup(auth);

    await user.click(await screen.findByRole('button', { name: 'アカウントメニュー' }));
    await user.click(screen.getByRole('menuitem', { name: '表示名を変更' }));
    const dialog = await screen.findByRole('dialog', { name: '表示名を変更' });
    const input = within(dialog).getByRole('textbox', { name: '表示名' });

    await user.clear(input);
    await user.click(within(dialog).getByRole('button', { name: '保存' }));
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('表示名を入力してください');

    await user.type(input, 'あ'.repeat(31));
    await user.click(within(dialog).getByRole('button', { name: '保存' }));
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('30 文字以内');
    expect(auth.updateName).not.toHaveBeenCalled();

    await user.click(within(dialog).getByRole('button', { name: 'キャンセル' }));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(auth.updateName).not.toHaveBeenCalled();
    expect(screen.getByRole('button', { name: 'アカウントメニュー' })).toHaveTextContent('山田 太郎');
  });

  it('保存に失敗したら、固定の案内を出してダイアログを残す。名前は変えない', async () => {
    installFetch(() => replyResponse());
    const auth = fakeAuth({ user: { email: 'a@example.com', name: '山田 太郎' } });
    auth.updateName.mockRejectedValueOnce(new Error('secret detail'));
    const { user } = setup(auth);

    await user.click(await screen.findByRole('button', { name: 'アカウントメニュー' }));
    await user.click(screen.getByRole('menuitem', { name: '表示名を変更' }));
    const dialog = await screen.findByRole('dialog', { name: '表示名を変更' });
    const input = within(dialog).getByRole('textbox', { name: '表示名' });
    await user.clear(input);
    await user.type(input, 'たろう');
    await user.click(within(dialog).getByRole('button', { name: '保存' }));

    const alert = await within(dialog).findByRole('alert');
    expect(alert).toHaveTextContent('表示名を保存できませんでした');
    expect(alert).not.toHaveTextContent('secret detail');
    expect(screen.getByRole('dialog')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'アカウントメニュー', hidden: true })).toHaveTextContent('山田 太郎');
  });

  it('起動直後（セッションの確認中）は、ログイン画面を一瞬出さずに待つ', async () => {
    installFetch(() => replyResponse());
    const auth = fakeAuth();
    let release!: () => void;
    auth.getUser.mockImplementationOnce(
      () => new Promise((resolve) => (release = () => resolve({ email: 'a@example.com' }))),
    );
    setup(auth);

    expect(screen.getByRole('status')).toHaveTextContent('読み込み中');
    expect(screen.queryByRole('button', { name: 'Google でログイン' })).not.toBeInTheDocument();
    release();
    expect(await screen.findByRole('textbox', { name: 'メッセージ' })).toBeInTheDocument();
  });

  it('起動時にログインの状態を確かめられなければ、ログイン画面ではなく案内と再試行を出す。再試行で確かめられたら入れる', async () => {
    installFetch(() => replyResponse());
    const auth = fakeAuth();
    auth.getUser.mockRejectedValueOnce(new Error('secret detail'));
    const { user } = setup(auth);

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('ログインの状態を確認できませんでした');
    expect(document.body).not.toHaveTextContent('secret detail');
    expect(screen.queryByRole('button', { name: 'Google でログイン' })).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: '再試行' }));
    expect(await screen.findByRole('textbox', { name: 'メッセージ' })).toBeInTheDocument();
  });

  it('ログアウトすると、端末のセッションと会話の ID を消してログイン画面に戻る', async () => {
    installFetch(() => replyResponse({ thread_id: 'thread-9' }));
    const auth = fakeAuth();
    const { user } = setup(auth);
    await ask(user, '質問');
    await screen.findByText(DEFAULT_REPLY);
    await waitFor(() => expect(window.sessionStorage.getItem(THREAD_ID_STORAGE_KEY)).toBe('thread-9'));

    await user.click(screen.getByRole('button', { name: 'アカウントメニュー' }));
    await user.click(screen.getByRole('menuitem', { name: 'ログアウト' }));

    expect(await screen.findByRole('button', { name: 'Google でログイン' })).toBeInTheDocument();
    expect(auth.signOut).toHaveBeenCalledTimes(1);
    expect(window.sessionStorage.getItem(THREAD_ID_STORAGE_KEY)).toBeNull();
  });

  it('別のタブでログアウトされたら、ログイン画面に戻る', async () => {
    installFetch(() => replyResponse());
    const auth = fakeAuth();
    setup(auth);
    await screen.findByRole('textbox', { name: 'メッセージ' });

    auth.emit(null);

    expect(await screen.findByRole('button', { name: 'Google でログイン' })).toBeInTheDocument();
  });
});

describe('ログイン: トークンの更新', () => {
  it('401 でも、更新に成功すれば送り直して回答が届く（ログイン画面に戻らない）', async () => {
    const { chatInits } = installFetch((_body, call) =>
      call === 1 ? errorResponse(401, UNAUTHORIZED) : replyResponse(),
    );
    const auth = fakeAuth();
    const { user } = setup(auth);

    await ask(user, '質問');

    expect(await screen.findByText(DEFAULT_REPLY)).toBeInTheDocument();
    expect(auth.refreshAccessToken).toHaveBeenCalledTimes(1);
    expect(authorization(chatInits()[0]!)).toBe('Bearer tok-1');
    expect(authorization(chatInits()[1]!)).toBe('Bearer tok-2');
    expect(screen.queryByRole('button', { name: 'Google でログイン' })).not.toBeInTheDocument();
  });

  it('更新できなければ、期限切れの案内つきでログイン画面に戻る', async () => {
    installFetch(() => errorResponse(401, UNAUTHORIZED));
    const auth = fakeAuth({ refreshed: null });
    const { user } = setup(auth);

    await ask(user, '質問');

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent(MSG_SESSION_EXPIRED);
    expect(within(document.body).getByRole('button', { name: 'Google でログイン' })).toBeInTheDocument();
    expect(auth.signOut).toHaveBeenCalledTimes(1);
  });

  it('期限切れで戻ったときは、会話の ID を残す（同じ人が入り直せば続きを読める）', async () => {
    installFetch((_body, call) =>
      call === 1 ? replyResponse({ thread_id: 'thread-7' }) : errorResponse(401, UNAUTHORIZED),
    );
    const auth = fakeAuth({ refreshed: null });
    const { user } = setup(auth);
    await ask(user, '1 つ目');
    await screen.findByText(DEFAULT_REPLY);
    await waitFor(() => expect(window.sessionStorage.getItem(THREAD_ID_STORAGE_KEY)).toBe('thread-7'));

    await ask(user, '2 つ目');

    await screen.findByText(MSG_SESSION_EXPIRED);
    expect(window.sessionStorage.getItem(THREAD_ID_STORAGE_KEY)).toBe('thread-7');
  });
});

describe('ログイン: 共有リンクの画面を保つ', () => {
  it('ログインを始めるとき、いまの画面の状態を預ける（ログインの code などは預けない）', async () => {
    installFetch(() => replyResponse());
    window.history.replaceState(null, '', '/?tab=documents&doc=3&view=graph&item=a11p1&code=secret');
    const { user } = setup(fakeAuth({ user: null }));

    await user.click(await screen.findByRole('button', { name: 'Google でログイン' }));

    expect(window.sessionStorage.getItem(RETURN_TO_STORAGE_KEY)).toBe('?tab=documents&doc=3&view=graph&item=a11p1');
  });

  it('チャットが既定（画面の指定なし）のときは、何も預けない（前に預けた分も捨てる）', async () => {
    installFetch(() => replyResponse());
    saveReturnTo('?tab=documents&doc=9');
    window.history.replaceState(null, '', '/');
    const { user } = setup(fakeAuth({ user: null }));

    await user.click(await screen.findByRole('button', { name: 'Google でログイン' }));

    expect(window.sessionStorage.getItem(RETURN_TO_STORAGE_KEY)).toBeNull();
  });

  it('資料一覧を開いているときは、資料一覧を預ける（既定ではないので）。チャットは既定なので預けない', async () => {
    installFetch(() => replyResponse());
    window.history.replaceState(null, '', '/?tab=documents&code=secret');
    const { user } = setup(fakeAuth({ user: null }));

    await user.click(await screen.findByRole('button', { name: 'Google でログイン' }));

    expect(window.sessionStorage.getItem(RETURN_TO_STORAGE_KEY)).toBe('?tab=documents');
  });

  it('ログインして戻ったら、預けた画面の状態を URL に戻し、預け場所を空にする', async () => {
    installFetch(() => replyResponse());
    saveReturnTo('?tab=documents&doc=3&view=pdf&page=2');
    window.history.replaceState(null, '', '/');
    const auth = fakeAuth({ user: null });
    setup(auth);
    await screen.findByRole('button', { name: 'Google でログイン' });
    expect(window.location.search).toBe('');

    auth.emit({ email: 'a@example.com' });

    await waitFor(() => expect(window.location.search).toBe('?tab=documents&doc=3&view=pdf&page=2'));
    expect(window.sessionStorage.getItem(RETURN_TO_STORAGE_KEY)).toBeNull();
  });

  it('戻った URL に画面の指定がすでにあれば、そちらを優先する', async () => {
    installFetch(() => replyResponse());
    saveReturnTo('?tab=documents&doc=3');
    window.history.replaceState(null, '', '/?tab=documents&doc=5');
    const auth = fakeAuth({ user: null });
    setup(auth);
    await screen.findByRole('button', { name: 'Google でログイン' });

    auth.emit({ email: 'a@example.com' });

    await screen.findByText('a@example.com');
    expect(window.location.search).toBe('?tab=documents&doc=5');
    expect(window.sessionStorage.getItem(RETURN_TO_STORAGE_KEY)).toBeNull();
  });

  it('預けた値が壊れていても、安全な形に整えてから使う', async () => {
    installFetch(() => replyResponse());
    saveReturnTo('?tab=documents&doc=abc&evil=1');
    window.history.replaceState(null, '', '/');
    const auth = fakeAuth({ user: null });
    setup(auth);
    await screen.findByRole('button', { name: 'Google でログイン' });

    auth.emit({ email: 'a@example.com' });

    await waitFor(() => expect(window.location.search).toBe('?tab=documents'));
  });
});

describe('ログイン: 利用資格がない（許可されていない）アカウント', () => {
  const NO_ACCESS = 'このアカウントには利用許可がありません。';
  const noMembership = () => jsonResponse({ detail: NO_ACCESS, code: 'APP_MEMBERSHIP_REQUIRED' }, { status: 403 });

  it('会話の一覧が識別コード付きの 403 なら、「利用許可がありません」の画面にする。メールとログアウトだけを出し、チャットは出さない', async () => {
    installFetch(() => replyResponse(), noMembership);
    setup(fakeAuth({ user: { email: 'denied@example.com' } }));

    expect(await screen.findByRole('alert')).toHaveTextContent(NO_ACCESS);
    expect(screen.getByText(/denied@example\.com/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'ログアウト' })).toBeInTheDocument();
    expect(screen.queryByRole('textbox', { name: 'メッセージ' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Google でログイン' })).not.toBeInTheDocument();
  });

  it('チャットの送信が識別コード付きの 403 でも、同じ画面にする', async () => {
    installFetch(() => noMembership());
    const { user } = setup(fakeAuth());

    await ask(user, '質問');

    expect(await screen.findByRole('alert')).toHaveTextContent(NO_ACCESS);
    expect(screen.queryByRole('textbox', { name: 'メッセージ' })).not.toBeInTheDocument();
  });

  it('「ログアウト」で、端末のセッションを消してログイン画面に戻る（別のアカウントで入り直せる）', async () => {
    installFetch(() => replyResponse(), noMembership);
    const auth = fakeAuth();
    const { user } = setup(auth);
    await user.click(await screen.findByRole('button', { name: 'ログアウト' }));

    expect(await screen.findByRole('button', { name: 'Google でログイン' })).toBeInTheDocument();
    expect(auth.signOut).toHaveBeenCalledTimes(1);
  });

  it('資料の権限の 403（識別コードなし）では、この画面にしない（従来どおり、チャットのまま案内だけ）', async () => {
    installFetch(() => errorResponse(403, '利用できる資料がありません。'));
    const { user } = setup(fakeAuth());

    await ask(user, '質問');

    expect(await screen.findByText('利用できる資料がありません。')).toBeInTheDocument();
    expect(screen.getByRole('textbox', { name: 'メッセージ' })).toBeInTheDocument();
    expect(screen.queryByText(NO_ACCESS)).not.toBeInTheDocument();
  });

  it('許可がない画面のとき、同じアカウントのセッションが再取得されても、チャットの画面には戻らない', async () => {
    installFetch(() => replyResponse(), noMembership);
    const auth = fakeAuth({ user: { email: 'denied@example.com' } });
    setup(auth);
    await screen.findByRole('alert');

    auth.emit({ email: 'denied@example.com' });

    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent(NO_ACCESS));
    expect(screen.queryByRole('textbox', { name: 'メッセージ' })).not.toBeInTheDocument();
  });
});
