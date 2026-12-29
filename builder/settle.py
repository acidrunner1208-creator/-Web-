"""確定レースの結果を取得し、推奨買い目の実績を ledger に記録 + モデルを逐次学習する。

    python -m builder.settle

- `public/data/recommended/*.json` のうち、まだ処理していない過去レースを処理
- 結果が取得できたレースは (成績に載せるかに関わらず) すべて学習モデルに逐次反映
  (`builder.model.update`)
- 成績 (ledger.entries) に反映するのは、発走前に `builder.raceday` が記録した
  注目レースの買い目だけ (`public/data/picks/`)。それ以外は `ledger.excluded` に記録する
- 買い目は各100円で購入したと仮定し、実際の払戻から損益を計算する
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import time
from datetime import date, datetime, timezone
from pathlib import Path

from builder.alerts import settle_alerts, write_csv
from builder.config import get_settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("settle")

UNIT = 100  # 1点あたりの購入額(円)
# 1回の実行で結果処理に使う時間の上限。残りは次回に回す (CI の時間切れで全て失われるのを防ぐ)
BUDGET_MINUTES = float(os.environ.get("SETTLE_BUDGET_MINUTES", "60"))


def _load_json(p: Path, default):
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return default
    return default


def _actual_top3(race) -> list[int]:
    finishers = sorted(
        (e for e in race.entries if e.result_finish_pos and not e.scratched),
        key=lambda e: e.result_finish_pos,
    )
    return [e.horse_number for e in finishers[:3] if e.horse_number]


def _settle_bet(bet: dict, top3: list[int], payouts: dict) -> dict:
    key = bet["key"]
    top3_set = frozenset(top3)
    res = {"key": key, "type": bet["type"], "hit": False, "stake": 0, "ret": 0}

    if key == "tansho":
        picks = [c[0] for c in bet.get("combos", [])] or (bet.get("axis") or bet.get("nums") or [None])[:1]
        res["stake"] = UNIT * len(picks)
        for row in payouts.get("win", []):
            if row["combo"] and row["combo"][0] in picks:
                res["hit"] = True
                res["ret"] = row["yen"]
        return res

    if key == "sanrentan":
        combos = [list(c) for c in bet.get("combos", [])]
        if not combos and bet.get("nums"):          # 旧形式(単点)フォールバック
            combos = [list(bet["nums"])]
        res["stake"] = len(combos) * UNIT
        rows = payouts.get("trifecta", [])
        actual = list(top3)                          # [1着, 2着, 3着]
        if any(c == actual for c in combos):
            res["hit"] = True
            res["ret"] = rows[0]["yen"] if rows else 0
        return res

    if key in ("sanrenpuku", "sanrenpuku_formation", "sanrenpuku_nagashi"):
        if bet.get("combos"):
            combos = {frozenset(c) for c in bet["combos"]}
        elif bet.get("partners"):                    # 旧・軸1頭ながし形式
            axis, partners = bet["axis"][0], bet["partners"]
            combos = {frozenset((axis, a, b))
                      for i, a in enumerate(partners) for b in partners[i + 1:]}
        else:
            combos = set()
        res["stake"] = len(combos) * UNIT
        rows = payouts.get("trio", [])
        if len(top3_set) == 3 and frozenset(top3_set) in combos:
            res["hit"] = True
            res["ret"] = rows[0]["yen"] if rows else 0
        return res
    return res


def settle(out_dir: Path | None = None) -> dict:
    from builder.scraping.netkeiba import fetch_payouts, fetch_race_result

    out_dir = out_dir or get_settings().out_path
    rec_dir = out_dir / "data" / "recommended"
    ledger_path = out_dir / "data" / "ledger.json"
    ledger = _load_json(ledger_path, {"entries": [], "excluded": []})
    excluded = ledger.get("excluded", [])
    excluded_ids = {x["race_id"] for x in excluded}
    processed_ids = {e["race_id"] for e in ledger["entries"]} | excluded_ids
    today = date.today()

    # モデルの学習には、成績に載らないレースも含めて全レースを使う
    new_entries, new_excluded, model_ids = [], [], []
    new_alerts, alert_entries = [], ledger.get("alert_entries", [])
    candidates = 0
    updated = {"updated": 0}
    deadline = time.monotonic() + BUDGET_MINUTES * 60
    pending = [
        rec for f in (rec_dir.glob("*.json") if rec_dir.exists() else [])
        if (rec := _load_json(f, None)) and rec["race_id"] not in processed_ids
    ]
    # 成績に関わる注目レースを先に、その中では古い順に処理する
    pending.sort(key=lambda r: (not r.get("attention"), r.get("kaisai_date", ""), r["race_id"]))
    for i, rec in enumerate(pending):
        if time.monotonic() > deadline:
            log.warning("時間の上限に達したため、残り %d 件は次回に処理します", len(pending) - i)
            break
        try:
            rdate = date.fromisoformat(rec["kaisai_date"])
        except (ValueError, KeyError):
            continue
        if rdate > today:
            continue
        candidates += 1
        try:
            race = fetch_race_result(rec["race_id"])
            top3 = _actual_top3(race)
            if len(top3) < 3:
                # キャッシュされた不完全なページの可能性があるのでキャッシュを
                # 無視して1度だけ取り直す (自己修復)。
                race = fetch_race_result(rec["race_id"], use_cache=False)
                top3 = _actual_top3(race)
            if len(top3) < 3:
                log.warning("result %s: 着順3頭未満 (entries=%d)", rec["race_id"], len(race.entries))
                continue
            payouts = fetch_payouts(rec["race_id"])
            if not payouts:
                payouts = fetch_payouts(rec["race_id"], use_cache=False)
        except Exception as exc:  # noqa: BLE001
            log.warning("result %s: %s: %s", rec["race_id"], type(exc).__name__, exc)
            continue
        if not payouts:
            log.warning("result %s: 払戻が取得できませんでした", rec["race_id"])
            continue

        # 結果が取れたレースは (成績に載るかに関わらず) モデルの学習対象にする。
        model_ids.append(rec["race_id"])
        try:
            from builder.model.update import update_from_races

            res = update_from_races([rec["race_id"]])
            updated = {**res, "updated": updated["updated"] + res.get("updated", 0)}
        except Exception as exc:  # noqa: BLE001
            log.warning("model update failed %s: %s", rec["race_id"], exc)

        # 成績に載せるのは、発走前に記録した注目レースの買い目だけ。
        picks = _load_json(out_dir / "data" / "picks" / f"{rec['race_id']}.json", None)
        # 通知した買い目は、掲載の有無にかかわらず収支を記録する
        if picks and picks.get("alerts"):
            new_alerts.append(settle_alerts(picks, payouts))
        if not picks or not picks.get("bets"):
            new_excluded.append({"race_id": rec["race_id"], "reason": "not_attention"})
            continue

        bets = [_settle_bet(b, top3, payouts) for b in picks["bets"]]
        stake = sum(b["stake"] for b in bets)
        ret = sum(b["ret"] for b in bets)
        new_entries.append({
            "race_id": rec["race_id"], "date": rec["kaisai_date"], "venue": rec.get("venue"),
            "race_number": rec.get("race_number"), "name": rec.get("race_name"),
            "top3": top3, "bets": bets,
            "stake": stake, "ret": ret, "profit": ret - stake,
        })
        log.info("settled %s %s: stake=%d ret=%d profit=%+d",
                 rec["race_id"], rec.get("race_name", ""), stake, ret, ret - stake)

    if new_entries or new_excluded:
        alle = ledger["entries"] + new_entries
        alle.sort(key=lambda e: (e["date"], e["race_id"]))
        cum_s = cum_r = 0
        for e in alle:
            cum_s += e["stake"]
            cum_r += e["ret"]
            e["cum_stake"] = cum_s
            e["cum_ret"] = cum_r
            e["cum_profit"] = cum_r - cum_s
        hit = sum(1 for e in alle if e["profit"] > 0)
        ledger = {
            "updated": datetime.now(timezone.utc).isoformat(),
            "summary": {
                "races": len(alle), "stake": cum_s, "ret": cum_r, "profit": cum_r - cum_s,
                "roi": round(cum_r / cum_s, 4) if cum_s else 0.0, "hit_races": hit,
            },
            "entries": alle,
            "excluded": excluded + new_excluded,
            "alert_entries": sorted(alert_entries + new_alerts, key=lambda e: (e["date"], e["race_id"])),
        }
        ledger_path.parent.mkdir(parents=True, exist_ok=True)
        ledger_path.write_text(json.dumps(ledger, ensure_ascii=False), encoding="utf-8")
        write_csv(out_dir / "data" / "alerts.csv", ledger["alert_entries"])

    not_attn = sum(1 for x in new_excluded if x["reason"] == "not_attention")
    log.info("完了: 結果取得%d件・学習%d件 / 成績反映=%d (注目レース対象外%d件を除外)",
             candidates, len(model_ids), len(new_entries), not_attn)
    return {"settled": len(new_entries), "model": updated, "candidates": candidates,
            "model_updates": len(model_ids), "excluded_not_attention": not_attn}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    r = settle(Path(args.out) if args.out else None)
    log.info("完了: %s", r)


if __name__ == "__main__":
    main()
