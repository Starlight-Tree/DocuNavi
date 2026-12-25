"""環境変数の読み取りの共通部品。ほかの app のモジュールに依存しない。

数値は、未設定・不正値・範囲外を既定値に戻す読み方だけを置く。不正値で起動を失敗させる設定
（検索のフラグ・DB の接続数・アクセス制御など）は、それぞれのモジュールが自分で読む。
"""

import math
import os

# キー未設定とみなす値。.env.example のままコピーされた場合も含める
PLACEHOLDER_KEYS = frozenset({"", "your_api_key_here"})


def env_float(name: str, default: float, *, allow_zero: bool = False) -> float:
    """環境変数 name の小数。未設定・不正値・無限大・NaN・負数は default に戻す。0 は allow_zero のときだけ受け付ける。"""
    try:
        value = float(os.environ.get(name, ""))
    except ValueError:
        return default
    if not math.isfinite(value) or value < 0 or (value == 0 and not allow_zero):
        return default
    return value


def env_int(name: str, default: int) -> int:
    """環境変数 name の 1 以上の整数。未設定・不正値・1 未満は default に戻す。"""
    try:
        value = int(os.environ.get(name, "").strip())
    except ValueError:
        return default
    return value if value >= 1 else default
