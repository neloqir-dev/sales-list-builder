"""APIトークンなしで動かすための、架空のサンプルデータ。

会社名・法人番号・所在地・数字はすべて作りもので、実在の法人とは関係ありません。
同じ日付なら何度動かしても同じ結果になります。
"""

from __future__ import annotations

import random
from datetime import date, timedelta

from .config import ListSpec

SPECS = [
    ListSpec(
        id="tokyo-it",
        name="【サンプル】東京都の情報通信業(従業員10〜100人)",
        prefecture="東京都",
        industries=("情報通信業",),
        employees_from=10,
        employees_to=100,
        max_companies=100,
    ),
    ListSpec(
        id="osaka-food",
        name="【サンプル】大阪府の食品関連(製造・卸売)",
        prefecture="大阪府",
        industries=("製造業", "卸売業"),
        founded_from=2000,
        founded_to=2026,
        max_companies=100,
    ),
]

BASE_DATE = date(2026, 10, 26)  # サンプルの最初の週
_TYPES = ["株式会社", "合同会社", "有限会社"]

_PROFILES = {
    "tokyo-it": {
        "prefecture": "東京都",
        "towns": ["架空区見本町", "架空区試験台", "見本市サンプル通", "架空区例題坂"],
        # words と summaries は同じ順番で対応している
        "words": ["クラウド", "データ", "ネット", "アプリ", "システム", "ウェブ", "デジタル", "ソフト"],
        "industries": [["情報通信業"]] * 5 + [["学術研究、専門・技術サービス業"], ["卸売業、小売業"]],
        "summaries": [
            "クラウドサービスの企画・開発・運営",
            "データ分析基盤の構築支援",
            "社内ネットワークの設計と構築",
            "スマートフォン向けアプリの開発",
            "業務システムの受託開発と保守",
            "ウェブサイトの制作と運用支援",
            "紙の書類の電子化支援",
            "パッケージソフトの開発と販売",
        ],
        "employees": (5, 140),
        "count": 150,
    },
    "osaka-food": {
        "prefecture": "大阪府",
        "towns": ["架空市見本町", "架空市試験浜", "見本区サンプル筋", "架空市例題北"],
        "words": ["フーズ", "製菓", "食品", "珈琲", "米穀", "水産", "青果", "ベーカリー"],
        "industries": [["製造業"]] * 3 + [["卸売業、小売業"]] * 3 + [["宿泊業、飲食サービス業"], ["運輸業、郵便業"]],
        "summaries": [
            "業務用食材の卸売",
            "菓子の製造と販売",
            "冷凍食品の製造",
            "コーヒー豆の焙煎と卸売",
            "米の精米と卸売",
            "水産加工品の製造",
            "青果物の仲卸",
            "パンの製造と店舗向け卸売",
        ],
        "employees": (3, 220),
        "count": 110,
    },
}


def _catalog(list_id: str) -> list[dict]:
    profile = _PROFILES[list_id]
    rng = random.Random(f"sample:{list_id}")
    prefix = "99999" + ("01" if list_id == "tokyo-it" else "02")
    companies = []
    for index in range(1, profile["count"] + 1):
        word_index = rng.randrange(len(profile["words"]))
        word = profile["words"][word_index]
        kind = rng.choices(_TYPES, weights=[7, 2, 1])[0]
        founded = date(rng.randint(1996, 2026), rng.randint(1, 12), rng.randint(1, 28))
        # 多くは最初の週からあり、一部が後の週に「新着」として現れる
        week = rng.choices([0, 1, 2, 3, 4], weights=[80, 5, 5, 5, 5])[0]
        companies.append(
            {
                "corporate_number": f"{prefix}{index:06d}",
                "name": f"{kind}サンプル{word}{index:02d}",
                "location": f"{profile['prefecture']}{rng.choice(profile['towns'])}"
                f"{rng.randint(1, 9)}-{rng.randint(1, 20)}-{rng.randint(1, 15)}",
                "postal_code": "0000000",
                "status": "",
                "update_date": (BASE_DATE + timedelta(weeks=week)).isoformat(),
                "industry": rng.choice(profile["industries"]),
                "business_summary": profile["summaries"][word_index],  # 社名の言葉と事業内容をそろえる
                "date_of_establishment": min(founded, BASE_DATE).isoformat(),
                "capital_stock": rng.choice([1, 3, 5, 10, 10, 20, 30, 50, 100]) * 1_000_000,
                "employee_number": rng.randint(*profile["employees"]),
                "company_url": "",
                "appears_on": (BASE_DATE + timedelta(weeks=week)).isoformat(),
            }
        )
    return companies


class SampleClient:
    """gbizinfo.Client と同じ使い方ができる、サンプル用の取得元。"""

    def __init__(self, today: str):
        self.today = today
        self._by_list = {spec.id: _catalog(spec.id) for spec in SPECS}
        self._by_number = {c["corporate_number"]: c for items in self._by_list.values() for c in items}

    def search_page(self, spec: ListSpec, page: int) -> list[dict]:
        if page > 1:
            return []
        results = []
        for company in self._by_list.get(spec.id, []):
            if company["appears_on"] > self.today:
                continue
            employees, founded = company["employee_number"], int(company["date_of_establishment"][:4])
            if spec.employees_from is not None and employees < spec.employees_from:
                continue
            if spec.employees_to is not None and employees > spec.employees_to:
                continue
            if spec.founded_from is not None and not spec.founded_from <= founded <= (spec.founded_to or 9999):
                continue
            results.append({k: company[k] for k in ("corporate_number", "name", "location", "status", "update_date")})
        return results

    def detail(self, corporate_number: str) -> dict | None:
        return self._by_number.get(corporate_number)
