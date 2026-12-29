"""騎手・調教師・コース別枠順の成績 (確定結果から積み上げる集計値)。

予測時点より前の結果だけを使うこと。`add` はそのレースの特徴量を作った後に呼ぶ。
"""
from __future__ import annotations

import json
from pathlib import Path

from builder import circuit

STATS_PATH = circuit.STATE_DIR / "stats.json"

EXTRA_FEATURES = ["jockey_rate", "trainer_rate", "draw_bias"]
BASE_TOP3 = 0.22      # 3着内率の全体平均の目安 (少数サンプルはここへ寄せる)
PRIOR_N = 30          # 平均へ寄せる強さ (騎手・調教師)
PRIOR_DRAW_N = 100    # 同 (コース×枠)


def _rate(rec: list[int] | None, prior_n: int) -> float:
    n, top3 = rec or (0, 0)
    return (top3 + BASE_TOP3 * prior_n) / (n + prior_n)


class Stats:
    def __init__(self, data: dict | None = None) -> None:
        data = data or {}
        self.jockey: dict = data.get("jockey", {})
        self.trainer: dict = data.get("trainer", {})
        self.draw: dict = data.get("draw", {})

    @classmethod
    def load(cls, path: Path = STATS_PATH) -> "Stats":
        if not path.exists():
            return cls()
        return cls(json.loads(path.read_text(encoding="utf-8")))

    def save(self, path: Path = STATS_PATH) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(
            {"jockey": self.jockey, "trainer": self.trainer, "draw": self.draw},
            ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    def features(self, jockey_id, trainer_id, venue, surface, draw) -> dict:
        course = f"{venue}|{surface}|{draw}"
        return {
            "jockey_rate": _rate(self.jockey.get(jockey_id or ""), PRIOR_N),
            "trainer_rate": _rate(self.trainer.get(trainer_id or ""), PRIOR_N),
            "draw_bias": _rate(self.draw.get(course), PRIOR_DRAW_N) - BASE_TOP3,
        }

    def add(self, venue, surface, runners: list[tuple]) -> None:
        """runners: [(jockey_id, trainer_id, draw, finish_pos), ...]"""
        for jockey_id, trainer_id, draw, pos in runners:
            if not pos:
                continue
            hit = int(pos <= 3)
            for table, key in ((self.jockey, jockey_id), (self.trainer, trainer_id),
                               (self.draw, f"{venue}|{surface}|{draw}" if draw else None)):
                if key:
                    n, t = table.get(key, (0, 0))
                    table[key] = [n + 1, t + hit]
