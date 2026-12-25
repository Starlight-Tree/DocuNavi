import asyncio
import logging
import uuid
from collections.abc import Callable, Sequence
from contextlib import aclosing
from typing import Any, NamedTuple

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import (
    AIMessage,
    AIMessageChunk,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
    message_chunk_to_message,
)
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import MemorySaver
from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition

from app.access import MASKED_ANSWER_TEXT, MASKED_TOOL_TEXT, mask_hidden_turns
from app.agents import evidence, followup
from app.agents.guardrails import (
    INPUT_REFUSAL_REPLY,
    OUTPUT_FALLBACK_REPLY,
    REDACTED_USER_TEXT,
    StreamingOutputGuard,
    check_input,
    sanitize_output,
)

# 定義は llm.py へ移した。以前からの `from app.agents.graph import …` を通すため、同じ名前をここでも読めるようにする
from app.agents.llm import (  # noqa: F401
    ANSWER_GEMINI,
    ANSWER_WORKERS_AI,
    DEFAULT_FALLBACK_HOLD_SECONDS,
    DEFAULT_LLM_ATTEMPT_TIMEOUT_SECONDS,
    DEFAULT_LLM_ATTEMPT_TIMEOUT_SECONDS_SEQUENTIAL,
    DEFAULT_LLM_FIRST_CHUNK_DEADLINE_SECONDS,
    DEFAULT_LLM_HEDGE_DELAY_SECONDS,
    DEFAULT_LLM_MAX_ATTEMPTS,
    DEFAULT_MAX_SEARCHES_PER_TURN,
    DEFAULT_MODEL,
    DEFAULT_QUERY_REWRITE_TIMEOUT_SECONDS,
    MOCK_REPLY,
    RETRIEVAL_AGENT,
    RETRIEVAL_DIRECT,
    MockChatModel,
    answer_backend,
    create_fallback_llm,
    create_llm,
    create_paid_llm,
    create_rewrite_llm,
    is_mock_mode,
    llm_attempt_timeout_seconds,
    llm_early_fallback,
    llm_fallback_hold_seconds,
    llm_fallback_model,
    llm_first_chunk_deadline_seconds,
    llm_hedge_delay_seconds,
    llm_hedge_policy,
    llm_max_attempts,
    llm_thinking_level,
    max_searches_per_turn,
    query_rewrite_timeout_seconds,
    retrieval_mode,
    skip_smalltalk_search,
    use_vertex_ai,
)

# 定義は prompts.py へ移した。以前からの `from app.agents.graph import …` を通すため、同じ名前をここでも読めるようにする
from app.agents.prompts import (  # noqa: F401
    CITATION_RULE,
    DIRECT_SYSTEM_PROMPT,
    SMALLTALK_SYSTEM_PROMPT,
    STYLE_RULE,
    SYSTEM_PROMPT,
)
from app.agents.resilience import (
    EmptyStream,
    FallbackTrace,
    HedgePolicy,
    KeySwitch,
    PrimaryBreaker,
    call_with_fallback,
    call_with_key_switch,
    hedged_call,
    hedged_stream,
    key_switch_hold_seconds,
    stream_with_fallback,
    stream_with_key_switch,
)
from app.agents.smalltalk import is_smalltalk
from app.agents.state import AgentState
from app.agents.tools import COLLECTION_KEY, TARGET_KEY, TOOLS, renumber_content
from app.agents.workers_ai import create_workers_ai_llm
from app.scope import ACCESS_SCOPE_KEY, Scope

logger = logging.getLogger(__name__)

# 上限に達したあとも検索を求められたときの、固定の回答（本文が付いていれば、それを使う）
SEARCH_LIMIT_REPLY = (
    "資料を検索しましたが、質問に答えられる記載を見つけられませんでした。質問の言い方を変えてお試しください。"
)

# POST /chat/stream だけが config["configurable"][STREAM_TOKENS_KEY] = True にする。真のとき、エージェントは
# LLM の応答をチャンクごとに受け、本文を逐次ガードに通して、カスタムストリーム（stream_mode="custom"）へ流す。
# 偽のとき（/chat）は従来どおり ainvoke で完成した応答を 1 回で受ける
STREAM_TOKENS_KEY = "stream_tokens"
# カスタムストリームへ流すイベント（dict の "type"）
EVENT_TEXT = "text"  # {"type": "text", "text": 利用者へ送ってよい本文の断片}
EVENT_TURN_END = "turn_end"  # {"type": "turn_end"} LLM の 1 回の応答の本文の終わり
EVENT_STATUS = "status"  # {"type": "status", "phase": PHASE_*} いま何をしているか（画面の待機表示用。履歴には入らない）
PHASE_ANALYZING = "analyzing"  # 質問を読み、検索が要るかを LLM が決めている（最初の LLM 呼び出し）
PHASE_SEARCHING = "searching"  # 資料を検索している（ツールの実行）
PHASE_GENERATING = "generating"  # 検索の結果を受けて、回答を LLM が作っている（2 回目の LLM 呼び出し）


# ログに出す、フォールバックのモデルの呼び名（モデル名が分からないとき）
DEFAULT_FALLBACK_NAME = "フォールバックのモデル"


class FollowupContext(NamedTuple):
    """追質問が頼っている前の話題（検索語の補完と、前の根拠の持ち越しの材料）。"""

    prior: list[str]  # 前の質問（古い順）
    last_answer: str
    history: list[BaseMessage]  # アクセス制御で伏せた後の会話


def _unanswered_user_messages(messages: list[BaseMessage]) -> list[HumanMessage]:
    """直近の最終回答（ツール呼び出しの無い AIMessage）より後のユーザー発言。古い順。"""
    start = 0
    for index in range(len(messages) - 1, -1, -1):
        message = messages[index]
        if isinstance(message, AIMessage) and not message.tool_calls:
            start = index + 1
            break
    return [m for m in messages[start:] if isinstance(m, HumanMessage)]


# 実行されなかったツール呼び出しだけの発話を、本文の無い AIMessage にしないための定型文
INTERRUPTED_TOOL_CALL_NOTE = "（検索の途中で処理が中断されたため、この発言への回答は作られませんでした）"


def _repair_dangling_tool_calls(messages: list[BaseMessage]) -> list[AIMessage]:
    """結果の ToolMessage が付かないまま履歴に残った tool_calls を外した AIMessage（同じ id で置換する）。

    tools ノードの実行中に取り消されると、tool_calls を持つ AIMessage だけがコミット済みで、
    対応する ToolMessage が無い履歴になる。そのまま次のターンに進むと、実行されなかった呼び出しが
    LLM の入力に残るため、呼び出しの側を外して履歴の並びを保つ（結果を捏造して補うことはしない）。
    外した結果、本文も無くなる場合は INTERRUPTED_TOOL_CALL_NOTE を入れ、AI の発話が空にならないようにする。
    guard_input はターンの先頭でしか動かないので、この時点で結果の無い呼び出しは、前のターンの取り残しに限られる。
    """
    answered = {m.tool_call_id for m in messages if isinstance(m, ToolMessage)}
    repaired: list[AIMessage] = []
    for message in messages:
        if not isinstance(message, AIMessage) or not message.tool_calls:
            continue
        kept = [call for call in message.tool_calls if call["id"] in answered]
        if len(kept) == len(message.tool_calls):
            continue
        text = message.text
        if not kept and not text:
            text = INTERRUPTED_TOOL_CALL_NOTE
        repaired.append(AIMessage(content=text, tool_calls=kept, id=message.id))
    return repaired


def _cap_searches(reply: AIMessage, messages: list[BaseMessage]) -> AIMessage:
    """今ターンの検索がすでに上限（`max_searches_per_turn`）なら、さらに検索を求める応答から、ツール呼び出しを外す。

    本文が付いていればそれを、無ければ固定の回答（SEARCH_LIMIT_REPLY）にする。ツール呼び出しを残したまま止めると、
    結果の無い呼び出しが履歴に残り、利用者にも何も返らないため。同じ id で置換するので、履歴にはこの形で残る。
    """
    if not reply.tool_calls:
        return reply
    last_human = max((i for i, m in enumerate(messages) if isinstance(m, HumanMessage)), default=-1)
    searched = sum(isinstance(m, ToolMessage) for m in messages[last_human + 1 :])
    limit = max_searches_per_turn()
    if searched < limit:
        return reply
    logger.warning("検索の回数が上限（%d 回）に達したため、追加の検索を打ち切ります", limit)
    return AIMessage(content=reply.text.strip() or SEARCH_LIMIT_REPLY, id=reply.id)


def _open_stream(
    llm: Any,
    messages: list[BaseMessage],
    hedge: HedgePolicy | None,
    fallback_llm: Any = None,
    fallback_name: str = DEFAULT_FALLBACK_NAME,
    trace: FallbackTrace | None = None,
) -> Any:
    """LLM のチャンクのストリーム。ヘッジありなら、最初のチャンクが届いた試行を採る。

    ヘッジありで fallback_llm があれば、最初のヘッジで fallback_llm のストリームも並行して開き、
    先に最初のチャンクが届いた方を採る（採ったのがフォールバックなら trace.won が立つ）。
    """
    if hedge is None:
        return llm.astream(messages)
    return hedged_stream(
        lambda: llm.astream(messages),
        hedge,
        name="Gemini",
        fallback=(lambda: fallback_llm.astream(messages)) if fallback_llm is not None else None,
        fallback_name=fallback_name,
        trace=trace,
    )


async def _stream_reply(
    llm: Any,
    messages: list[BaseMessage],
    hedge: HedgePolicy | None,
    fallback_llm: Any = None,
    fallback_name: str = DEFAULT_FALLBACK_NAME,
    prefer_fallback: bool = False,
    breaker: PrimaryBreaker | None = None,
    on_fallback: Callable[[], None] | None = None,
    trace: FallbackTrace | None = None,
    paid_llm: Any = None,
    key_switch: KeySwitch | None = None,
    system_prompt: str = SYSTEM_PROMPT,
) -> AIMessage:
    """LLM の応答をチャンクごとに受け、本文を逐次ガードに通してカスタムストリームへ流す。

    戻り値は、ainvoke と同じ形の完成した AIMessage（履歴への保存と、ツール呼び出しの判定に使う）。
    ヘッジありのときは、最初のチャンクが届いた試行を採る（それ以降は切り替えない）。
    fallback_llm があれば、主モデルが最初のチャンクの前に一時的な失敗を続けたときだけ、それで 1 回試す
    （最初のチャンクの後は切り替えない。送った本文と食い違うため）。prefer_fallback・breaker・on_fallback は
    stream_with_fallback と同じ（同じ質問の中でフォールバックを覚える・主モデルを一時的に飛ばす）。
    trace は、ヘッジの中で並行して投げたフォールバックの結果を受け取る（この呼び出しごとに新しいもの）。
    paid_llm（と key_switch）があれば、無料キーの試行（ヘッジ・429 の間隔を空けた再試行）が最初のチャンクの前に
    429 で尽きたときだけ、有料キーの同じモデルで 1 回試す（stream_with_key_switch）。
    ガードが漏洩を検知したら、LLM の受信をやめ、そのターンのメッセージを定型文に置き換える（ツール呼び出しも
    捨てる）。漏洩した本文が履歴に残らず、そのターンの検索（ツール）へも進まない。
    """
    writer = get_stream_writer()
    guard = StreamingOutputGuard(system_prompt)

    def open_primary() -> Any:
        if paid_llm is None or key_switch is None:
            return _open_stream(llm, messages, hedge, fallback_llm, fallback_name, trace)
        return stream_with_key_switch(
            lambda: _open_stream(llm, messages, hedge, fallback_llm, fallback_name, trace),
            lambda: _open_stream(paid_llm, messages, hedge, fallback_llm, fallback_name, trace),
            switch=key_switch,
            name="Gemini",
        )

    if fallback_llm is None:
        chunks = open_primary()
    else:
        chunks = stream_with_fallback(
            open_primary,
            lambda: fallback_llm.astream(messages),
            name="Gemini",
            fallback_name=fallback_name,
            prefer_fallback=prefer_fallback,
            breaker=breaker,
            on_fallback=on_fallback,
            trace=trace,
        )

    full: AIMessageChunk | None = None
    async with aclosing(chunks):
        async for chunk in chunks:
            full = chunk if full is None else full + chunk
            safe = guard.feed(chunk.text)
            if safe:
                writer({"type": EVENT_TEXT, "text": safe})
            if guard.tripped:
                break
    if full is None:
        raise EmptyStream("Gemini: 応答が空でした")
    rest = guard.finish()  # 検知済み（または、残していた末尾の最後の検査で検知）なら空
    if rest:
        writer({"type": EVENT_TEXT, "text": rest})
    writer({"type": EVENT_TURN_END})
    if guard.tripped:
        return AIMessage(content=OUTPUT_FALLBACK_REPLY, id=full.id)
    return message_chunk_to_message(full)


async def _invoke_reply(
    llm: Any,
    messages: list[BaseMessage],
    hedge: HedgePolicy | None,
    fallback_llm: Any = None,
    fallback_name: str = DEFAULT_FALLBACK_NAME,
    prefer_fallback: bool = False,
    breaker: PrimaryBreaker | None = None,
    on_fallback: Callable[[], None] | None = None,
    paid_llm: Any = None,
    key_switch: KeySwitch | None = None,
) -> AIMessage:
    """LLM の応答を、完成した形で 1 回で受ける（/chat）。引数の意味は `_stream_reply` と同じ。"""

    async def call_on(model: Any) -> AIMessage:
        if hedge is None:
            return await model.ainvoke(messages)
        # /chat（画面は使っていない）は、フォールバックを並行して投げない。主モデルの試行が尽きてから
        # 1 回だけ試す（無応答のときは、試行ごとの上限まで待つ）。並行して投げるのは /chat/stream だけ
        return await hedged_call(lambda: model.ainvoke(messages), hedge, name="Gemini")

    async def call_primary() -> AIMessage:
        if paid_llm is None or key_switch is None:
            return await call_on(llm)
        return await call_with_key_switch(
            lambda: call_on(llm),
            lambda: call_on(paid_llm),
            switch=key_switch,
            name="Gemini",
        )

    if fallback_llm is None:
        return await call_primary()
    return await call_with_fallback(
        call_primary,
        lambda: fallback_llm.ainvoke(messages),
        name="Gemini",
        fallback_name=fallback_name,
        prefer_fallback=prefer_fallback,
        breaker=breaker,
        on_fallback=on_fallback,
    )


class _ModelSetup(NamedTuple):
    """グラフが使う LLM と、遅い・失敗したときの切り替えの方針。意味は `build_graph` の引数と同じ。"""

    llm: BaseChatModel
    # 追質問の検索語の補完に使う LLM。回答の生成だけを切り替えるときも、補完は Gemini のまま
    rewrite_llm: BaseChatModel
    hedge: HedgePolicy | None
    fallback_llm: BaseChatModel | None
    fallback_name: str
    fallback_breaker: PrimaryBreaker | None
    paid_llm: BaseChatModel | None
    key_switch: KeySwitch | None
    retrieval: str | None


def _paid_from_env(key_switch: KeySwitch | None) -> tuple[BaseChatModel | None, KeySwitch | None]:
    """GEMINI_API_KEY_PAID があれば、有料キーの LLM と、切り替えの保持を作る。"""
    paid_llm = create_paid_llm()
    if paid_llm is not None:
        hold = key_switch_hold_seconds()
        key_switch = key_switch or KeySwitch(hold, name="Gemini")
        logger.info(
            "LLM の有料キー: 無料キーが 429 で尽きたときだけ使う（切り替えたあとの %g 秒は、最初から有料キーを使う）",
            hold,
        )
    return paid_llm, key_switch


def _fallback_from_env(
    breaker: PrimaryBreaker | None,
) -> tuple[BaseChatModel | None, str, PrimaryBreaker | None]:
    """GEMINI_FALLBACK_MODEL があれば、フォールバックの LLM・ログに出す名前・主モデルを飛ばす状態を作る。"""
    fallback_llm = create_fallback_llm()
    if fallback_llm is None:
        return None, DEFAULT_FALLBACK_NAME, breaker
    model = llm_fallback_model()
    hold = llm_fallback_hold_seconds()
    if breaker is None and hold > 0:
        breaker = PrimaryBreaker(hold, name="Gemini")
    logger.info(
        "LLM のフォールバック: %s（主モデルの一時的な失敗が続いたときだけ使う。切り替えたあとの %g 秒は、"
        "次の質問でも主モデルを飛ばす）",
        model,
        hold,
    )
    return fallback_llm, f"フォールバックのモデル（{model}）", breaker


def _setup_from_env(
    *,
    hedge: HedgePolicy | None,
    fallback_llm: BaseChatModel | None,
    fallback_breaker: PrimaryBreaker | None,
    paid_llm: BaseChatModel | None,
    key_switch: KeySwitch | None,
    retrieval: str | None,
) -> _ModelSetup:
    """llm を渡さないとき（本番）の構成を、環境変数から決める。渡された値（None 以外）は、そのまま使う。モックなら、環境変数の方針は適用しない。"""
    llm = create_llm()
    rewrite_llm = create_rewrite_llm(llm)
    fallback_name = DEFAULT_FALLBACK_NAME
    if not isinstance(llm, MockChatModel):
        # 回答だけ Workers AI にするときは、ヘッジ・有料キー・フォールバックを使わない（Gemini へ自動では切り替えない）
        workers_ai = answer_backend() == ANSWER_WORKERS_AI
        if workers_ai:
            llm = create_workers_ai_llm(timeout=llm_attempt_timeout_seconds())
            hedge = None
            logger.info("回答の生成: Cloudflare Workers AI（試験用。Gemini へは自動で切り替えない）")
        if retrieval is None:
            retrieval = retrieval_mode()
        if hedge is None and not workers_ai:
            hedge = llm_hedge_policy()
        if paid_llm is None and not workers_ai:
            paid_llm, key_switch = _paid_from_env(key_switch)
        if fallback_llm is None and not workers_ai:
            fallback_llm, fallback_name, fallback_breaker = _fallback_from_env(fallback_breaker)
    return _ModelSetup(
        llm=llm,
        rewrite_llm=rewrite_llm,
        hedge=hedge,
        fallback_llm=fallback_llm,
        fallback_name=fallback_name,
        fallback_breaker=fallback_breaker,
        paid_llm=paid_llm,
        key_switch=key_switch,
        retrieval=retrieval,
    )


def emit_status(config: RunnableConfig, phase: str) -> None:
    # 画面の待機表示のための合図。/chat（ストリームを受けない呼び出し）には流さない
    if (config.get("configurable") or {}).get(STREAM_TOKENS_KEY):
        get_stream_writer()({"type": EVENT_STATUS, "phase": phase})


def _visible_history(messages: list[BaseMessage], config: RunnableConfig) -> list[BaseMessage]:
    """いま見えないグループの検索結果に基づく部分を伏せた会話（範囲が渡されていなければ、何も見えない扱い）。"""
    scope = (config.get("configurable") or {}).get(ACCESS_SCOPE_KEY)
    history, _ = mask_hidden_turns(messages, scope if isinstance(scope, Scope) else Scope.NONE)
    return history


async def guard_input(state: AgentState) -> dict:
    messages = state["messages"]
    last = messages[-1] if messages else None
    # 今ターンの発言だけでなく、まだ回答の付いていない過去の発言も検査する。クライアントの切断などで
    # ターンが入力ガードの前に取り消されると、検査されていない発言が未回答のまま履歴に残り、
    # 次のターンで最後の 1 件だけを検査していると LLM に素通りしてしまうため。
    # 拒否対象の過去の発言は、今ターンの可否にかかわらず伏せ字に差し替える（下記と同じ理由）。
    earlier = [
        HumanMessage(content=REDACTED_USER_TEXT, id=m.id, additional_kwargs=m.additional_kwargs)
        for m in _unanswered_user_messages(messages)
        if m is not last and check_input(m.text) is not None
    ]
    # ツールの実行中に取り消されたターンの、結果の無い tool_calls も外す（同じ id で置換する）
    earlier = [*_repair_dangling_tool_calls(messages), *earlier]
    reason = check_input(last.text) if isinstance(last, HumanMessage) else None
    if reason is None:
        reset = {"guard_reason": None, "fallback_used": False}
        return {"messages": earlier, **reset} if earlier else reset
    # 拒否した発言をそのまま履歴に残すと、後続ターンで LLM に渡って汚染源になる。
    # 一方で履歴から単純に消すと、Human/AI の交互並びが崩れて Gemini が嫌う
    # 「AI が連続する履歴」になる。そこで同じ id で定型の伏せ字に差し替える
    # （add_messages は id が一致するメッセージを置換する）。
    return {
        "messages": [
            *earlier,
            HumanMessage(content=REDACTED_USER_TEXT, id=last.id, additional_kwargs=last.additional_kwargs),
            AIMessage(content=INPUT_REFUSAL_REPLY),
        ],
        "context": "",
        "sources": [],
        "guard_reason": reason,
        "fallback_used": False,
    }


def _number_results(messages: Sequence[BaseMessage]) -> tuple[list[BaseMessage], list[dict], list[dict]]:
    """検索の結果のメッセージの引用番号を通しで数え直し、(メッセージ, 出典, `_text` 付きの項目) を返す。

    引用の番号は、今回の検索（ToolNode の 1 回分。同時に呼ばれた検索は通して数える）の出典の並びの n 番目を指す。
    ツールは番号を 1 から付けるので、ここで数え直す。
    """
    found: list[dict] = []
    raw: list[dict] = []  # 今回の検索結果の項目（`_text` 付き。足す前の結果との重複の判定に使う）
    numbered: list[BaseMessage] = []
    for message in messages:
        artifact = getattr(message, "artifact", None)
        if isinstance(artifact, list) and all(isinstance(item, dict) for item in artifact):
            raw.extend(artifact)
            content = renumber_content(artifact, len(found) + 1)
            # `_text`（数え直し用の本文）は、履歴にも画面にも残さない。ページは LLM に見せず、artifact で画面にだけ渡す
            clean = [{key: value for key, value in item.items() if key != "_text"} for item in artifact]
            update = {"artifact": clean} if content is None else {"artifact": clean, "content": content}
            message = message.model_copy(update=update)
            found.extend(clean)
        numbered.append(message)
    return numbered, found, raw


def _followup_context(state: AgentState, config: RunnableConfig) -> tuple[str, FollowupContext | None]:
    """今ターンの質問と、前の話題に頼る追質問のときだけ、その材料（前の質問・直前の回答・履歴）を返す。頼っていなければ None。"""
    messages = state["messages"]
    question = next((m.text.strip() for m in reversed(messages) if isinstance(m, HumanMessage)), "")
    # 補完の材料も、LLM に渡す履歴と同じく、いま見えないグループに基づく部分を伏せたものを使う
    history = _visible_history(messages, config)
    prior, last_answer = followup.prior_context(
        history, frozenset({REDACTED_USER_TEXT, MASKED_ANSWER_TEXT, MASKED_TOOL_TEXT, INPUT_REFUSAL_REPLY})
    )
    # 挨拶・お礼だけの発言は、短くても前の話題に頼らない。補完の LLM を呼ばない（検索を飛ばすかは CHAT_SMALLTALK_SKIP の別の判断）
    if not prior or is_smalltalk(question) or not followup.needs_completion(question):
        return question, None
    return question, FollowupContext(prior, last_answer, history)


class _ChatNodes:
    """グラフのノードと分岐のうち、LLM・方針・プロンプトを使うもの。

    グラフは使い回されるので、ここにはターンをまたいで変わらない値だけを持つ（リクエストごとの値は、グラフの状態か呼び出しごとの変数に置く）。
    """

    def __init__(self, setup: _ModelSetup) -> None:
        self.setup = setup
        self.direct = setup.retrieval == RETRIEVAL_DIRECT
        self.system_prompt = DIRECT_SYSTEM_PROMPT if self.direct else SYSTEM_PROMPT
        if self.direct:
            logger.info(
                "検索の進め方: 質問ごとに先に検索し、LLM を 1 回呼ぶ（CHAT_RETRIEVAL_MODE=%s で従来に戻せる）",
                RETRIEVAL_AGENT,
            )
        self.llm = setup.llm.bind_tools(TOOLS)
        self.fallback_llm = setup.fallback_llm.bind_tools(TOOLS) if setup.fallback_llm is not None else None
        self.paid_llm = setup.paid_llm.bind_tools(TOOLS) if setup.paid_llm is not None else None
        self.key_switch = setup.key_switch
        if self.paid_llm is not None and self.key_switch is None:
            self.key_switch = KeySwitch(key_switch_hold_seconds(), name="Gemini")
        self.tool_node = ToolNode(TOOLS)
        self.skip_smalltalk = self.direct and skip_smalltalk_search()

    def is_smalltalk_turn(self, state: AgentState) -> bool:
        """このターンが挨拶・お礼だけで、検索を飛ばす設定か（最後の発言が人間の発言で、全体が一覧に一致したときだけ）。"""
        if not self.skip_smalltalk:
            return False
        last = state["messages"][-1] if state["messages"] else None
        return isinstance(last, HumanMessage) and is_smalltalk(last.text)

    def prompt_for(self, state: AgentState) -> str:
        """この履歴に続く返答を作るときのプロンプト。挨拶・お礼だけのターンは検索していないので、「検索は済んでいる」前提の方は使わない。"""
        return SMALLTALK_SYSTEM_PROMPT if self.is_smalltalk_turn(state) else self.system_prompt

    def route_after_guard(self, state: AgentState) -> str:
        if state.get("guard_reason"):
            return END
        if self.direct:
            return "agent" if self.is_smalltalk_turn(state) else "retrieve"
        return "agent"

    async def agent(self, state: AgentState, config: RunnableConfig) -> dict:
        # 直前がツールの結果なら、検索を受けて回答を作る呼び出し。それ以外は、検索が要るかを決める呼び出し
        after_search = bool(state["messages"]) and isinstance(state["messages"][-1], ToolMessage)
        emit_status(config, PHASE_GENERATING if after_search else PHASE_ANALYZING)
        # 過去の質問のうち、いま見えないグループの検索結果に基づく部分は、LLM にも渡さない
        history = _visible_history(state["messages"], config)
        prompt = self.prompt_for(state)
        messages = [SystemMessage(content=prompt), *history]
        served_by_fallback = False

        def mark_fallback() -> None:
            nonlocal served_by_fallback
            served_by_fallback = True

        models = (self.llm, messages, self.setup.hedge, self.fallback_llm, self.setup.fallback_name)
        switching = {
            # 同じ質問の中で先の呼び出しがフォールバックに切り替わっていたら、落ちている主モデルを待たずに始める
            "prefer_fallback": bool(state.get("fallback_used")),
            "breaker": self.setup.fallback_breaker,
            "on_fallback": mark_fallback,
            "paid_llm": self.paid_llm,
            "key_switch": self.key_switch,
        }
        if (config.get("configurable") or {}).get(STREAM_TOKENS_KEY):
            # trace は、この呼び出しの中で、フォールバックを並行して投げたか・採ったか
            reply = await _stream_reply(*models, **switching, trace=FallbackTrace(), system_prompt=prompt)
        else:
            reply = await _invoke_reply(*models, **switching)
        reply = _cap_searches(reply, state["messages"])
        if self.fallback_llm is None:
            return {"messages": [reply]}
        return {"messages": [reply], "fallback_used": served_by_fallback}

    async def run_search(
        self,
        state: AgentState,
        config: RunnableConfig,
        messages: list[BaseMessage],
        carry: Sequence[tuple[dict, str]] = (),
    ) -> dict:
        """messages の最後の AI の tool_calls を実行し、結果のメッセージと、画面・状態に残す値を返す。

        carry は、追質問で足す前の質問の検索結果（出典の項目, 本文）。今回の結果の後ろに、続きの番号で付ける（`evidence.merge_carried`）。
        """
        # 検索対象は、会話の状態（最初の発言で決まり、チェックポイントに残る）から取る。既存の会話を開いたときも、ここで復元される
        tool_config = {
            **config,
            "configurable": {
                **(config.get("configurable") or {}),
                COLLECTION_KEY: state.get("collection"),
                TARGET_KEY: state.get("target"),
            },
        }
        result = await self.tool_node.ainvoke({**state, "messages": messages}, tool_config)
        # 出典・本文は従来どおり、最後の検索だけを残す（見つからなければ空）
        numbered, found, raw = _number_results(result["messages"])
        hit_count = len(found)  # 足す前の結果は数えない（「該当する資料がありません」の判定は、今回の検索だけで行う）
        if carry and numbered and isinstance(numbered[-1], ToolMessage) and isinstance(numbered[-1].content, str):
            content, carried = evidence.merge_carried(numbered[-1].content, raw, carry)
            if carried:
                last = numbered[-1]
                artifact = [*(last.artifact if isinstance(last.artifact, list) else []), *carried]
                numbered[-1] = last.model_copy(update={"content": content, "artifact": artifact})
                found.extend(carried)
        retrieved = "\n\n".join(str(m.content) for m in numbered)
        return {**result, "messages": numbered, "context": retrieved, "sources": found, "hit_count": hit_count}

    async def tools(self, state: AgentState, config: RunnableConfig) -> dict:
        emit_status(config, PHASE_SEARCHING)
        return await self.run_search(state, config, state["messages"])

    async def search_query_for(self, question: str, context: FollowupContext | None, config: RunnableConfig) -> str:
        """今ターンの質問から、検索語を決める。通常は質問そのまま。追質問で前の話題に頼っているときだけ補う。"""
        if context is None:
            return question
        prior, last_answer = context.prior, context.last_answer
        emit_status(config, PHASE_ANALYZING)
        try:
            reply = await asyncio.wait_for(
                self.setup.rewrite_llm.ainvoke(followup.rewrite_messages(question, prior, last_answer)),
                query_rewrite_timeout_seconds(),
            )
            rewritten = followup.parse_rewrite(reply.text)
        except Exception as exc:  # noqa: BLE001 - 補完の失敗で回答を止めない（検索語を前の質問を足したものにする）。取り消しは通る
            logger.warning(
                "追質問の検索語の補完に失敗しました（%s）。前の質問を足した検索語にします", type(exc).__name__
            )
            rewritten = None
        if rewritten:
            logger.info("追質問の検索語: LLM で補完しました")
            return rewritten
        logger.info("追質問の検索語: 前の質問を足しました")
        return followup.rule_query(question, prior)

    async def retrieve(self, state: AgentState, config: RunnableConfig) -> dict:
        """（direct）質問ごとに、LLM を待たずに先に検索する。search_documents の呼び出しと結果を、履歴に残す。"""
        question, context = _followup_context(state, config)
        query = await self.search_query_for(question, context, config)
        # 追質問のときだけ、直前の質問の検索結果（元資料の抜粋）を、今回の根拠セットに足す材料にする。
        # 話題を変える質問・指示語の無い長い質問では足さない（古い根拠を持ち越さない）。履歴は、アクセス制御で伏せた後のもの
        carry = [] if context is None else evidence.previous_evidence(context.history)
        emit_status(config, PHASE_SEARCHING)
        call = AIMessage(
            content="",
            tool_calls=[
                {
                    "name": TOOLS[0].name,
                    "args": {"query": query},
                    "id": f"direct-{uuid.uuid4().hex[:12]}",
                    "type": "tool_call",
                }
            ],
        )
        result = await self.run_search(state, config, [*state["messages"], call], carry)
        return {**result, "messages": [call, *result["messages"]]}

    async def guard_output(self, state: AgentState) -> dict:
        last = state["messages"][-1]
        # 照合の相手は、この返答を作ったときのプロンプト（返答の直前までの履歴で決まる）
        safe = sanitize_output(last.text, self.prompt_for({**state, "messages": state["messages"][:-1]}))
        if safe == last.text:
            return {}
        # 同じ id で置換し、漏れた本文を履歴（次ターンの LLM 入力）にも残さない
        return {"messages": [AIMessage(content=safe, id=last.id)]}


def build_graph(
    llm: BaseChatModel | None = None,
    hedge: HedgePolicy | None = None,
    checkpointer: BaseCheckpointSaver | None = None,
    fallback_llm: BaseChatModel | None = None,
    fallback_breaker: PrimaryBreaker | None = None,
    paid_llm: BaseChatModel | None = None,
    key_switch: KeySwitch | None = None,
    retrieval: str | None = None,
):
    """START -> guard_input -> [retrieve ->] agent -> (tools -> agent)* -> guard_output -> END のグラフを組み立てる。

    retrieval は、検索の進め方。`direct`（本番の既定）は、質問ごとに graph が先に検索して（`retrieve`。追質問で必要なときだけ
    検索語を補う）、LLM を 1 回呼んで回答させる（検索の結果は、履歴では「search_documents の呼び出しと結果」の形で残る。
    アクセス制御の伏せ（`mask_hidden_turns`）が、結果の出典を見るため）。`agent` は従来の、LLM が検索を決める 2 回呼び出し。
    llm を渡したとき（テスト等）は、明示しない限り `agent`。llm を渡さないときは、本物の Gemini なら CHAT_RETRIEVAL_MODE（既定 direct）、
    モック（資料を検索しない）なら `agent`。

    入力ガードが拒否した場合は guard_input から直接 END へ進み、LLM もツールも呼ばない。
    llm を渡さないとき（本番）は、本物の Gemini にだけ環境変数のヘッジ方針（hedge）と、GEMINI_FALLBACK_MODEL の
    フォールバックを適用する。llm を渡したとき（テスト等）は、hedge と fallback_llm を明示しない限り使わない。
    fallback_llm は、主モデルの試行（ヘッジ・再試行）が一時的な失敗で尽きたときに 1 回だけ試す別のモデル。
    ヘッジありのストリーミングでは、最初のヘッジの時刻（最初のチャンクが届かない）に、主モデルの追加の試行の
    代わりにこれを並行して投げ、先に最初のチャンクが届いた方を採る（/chat は並行して投げない）。
    切り替えたあと、同じ質問の中の以降の呼び出しは、フォールバックから始める（常に）。fallback_breaker は、
    切り替えたあと一定時間、次の質問でも主モデルを飛ばすための状態（llm を渡さないとき、
    GEMINI_FALLBACK_HOLD_SECONDS から作る。テスト等は明示しない限り使わない）。
    paid_llm は、無料キーの試行（ヘッジ・再試行）が 429（レート制限）で尽きたときだけ 1 回試す、有料キーの同じモデル。
    切り替えたあと key_switch の保持の間は、最初から有料キーを使う（llm を渡さないとき、GEMINI_API_KEY_PAID が
    あれば作る。保持は GEMINI_KEY_SWITCH_HOLD_SECONDS。テスト等は明示しない限り使わない）。
    checkpointer は会話履歴（thread_id ごとの状態）の保存先。渡さなければプロセス内メモリ（MemorySaver）で、
    再起動で消え、複数のワーカー・インスタンス間では共有されない。
    """
    if llm is None:
        setup = _setup_from_env(
            hedge=hedge,
            fallback_llm=fallback_llm,
            fallback_breaker=fallback_breaker,
            paid_llm=paid_llm,
            key_switch=key_switch,
            retrieval=retrieval,
        )
    else:
        setup = _ModelSetup(
            llm=llm,
            rewrite_llm=llm,
            hedge=hedge,
            fallback_llm=fallback_llm,
            fallback_name=DEFAULT_FALLBACK_NAME,
            fallback_breaker=fallback_breaker,
            paid_llm=paid_llm,
            key_switch=key_switch,
            retrieval=retrieval,
        )
    nodes = _ChatNodes(setup)
    builder = StateGraph(AgentState)
    builder.add_node("guard_input", guard_input)
    builder.add_node("agent", nodes.agent)
    builder.add_node("tools", nodes.tools)
    builder.add_node("guard_output", nodes.guard_output)
    builder.add_edge(START, "guard_input")
    if nodes.direct:
        builder.add_node("retrieve", nodes.retrieve)
        builder.add_conditional_edges(
            "guard_input", nodes.route_after_guard, {"retrieve": "retrieve", "agent": "agent", END: END}
        )
        builder.add_edge("retrieve", "agent")
    else:
        builder.add_conditional_edges("guard_input", nodes.route_after_guard, {"agent": "agent", END: END})
    # ツール呼び出しがあれば tools へ、なければ出力ガードを通して終了
    builder.add_conditional_edges("agent", tools_condition, {"tools": "tools", END: "guard_output"})
    builder.add_edge("tools", "agent")
    builder.add_edge("guard_output", END)
    # thread_id ごとに会話履歴を保持する。既定はプロセス内メモリ
    return builder.compile(checkpointer=checkpointer if checkpointer is not None else MemorySaver())
