from sales_list.builder import Budget, build
from sales_list.companies import Company, read_cache, read_list, write_cache, write_list
from sales_list.config import ListSpec
from sales_list.gbizinfo import PAGE_SIZE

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
