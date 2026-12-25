"""取り込み・埋め込み・質問の生成のコマンドの入口を、同じプロセスの中で呼ぶ関数（`sync` と `queue_worker` が使う）。

各モジュールは、呼ぶときに読み込む（設定の確認だけの実行で、使わない依存を読み込まない）。
"""

from collections.abc import Sequence


def call_ingest(argv: Sequence[str]) -> int:
    from app.ingestion.__main__ import main

    return main(argv)


def call_embed(argv: Sequence[str]) -> int:
    from app.ingestion.embed import main

    return main(argv)


def call_suggest(argv: Sequence[str]) -> int:
    from app.ingestion.suggest import main

    return main(argv)
