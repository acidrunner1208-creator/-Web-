"""発走前オッズによる注目レース判定。"""
import json
from datetime import date

import pytest

import builder.notify as notify
import builder.raceday as raceday
import builder.report as report
from builder.alerts import settle_alerts, summarize, write_csv
from builder.bet.ev import blend_probs, market_probs, select_bets, ticket_probs
from builder.model.extras import BASE_TOP3, Stats
from builder.scraping.odds import parse_odds


def test_parse_odds():
    payload = {"data": {"odds": {"7": {"010203": ["1,234.5", "0.0", "1"],
                                       "010204": ["-1.0"], "010205": ["---.-"]}}}}
    assert parse_odds(payload, 7) == {(1, 2, 3): 1234.5}
    assert parse_odds({"status": "middle", "data": ""}, 1) == {}


def test_market_and_blend_probs():
    market = market_probs({1: 2.0, 2: 4.0, 3: 4.0})
    assert market == pytest.approx({1: 0.5, 2: 0.25, 3: 0.25})
    # 市場の重み1・モデルの重み0 なら市場の確率そのまま
    assert blend_probs({1: 0.1, 2: 0.8, 3: 0.1}, market, 0.0, 1.0) == pytest.approx(market)


def test_ticket_probs_sum_to_one():
    t = ticket_probs({1: 0.4, 2: 0.3, 3: 0.2, 4: 0.1}, 0.8, 0.7)
    assert sum(t["sanrentan"].values()) == pytest.approx(1.0)
    assert sum(t["sanrenpuku"].values()) == pytest.approx(1.0)


def test_select_bets_applies_thresholds():
    probs = {"tansho": {(1,): 0.5, (2,): 0.3, (3,): 0.2}}
    odds = {"tansho": {(1,): 2.0, (2,): 5.0, (3,): 7.0}}
    cfg = {"bets": {"tansho": {"min_ev": 0.3, "min_prob": 0.25, "max_points": 3}}}
    bet, = select_bets(probs, odds, cfg)
    assert bet["combos"] == [[2]]          # 3番は確率不足、1番は期待値不足
    cfg["bets"]["tansho"]["min_ev"] = 0.6
    assert select_bets(probs, odds, cfg) == []


def test_stats_features_accumulate():
    s = Stats()
    before = s.features("00001", "00002", "中山", "芝", 1)
    assert before["jockey_rate"] == pytest.approx(BASE_TOP3)
    s.add("中山", "芝", [("00001", "00002", 1, 1), ("00003", None, 2, None)])
    after = s.features("00001", "00002", "中山", "芝", 1)
    assert after["jockey_rate"] > before["jockey_rate"]
    assert after["draw_bias"] > 0
    assert "00003" not in s.jockey


def test_judge_and_summary(monkeypatch, tmp_path):
    odds = {1: {(1,): 10.0, (2,): 2.0, (3,): 3.0}}
    monkeypatch.setattr(raceday, "fetch_odds", lambda rid, t, **kw: odds[t])
    race = {"race_id": "r1", "kaisai_date": "2999-01-01", "start_time": "15:25", "venue": "中山",
            "race_number": 11, "race_name": "テスト",
            "horses": [{"num": n, "name": f"馬{n}", "p_model": 1 / 3} for n in (1, 2, 3)]}
    cfg = {"w_model": 1.0, "w_market": 0.0, "lambda2": 1.0, "lambda3": 1.0,
           "bets": {"tansho": {"min_ev": 0.5, "min_prob": 0.05, "max_points": 3}}}
    result = raceday.judge(race, cfg)
    assert result["bets"][0]["combos"] == [[1]]

    (tmp_path / "data" / "picks").mkdir(parents=True)
    (tmp_path / "data" / "picks" / "r1.json").write_text(json.dumps(result), encoding="utf-8")
    raceday.write_summary(tmp_path)
    summary = json.loads((tmp_path / "data" / "picks.json").read_text(encoding="utf-8"))
    assert [r["race_id"] for r in summary["races"]] == ["r1"]


def test_alert_threshold_is_separate_from_attention(monkeypatch):
    odds = {(1,): 3.45, (2,): 2.0, (3,): 2.0}     # 1番の期待値 = 3.45/3 - 1 = +15%
    monkeypatch.setattr(raceday, "fetch_odds", lambda rid, t, **kw: odds)
    race = {"race_id": "r1", "kaisai_date": "2999-01-01", "start_time": "15:25", "venue": "中山",
            "race_number": 11, "race_name": "テスト",
            "horses": [{"num": n, "name": f"馬{n}", "p_model": 1 / 3} for n in (1, 2, 3)]}
    cfg = {"w_model": 1.0, "w_market": 0.0, "lambda2": 1.0, "lambda3": 1.0,
           "bets": {"tansho": {"min_ev": 0.5, "min_prob": 0.05, "max_points": 3}}}
    result = raceday.judge(race, cfg)
    assert result["bets"] == []                        # 掲載の基準 (+50%) には届かない
    assert result["alerts"][0]["combos"] == [[1]]      # 通知の基準 (+10%) は超える
    subject, body = notify.race_mail(result)
    assert "中山11R" in subject and "馬1" in body and "+15%" in body


def test_send_mail(monkeypatch):
    for k in ("NOTIFY_EMAIL", "SMTP_USER", "SMTP_PASSWORD"):
        monkeypatch.delenv(k, raising=False)
    assert notify.send("s", "b") is False              # 未設定なら何もしない

    sent = []

    class FakeSMTP:
        def __init__(self, *a, **k): ...
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def login(self, *a): ...
        def send_message(self, msg): sent.append(msg)

    monkeypatch.setattr(notify.smtplib, "SMTP_SSL", FakeSMTP)
    monkeypatch.setenv("NOTIFY_EMAIL", "to@example.com")
    monkeypatch.setenv("SMTP_USER", "from@example.com")
    monkeypatch.setenv("SMTP_PASSWORD", "x")
    assert notify.send("件名", "本文") is True
    assert sent[0]["To"] == "to@example.com"


def test_alert_ledger_and_report(tmp_path):
    picks = {"race_id": "r1", "kaisai_date": "2027-01-05", "venue": "中山", "race_number": 11,
             "race_name": "テスト", "alerts": [
                 {"key": "sanrenpuku", "type": "3連複", "tickets": [
                     {"combo": [1, 2, 3], "prob": 0.1, "odds": 15.0, "ev": 0.5},
                     {"combo": [1, 2, 4], "prob": 0.05, "odds": 30.0, "ev": 0.5}]}]}
    payouts = {"trio": [{"combo": [3, 2, 1], "yen": 1400}]}
    entry = settle_alerts(picks, payouts)
    assert (entry["stake"], entry["ret"], entry["profit"]) == (200, 1400, 1200)
    total = summarize([entry])[-1]
    assert total["hits"] == 1 and total["expected_hits"] == pytest.approx(0.15)
    write_csv(tmp_path / "a.csv", [entry])
    assert len((tmp_path / "a.csv").read_text(encoding="utf-8-sig").splitlines()) == 3
    text = report.body({"alert_entries": [entry]}, date(2027, 2, 2))
    assert "2027-01" in text and "収支+1,200円" in text
