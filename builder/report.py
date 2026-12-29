"""月次の点検: 全データで再学習し、通知した買い目の収支と的中率の精度をメールする。

    python -m builder.report
"""
from __future__ import annotations

import json
import logging
import sys
from datetime import date, timedelta
from pathlib import Path

from builder import circuit, notify
from builder.alerts import (BUY_MIN_POINTS, BUY_MIN_ROI, BUY_MIN_ROI_EX2, summarize,
                            verdict)
from builder.config import get_settings
from builder.model.dataset import history_as_races
from builder.model.model import RankModel

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("report")


def refit() -> int:
    """1レースずつの逐次学習で生じる偏りを、全データの再学習で直す。"""
    races, weights = history_as_races()
    if len(races) < 200:
        return 0
    model = RankModel()
    model.fit(races, epochs=60, weights=weights)
    model.n_races = len(races)
    model.save()
    return len(races)


def _table(title: str, entries: list[dict]) -> list[str]:
    lines = [f"■ {title}"]
    if not entries:
        return lines + ["  通知した買い目はありません", ""]
    for r in summarize(entries):
        lines.append(f"  {r['type']}: {r['points']}点 投資{r['stake']:,}円 払戻{r['ret']:,}円 "
                     f"収支{r['profit']:+,}円 (回収率{r['roi']:.1f}%) "
                     f"的中{r['hits']}点 / モデルの想定{r['expected_hits']:.1f}点")
    return lines + [""]


def load_ledgers(root: Path) -> dict[str, list[dict]]:
    """中央と地方の通知記録。"""
    out = {}
    for label, path in (("中央競馬", root / "data" / "ledger.json"),
                        ("地方競馬", root / "nar" / "data" / "ledger.json")):
        ledger = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        out[label] = ledger.get("alert_entries", [])
    return out


def judgement(label: str, entries: list[dict]) -> list[str]:
    """中央と地方は別々に判定し、合格した側だけを検討する。"""
    v = verdict(entries)
    mark = lambda ok: "○" if ok else "×"  # noqa: E731
    return [f"■ 購入開始の基準: {label}",
            f"  {mark(v['points'] >= BUY_MIN_POINTS)} 記録 {BUY_MIN_POINTS:,}点以上: {v['points']:,}点",
            f"  {mark(v['roi'] > BUY_MIN_ROI)} 回収率 {BUY_MIN_ROI:.0f}%超: {v['roi']:.1f}%",
            f"  {mark(v['roi_ex2'] > BUY_MIN_ROI_EX2)} 大当たり2本を除いて {BUY_MIN_ROI_EX2:.0f}%超: {v['roi_ex2']:.1f}%",
            "  判定: " + ("基準を満たしました (利益の保証ではありません)" if v["passed"]
                        else "基準を満たしていません。記録を続けてください"), ""]


def review(ledgers: dict[str, list[dict]]) -> str:
    """3か月後の判定メール。"""
    lines = ["記録の判定 (各点100円で全て購入した場合)", ""]
    for label, entries in ledgers.items():
        lines += judgement(label, entries)
        lines += _table(f"{label} の内訳 (参考)", entries)
    return "\n".join(lines)


def body(ledger: dict, today: date) -> str:
    entries = ledger.get("alert_entries", [])
    last_end = today.replace(day=1) - timedelta(days=1)
    month = last_end.strftime("%Y-%m")
    lines = [f"{circuit.LABEL} 通知条件に該当した買い目の収支 (各点100円で全て購入した場合)", ""]
    lines += _table(f"{month} の分", [e for e in entries if e["date"].startswith(month)])
    lines += _table("記録開始からの累計", entries)
    lines.append("的中数がモデルの想定を大きく下回る場合は、確率を高く見積もりすぎています。"
                 "このメールを Claude に見せて、基準の見直しを依頼してください。")
    return "\n".join(lines)


def main() -> None:
    out = get_settings().out_path
    root = out.parent if circuit.IS_NAR else out
    if "--review" in sys.argv:
        ok = notify.send("[競馬シミュレーター] 3か月の記録の判定", review(load_ledgers(root)))
        raise SystemExit(0 if ok else 1)     # 送れなければ失敗として残す
    n = refit()
    log.info("再学習: %d レース", n)
    path = get_settings().out_path / "data" / "ledger.json"
    ledger = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    notify.send(f"[競馬シミュレーター] {circuit.LABEL} 月次レポート",
                body(ledger, date.today()) + "\n\n" + "\n".join(judgement(circuit.LABEL, ledger.get("alert_entries", []))))


if __name__ == "__main__":
    main()
