import pytest

from sales_list.config import PREFECTURE_CODES, ConfigError, load_lists, parse_lists


def spec(**changes):
    entry = {"id": "a", "name": "リストA", "prefecture": "東京都"}
    entry.update(changes)
    return parse_lists({"lists": [entry]})[0]


def test_repository_config_is_valid():
    specs = load_lists("config/lists.toml")
    assert specs[0].city_code == "13113"
    assert specs[0].industries == ("情報通信業",)


def test_prefecture_codes():
    assert (PREFECTURE_CODES["北海道"], PREFECTURE_CODES["東京都"], PREFECTURE_CODES["沖縄県"]) == ("01", "13", "47")
    assert len(PREFECTURE_CODES) == 47


def test_prefecture_code_comes_from_name_or_city_code():
    assert spec().prefecture_code == "13"
    assert spec(prefecture="", city_code="27127").prefecture_code == "27"


def test_describe_lists_the_conditions():
    text = spec(industries=["情報通信業"], employees_from=10, employees_to=100, capital_from=1000000).describe()
    assert text == "東京都 / 業種: 情報通信業 / 資本金 1,000,000円以上 / 従業員 10人以上 100人以下"
    assert spec(prefecture="", city_code="27127", founded_from=2024, founded_to=2026).describe() == (
        "大阪府 / 市区町村コード 27127 / 設立 2024年〜2026年"
    )


@pytest.mark.parametrize(
    "changes, expected",
    [
        ({"id": "A B"}, "id は"),
        ({"name": ""}, "name"),
        ({"prefecture": "東京"}, "prefecture"),
        ({"city_code": "1311"}, "city_code"),
        ({"city_code": "99113", "prefecture": ""}, "city_code"),
        ({"city_code": "27127"}, "合っていません"),
        ({"corporate_types": ["NPO"]}, "corporate_types"),
        ({"capital_from": -1}, "capital_from"),
        ({"employees_from": 100, "employees_to": 10}, "employees_from"),
        ({"founded_from": 2020}, "両方"),
        ({"max_companies": 99999}, "max_companies"),
        ({"industries": "製造業"}, "industries は .*かっこ"),
        ({"industries": [1]}, "industries は .*かっこ"),
        ({"corporate_types": "株式会社"}, "corporate_types は .*かっこ"),
    ],
)
def test_invalid_entries_are_rejected(changes, expected):
    with pytest.raises(ConfigError, match=expected):
        spec(**changes)


def test_duplicate_ids_and_empty_config_are_rejected():
    entry = {"id": "a", "name": "x", "prefecture": "東京都"}
    with pytest.raises(ConfigError, match="重複"):
        parse_lists({"lists": [entry, entry]})
    with pytest.raises(ConfigError, match="1件も"):
        parse_lists({})
