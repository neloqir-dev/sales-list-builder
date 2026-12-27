import csv
import urllib.error

import pytest

from sales_list.builder import MAX_CANDIDATES, Budget, build
from sales_list.companies import Company, csv_cell, read_cache, read_list, write_cache, write_list
from sales_list.config import ListSpec
from sales_list.gbizinfo import PAGE_SIZE, ApiError

SPEC = ListSpec(id="a", name="リストA", prefecture="東京都", industries=("情報通信業",), max_companies=50)


class FakeClient:
    """決まった会社を返す、テスト用の取得元。"""

    def __init__(self, companies):
        self.companies = companies  # 法人番号 → 詳細
        self.detail_calls = []
        self.search_calls = []

    def search_page(self, spec, page):
        self.search_calls.append(page)
        numbers = sorted(self.companies)
        chunk = numbers[(page - 1) * PAGE_SIZE : page * PAGE_SIZE]
        return [
            {"corporate_number": n, "name": self.companies[n]["name"], "status": self.companies[n].get("status", ""),
             "update_date": self.companies[n].get("update_date", "2026-01-01")}
            for n in chunk
        ]

    def detail(self, number):
        self.detail_calls.append(number)
        return self.companies.get(number)


def company(number, industry="情報通信業", **extra):
    return {"corporate_number": number, "name": f"会社{number}", "industry": [industry],
            "update_date": "2026-01-01", **extra}


def run(client, cache=None, previous=None, lookups=100, spec=SPEC, today="2026-11-23"):
    cache = {} if cache is None else cache
    return build(spec, client, cache, previous or {}, today, Budget(lookups)), cache


def test_filters_by_industry_and_marks_everything_new_on_first_run():
    client = FakeClient({"1": company("1"), "2": company("2", "製造業"), "3": company("3")})
    result, cache = run(client)
    assert [c.corporate_number for c in result.companies] == ["1", "3"]
    assert result.first_run is True
    assert result.added == {"1": "2026-11-23", "3": "2026-11-23"}
    assert set(cache) == {"1", "2", "3"}  # 対象外の会社も「調査済み」として覚える


def test_second_run_only_looks_up_new_companies_and_reports_them():
    companies = {"1": company("1"), "2": company("2", "製造業")}
    client = FakeClient(companies)
    _, cache = run(client)
    companies["3"] = company("3")
    client.detail_calls.clear()

    result, _ = run(client, cache=cache, previous={"1": "2026-11-16"})

    assert client.detail_calls == ["3"]
    assert [c.corporate_number for c in result.new] == ["3"]
    assert result.first_run is False
    assert result.added == {"1": "2026-11-16", "3": "2026-11-23"}  # 前からある会社の追加日は変えない


def test_company_updated_at_the_source_is_looked_up_again():
    companies = {"1": company("1", "製造業")}
    client = FakeClient(companies)
    _, cache = run(client)
    companies["1"] = company("1", "情報通信業", update_date="2026-11-20")
    client.detail_calls.clear()

    result, _ = run(client, cache=cache, previous={"9": "2026-11-16"})
    assert client.detail_calls == ["1"]
    assert [c.corporate_number for c in result.new] == ["1"]


def test_lookup_budget_limits_requests_and_reports_pending():
    client = FakeClient({str(n): company(str(n)) for n in range(1, 11)})
    result, cache = run(client, lookups=4)
    assert len(client.detail_calls) == 4
    assert len(result.companies) == 4
    assert result.pending == 6

    client.detail_calls.clear()
    result, _ = run(client, cache=cache, lookups=100, previous={c.corporate_number: "x" for c in result.companies})
    assert len(client.detail_calls) == 6  # 残りは次の回で調べる
    assert result.pending == 0
    assert len(result.new) == 6


def test_budget_is_shared_between_lists():
    client = FakeClient({str(n): company(str(n)) for n in range(1, 6)})
    budget = Budget(3)
    other = ListSpec(id="b", name="リストB", prefecture="東京都")
    first = build(SPEC, client, {}, {}, "2026-11-23", budget)
    second = build(other, client, {}, {}, "2026-11-23", budget)
    assert (len(first.companies), len(second.companies)) == (3, 0)
    assert budget.lookups == 0


def test_closed_companies_and_missing_details_are_left_out():
    client = FakeClient({
        "1": company("1"),
        "2": company("2", close_date="2026-01-01"),
        "3": company("3", status="閉鎖"),
    })
    result, _ = run(client)
    assert [c.corporate_number for c in result.companies] == ["1"]
    assert client.detail_calls == ["1", "2"]  # 検索結果で閉鎖と分かる会社は詳細も取りに行かない


def test_no_industry_condition_keeps_every_company_up_to_the_limit():
    spec = ListSpec(id="a", name="A", prefecture="東京都", max_companies=2)
    client = FakeClient({str(n): company(str(n), "製造業") for n in range(1, 6)})
    result, _ = run(client, spec=spec)
    assert len(result.companies) == 2


def test_search_stops_when_a_page_is_not_full():
    client = FakeClient({f"{n:04d}": company(f"{n:04d}") for n in range(PAGE_SIZE + 5)})
    result, _ = run(client, lookups=0)
    assert client.search_calls == [1, 2]
    assert result.candidates == PAGE_SIZE + 5


def test_pause_is_called_before_every_request():
    calls = []
    client = FakeClient({"1": company("1"), "2": company("2")})
    build(SPEC, client, {}, {}, "2026-11-23", Budget(10), pause=lambda: calls.append(1))
    assert len(calls) == 3  # 検索1回 + 詳細2回


def test_list_and_cache_files_round_trip(tmp_path):
    a = Company("1", "あ商事", "東京都", ("情報通信業", "製造業"), "概要, \"引用\"", "2020-04-01", 1000000, 12,
                "https://example.com/", "2026-01-01")
    b = Company("2", "い工業", closed=False)
    write_list(tmp_path / "lists" / "a.csv", [a, b], {"1": "2026-11-16", "2": "2026-11-23"})
    assert read_list(tmp_path / "lists" / "a.csv") == {"2": "2026-11-23", "1": "2026-11-16"}
    text = (tmp_path / "lists" / "a.csv").read_text(encoding="utf-8-sig")
    lines = text.splitlines()
    assert lines[1].startswith("2,い工業")  # 新しく追加された会社が上
    assert "情報通信業・製造業" in lines[2]
    assert lines[2].endswith("https://info.gbiz.go.jp/hojin/ichiran?hojinBango=1")
    assert (tmp_path / "lists" / "a.csv").read_bytes().startswith(b"\xef\xbb\xbf")

    write_list(tmp_path / "plain.csv", [a], {"1": "2026-11-16"}, with_links=False)
    assert "info.gbiz.go.jp" not in (tmp_path / "plain.csv").read_text(encoding="utf-8-sig")

    write_cache(tmp_path / "cache.json", {"1": a, "2": b})
    assert read_cache(tmp_path / "cache.json") == {"1": a, "2": b}
    assert read_cache(tmp_path / "none.json") == {}
    assert read_list(tmp_path / "none.csv") == {}


def http_error(code):
    return urllib.error.HTTPError("https://example.invalid", code, "error", None, None)


class BrokenClient(FakeClient):
    """決まった法人番号のときだけ、失敗する取得元。"""

    def __init__(self, companies, errors):
        super().__init__(companies)
        self.errors = errors

    def detail(self, number):
        if number in self.errors:
            self.detail_calls.append(number)
            raise self.errors[number]
        return super().detail(number)


def test_one_company_that_cannot_be_fetched_does_not_stop_the_list():
    companies = {str(n): company(str(n)) for n in range(1, 6)}
    for error in (http_error(404), http_error(500), ApiError("その会社はありません")):
        result, _ = run(BrokenClient(companies, {"2": error}))
        assert [c.corporate_number for c in result.companies] == ["1", "3", "4", "5"]
        assert result.unavailable == 1


def test_many_missing_companies_are_skipped_but_an_outage_stops_the_list():
    companies = {str(n): company(str(n)) for n in range(1, 8)}
    result, _ = run(BrokenClient(companies, {str(n): http_error(404) for n in range(1, 6)}))
    assert [c.corporate_number for c in result.companies] == ["6", "7"]

    down = BrokenClient(companies, {str(n): http_error(503) for n in range(1, 8)})
    with pytest.raises(urllib.error.HTTPError):
        run(down)
    assert len(down.detail_calls) == 3  # 不調の相手に、残りの会社の分まで問い合わせ続けない


def test_a_wrong_token_stops_the_list_at_once():
    client = BrokenClient({"1": company("1"), "2": company("2")}, {"1": http_error(401)})
    with pytest.raises(urllib.error.HTTPError):
        run(client)
    assert client.detail_calls == ["1"]


def test_cut_off_search_results_and_companies_over_the_limit_are_reported():
    client = FakeClient({f"{n:05d}": company(f"{n:05d}") for n in range(MAX_CANDIDATES + 1)})
    result, _ = run(client, lookups=60)
    assert result.truncated is True and result.candidates == MAX_CANDIDATES
    assert (len(result.companies), result.over_limit) == (50, 10)  # SPEC の max_companies は50

    small, _ = run(FakeClient({"1": company("1")}))
    assert (small.truncated, small.over_limit) == (False, 0)


def test_companies_waiting_since_the_first_run_are_not_reported_as_new():
    companies = {str(n): company(str(n)) for n in range(1, 6)}
    client = FakeClient(companies)
    first, cache = run(client, lookups=2, today="2026-11-16")
    assert first.waiting == {"3", "4", "5"}

    companies["6"] = company("6")  # 次の週に、本当に新しく現れた会社
    second = build(SPEC, client, cache, first.added, "2026-11-23", Budget(2),
                   first_run=False, waiting=first.waiting, created="2026-11-16")
    assert (second.new, second.backfilled, second.waiting) == ([], 2, {"5"})
    assert second.added["3"] == "2026-11-16"  # 追加日は、リストを作った日にそろえる

    third = build(SPEC, client, cache, second.added, "2026-11-30", Budget(100),
                  first_run=False, waiting=second.waiting, created="2026-11-16")
    assert [c.corporate_number for c in third.new] == ["6"]
    assert third.added["6"] == "2026-11-30" and third.waiting == set()


def test_list_file_neutralizes_formulas(tmp_path):
    bad = Company("1", "=1+1", "@東京都", ("-製造業",), "\t=1", "+2020", 1000000, 12)
    write_list(tmp_path / "a.csv", [bad], {"1": "2026-11-23"})
    with open(tmp_path / "a.csv", encoding="utf-8-sig", newline="") as f:
        row = next(csv.DictReader(f))
    assert [row[k] for k in ("法人名", "所在地", "業種", "事業概要", "設立")] == [
        "'=1+1", "'@東京都", "'-製造業", "'\t=1", "'+2020",
    ]
    assert (row["資本金"], row["従業員数"]) == ("1000000", "12")
    assert [csv_cell(v) for v in ("-200", "-1.5", "株式会社A", "")] == ["-200", "-1.5", "株式会社A", ""]
