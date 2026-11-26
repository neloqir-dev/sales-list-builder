"""条件に合う企業リストを組み立てる。

流れ:
  1. 地域・資本金・従業員数・設立年などで検索し、候補の会社を集める
  2. まだ調べていない会社(と、取得元で更新された会社)だけ、詳細を取得する
  3. 業種で絞り込み、前回のリストと比べて「新着」を見つける
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Callable

from .companies import Company, from_detail
from .config import ListSpec
from .gbizinfo import MAX_PAGE, PAGE_SIZE

log = logging.getLogger(__name__)

MAX_CANDIDATES = 2000  # 1つのリストで検索結果から調べる会社数の上限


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


def collect_candidates(spec: ListSpec, client, pause: Callable[[], None]) -> list[dict]:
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
        if len(infos) < PAGE_SIZE or len(candidates) >= MAX_CANDIDATES:
            break
    return candidates[:MAX_CANDIDATES]


def build(
    spec: ListSpec,
    client,
    cache: dict[str, Company],
    previous: dict[str, str],
    today: str,
    budget: Budget,
    pause: Callable[[], None] = lambda: None,
) -> Result:
    result = Result(spec=spec, first_run=not previous)
    candidates = collect_candidates(spec, client, pause)
    result.candidates = len(candidates)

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
        detail = client.detail(number)
        if detail is not None:
            cache[number] = from_detail(detail, info)

    for info in candidates:
        company = cache.get(str(info["corporate_number"]))
        if company is None or company.closed or not company.matches(spec.industries):
            continue
        result.companies.append(company)
        if len(result.companies) >= spec.max_companies:
            break

    for company in result.companies:
        number = company.corporate_number
        result.added[number] = previous.get(number) or today
        if number not in previous:
            result.new.append(company)
    log.info(
        "%s: 候補 %s社 → 掲載 %s社(新着 %s社、未調査 %s社)",
        spec.name, result.candidates, len(result.companies), len(result.new), result.pending,
    )
    return result
