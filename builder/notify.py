"""期待値の高い買い目が出たレースをメールで知らせる。

宛先と送信用アカウントは環境変数 (GitHub の Secrets) から読む。コードには書かない。
    NOTIFY_EMAIL   : 宛先
    SMTP_USER      : 送信に使うメールアドレス (Gmail 想定)
    SMTP_PASSWORD  : そのアプリパスワード
    SMTP_HOST      : 省略時 smtp.gmail.com (SSL, 465)

    python -m builder.notify      # 設定確認のテストメールを送る
"""
from __future__ import annotations

import logging
import os
import smtplib
from email.message import EmailMessage

from builder import circuit

log = logging.getLogger("notify")

MIN_EV = float(os.environ.get("NOTIFY_MIN_EV") or 0.10)   # 期待値が元手 +10% 以上で通知
SITE_URL = "https://keiba-simulator.pages.dev"


def send(subject: str, body: str) -> bool:
    """送れたら True。失敗しても判定処理は止めない。"""
    to, user = os.environ.get("NOTIFY_EMAIL"), os.environ.get("SMTP_USER")
    password = os.environ.get("SMTP_PASSWORD")
    if not (to and user and password):
        log.warning("メール未設定のため通知しません (NOTIFY_EMAIL / SMTP_USER / SMTP_PASSWORD)")
        return False
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = subject, user, to
    msg.set_content(body)
    try:
        with smtplib.SMTP_SSL(os.environ.get("SMTP_HOST") or "smtp.gmail.com", 465, timeout=30) as smtp:
            smtp.login(user, password)
            smtp.send_message(msg)
    except (OSError, smtplib.SMTPException) as exc:
        # 公開ログにアドレスが出ないよう、例外の中身は記録しない
        log.warning("メール送信に失敗しました: %s", type(exc).__name__)
        return False
    return True


def race_mail(result: dict) -> tuple[str, str]:
    race = f"{result['venue']}{result['race_number']}R"
    subject = f"[競馬シミュレーター] {circuit.LABEL} {race} {result['start_time']}発走 期待値+{MIN_EV:.0%}以上"
    lines = [f"{result['kaisai_date']} {race} {result.get('race_name') or ''}",
             f"発走 {result['start_time']} / オッズ取得 {result['checked_at'][11:16]}", ""]
    total = sum(len(b["tickets"]) for b in result["alerts"])
    lines += [f"【買い方】各100円 / 合計{total}点 {total * 100:,}円", ""]
    for bet in result["alerts"]:
        sep = "→" if bet["key"] == "sanrentan" else "-"
        note = {"tansho": "1着になる馬", "sanrenpuku": "着順は問わない", "sanrentan": "着順どおり"}[bet["key"]]
        lines.append(f"■ {bet['type']} ({note}) {len(bet['tickets'])}点 {len(bet['tickets']) * 100:,}円")
        for t in bet["tickets"]:
            nums = sep.join(map(str, t["combo"]))
            names = sep.join(result["names"].get(str(n)) or "?" for n in t["combo"])
            lines.append(f"  {nums}  ({names})")
            lines.append(f"    {t['odds']}倍 / 推定的中率 {t['prob']:.1%} / 期待値 +{t['ev']:.0%}")
            if "ev2" in t:
                lines.append(f"    2段目の見積もり: 的中率 {t['prob2']:.1%} / 期待値 {t['ev2']:+.0%}")
        if bet["key"] == "sanrentan" and not circuit.IS_NAR:
            lines.append("  ※ 過去312レースの検証では、3連単の回収率は約50〜60%でした")
        lines.append("")
    if circuit.IS_NAR:
        lines.append("※ 地方の検証(395レース)では、この条件で全点を買った回収率は約70%でした。")
    if any("ev2" in t for b in result["alerts"] for t in b["tickets"]):
        lines.append("2段目の見積もりは、その券種のオッズ自体を重視した値です。検証ではこちらの方が正確でした。")
    lines += ["", f"{SITE_URL}{circuit.URL_BASE}/races/{result['race_id']}.html", "",
              "期待値はモデルの推定で、利益を保証するものではありません。オッズは発走まで変動します。"]
    return subject, "\n".join(lines)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    ok = send("[競馬シミュレーター] テスト通知", "メール通知の設定は正しく動いています。")
    raise SystemExit(0 if ok else 1)
