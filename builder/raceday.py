"""開催日に、各レースの発走直前オッズで期待値を計算して注目レースを決める。

    python -m builder.raceday

- 対象は当日の予測済みレース (`public/data/races/*.json`)
- 発走 LEAD_MINUTES 分前にオッズを取得し、期待値がしきい値以上の買い目を記録する
- 記録 (`public/data/picks/{race_id}.json`) は一度作ったら書き換えない (成績の根拠)
- 期待値の条件を満たす買い目があるレースだけが「注目レース」(0件の日もある)
"""
from __future__ import annotations

import json
import logging
import os
import subprocess
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from builder import circuit, notify
from builder.bet.ev import (ODDS_TYPE, blend_probs, load_config, market_probs, second_probs,
                            select_bets, ticket_probs)
from builder.config import get_settings
from builder.scraping.odds import fetch_odds

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("raceday")

JST = timezone(timedelta(hours=9))
LEAD_MINUTES = 10        # 発走の何分前に判定するか (購入する時間を残す)
MIN_LEAD_MINUTES = 2     # これより発走が近いレースは判定しない
EARLY_MINUTES = 30       # オッズの動きを記録する最初の時点
EARLY_LIMIT = 20         # これより発走が近ければ最初の記録はしない
NAR_AXES = 4             # 地方の3連系オッズは軸馬ごとの取得になるため上位馬だけ見る


def start_of(race: dict) -> datetime | None:
    try:
        return datetime.fromisoformat(
            f"{race['kaisai_date']}T{race['start_time'].zfill(5)}").replace(tzinfo=JST)
    except (KeyError, TypeError, ValueError, AttributeError):
        return None


def _read(p: Path) -> dict | None:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def todays_races(out: Path, now: datetime) -> list[tuple[datetime, dict]]:
    races = []
    for f in (out / "data" / "races").glob("*.json"):
        r = _read(f)
        if r and r.get("kaisai_date") == now.date().isoformat() and (s := start_of(r)):
            races.append((s, r))
    return sorted(races, key=lambda x: (x[0], x[1]["race_id"]))


def judge(race: dict, config: dict) -> dict | None:
    """発走前オッズから買い目を選ぶ。オッズや能力値が無ければ None。"""
    model_p = {h["num"]: h["p_model"] for h in race["horses"] if h.get("p_model")}
    if len(model_p) < 3:
        return None
    rid = race["race_id"]
    win = {k[0]: v for k, v in fetch_odds(rid, ODDS_TYPE["tansho"]).items()}
    if len(win) < 3:
        return None
    probs = blend_probs(model_p, market_probs(win), config["w_model"], config["w_market"])
    tickets = ticket_probs(probs, config["lambda2"], config["lambda3"])
    odds = {"tansho": {(n,): o for n, o in win.items()}}
    axes = sorted(probs, key=probs.get, reverse=True)[:NAR_AXES]
    notify_rules = config.get("notify_bets") or config["bets"]
    for key in {**config["bets"], **notify_rules}:
        if key != "tansho":
            odds[key] = fetch_odds(rid, ODDS_TYPE[key], axes=axes)
    names = {h["num"]: h["name"] for h in race["horses"]}
    bets = select_bets(tickets, odds, config)
    # 通知は期待値の基準だけを +10% にする (的中率の下限などは掲載と同じ)
    alerts = select_bets(tickets, odds, {"bets": {k: {**v, "min_ev": notify.MIN_EV}
                                                  for k, v in notify_rules.items()}})
    for bet in alerts:       # 2段目の見積もりを併記する
        coefs = config.get("second", {}).get(bet["key"])
        if not coefs:
            continue
        p2 = second_probs(odds[bet["key"]], tickets[bet["key"]], coefs)
        for t in bet["tickets"]:
            prob = p2.get(tuple(t["combo"]))
            if prob is not None:
                t["prob2"], t["ev2"] = round(prob, 4), round(prob * t["odds"] - 1.0, 3)
    return {
        "win_odds": {str(n): o for n, o in win.items()},
        **{k: race.get(k) for k in ("race_id", "kaisai_date", "venue", "race_number",
                                    "race_name", "start_time")},
        "checked_at": datetime.now(JST).isoformat(timespec="seconds"),
        "names": {str(n): names.get(n) for b in bets + alerts for c in b["combos"] for n in c},
        "bets": bets,
        "alerts": alerts,
    }


def record_odds(path: Path, label: str, win: dict) -> None:
    """単勝オッズの時点記録 (後でオッズの動きを検証するため)。"""
    data = _read(path) or {}
    data[label] = {"at": datetime.now(JST).isoformat(timespec="seconds"),
                   "win": {str(n): o for n, o in win.items()}}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def write_summary(out: Path) -> None:
    """画面表示用: 直近の注目レース一覧。"""
    since = (datetime.now(JST) - timedelta(days=7)).date().isoformat()
    picks = [p for f in (out / "data" / "picks").glob("*.json") if (p := _read(f))]
    recent = sorted((p for p in picks if p["kaisai_date"] >= since and p["bets"]),
                    key=lambda p: (p["kaisai_date"], p.get("start_time") or "", p["race_id"]))
    (out / "data" / "picks.json").write_text(
        json.dumps({"updated": datetime.now(JST).isoformat(timespec="seconds"), "races": recent},
                   ensure_ascii=False), encoding="utf-8")


def _sync(command: str | None) -> None:
    if command and subprocess.run(command, shell=True).returncode != 0:  # noqa: S602
        log.warning("コマンド失敗: %s", command)


def run(max_minutes: float = 330) -> int:
    out = get_settings().out_path
    config = load_config()
    pick_dir = out / "data" / "picks"
    pick_dir.mkdir(parents=True, exist_ok=True)
    deadline = datetime.now(JST) + timedelta(minutes=max_minutes)
    pull, publish = os.environ.get("RACEDAY_PULL"), os.environ.get("RACEDAY_PUBLISH")
    odds_dir = circuit.STATE_DIR / "odds_log"
    skipped: set[str] = set()
    early_done: set[str] = set()
    judged = 0
    while True:
        _sync(pull)
        now = datetime.now(JST)
        todo = [(s, r) for s, r in todays_races(out, now)
                if r["race_id"] not in skipped
                and not (pick_dir / f"{r['race_id']}.json").exists()
                and s - now >= timedelta(minutes=MIN_LEAD_MINUTES)]
        if not todo:
            break
        events = []
        for start, r in todo:
            rid = r["race_id"]
            if (rid not in early_done and not (odds_dir / f"{rid}.json").exists()
                    and start - now >= timedelta(minutes=EARLY_LIMIT)):
                events.append((start - timedelta(minutes=EARLY_MINUTES), "early", start, r))
            events.append((start - timedelta(minutes=LEAD_MINUTES), "judge", start, r))
        wake, kind, _, race = min(events, key=lambda e: (e[0], e[2], e[3]["race_id"]))
        if wake > deadline:
            log.info("残りは次の実行に任せます")
            break
        if wake > now:
            time.sleep((wake - now).total_seconds())
            continue  # 予測が更新されているかもしれないので読み直す
        log_path = odds_dir / f"{race['race_id']}.json"
        if kind == "early":
            early_done.add(race["race_id"])
            try:
                win = {k[0]: v for k, v in fetch_odds(race["race_id"], ODDS_TYPE["tansho"]).items()}
                if win:
                    record_odds(log_path, "t30", win)
            except Exception as exc:  # noqa: BLE001
                log.warning("%s: %s", race["race_id"], exc)
            continue
        try:
            result = judge(race, config)
        except Exception as exc:  # noqa: BLE001
            log.warning("%s: %s", race["race_id"], exc)
            result = None
        if result is None:
            skipped.add(race["race_id"])
            continue
        record_odds(log_path, "t10", result.pop("win_odds"))
        (pick_dir / f"{race['race_id']}.json").write_text(
            json.dumps(result, ensure_ascii=False), encoding="utf-8")
        judged += 1
        if result["alerts"] and config.get("send_mail", True):   # サイト反映より先に送る
            notify.send(*notify.race_mail(result))
        log.info("%s%sR: 買い目 %d 点", race["venue"], race["race_number"],
                 sum(len(b["combos"]) for b in result["bets"]))
        write_summary(out)
        _sync(publish)
    log.info("完了: %d レースを判定", judged)
    return judged


if __name__ == "__main__":
    run()
