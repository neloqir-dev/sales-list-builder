"""gBizINFO(Gビズインフォ)REST API v2 から法人情報を取得する。

仕様: https://api.info.gbiz.go.jp/hojin/swagger-ui/index.html?urls.primaryName=v2
利用規約: https://help.info.gbiz.go.jp/hc/ja/articles/4999421139102

検索(/v2/hojin)は地域・資本金・従業員数・設立年などで絞り込めるが、業種では絞り込めない。
業種は1社ずつの詳細(/v2/hojin/{法人番号})に入っているため、詳細を取得してから絞り込む。
"""

from __future__ import annotations

import json
import urllib.parse
import urllib.request
from typing import Callable

from .config import CORPORATE_TYPES, ListSpec
from .retry import call_with_retry

BASE_URL = "https://api.info.gbiz.go.jp/hojin/v2/hojin"
USER_AGENT = "sales-list-builder/1.0"
PAGE_SIZE = 500
MAX_PAGE = 10  # APIの上限

# 日本標準産業分類の大分類。業種がコード(A〜T)で返ってきた場合に名前へ直す
INDUSTRY_NAMES = {
    "A": "農業、林業", "B": "漁業", "C": "鉱業、採石業、砂利採取業", "D": "建設業", "E": "製造業",
    "F": "電気・ガス・熱供給・水道業", "G": "情報通信業", "H": "運輸業、郵便業", "I": "卸売業、小売業",
    "J": "金融業、保険業", "K": "不動産業、物品賃貸業", "L": "学術研究、専門・技術サービス業",
    "M": "宿泊業、飲食サービス業", "N": "生活関連サービス業、娯楽業", "O": "教育、学習支援業",
    "P": "医療、福祉", "Q": "複合サービス事業", "R": "サービス業(他に分類されないもの)",
    "S": "公務(他に分類されるものを除く)", "T": "分類不能の産業",
}


class ApiError(RuntimeError):
    """APIがエラーを返した。"""


def search_params(spec: ListSpec, page: int, limit: int = PAGE_SIZE) -> dict[str, str]:
    params = {"prefecture": spec.prefecture_code, "page": str(page), "limit": str(limit)}
    if spec.city_code:
        params["city"] = spec.city_code[2:]
    if spec.corporate_types:
        params["corporate_type"] = ",".join(CORPORATE_TYPES[t] for t in spec.corporate_types)
    for key, value in (
        ("capital_stock_from", spec.capital_from),
        ("capital_stock_to", spec.capital_to),
        ("employee_number_from", spec.employees_from),
        ("employee_number_to", spec.employees_to),
    ):
        if value is not None:
            params[key] = str(value)
    if spec.founded_from is not None and spec.founded_to is not None:
        params["founded_year"] = ",".join(str(y) for y in range(spec.founded_from, spec.founded_to + 1))
    return params


def http_get_json(url: str, token: str, timeout: float = 30.0) -> dict:
    request = urllib.request.Request(
        url,
        headers={"X-hojinInfo-api-token": token, "Accept": "application/json", "User-Agent": USER_AGENT},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.load(response)


def _infos(data: dict) -> list[dict]:
    errors = data.get("errors")
    if errors:
        detail = " / ".join(str(e.get("message", "")) for e in errors if isinstance(e, dict))
        raise ApiError(f"APIがエラーを返しました: {detail or data.get('message', '')}")
    return data.get("hojin-infos") or []


class Client:
    """APIへの問い合わせをまとめる。get_json と sleep はテストで差し替える。"""

    def __init__(
        self,
        token: str,
        *,
        get_json: Callable[[str, str], dict] = http_get_json,
        sleep: Callable[[float], None] | None = None,
    ):
        self.token = token
        self._get_json = get_json
        self._sleep = sleep

    def _get(self, url: str) -> dict:
        options = {"sleep": self._sleep} if self._sleep else {}
        return call_with_retry(lambda: self._get_json(url, self.token), **options)

    def search_page(self, spec: ListSpec, page: int) -> list[dict]:
        """条件に合う法人を1ページ分返す(法人番号・法人名・所在地などの基本情報のみ)。"""
        url = BASE_URL + "?" + urllib.parse.urlencode(search_params(spec, page))
        return _infos(self._get(url))

    def detail(self, corporate_number: str) -> dict | None:
        """1社の詳細(業種・事業概要・資本金・従業員数など)を返す。"""
        url = f"{BASE_URL}/{urllib.parse.quote(corporate_number)}"
        infos = _infos(self._get(url))
        return infos[0] if infos else None


def industry_names(values) -> list[str]:
    """業種の値を、表示用の名前のリストにそろえる。"""
    if not values:
        return []
    if isinstance(values, str):
        values = [values]
    return [INDUSTRY_NAMES.get(str(v).strip(), str(v).strip()) for v in values if str(v).strip()]
