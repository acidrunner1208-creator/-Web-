"""中央 (jra) と地方 (nar) の切り替え。環境変数 CIRCUIT=nar で地方競馬版になる。

プロセスごとにどちらか一方を扱う (学習データ・モデル・成績・出力先はすべて別)。
"""
from __future__ import annotations

import os
from pathlib import Path

CIRCUIT = os.environ.get("CIRCUIT", "jra").strip().lower() or "jra"
if CIRCUIT not in ("jra", "nar"):
    raise ValueError(f"CIRCUIT は jra か nar: {CIRCUIT!r}")
IS_NAR = CIRCUIT == "nar"
LABEL = "地方競馬" if IS_NAR else "中央競馬"

HOST = "https://nar.netkeiba.com" if IS_NAR else "https://race.netkeiba.com"
URL_BASE = "/nar" if IS_NAR else ""           # サイト内のリンクの接頭辞
SUFFIX = "_nar" if IS_NAR else ""

_BUILDER = Path(__file__).parent
STATE_DIR = _BUILDER / "model" / f"state{SUFFIX}"
STORE_PATH = _BUILDER / "data" / f"horse_store{SUFFIX}.json.gz"
STRATEGY_PATH = _BUILDER / "bet" / f"strategy{SUFFIX}.json"

# ばんえい (帯広 65) はそりを引く別競技なので対象外
EXCLUDED_VENUE_CODES = {"65"} if IS_NAR else set()
NAR_VENUES = {
    "30": "門別", "35": "盛岡", "36": "水沢", "42": "浦和", "43": "船橋", "44": "大井",
    "45": "川崎", "46": "金沢", "47": "笠松", "48": "名古屋", "50": "園田", "51": "姫路",
    "54": "高知", "55": "佐賀", "65": "帯広",
}
