"""リストの条件を書いた設定ファイル(TOML)を読み込む。"""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

PREFECTURES = [
    "北海道", "青森県", "岩手県", "宮城県", "秋田県", "山形県", "福島県", "茨城県", "栃木県", "群馬県",
    "埼玉県", "千葉県", "東京都", "神奈川県", "新潟県", "富山県", "石川県", "福井県", "山梨県", "長野県",
    "岐阜県", "静岡県", "愛知県", "三重県", "滋賀県", "京都府", "大阪府", "兵庫県", "奈良県", "和歌山県",
    "鳥取県", "島根県", "岡山県", "広島県", "山口県", "徳島県", "香川県", "愛媛県", "高知県", "福岡県",
    "佐賀県", "長崎県", "熊本県", "大分県", "宮崎県", "鹿児島県", "沖縄県",
]
# 都道府県コード(01〜47)は、上の並び順と同じ
PREFECTURE_CODES = {name: f"{index:02d}" for index, name in enumerate(PREFECTURES, start=1)}

CORPORATE_TYPES = {
    "株式会社": "301",
    "有限会社": "302",
    "合名会社": "303",
    "合資会社": "304",
    "合同会社": "305",
}

DEFAULT_MAX_COMPANIES = 200
MAX_COMPANIES_LIMIT = 2000


class ConfigError(ValueError):
    """設定ファイルの書き方に誤りがあるときのエラー。"""


@dataclass(frozen=True)
class ListSpec:
    id: str
    name: str
    prefecture: str = ""  # 都道府県名
    city_code: str = ""  # 市区町村コード(5桁)
    industries: tuple[str, ...] = ()  # 業種名(部分一致)。空なら業種で絞らない
    corporate_types: tuple[str, ...] = ()
    capital_from: int | None = None
    capital_to: int | None = None
    employees_from: int | None = None
    employees_to: int | None = None
    founded_from: int | None = None
    founded_to: int | None = None
    max_companies: int = DEFAULT_MAX_COMPANIES

    @property
    def prefecture_code(self) -> str:
        return self.city_code[:2] if self.city_code else PREFECTURE_CODES[self.prefecture]

    def describe(self) -> str:
        """画面に出す、条件の説明文。"""
        parts = [self.prefecture or PREFECTURES[int(self.city_code[:2]) - 1]]
        if self.city_code:
            parts.append(f"市区町村コード {self.city_code}")
        if self.industries:
            parts.append("業種: " + "・".join(self.industries))
        if self.corporate_types:
            parts.append("・".join(self.corporate_types))
        for label, low, high, unit in (
            ("資本金", self.capital_from, self.capital_to, "円"),
            ("従業員", self.employees_from, self.employees_to, "人"),
            ("設立", self.founded_from, self.founded_to, "年"),
        ):
            if low is None and high is None:
                continue
            if unit == "年":
                parts.append(f"{label} {low}年〜{high}年")
                continue
            fmt = (lambda v: str(v)) if unit == "年" else (lambda v: f"{v:,}")
            low_text = fmt(low) + unit + "以上" if low is not None else ""
            high_text = fmt(high) + unit + "以下" if high is not None else ""
            parts.append(f"{label} {low_text}{' ' if low_text and high_text else ''}{high_text}")
        return " / ".join(parts)


_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]*$")


def load_lists(path: str | Path) -> list[ListSpec]:
    with open(path, "rb") as f:
        data = tomllib.load(f)
    return parse_lists(data)


def _number(entry: dict, key: str, where: str) -> int | None:
    value = entry.get(key)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ConfigError(f"{where}: {key} は0以上の整数で書いてください")
    return value


def _texts(entry: dict, key: str, where: str) -> tuple[str, ...]:
    """文字の並び。かっこを忘れて "製造業" と書くと1字ずつに分かれてしまうので、並びでなければ断る。"""
    value = entry.get(key, [])
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ConfigError(f'{where}: {key} は ["…", "…"] のように、かっこ [ ] で囲んで書いてください')
    return tuple(v.strip() for v in value if v.strip())


def parse_lists(data: dict) -> list[ListSpec]:
    entries = data.get("lists") or []
    if not entries:
        raise ConfigError("リストの条件が1件も書かれていません([[lists]] を追加してください)")

    specs: list[ListSpec] = []
    seen: set[str] = set()
    for number, entry in enumerate(entries, start=1):
        where = f"{number}件目のリスト"
        list_id = str(entry.get("id", "")).strip()
        name = str(entry.get("name", "")).strip()
        prefecture = str(entry.get("prefecture", "")).strip()
        city_code = str(entry.get("city_code", "")).strip()

        if not _ID_PATTERN.match(list_id):
            raise ConfigError(f"{where}: id は半角の英小文字・数字・ハイフンで書いてください")
        if list_id in seen:
            raise ConfigError(f"{where}: id「{list_id}」が重複しています")
        if not name:
            raise ConfigError(f"{where}: name(画面に出すリスト名)を書いてください")
        if city_code:
            if not re.fullmatch(r"\d{5}", city_code) or not 1 <= int(city_code[:2]) <= 47:
                raise ConfigError(f"{where}: city_code は5桁の市区町村コードで書いてください")
            if prefecture and PREFECTURE_CODES.get(prefecture) != city_code[:2]:
                raise ConfigError(f"{where}: prefecture と city_code の都道府県が合っていません")
        elif prefecture not in PREFECTURE_CODES:
            raise ConfigError(f"{where}: prefecture(都道府県名)か city_code を書いてください")

        types = _texts(entry, "corporate_types", where)
        for corporate_type in types:
            if corporate_type not in CORPORATE_TYPES:
                raise ConfigError(
                    f"{where}: corporate_types は {'・'.join(CORPORATE_TYPES)} から選んでください"
                )

        ranges = {}
        for low_key, high_key in (
            ("capital_from", "capital_to"),
            ("employees_from", "employees_to"),
            ("founded_from", "founded_to"),
        ):
            low, high = _number(entry, low_key, where), _number(entry, high_key, where)
            if low is not None and high is not None and low > high:
                raise ConfigError(f"{where}: {low_key} は {high_key} 以下にしてください")
            ranges[low_key], ranges[high_key] = low, high
        if (ranges["founded_from"] is None) != (ranges["founded_to"] is None):
            raise ConfigError(f"{where}: founded_from と founded_to は両方書いてください")

        max_companies = _number(entry, "max_companies", where) or DEFAULT_MAX_COMPANIES
        if max_companies > MAX_COMPANIES_LIMIT:
            raise ConfigError(f"{where}: max_companies は {MAX_COMPANIES_LIMIT} 以下にしてください")

        seen.add(list_id)
        specs.append(
            ListSpec(
                id=list_id,
                name=name,
                prefecture=prefecture,
                city_code=city_code,
                industries=_texts(entry, "industries", where),
                corporate_types=types,
                max_companies=max_companies,
                **ranges,
            )
        )
    return specs
