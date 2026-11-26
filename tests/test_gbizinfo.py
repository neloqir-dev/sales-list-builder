import urllib.error
import urllib.parse

import pytest

from sales_list.companies import from_detail
from sales_list.config import ListSpec
from sales_list.gbizinfo import ApiError, Client, industry_names, search_params

SPEC = ListSpec(
    id="a",
    name="A",
    prefecture="東京都",
    city_code="13113",
    corporate_types=("株式会社", "合同会社"),
    capital_from=1000000,
    employees_from=10,
    employees_to=100,
    founded_from=2024,
    founded_to=2026,
)


def test_search_params_follow_the_api_spec():
    assert search_params(SPEC, page=2) == {
        "prefecture": "13",
        "city": "113",
        "corporate_type": "301,305",
        "capital_stock_from": "1000000",
        "employee_number_from": "10",
        "employee_number_to": "100",
        "founded_year": "2024,2025,2026",
        "page": "2",
        "limit": "500",
    }


def test_search_params_without_optional_conditions():
    assert search_params(ListSpec(id="a", name="A", prefecture="大阪府"), page=1) == {
        "prefecture": "27",
        "page": "1",
        "limit": "500",
    }


def test_client_sends_the_token_in_the_header_not_in_the_url():
    calls = []

    def get_json(url, token):
        calls.append((url, token))
        return {"hojin-infos": [{"corporate_number": "1"}]}

    client = Client("TOKEN", get_json=get_json)
    assert client.search_page(SPEC, 1) == [{"corporate_number": "1"}]
    assert client.detail("1234567890123") == {"corporate_number": "1"}

    search_url, detail_url = calls[0][0], calls[1][0]
    assert all(token == "TOKEN" for _, token in calls)
    assert "TOKEN" not in search_url and "TOKEN" not in detail_url
    assert urllib.parse.urlsplit(search_url).path == "/hojin/v2/hojin"
    assert detail_url.endswith("/hojin/v2/hojin/1234567890123")  # 末尾にスラッシュを付けない


def test_client_returns_none_when_the_company_is_not_found():
    client = Client("TOKEN", get_json=lambda url, token: {"hojin-infos": []})
    assert client.detail("1") is None


def test_api_errors_are_raised():
    client = Client("TOKEN", get_json=lambda url, token: {"errors": [{"item": "city", "message": "不正な値です"}]})
    with pytest.raises(ApiError, match="不正な値です"):
        client.search_page(SPEC, 1)


def test_client_retries_on_server_errors():
    calls = []
    waits = []

    def get_json(url, token):
        calls.append(url)
        if len(calls) < 3:
            raise urllib.error.HTTPError(url, 503, "error", None, None)
        return {"hojin-infos": []}

    assert Client("TOKEN", get_json=get_json, sleep=waits.append).search_page(SPEC, 1) == []
    assert waits == [2.0, 4.0]


def test_industry_names_accept_names_and_codes():
    assert industry_names(["情報通信業"]) == ["情報通信業"]
    assert industry_names(["G", "E"]) == ["情報通信業", "製造業"]
    assert industry_names("卸売業、小売業") == ["卸売業、小売業"]
    assert industry_names(None) == []


def test_from_detail_keeps_only_the_needed_fields():
    detail = {
        "corporate_number": "1234567890123",
        "name": "テスト株式会社",
        "location": "東京都渋谷区1-1-1",
        "industry": ["G"],
        "business_summary": "システム開発\n  と  保守",
        "date_of_establishment": "2020-04-01T00:00:00+09:00",
        "capital_stock": 5000000,
        "employee_number": 42,
        "company_url": "https://example.com/",
        "representative_name": "山田 太郎",
        "update_date": "2026-11-01",
    }
    company = from_detail(detail)
    assert company.industries == ("情報通信業",)
    assert company.summary == "システム開発 と 保守"
    assert company.founded == "2020-04-01"
    assert (company.capital, company.employees) == (5000000, 42)
    assert company.url == "https://example.com/"
    assert not hasattr(company, "representative_name")  # 代表者名(個人名)は保存しない
    assert "山田" not in repr(company)


def test_from_detail_handles_missing_and_odd_values():
    company = from_detail(
        {"corporate_number": "1", "founding_year": 1998, "company_url": "javascript:alert(1)", "close_date": "2025-01-01"},
        {"name": "基本情報の名前", "location": "大阪府", "update_date": "2026-01-01"},
    )
    assert (company.name, company.location, company.founded) == ("基本情報の名前", "大阪府", "1998")
    assert company.url == ""
    assert company.closed is True
    assert company.capital is None
    assert len(from_detail({"corporate_number": "1", "business_summary": "あ" * 500}).summary) == 201
