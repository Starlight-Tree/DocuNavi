"""LLM のクライアントを作る関数と、環境変数で決まる設定の読み取り（ヘッジ・フォールバック・有料キー・検索の進め方）。

グラフの組み立ては graph.py。以前からの `from app.agents.graph import …` も、同じ名前で読める。
"""

import logging
import math
import os
from typing import Any

from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_google_genai import ChatGoogleGenerativeAI

from app.agents.resilience import HedgePolicy, paid_api_key

# ロガー名は、graph.py にあったときの `app.agents.graph` のまま（ログに出る名前を変えない）
logger = logging.getLogger("app.agents.graph")

# .env.example のままコピーされた場合もキー未設定として扱う
_PLACEHOLDER_KEYS = {"", "your_api_key_here"}
# モックモード（GEMINI_API_KEY が未設定）の固定の返答。資料の検索も回答もしない（DB も API も使わずに、画面と API の動きだけを確かめるためのもの）
MOCK_REPLY = (
    "【モックモード】GEMINI_API_KEY が未設定のため、資料の検索と回答は行いません。"
    "これは画面と API の動作確認用の固定の返答です。資料に基づく回答を得るには、GEMINI_API_KEY と DATABASE_URL を設定してください。"
)


DEFAULT_MODEL = "gemini-3.1-flash-lite"
_TRUTHY = {"1", "true", "yes", "on"}

# Gemini は速い回（1〜3 秒）と極端に遅い回（20 秒超・無応答）が混在することがある。
# 既定のまま（試行ごとの上限なし・最大 6 回試行・指数バックオフ）だと、止まった 1 回を待ち続けて
# /chat 全体の上限（LLM_TIMEOUT_SECONDS）に達してしまう。そこで、遅い呼び出しは待たずに追加の試行を
# 投げ（ヘッジ）、最初に成功したものを採る。試行ごとの上限は、ヘッジあり（既定）なら長め、
# ヘッジなし（逐次の再試行）なら短めのほうが成功率が高いと見ている（2026-10 に実 API で観測した
# 少数のサンプルとシミュレーションに基づく目安。モデルや時間帯で変わるので環境変数で調整できる）。
DEFAULT_LLM_HEDGE_DELAY_SECONDS = 8.0
DEFAULT_LLM_ATTEMPT_TIMEOUT_SECONDS = 30.0  # ヘッジあり
DEFAULT_LLM_ATTEMPT_TIMEOUT_SECONDS_SEQUENTIAL = 15.0  # ヘッジなし（LLM_HEDGE_DELAY_SECONDS=0）
DEFAULT_LLM_MAX_ATTEMPTS = 3
DEFAULT_FALLBACK_HOLD_SECONDS = 60.0
# 最初のチャンクを待つ総時間の上限（ヘッジ・再試行・フォールバックを含む、LLM の 1 回の呼び出しあたり）。0 で上限なし。
# 20 秒は実測した値ではなく、通常の 1〜5 秒と、主モデルが落ちている間の 14〜60 秒（2026-11-04 の本番ログ）の間に置いた暫定値
DEFAULT_LLM_FIRST_CHUNK_DEADLINE_SECONDS = 20.0
# 追質問の検索語の補完（LLM の短い 1 回）を待つ上限。超えたら前の質問を足した検索語にする。
# 3 秒は、2026-11-09 の実測（Vertex AI、補完 11 回）の最大 1.37 秒に、約 2 倍の余裕を見た値
DEFAULT_QUERY_REWRITE_TIMEOUT_SECONDS = 3.0

# 1 回の質問で検索できる最大回数（`direct` の最初の検索を含む）。LangGraph の再帰の上限は既定で 10007 なので、
# モデルがツールを呼び続けると、1 回の質問が LLM_TIMEOUT_SECONDS（60 秒）まで検索と LLM の呼び出しを繰り返してしまう
DEFAULT_MAX_SEARCHES_PER_TURN = 2

RETRIEVAL_DIRECT = "direct"  # 質問ごとに、graph が先に検索して LLM を 1 回呼ぶ（既定）
RETRIEVAL_AGENT = "agent"  # 従来: LLM が検索するかを決め（1 回目）、結果を受けて回答する（2 回目）
_THINKING_LEVELS = frozenset({"minimal", "low", "medium", "high"})


def use_vertex_ai() -> bool:
    """GOOGLE_GENAI_USE_VERTEXAI（google-genai SDK 標準の変数名）が真なら Vertex AI を使う。

    Vertex AI は API キーではなく ADC（Cloud Run ならサービスアカウント）で認証する。
    """
    return os.environ.get("GOOGLE_GENAI_USE_VERTEXAI", "").strip().lower() in _TRUTHY


def is_mock_mode() -> bool:
    """本物の LLM の認証情報が無ければモックモード。

    Vertex AI が有効ならキーが無くても本物の LLM を使う。そうでなければ GEMINI_API_KEY が
    未設定（またはテンプレートのまま）のときにモックになる。
    """
    if use_vertex_ai():
        return False
    return os.environ.get("GEMINI_API_KEY", "").strip() in _PLACEHOLDER_KEYS


class MockChatModel(BaseChatModel):
    """API キーなしで動かすための擬似 LLM。ツールを呼ばず、いつも固定の返答（MOCK_REPLY）を返す。"""

    @property
    def _llm_type(self) -> str:
        return "mock-zahard"

    def bind_tools(self, tools: Any, **kwargs: Any) -> "MockChatModel":
        # ツールは呼ばないので、バインドは不要
        return self

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=MOCK_REPLY))])


def llm_hedge_delay_seconds() -> float:
    """LLM_HEDGE_DELAY_SECONDS（既定 8）。この秒数たっても LLM が応答しなければ、追加の試行を投げる。

    0 でヘッジを無効にする（失敗時の再試行だけ SDK に任せる）。不正値・負数は既定値に戻す。
    """
    try:
        value = float(os.environ.get("LLM_HEDGE_DELAY_SECONDS", ""))
    except ValueError:
        return DEFAULT_LLM_HEDGE_DELAY_SECONDS
    return value if math.isfinite(value) and value >= 0 else DEFAULT_LLM_HEDGE_DELAY_SECONDS


def llm_attempt_timeout_seconds() -> float:
    """LLM_ATTEMPT_TIMEOUT_SECONDS。LLM への 1 回の試行を待つ上限秒数。

    未設定・不正値・0 以下のときは、ヘッジありなら 30、ヘッジなしなら 15。
    """
    default = (
        DEFAULT_LLM_ATTEMPT_TIMEOUT_SECONDS
        if llm_hedge_delay_seconds() > 0
        else DEFAULT_LLM_ATTEMPT_TIMEOUT_SECONDS_SEQUENTIAL
    )
    try:
        value = float(os.environ.get("LLM_ATTEMPT_TIMEOUT_SECONDS", ""))
    except ValueError:
        return default
    return value if math.isfinite(value) and value > 0 else default


def llm_max_attempts() -> int:
    """LLM_MAX_ATTEMPTS（既定 3）。1 回の LLM 呼び出しで投げる試行の最大数（最初の 1 回を含む）。

    ヘッジが有効ならヘッジと再試行を合わせた本数、無効なら SDK の再試行回数。1 なら再試行しない。

    不正値・1 未満は既定値に戻す（SDK は 0 を「既定の 5 回」と解釈するため、0 は渡さない）。
    """
    try:
        value = int(os.environ.get("LLM_MAX_ATTEMPTS", "").strip())
    except ValueError:
        return DEFAULT_LLM_MAX_ATTEMPTS
    return value if value >= 1 else DEFAULT_LLM_MAX_ATTEMPTS


def _with_retry_policy(llm: ChatGoogleGenerativeAI) -> ChatGoogleGenerativeAI:
    """試行ごとのタイムアウトと最大試行回数を設定する。

    ヘッジが有効なら再試行は hedged_call（graph のエージェントノード）が担うので、SDK の再試行は
    切る（max_retries=1）。二重に再試行すると、1 回の呼び出しで投げる本数が掛け算で増えてしまう。
    ヘッジが無効なら、タイムアウトした試行も含めて SDK が再試行する（バックオフは約 1〜3 秒）。
    /chat 全体の上限 LLM_TIMEOUT_SECONDS はこの外側で別に効く。

    注意: ヘッジが有効なとき、このクライアントは build_graph() が hedged_call 越しに呼ぶ前提の設定になる。
    build_graph(create_llm()) のように llm を渡して使うと、ヘッジも SDK の再試行も無い（hedge を明示する）。
    試行のタイムアウトは httpx の段階ごと（接続・送信・受信）の上限で、本文が少しずつ届く応答までは切らない。
    """
    llm.timeout = llm_attempt_timeout_seconds()
    llm.max_retries = 1 if llm_hedge_delay_seconds() > 0 else llm_max_attempts()
    return llm


def llm_first_chunk_deadline_seconds() -> float | None:
    """LLM_FIRST_CHUNK_DEADLINE_SECONDS（既定 20）。最初のチャンクを待つ総時間の上限。0 で上限なし（None）。不正値・負数は既定値に戻す。"""
    try:
        value = float(os.environ.get("LLM_FIRST_CHUNK_DEADLINE_SECONDS", ""))
    except ValueError:
        return DEFAULT_LLM_FIRST_CHUNK_DEADLINE_SECONDS
    if not math.isfinite(value) or value < 0:
        return DEFAULT_LLM_FIRST_CHUNK_DEADLINE_SECONDS
    return value or None


def max_searches_per_turn() -> int:
    """LLM_MAX_SEARCHES（既定 2）。1 回の質問で検索できる最大回数（最初の検索を含む。`direct` なら再検索は 1 回まで）。不正値・1 未満は既定値に戻す。"""
    try:
        value = int(os.environ.get("LLM_MAX_SEARCHES", "").strip())
    except ValueError:
        return DEFAULT_MAX_SEARCHES_PER_TURN
    return value if value >= 1 else DEFAULT_MAX_SEARCHES_PER_TURN


def llm_early_fallback() -> bool:
    """LLM_EARLY_FALLBACK（既定 on）。主モデルの一時的な失敗のあと、主モデルを再試行せず、すぐフォールバックを投げる。"""
    return os.environ.get("LLM_EARLY_FALLBACK", "").strip().lower() not in {"0", "false", "no", "off"}


def llm_hedge_policy() -> HedgePolicy | None:
    """環境変数から組み立てたヘッジの方針。LLM_HEDGE_DELAY_SECONDS=0 なら None（ヘッジなし）。"""
    delay = llm_hedge_delay_seconds()
    if delay <= 0:
        return None
    return HedgePolicy(
        hedge_delay=delay,
        max_attempts=llm_max_attempts(),
        early_fallback=llm_early_fallback(),
        deadline=llm_first_chunk_deadline_seconds(),
    )


def _thinking_kwargs(variable: str) -> dict[str, str]:
    """`_create_gemini` へ渡す thinking_level（未設定なら空。引数を増やさず、従来の呼び出しの形のままにする）。"""
    level = llm_thinking_level(variable)
    return {} if level is None else {"thinking_level": level}


ANSWER_GEMINI = "gemini"
ANSWER_WORKERS_AI = "workers_ai"


def answer_backend() -> str:
    """CHAT_ANSWER_BACKEND（既定 gemini）。`workers_ai` で、回答の生成だけを Cloudflare Workers AI（Qwen3）に切り替える試験用の設定。

    検索（質問の埋め込みを含む）・履歴・ガードは変わらない。Gemini へ自動では戻さない。不正な値は、黙って既定に戻さず失敗させる
    （回答の送り先を取り違えないため）。
    """
    value = os.environ.get("CHAT_ANSWER_BACKEND", "").strip().lower()
    if value in {"", ANSWER_GEMINI}:
        return ANSWER_GEMINI
    if value == ANSWER_WORKERS_AI:
        return value
    raise ValueError(f"CHAT_ANSWER_BACKEND は {ANSWER_GEMINI} か {ANSWER_WORKERS_AI} にしてください")


def skip_smalltalk_search() -> bool:
    """CHAT_SMALLTALK_SKIP（既定 off）。on なら、挨拶・お礼だけの発言（`smalltalk.is_smalltalk`）のとき検索を飛ばして答える（direct のみ）。

    既定は off（従来どおり、どの発言でも先に検索する）。回答の質を確かめてから on にする。
    """
    return os.environ.get("CHAT_SMALLTALK_SKIP", "").strip().lower() in _TRUTHY


def retrieval_mode() -> str:
    """CHAT_RETRIEVAL_MODE（既定 direct）。`agent` で従来の「LLM が検索を決める 2 回呼び出し」に戻す。それ以外の値は既定に戻す。"""
    value = os.environ.get("CHAT_RETRIEVAL_MODE", "").strip().lower()
    return RETRIEVAL_AGENT if value == RETRIEVAL_AGENT else RETRIEVAL_DIRECT


def query_rewrite_timeout_seconds() -> float:
    """LLM_QUERY_REWRITE_TIMEOUT_SECONDS（既定 3）。追質問の検索語の補完を待つ上限。不正値・0 以下は既定値に戻す。"""
    try:
        value = float(os.environ.get("LLM_QUERY_REWRITE_TIMEOUT_SECONDS", ""))
    except ValueError:
        return DEFAULT_QUERY_REWRITE_TIMEOUT_SECONDS
    return value if math.isfinite(value) and value > 0 else DEFAULT_QUERY_REWRITE_TIMEOUT_SECONDS


def llm_thinking_level(variable: str) -> str | None:
    """GEMINI_THINKING_LEVEL（主モデル）/ GEMINI_FALLBACK_THINKING_LEVEL（フォールバック）。minimal・low・medium・high のどれか。

    未設定（既定）なら送らず、モデルの既定のまま。値の不正は無視する（どのモデルがどの値に対応するかは、実 API で確かめるまで未確認）。
    """
    value = os.environ.get(variable, "").strip().lower()
    if not value:
        return None
    if value not in _THINKING_LEVELS:
        logger.warning(
            "%s の値が不正です（%s のどれかにしてください）。送りません", variable, "・".join(sorted(_THINKING_LEVELS))
        )
        return None
    return value


def _create_gemini(model: str, api_key: str | None = None, thinking_level: str | None = None) -> ChatGoogleGenerativeAI:
    """Vertex AI（ADC）または Gemini API キーで、指定したモデルのクライアントを作る（モックの判定は呼び出し側）。

    temperature は渡さない。Gemini 3 系は既定の 1.0 のままにするのが公式の推奨で（1.0 未満はループや性能低下の
    恐れ）、gemini-3.5-flash-lite 以降は指定しても無視される。langchain-google-genai は Gemini 3 以降で
    未指定なら temperature を送らない（Gemini 3 より前のモデルではライブラリの既定 0.7 になる）。
    thinking_level は指定されたときだけ渡す（未指定ならモデルの既定。`llm_thinking_level`）。
    """
    kwargs: dict[str, Any] = {}
    if thinking_level is not None:
        kwargs["thinking_level"] = thinking_level
    if use_vertex_ai():
        if project := os.environ.get("GOOGLE_CLOUD_PROJECT", "").strip():
            kwargs["project"] = project
        if location := os.environ.get("GOOGLE_CLOUD_LOCATION", "").strip():
            kwargs["location"] = location
        return _with_retry_policy(ChatGoogleGenerativeAI(model=model, vertexai=True, **kwargs))
    return _with_retry_policy(
        ChatGoogleGenerativeAI(model=model, google_api_key=api_key or os.environ["GEMINI_API_KEY"], **kwargs)
    )


def create_llm() -> BaseChatModel:
    """Vertex AI（ADC）または Gemini API キーがあれば Gemini、なければモックを返す。

    モデル名は GEMINI_MODEL で差し替えられる（Vertex AI はリージョンごとに提供モデルが違うため）。
    Vertex AI のプロジェクト・ロケーションは GOOGLE_CLOUD_PROJECT / GOOGLE_CLOUD_LOCATION を使い、
    未設定なら SDK が ADC やメタデータサーバーから解決する。
    試行ごとのタイムアウトと再試行回数は LLM_ATTEMPT_TIMEOUT_SECONDS / LLM_MAX_ATTEMPTS。
    """
    if is_mock_mode():
        return MockChatModel()
    return _create_gemini(
        os.environ.get("GEMINI_MODEL", "").strip() or DEFAULT_MODEL,
        **_thinking_kwargs("GEMINI_THINKING_LEVEL"),
    )


def create_rewrite_llm(answer_llm: BaseChatModel) -> BaseChatModel:
    """追質問の検索語の補完に使う LLM。GEMINI_THINKING_LEVEL を渡さない（モデルの既定）。

    補完は待つ上限が短い（LLM_QUERY_REWRITE_TIMEOUT_SECONDS、既定 3 秒）ので、回答のために思考を上げても、
    補完まで遅くならないようにする。思考の指定が無い・モックのときは、回答と同じ LLM をそのまま使う。
    """
    if isinstance(answer_llm, MockChatModel) or llm_thinking_level("GEMINI_THINKING_LEVEL") is None:
        return answer_llm
    return _create_gemini(os.environ.get("GEMINI_MODEL", "").strip() or DEFAULT_MODEL)


def create_paid_llm() -> BaseChatModel | None:
    """無料キーが 429 で尽きたときに 1 回だけ試す、有料キー（GEMINI_API_KEY_PAID）の同じモデルのクライアント。使わないときは None。

    GEMINI_API_KEY_PAID が空・モックモード・Vertex AI（キーを使わない）のときは None。モデルも履歴も主キーと同じなので、
    別モデルへのフォールバックと違い、履歴（thought signature）の引き継ぎの問題はない。
    """
    key = paid_api_key()
    if not key or is_mock_mode() or use_vertex_ai():
        return None
    return _create_gemini(
        os.environ.get("GEMINI_MODEL", "").strip() or DEFAULT_MODEL,
        api_key=key,
        **_thinking_kwargs("GEMINI_THINKING_LEVEL"),
    )


def llm_fallback_model() -> str:
    """GEMINI_FALLBACK_MODEL。空（既定）ならフォールバックしない。"""
    return os.environ.get("GEMINI_FALLBACK_MODEL", "").strip()


def llm_fallback_hold_seconds() -> float:
    """GEMINI_FALLBACK_HOLD_SECONDS（既定 60）。フォールバックに切り替えたあと、主モデルを飛ばす秒数。

    0 で無効（毎回、主モデルから試す。同じ質問の中でフォールバックを覚えるのは、これとは別に常に効く）。
    不正値・負数は既定値に戻す。
    """
    try:
        value = float(os.environ.get("GEMINI_FALLBACK_HOLD_SECONDS", ""))
    except ValueError:
        return DEFAULT_FALLBACK_HOLD_SECONDS
    return value if math.isfinite(value) and value >= 0 else DEFAULT_FALLBACK_HOLD_SECONDS


def create_fallback_llm() -> BaseChatModel | None:
    """主モデルが一時的な失敗を続けたときに 1 回だけ試す、別モデルのクライアント。使わないときは None。

    GEMINI_FALLBACK_MODEL が空・モックモード・主モデルと同じ名前のときは None（同じモデルへ投げ直しても意味が
    ない）。接続の設定（キー・Vertex AI・タイムアウト）は主モデルと同じ。履歴は主モデルのものをそのまま渡す。
    """
    model = llm_fallback_model()
    if not model or is_mock_mode():
        return None
    if model == (os.environ.get("GEMINI_MODEL", "").strip() or DEFAULT_MODEL):
        return None
    return _create_gemini(model, **_thinking_kwargs("GEMINI_FALLBACK_THINKING_LEVEL"))
