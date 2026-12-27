"""条件に合う企業リストを組み立てる。

流れ:
  1. 地域・資本金・従業員数・設立年などで検索し、候補の会社を集める
  2. まだ調べていない会社(と、取得元で更新された会社)だけ、詳細を取得する
  3. 業種で絞り込み、前回のリストと比べて「新着」を見つける
"""

from __future__ import annotations

import logging
import urllib.error
from dataclasses import dataclass, field
from typing import Callable

from .companies import Company, from_detail
from .config import ListSpec
from .gbizinfo import MAX_PAGE, PAGE_SIZE, ApiError
from .retry import describe_error, is_retryable

log = logging.getLogger(__name__)

MAX_CANDIDATES = 2000  # 1つのリストで検索結果から調べる会社数の上限
MAX_FAILURES_IN_A_ROW = 3  # 続けてこの回数取得できなければ、取得元の不調とみなして止める


@dataclass
class Budget:
    """1回の実行で詳細を取得してよい回数。相手のサーバーに負荷をかけないための上限。"""

    lookups: int


@dataclass
class Result:
    spec: ListSpec
    companies: list[Company] = field(default_factory=list)
    added: dict[str, str] = field(default_factory=dict)  # 法人番号 → 追加日
    new: list[Company] = field(default_factory=list)
    first_run: bool = False
    candidates: int = 0
    pending: int = 0  # 上限のため今回は調べられなかった会社数(次回以降に調べる)
    unavailable: int = 0  # 取得元が答えを返さず、今回は調べられなかった会社数
    truncated: bool = False  # 検索結果が多すぎて、途中までしか調べていない
    over_limit: int = 0  # 条件に合うが、max_companies をこえたため載せていない会社数
    backfilled: int = 0  # 最初の回に調べきれず、あとから載せた会社数(新着には数えない)
    waiting: set[str] = field(default_factory=set)  # 最初の回からいて、まだリストに載せていない会社


def collect_candidates(spec: ListSpec, client, pause: Callable[[], None]) -> tuple[list[dict], bool]:
    """候補の会社と、「検索結果が多く、途中で打ち切ったか」を返す。"""
    candidates: list[dict] = []
    seen: set[str] = set()
    for page in range(1, MAX_PAGE + 1):
        pause()
        infos = client.search_page(spec, page)
        for info in infos:
            number = str(info.get("corporate_number") or "")
            if number and number not in seen and "閉鎖" not in str(info.get("status") or ""):
                seen.add(number)
                candidates.append(info)
        if len(infos) < PAGE_SIZE:
            return candidates[:MAX_CANDIDATES], len(candidates) > MAX_CANDIDATES
        if len(candidates) >= MAX_CANDIDATES:
            break
    return candidates[:MAX_CANDIDATES], True


def _only_this_company(error: Exception) -> bool:
    """その会社だけの失敗かもしれないか。トークンの誤り(401・403)や混雑(429)は、全体の失敗として扱う。"""
    if isinstance(error, urllib.error.HTTPError):
        return error.code not in (401, 403, 429)
    return isinstance(error, ApiError) or is_retryable(error)


def build(
    spec: ListSpec,
    client,
    cache: dict[str, Company],
    previous: dict[str, str],
    today: str,
    budget: Budget,
    pause: Callable[[], None] = lambda: None,
    *,
    first_run: bool | None = None,
    waiting: set[str] | None = None,
    created: str = "",
) -> Result:
    """リストを1つ組み立てる。

    first_run … 初めて作るリストか。省略時は、前回のリストが空なら初めてとみなす
    waiting   … 最初の回に候補にいたのに、まだ載せていない会社(前回の Result.waiting)
    created   … リストを最初に作った日。waiting の会社は、この日からいたものとして載せる
    """
    result = Result(spec=spec, first_run=not previous if first_run is None else first_run)
    candidates, result.truncated = collect_candidates(spec, client, pause)
    result.candidates = len(candidates)

    failures_in_a_row = 0
    for info in candidates:
        number = str(info["corporate_number"])
        cached = cache.get(number)
        if cached is not None and cached.update_date == str(info.get("update_date") or ""):
            continue
        if budget.lookups <= 0:
            if cached is None:
                result.pending += 1
            continue
        budget.lookups -= 1
        pause()
        try:
            detail = client.detail(number)
        except Exception as error:  # noqa: BLE001 - 種類は _only_this_company で判定する
            if not _only_this_company(error):
                raise
            # 「見つからない」は会社ごとの答えなので数えない。ほかの失敗が続くときは、取得元の不調とみなす
            if not (isinstance(error, urllib.error.HTTPError) and error.code in (404, 410)):
                failures_in_a_row += 1
                if failures_in_a_row >= MAX_FAILURES_IN_A_ROW:
                    raise
            result.unavailable += 1
            log.warning("%s: 法人番号 %s は調べられませんでした(%s)", spec.name, number, describe_error(error))
            continue
        failures_in_a_row = 0
        if detail is not None:
            cache[number] = from_detail(detail, info)

    for info in candidates:
        company = cache.get(str(info["corporate_number"]))
        if company is None or company.closed or not company.matches(spec.industries):
            continue
        if len(result.companies) >= spec.max_companies:
            result.over_limit += 1
        else:
            result.companies.append(company)

    waiting = waiting or set()
    for company in result.companies:
        number = company.corporate_number
        if number in previous:
            result.added[number] = previous[number] or today
        elif number in waiting and not result.first_run:
            # 最初の回からいた会社を、あとから調べて載せた。「新着」ではない
            result.added[number] = created or today
            result.backfilled += 1
        else:
            result.added[number] = today
            result.new.append(company)

    if result.first_run:
        waiting = {str(info["corporate_number"]) for info in candidates}
    result.waiting = {
        number for number in waiting
        if number not in result.added
        and not (number in cache and (cache[number].closed or not cache[number].matches(spec.industries)))
    }
    log.info(
        "%s: 候補 %s社 → 掲載 %s社(新着 %s社、未調査 %s社、取得できず %s社)",
        spec.name, result.candidates, len(result.companies), len(result.new), result.pending,
        result.unavailable,
    )
    return result
