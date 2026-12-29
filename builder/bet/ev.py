"""期待値にもとづく買い目選び。

1. 能力モデルの勝率と、単勝オッズから求めた市場の勝率を混ぜる
2. 2着・3着は Harville 式 (人気馬の過大評価を指数で補正) で組合せの確率にする
3. 確率 × オッズ − 1 がしきい値以上の組合せだけを買い目にする
"""
from __future__ import annotations

import json
from itertools import permutations
from pathlib import Path

import numpy as np

from builder import circuit

CONFIG_PATH = circuit.STRATEGY_PATH
BET_LABEL = {"tansho": "単勝", "sanrenpuku": "3連複", "sanrentan": "3連単"}
ODDS_TYPE = {"tansho": 1, "sanrenpuku": 7, "sanrentan": 8}


def load_config(path: Path = CONFIG_PATH) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def market_probs(win_odds: dict[int, float]) -> dict[int, float]:
    inv = {n: 1.0 / o for n, o in win_odds.items() if o and o >= 1.0}
    s = sum(inv.values())
    return {n: v / s for n, v in inv.items()}


def blend_probs(model_p: dict[int, float], market_p: dict[int, float],
                w_model: float, w_market: float) -> dict[int, float]:
    nums = [n for n in market_p if n in model_p]
    logit = np.array([w_model * np.log(max(model_p[n], 1e-6)) + w_market * np.log(market_p[n])
                      for n in nums])
    p = np.exp(logit - logit.max())
    p /= p.sum()
    return dict(zip(nums, (float(x) for x in p)))


def order_probs(p: dict[int, float], lam2: float, lam3: float) -> dict[tuple[int, int, int], float]:
    """(1着, 2着, 3着) の確率。"""
    p2 = {n: v ** lam2 for n, v in p.items()}
    p3 = {n: v ** lam3 for n, v in p.items()}
    s2, s3 = sum(p2.values()), sum(p3.values())
    return {(a, b, c): p[a] * p2[b] / (s2 - p2[a]) * p3[c] / (s3 - p3[a] - p3[b])
            for a, b, c in permutations(p, 3)}


def ticket_probs(p: dict[int, float], lam2: float, lam3: float) -> dict[str, dict[tuple, float]]:
    orders = order_probs(p, lam2, lam3) if len(p) >= 3 else {}
    trio: dict[tuple, float] = {}
    for k, v in orders.items():
        key = tuple(sorted(k))
        trio[key] = trio.get(key, 0.0) + v
    return {"tansho": {(n,): v for n, v in p.items()}, "sanrenpuku": trio, "sanrentan": orders}


def second_probs(pool_odds: dict[tuple, float], base: dict[tuple, float],
                 coefs: list[float]) -> dict[tuple, float]:
    """2段目の見積もり: その券種自体のオッズ (coefs[0]) と単勝からの換算 (coefs[1]) を合成する。

    地方は一部の組しかオッズを取らないため、合計は換算確率の同じ組の合計に合わせる。
    """
    keys = [k for k in base if pool_odds.get(k)]
    if not keys:
        return {}
    inv = np.array([1.0 / pool_odds[k] for k in keys])
    b = np.array([base[k] for k in keys])
    s = coefs[0] * np.log(inv / inv.sum()) + coefs[1] * np.log(np.maximum(b, 1e-12))
    p = np.exp(s - s.max())
    p *= b.sum() / p.sum()
    return dict(zip(keys, (float(x) for x in p)))


def select_bets(probs: dict, odds: dict[str, dict[tuple, float]], config: dict) -> list[dict]:
    """券種ごとに期待値がしきい値以上の組合せを、期待値の高い順に上限点数まで選ぶ。"""
    out = []
    for key, rule in config["bets"].items():
        picks = []
        for combo, prob in probs.get(key, {}).items():
            o = odds.get(key, {}).get(combo)
            if not o or prob < rule["min_prob"] or o > rule.get("max_odds", 1e9):
                continue
            ev = prob * o - 1.0
            if ev >= rule["min_ev"]:
                picks.append((ev, prob, o, combo))
        picks.sort(reverse=True)
        picks = picks[: rule["max_points"]]
        if picks:
            out.append({
                "key": key, "type": BET_LABEL[key],
                "combos": [list(c) for _, _, _, c in picks],
                "tickets": [{"combo": list(c), "prob": round(pr, 4), "odds": o, "ev": round(ev, 3)}
                            for ev, pr, o, c in picks],
            })
    return out
