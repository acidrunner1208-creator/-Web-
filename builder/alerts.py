"""メールで通知した買い目の収支 (各点100円で購入した場合)。成績表示とは別に全点を記録する。"""
from __future__ import annotations

import csv
from pathlib import Path

UNIT = 100
# 実際に買い始めるかを判断する基準 (ユーザーと事前に決めたもの。結果を見てから変えない)
BUY_MIN_POINTS = 1000
BUY_MIN_ROI = 110.0          # 回収率(%) がこれを超える
BUY_MIN_ROI_EX2 = 100.0      # 払戻の大きい2本を除いてもこれを超える
_PAYOUT_KIND = {"tansho": "win", "sanrenpuku": "trio", "sanrentan": "trifecta"}


def ticket_return(key: str, combo: list[int], payouts: dict) -> int:
    """的中なら払戻額 (100円あたり)。同着で払戻が複数あっても組合せで照合する。"""
    for row in payouts.get(_PAYOUT_KIND[key], []):
        same = sorted(row["combo"]) == sorted(combo) if key == "sanrenpuku" else row["combo"] == list(combo)
        if same:
            return row["yen"]
    return 0


def settle_alerts(picks: dict, payouts: dict) -> dict:
    tickets = []
    for bet in picks["alerts"]:
        for t in bet["tickets"]:
            tickets.append({"key": bet["key"], "type": bet["type"], "combo": t["combo"],
                            "prob": t["prob"], "odds": t["odds"], "ev": t["ev"],
                            "prob2": t.get("prob2"), "ev2": t.get("ev2"),
                            "ret": ticket_return(bet["key"], t["combo"], payouts)})
    stake, ret = UNIT * len(tickets), sum(t["ret"] for t in tickets)
    return {"race_id": picks["race_id"], "date": picks["kaisai_date"], "venue": picks.get("venue"),
            "race_number": picks.get("race_number"), "name": picks.get("race_name"),
            "tickets": tickets, "stake": stake, "ret": ret, "profit": ret - stake}


def summarize(entries: list[dict]) -> list[dict]:
    """券種別と合計の収支。expected_hits は推定確率の合計 (実際の的中数と比べて精度を確認する)。"""
    rows = []
    every = [t for e in entries for t in e["tickets"]]
    for label, ts in [(k, [t for t in every if t["type"] == k]) for k in ("単勝", "3連複", "3連単")] + [("合計", every)]:
        if not ts:
            continue
        stake, ret = UNIT * len(ts), sum(t["ret"] for t in ts)
        rows.append({"type": label, "points": len(ts), "stake": stake, "ret": ret, "profit": ret - stake,
                     "roi": ret / stake * 100, "hits": sum(t["ret"] > 0 for t in ts),
                     "expected_hits": sum(t["prob"] for t in ts),
                     "expected_hits2": sum(t["prob2"] for t in ts if t.get("prob2") is not None)})
    return rows


def verdict(entries: list[dict]) -> dict:
    """全通知をまとめて購入開始の基準と照合する (大当たりは除いても投資額は変えない)。"""
    rets = sorted((t["ret"] for e in entries for t in e["tickets"]), reverse=True)
    stake = UNIT * len(rets)
    roi = sum(rets) / stake * 100 if stake else 0.0
    ex2 = sum(rets[2:]) / stake * 100 if stake else 0.0
    return {"points": len(rets), "roi": roi, "roi_ex2": ex2,
            "passed": len(rets) >= BUY_MIN_POINTS and roi > BUY_MIN_ROI and ex2 > BUY_MIN_ROI_EX2}


def write_csv(path: Path, entries: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as f:   # Excel で開けるよう BOM 付き
        w = csv.writer(f)
        w.writerow(["日付", "競馬場", "R", "レース名", "券種", "組合せ", "判定時オッズ", "推定確率", "期待値", "購入額", "払戻", "2段目の確率", "2段目の期待値"])
        for e in entries:
            for t in e["tickets"]:
                w.writerow([e["date"], e["venue"], e["race_number"], e["name"], t["type"],
                            "-".join(map(str, t["combo"])), t["odds"], t["prob"], t["ev"], UNIT, t["ret"],
                            t.get("prob2"), t.get("ev2")])
