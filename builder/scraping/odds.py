"""JRA オッズ (netkeiba の公開 API)。発走前の注目レース判定にだけ使う。"""
from __future__ import annotations

import json
import re

from builder import circuit
from builder.scraping.client import get_client

ODDS_URL = "https://race.netkeiba.com/api/api_get_jra_odds.html?race_id={race_id}&type={type}"


def parse_odds(payload: dict, odds_type: int) -> dict[tuple, float]:
    """{(馬番, ...): オッズ}。3連複 (7) / 3連単 (8) のキーは "010203" 形式。"""
    data = payload.get("data")
    if not isinstance(data, dict):
        return {}
    out = {}
    for key, values in (data.get("odds", {}).get(str(odds_type)) or {}).items():
        try:
            odds = float(str(values[0]).replace(",", ""))
        except (ValueError, IndexError):
            continue
        if odds >= 1.0:
            out[tuple(int(key[i:i + 2]) for i in range(0, len(key), 2))] = odds
    return out


# 地方競馬は単勝が別API、3連系は軸馬ごとのHTML
NAR_WIN_URL = circuit.HOST + "/api/api_get_nar_odds.html?race_id={race_id}&type=1"
NAR_FORM_URL = circuit.HOST + "/odds/odds_get_form.html?type=b{type}&race_id={race_id}&jiku={axis}"
_NAR_CELL = re.compile(r'<td class="Odds[^"]*" id="chk_[^"]*?_b[78]_c0_(\d+)_(\d+)_(\d+)"[^>]*>\s*([\d,]+\.\d)')


def parse_nar_win(payload: dict) -> dict[tuple, float]:
    out = {}
    for key, value in (payload.get("ary_odds") or {}).items():
        try:
            odds = float(str(value["Odds"]).replace(",", ""))
        except (KeyError, TypeError, ValueError):
            continue
        if odds >= 1.0:
            out[(int(key),)] = odds
    return out


def parse_nar_form(html: str, odds_type: int) -> dict[tuple, float]:
    out = {}
    for a, b, c, value in _NAR_CELL.findall(html):
        combo = (int(a), int(b), int(c))
        out[tuple(sorted(combo)) if odds_type == 7 else combo] = float(value.replace(",", ""))
    return out


def fetch_odds(race_id: str, odds_type: int, *, use_cache: bool = False,
               axes: list[int] | None = None) -> dict[tuple, float]:
    """axes: 地方の3連系で取得する軸馬 (3連単は1着の馬)。中央は全組合せが1回で返る。"""
    def get(url: str, encoding: str | None) -> str:
        return get_client().get_text(url, 30 * 86400, encoding=encoding, use_cache=use_cache)

    if not circuit.IS_NAR:
        return parse_odds(json.loads(get(ODDS_URL.format(race_id=race_id, type=odds_type), "utf-8")),
                          odds_type)
    if odds_type == 1:
        return parse_nar_win(json.loads(get(NAR_WIN_URL.format(race_id=race_id), "utf-8")))
    out: dict[tuple, float] = {}
    for axis in axes or []:
        out.update(parse_nar_form(get(NAR_FORM_URL.format(race_id=race_id, type=odds_type, axis=axis), None),
                                  odds_type))
    return out
