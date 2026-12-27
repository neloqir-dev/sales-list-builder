"""企業1社分のデータと、リスト(CSV)・調査済みの記録(JSON)の読み書き。"""

from __future__ import annotations

import csv
import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path

from .gbizinfo import industry_names

# Excelでそのまま開けるよう、見出しは日本語・文字コードはBOM付きUTF-8にする
FIELDS = [
    "法人番号", "法人名", "所在地", "業種", "事業概要", "設立", "資本金", "従業員数",
    "Webサイト", "追加日", "詳細ページ",
]
DETAIL_PAGE = "https://info.gbiz.go.jp/hojin/ichiran?hojinBango="
SUMMARY_LIMIT = 200  # 事業概要はこの文字数までを保存する


@dataclass(frozen=True)
class Company:
    corporate_number: str
    name: str
    location: str = ""
    industries: tuple[str, ...] = ()
    summary: str = ""
    founded: str = ""  # 設立年月日、または創業年
    capital: int | None = None
    employees: int | None = None
    url: str = ""
    update_date: str = ""  # 取得元での更新日(取り直しの判断に使う)
    closed: bool = False

    def matches(self, industries: tuple[str, ...]) -> bool:
        """指定した業種のどれかを含むか。指定がなければ常に対象。"""
        if not industries:
            return True
        return any(wanted in own for wanted in industries for own in self.industries)


def from_detail(detail: dict, basic: dict | None = None) -> Company:
    """APIの詳細情報から、リストに使う項目だけを取り出す。代表者名などは保存しない。"""
    basic = basic or {}
    founded = str(detail.get("date_of_establishment") or "")[:10]
    if not founded and detail.get("founding_year"):
        founded = str(detail["founding_year"])
    summary = " ".join(str(detail.get("business_summary") or "").split())
    if len(summary) > SUMMARY_LIMIT:
        summary = summary[:SUMMARY_LIMIT] + "…"
    url = str(detail.get("company_url") or "").strip()
    return Company(
        corporate_number=str(detail.get("corporate_number") or basic.get("corporate_number") or ""),
        name=str(detail.get("name") or basic.get("name") or ""),
        location=str(detail.get("location") or basic.get("location") or ""),
        industries=tuple(industry_names(detail.get("industry"))),
        summary=summary,
        founded=founded,
        capital=detail.get("capital_stock") if isinstance(detail.get("capital_stock"), int) else None,
        employees=detail.get("employee_number") if isinstance(detail.get("employee_number"), int) else None,
        url=url if url.startswith(("http://", "https://")) else "",
        update_date=str(detail.get("update_date") or basic.get("update_date") or ""),
        closed=bool(detail.get("close_date")),
    )


def read_cache(path: str | Path) -> dict[str, Company]:
    """これまでに調べた会社の記録を読む。同じ会社を毎回取り直さないために使う。"""
    path = Path(path)
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return {
        number: Company(**{**item, "industries": tuple(item.get("industries", []))})
        for number, item in data.items()
    }


def write_cache(path: str | Path, cache: dict[str, Company]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {number: asdict(company) for number, company in sorted(cache.items())}
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def read_list(path: str | Path) -> dict[str, str]:
    """前回のリストを読み、法人番号 → 追加日 の対応を返す。"""
    path = Path(path)
    if not path.exists():
        return {}
    with open(path, encoding="utf-8-sig", newline="") as f:
        return {row["法人番号"]: row.get("追加日", "") for row in csv.DictReader(f)}


def csv_cell(value: str) -> str:
    """表計算ソフトで式として動かないよう、記号などで始まる文字には ' を付ける(負の数はそのまま)。"""
    if value[:1] in ("=", "+", "-", "@", "\t", "\r", "\n") and not re.fullmatch(r"-\d+(\.\d+)?", value):
        return "'" + value
    return value


def write_list(
    path: str | Path, companies: list[Company], added: dict[str, str], with_links: bool = True
) -> None:
    """リストをCSVに書く。with_links が偽なら詳細ページのURLを入れない(架空のサンプル用)。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # 新しく追加された会社を上に、同じ日なら法人名の順に並べる
    ordered = sorted(companies, key=lambda c: c.name)
    ordered.sort(key=lambda c: added.get(c.corporate_number, ""), reverse=True)
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        for c in ordered:
            writer.writerow(
                {
                    "法人番号": c.corporate_number,
                    "法人名": csv_cell(c.name),
                    "所在地": csv_cell(c.location),
                    "業種": csv_cell("・".join(c.industries)),
                    "事業概要": csv_cell(c.summary),
                    "設立": csv_cell(c.founded),
                    "資本金": "" if c.capital is None else str(c.capital),
                    "従業員数": "" if c.employees is None else str(c.employees),
                    "Webサイト": c.url,
                    "追加日": added.get(c.corporate_number, ""),
                    "詳細ページ": DETAIL_PAGE + c.corporate_number if with_links else "",
                }
            )
