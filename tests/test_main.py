import json
import urllib.error

import pytest

from sales_list import main as app
from sales_list.builder import Result
from sales_list.companies import Company, read_list
from sales_list.config import ListSpec
from sales_list.notify import DISCORD_LIMIT, build_message, deliver, send
from sales_list.retry import describe_error

SPEC = ListSpec(id="a", name="リストA", prefecture="東京都")


def sample_run(data_dir, day):
    return app.main(["--source", "sample", "--data-dir", str(data_dir), "--today", day, "--dry-run"])


def test_sample_run_writes_lists_index_and_log(tmp_path):
    assert sample_run(tmp_path, "2026-10-26") == 0
    index = json.loads((tmp_path / "lists.json").read_text(encoding="utf-8"))
    assert index["mode"] == "sample"
    assert [entry["id"] for entry in index["lists"]] == ["tokyo-it", "osaka-food"]
    assert all(entry["new_count"] == 0 for entry in index["lists"])  # 初回は「新着」に数えない
    for entry in index["lists"]:
        assert len(read_list(tmp_path / entry["file"])) == entry["count"] > 0
    assert (tmp_path / "run_log.csv").exists()


def test_sample_lists_contain_only_matching_industries(tmp_path):
    sample_run(tmp_path, "2026-11-23")
    text = (tmp_path / "lists" / "tokyo-it.csv").read_text(encoding="utf-8-sig")
    rows = text.splitlines()[1:]
    assert rows and all(",情報通信業," in row for row in rows)
    assert "info.gbiz.go.jp" not in text  # 架空の会社には詳細ページのURLを付けない


def test_later_weeks_add_new_companies_and_keep_old_dates(tmp_path):
    sample_run(tmp_path, "2026-10-26")
    first = read_list(tmp_path / "lists" / "tokyo-it.csv")
    for day in ("2026-11-02", "2026-11-09", "2026-11-16", "2026-11-23"):
        sample_run(tmp_path, day)
    last = read_list(tmp_path / "lists" / "tokyo-it.csv")

    assert len(last) > len(first)
    assert all(last[number] == "2026-10-26" for number in first)
    assert {date for number, date in last.items() if number not in first} <= {
        "2026-11-02", "2026-11-09", "2026-11-16", "2026-11-23",
    }


def test_running_twice_on_the_same_day_changes_nothing(tmp_path):
    sample_run(tmp_path, "2026-11-23")
    before = (tmp_path / "lists" / "osaka-food.csv").read_text(encoding="utf-8-sig")
    sample_run(tmp_path, "2026-11-23")
    assert (tmp_path / "lists" / "osaka-food.csv").read_text(encoding="utf-8-sig") == before


class FakeClient:
    def __init__(self, token, fail=False):
        self.fail = fail

    def search_page(self, spec, page):
        if self.fail:
            raise urllib.error.HTTPError("https://example.invalid", 401, "error", None, None)
        return [{"corporate_number": "1234567890123", "name": "テスト株式会社", "update_date": "2026-11-01"}]

    def detail(self, number):
        return {"corporate_number": number, "name": "テスト株式会社", "industry": ["情報通信業"],
                "update_date": "2026-11-01"}


@pytest.fixture
def real_mode(tmp_path, monkeypatch):
    monkeypatch.setenv("GBIZINFO_API_TOKEN", "TOKEN")
    monkeypatch.setattr(app.time, "sleep", lambda _: None)
    monkeypatch.setattr(app.gbizinfo, "Client", FakeClient)
    return [
        "--source", "gbizinfo", "--config", "config/lists.toml", "--data-dir", str(tmp_path / "data"),
        "--cache", str(tmp_path / "cache.json"), "--today", "2026-11-23", "--dry-run",
    ]


def test_switching_to_real_data_removes_sample_lists(tmp_path, real_mode):
    sample_run(tmp_path / "data", "2026-11-23")
    assert app.main(real_mode) == 0

    lists_dir = tmp_path / "data" / "lists"
    assert [p.name for p in lists_dir.glob("*.csv")] == ["shibuya-it.csv"]
    text = (lists_dir / "shibuya-it.csv").read_text(encoding="utf-8-sig")
    assert "テスト株式会社" in text and "サンプル" not in text
    assert "https://info.gbiz.go.jp/hojin/ichiran?hojinBango=1234567890123" in text
    index = json.loads((tmp_path / "data" / "lists.json").read_text(encoding="utf-8"))
    assert index["mode"] == "gbizinfo"
    assert json.loads((tmp_path / "cache.json").read_text(encoding="utf-8"))["1234567890123"]["name"] == "テスト株式会社"


def test_failed_list_is_reported_and_exit_code_is_error(tmp_path, real_mode, monkeypatch):
    monkeypatch.setattr(app.gbizinfo, "Client", lambda token: FakeClient(token, fail=True))
    assert app.main(real_mode) == 1
    index = json.loads((tmp_path / "data" / "lists.json").read_text(encoding="utf-8"))
    assert index["failed"] == [{"name": "渋谷区の情報通信業(従業員10〜100人)", "reason": "HTTP 401"}]


def test_missing_token_fails_without_touching_data(tmp_path, monkeypatch):
    monkeypatch.delenv("GBIZINFO_API_TOKEN", raising=False)
    monkeypatch.chdir(tmp_path)  # .env を読み込ませない
    assert app.main(["--data-dir", str(tmp_path / "data"), "--dry-run"]) == 1
    assert not (tmp_path / "data").exists()


def test_pause_skips_the_first_call_only():
    waits = []
    pause = app.make_pause(waits.append)
    pause(), pause(), pause()
    assert waits == [app.REQUEST_INTERVAL_SECONDS] * 2


def result(new, total, first_run=False):
    companies = [Company(str(n), f"会社{n}", f"東京都{n}") for n in range(total)]
    return Result(spec=SPEC, companies=companies, new=companies[:new], first_run=first_run)


def test_no_message_without_new_companies_or_failures():
    assert build_message("2026-11-23", [result(0, 10)], []) is None


def test_message_lists_new_companies_and_truncates_long_lists():
    lines = build_message("2026-11-23", [result(10, 30)], [], "https://example.github.io/x/").splitlines()
    assert lines[0] == "【営業リスト】2026-11-23 更新"
    assert lines[1] == "■ リストA: 新着 10社(全 30社)"
    assert lines[2] == "・会社0(東京都0)"
    assert "…ほか 2社" in lines
    assert lines[-1] == "一覧画面: https://example.github.io/x/"


def test_first_run_message_shows_only_the_total():
    assert build_message("2026-11-23", [result(30, 30, first_run=True)], []).splitlines() == [
        "【営業リスト】2026-11-23 更新",
        "■ リストA: 30社のリストを作成しました",
    ]


def test_failures_alone_still_produce_a_message():
    assert "更新できなかったリスト 1件" in build_message("2026-11-23", [], [("リストA", "HTTP 500")])


def test_send_formats_and_failure_handling():
    sent = []

    def post_json(url, payload):
        if "slack" in url:
            raise urllib.error.URLError("down")
        sent.append(payload)

    failed = send("あ" * 3000, slack_url="https://hooks.slack.example/x", discord_url="https://discord.example/y",
                  post_json=post_json, sleep=lambda _: None)
    assert failed == ["Slack"]
    assert sent[0]["content"].startswith("あ" * DISCORD_LIMIT) and len(sent[0]["content"]) < 2000


def test_lists_are_pushed_to_the_spreadsheet_when_configured(tmp_path, monkeypatch):
    sent = []
    monkeypatch.setenv("SHEETS_WEBHOOK_URL", "https://script.example/exec")
    monkeypatch.setenv("SHEETS_TOKEN", "TOKEN")
    monkeypatch.delenv("SLACK_WEBHOOK_URL", raising=False)
    monkeypatch.delenv("DISCORD_WEBHOOK_URL", raising=False)
    monkeypatch.setattr(app.sheets, "http_post_json", lambda url, payload: sent.append(payload) or {"ok": True})

    assert app.main(["--source", "sample", "--data-dir", str(tmp_path), "--today", "2026-11-23"]) == 0

    tabs = sent[-1]["tabs"]
    assert [t["name"] for t in tabs] == [
        "【サンプル】東京都の情報通信業(従業員10〜100人)",
        "【サンプル】大阪府の食品関連(製造・卸売)",
    ]
    header, first = tabs[0]["rows"][0], tabs[0]["rows"][1]
    assert header == app.SHEET_HEADER
    assert len(tabs[0]["rows"]) - 1 == len(read_list(tmp_path / "lists" / "tokyo-it.csv"))
    assert first[-1] == "2026-11-23" and isinstance(first[7], int)  # 新しく追加された会社が上、数は数のまま

    sent.clear()
    sample_run(tmp_path, "2026-11-30")  # --dry-run では送らない
    assert sent == []


class ListClient:
    """会社の一覧をそのまま返す取得元。companies はテストの途中で足せる。"""

    companies = []

    def __init__(self, token):
        pass

    def search_page(self, spec, page):
        return [{"corporate_number": n, "name": f"会社{n}", "update_date": "1"} for n in self.companies]

    def detail(self, number):
        return {"corporate_number": number, "name": f"会社{number}", "industry": ["情報通信業"], "update_date": "1"}


@pytest.fixture
def weekly(tmp_path, real_mode, monkeypatch):
    """1週分を動かす関数。送った通知は weekly.sent に入り、weekly.down を真にすると送信に失敗する。"""
    monkeypatch.setattr(ListClient, "companies", [])
    monkeypatch.setattr(app.gbizinfo, "Client", ListClient)
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://slack.example/x")
    for name in ("DISCORD_WEBHOOK_URL", "SHEETS_WEBHOOK_URL", "SITE_URL"):
        monkeypatch.delenv(name, raising=False)
    real_send = app.notify.send

    def post_json(url, payload):
        if week.down:
            raise urllib.error.HTTPError("https://example.invalid", 404, "error", None, None)
        week.sent.append(payload["text"])

    monkeypatch.setattr(app.notify, "send", lambda text, **o: real_send(text, **{**o, "post_json": post_json}))

    def week(day, *extra):
        code = app.main([a for a in real_mode if a != "--dry-run"] + ["--today", day, *extra])
        week.index = json.loads((tmp_path / "data" / "lists.json").read_text(encoding="utf-8"))
        return code

    week.sent, week.down, week.companies = [], False, ListClient.companies
    return week


def test_first_company_after_an_empty_week_is_reported_by_name(weekly):
    assert weekly("2026-12-07") == 0
    weekly.companies.append("1")
    assert weekly("2026-12-14") == 0
    assert "新着 1社(全 1社)" in weekly.sent[-1] and "・会社1(" in weekly.sent[-1]
    assert weekly.index["lists"][0]["new_count"] == 1
    assert weekly.index["lists"][0]["created"] == "2026-12-07"


def test_companies_left_over_from_the_first_week_are_added_quietly(tmp_path, weekly):
    weekly.companies.extend(["1", "2", "3"])
    weekly("2026-12-07", "--max-lookups", "1")
    assert json.loads((tmp_path / "waiting.json").read_text(encoding="utf-8")) == {"shibuya-it": ["2", "3"]}
    count = len(weekly.sent)
    weekly("2026-12-14")
    assert len(weekly.sent) == count  # 前からいた会社だけなので、新着の通知はしない
    assert weekly.index["lists"][0]["new_count"] == 0 and weekly.index["lists"][0]["count"] == 3
    assert set(read_list(tmp_path / "data" / "lists" / "shibuya-it.csv").values()) == {"2026-12-07"}
    assert not (tmp_path / "waiting.json").exists()


def test_unsent_notification_is_sent_again_next_week(tmp_path, weekly):
    weekly("2026-12-07")
    weekly.companies.append("1")
    weekly.down = True
    assert weekly("2026-12-14") == 1
    weekly.sent.clear()
    weekly.down = False
    assert weekly("2026-12-21") == 0  # この週の新着は0社
    assert len(weekly.sent) == 1 and "2026-12-14" in weekly.sent[0] and "・会社1(" in weekly.sent[0]
    assert not (tmp_path / "unsent.json").exists()


def test_failed_list_keeps_its_companies_but_not_the_new_mark(weekly, monkeypatch):
    weekly("2026-12-07")
    weekly.companies.append("1")
    weekly("2026-12-14")
    monkeypatch.setattr(app.gbizinfo, "Client", lambda token: FakeClient(token, fail=True))
    assert weekly("2026-12-21") == 1
    assert (weekly.index["lists"][0]["count"], weekly.index["lists"][0]["new_count"]) == (1, 0)


def test_deliver_keeps_order_and_only_the_targets_that_failed():
    sent = []

    def post_json(url, payload):
        if "slack" in url:
            raise urllib.error.URLError("down")
        sent.append(payload["content"])

    failed, left = deliver("今週", {"Slack": ["先週"], "Discord": ["先週"]},
                           {"Slack": "https://slack.example/x", "Discord": "https://discord.example/y"},
                           post_json=post_json, sleep=lambda _: None)
    assert (failed, left, sent) == (["Slack"], {"Slack": ["先週", "今週"]}, ["先週", "今週"])
    assert deliver(None, {}, {"Slack": "https://slack.example/x", "Discord": ""}) == ([], {})


def test_message_tells_when_companies_are_left_out():
    r = result(1, 30)
    r.truncated, r.candidates, r.over_limit, r.backfilled = True, 2000, 5, 3
    text = build_message("2026-11-23", [r], [])
    assert "先頭の 2,000社だけ" in text and "こえた 5社は、載せていません" in text and "後から調べた会社を 3社" in text


@pytest.mark.parametrize("url", ["hooks.example.invalid/services/HIMITSU", "https://hooks.example.invalid/HIMITSU x"])
def test_mistyped_webhook_url_is_not_written_to_the_log(url, caplog):
    assert send("x", slack_url=url, sleep=lambda _: None) == ["Slack"]
    assert "HIMITSU" not in caplog.text and "URLの書き方" in caplog.text
    assert "HIMITSU" not in describe_error(ValueError("bad: https://hooks.example.invalid/HIMITSU"))
