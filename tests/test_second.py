import json
from datetime import datetime, timedelta

from builder import notify, raceday, report
from builder.alerts import verdict
from builder.bet.ev import load_config, second_probs


def test_second_probs_keeps_mass_and_follows_pool_odds():
    base = {(1, 2, 3): 0.3, (1, 2, 4): 0.1, (1, 3, 4): 0.1}
    pool = {(1, 2, 3): 10.0, (1, 2, 4): 5.0}
    p = second_probs(pool, base, [1.0, 0.0])
    assert set(p) == set(pool)
    assert abs(sum(p.values()) - 0.4) < 1e-9
    assert abs(p[(1, 2, 4)] / p[(1, 2, 3)] - 2.0) < 1e-9


def test_mail_shows_second_estimate():
    result = {"venue": "中山", "race_number": 1, "start_time": "10:00", "kaisai_date": "2099-01-05",
              "race_name": "", "checked_at": "2099-01-05T09:50:00+09:00", "race_id": "x",
              "names": {}, "alerts": [{"key": "sanrenpuku", "type": "3連複", "tickets": [
                  {"combo": [1, 2, 3], "prob": 0.1, "odds": 12.0, "ev": 0.2, "prob2": 0.06, "ev2": -0.28}]}]}
    body = notify.race_mail(result)[1]
    assert "2段目の見積もり: 的中率 6.0% / 期待値 -28%" in body


def test_run_records_odds_at_two_points(tmp_path, monkeypatch):
    start = datetime.now(raceday.JST) + timedelta(minutes=25)
    race = {"race_id": "r1", "kaisai_date": start.date().isoformat(), "venue": "中山",
            "race_number": 1, "start_time": start.strftime("%H:%M")}
    monkeypatch.setattr(raceday, "todays_races", lambda out, now: [(start, race)])
    monkeypatch.setattr(raceday, "LEAD_MINUTES", 30)
    monkeypatch.setattr(raceday, "get_settings", lambda: type("S", (), {"out_path": tmp_path})())
    monkeypatch.setattr(raceday.circuit, "STATE_DIR", tmp_path / "state")
    monkeypatch.setattr(raceday, "fetch_odds", lambda *a, **k: {(1,): 2.0, (2,): 3.0, (3,): 6.0})
    monkeypatch.setattr(raceday, "judge", lambda r, c: {**r, "win_odds": {"1": 2.1}, "bets": [], "alerts": []})
    assert raceday.run() == 1
    log = json.loads((tmp_path / "state" / "odds_log" / "r1.json").read_text(encoding="utf-8"))
    assert log["t30"]["win"]["1"] == 2.0 and log["t10"]["win"]["1"] == 2.1
    pick = json.loads((tmp_path / "data" / "picks" / "r1.json").read_text(encoding="utf-8"))
    assert "win_odds" not in pick


def test_buy_criteria():
    def entry(rets):
        return {"tickets": [{"ret": r} for r in rets]}
    ok = verdict([entry([20000, 20000] + [120] * 998)])
    assert ok["passed"] and ok["points"] == 1000
    lucky = verdict([entry([100000, 100000] + [0] * 998)])
    assert lucky["roi"] > 110 and lucky["roi_ex2"] == 0 and not lucky["passed"]
    assert not verdict([entry([200] * 999)])["passed"]
    assert "基準を満たしていません" in report.review({"中央競馬": [], "地方競馬": []})


def test_local_mail_is_off_and_judged_separately():
    cfg = load_config(raceday.circuit.STRATEGY_PATH.with_name("strategy_nar.json"))
    assert cfg["send_mail"] is False and cfg["bets"] == {}
    text = report.review({"中央競馬": [], "地方競馬": []})
    assert text.count("基準を満たしていません") == 2
