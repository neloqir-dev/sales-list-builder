"""毎週の処理の入口:条件に合う企業を取得 → リストを更新 → 新着を通知。

使い方:
    python -m sales_list.main                    # gBizINFOから取得
    python -m sales_list.main --source sample --data-dir trial --dry-run   # APIトークンなしで試す
"""

from __future__ import annotations

import argparse
import csv
import json
import logging
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from . import gbizinfo, notify, sample_source, sheets
from .builder import Budget, Result, build
from .companies import read_cache, read_list, write_cache, write_list
from .config import load_lists
from .retry import describe_error

log = logging.getLogger("sales_list")

JST = ZoneInfo("Asia/Tokyo")
REQUEST_INTERVAL_SECONDS = 1.2  # 問い合わせのたびに空ける間隔
DEFAULT_MAX_LOOKUPS = 300  # 1回の実行で詳細を取得する会社数の上限
RUN_LOG_FIELDS = ["実行日時", "取得元", "リスト数", "掲載社数", "新着", "失敗", "メモ"]


def load_dotenv(path: Path) -> None:
    """手元で動かすとき用。.env の内容を環境変数に読み込む(設定済みの値は上書きしない)。"""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


def read_index(path: Path) -> dict:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def write_state(path: Path, data: dict) -> None:
    """次の回に引き継ぐ記録。引き継ぐものがなければ、ファイルを残さない。"""
    if data:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    else:
        path.unlink(missing_ok=True)


def append_run_log(path: Path, row: dict[str, str]) -> None:
    is_new = not path.exists()
    with open(path, "a", encoding="utf-8-sig" if is_new else "utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=RUN_LOG_FIELDS, lineterminator="\n")
        if is_new:
            writer.writeheader()
        writer.writerow(row)


def make_pause(sleep=time.sleep):
    """最初の1回を除き、問い合わせのたびに間隔を空ける関数を作る。"""
    state = {"first": True}

    def pause() -> None:
        if state["first"]:
            state["first"] = False
        else:
            sleep(REQUEST_INTERVAL_SECONDS)

    return pause


SHEET_HEADER = ["法人番号", "法人名", "所在地", "業種", "事業概要", "設立", "資本金", "従業員数", "Webサイト", "追加日"]


def sheet_tab(result: Result, name: str = "") -> dict:
    """スプレッドシートに書き出す内容:1つのリストを1枚のシートにする(新しく追加された会社が上)。"""
    companies = sorted(result.companies, key=lambda c: c.name)
    companies.sort(key=lambda c: result.added.get(c.corporate_number, ""), reverse=True)
    blank = lambda v: "" if v is None else v  # noqa: E731
    return sheets.tab(
        name or result.spec.name,
        SHEET_HEADER,
        [[c.corporate_number, c.name, c.location, "・".join(c.industries), c.summary, c.founded,
          blank(c.capital), blank(c.employees), c.url, result.added.get(c.corporate_number, "")]
         for c in companies],
    )


def run(args: argparse.Namespace) -> int:
    data_dir = Path(args.data_dir)
    lists_dir = data_dir / "lists"
    index_path = data_dir / "lists.json"
    cache_path = Path(args.cache)
    waiting_path = cache_path.with_name("waiting.json")  # 最初の回に調べきれなかった会社
    unsent_path = cache_path.with_name("unsent.json")  # 送れなかった通知
    now = datetime.now(JST)
    today = args.today or now.strftime("%Y-%m-%d")

    index = read_index(index_path)
    same_source = index.get("mode") == args.source

    if args.source == "gbizinfo":
        token = os.environ.get("GBIZINFO_API_TOKEN", "")
        if not token:
            raise RuntimeError("GBIZINFO_API_TOKEN が設定されていません(.env または GitHub Secrets)")
        specs = load_lists(args.config)
        client = gbizinfo.Client(token)
        cache = read_cache(cache_path)
        waiting = read_index(waiting_path) if same_source else {}
        unsent = read_index(unsent_path)
        pause = make_pause()
    else:
        specs = sample_source.SPECS
        client = sample_source.SampleClient(today)
        cache, waiting, unsent = {}, {}, {}
        pause = lambda: None  # noqa: E731 - サンプルは通信しないので待たない

    if index and not same_source:
        # サンプルデータと実データを混ぜない。取得元を切り替えたらリストは作り直す
        log.info("取得元が変わったため、これまでのリストを使わず新しく作ります")
        for old in lists_dir.glob("*.csv"):
            old.unlink()

    budget = Budget(lookups=args.max_lookups)
    results: list[Result] = []
    failures: list[tuple[str, str]] = []
    entries = []
    for spec in specs:
        path = lists_dir / f"{spec.id}.csv"
        previous = next((e for e in index.get("lists", []) if e.get("id") == spec.id), None) if same_source else None
        # 前回が0社でも、リストのファイルがあれば「初めて」ではない
        first_run = not path.exists()
        created = today if first_run else (previous or {}).get("created", "")
        try:
            result = build(spec, client, cache, read_list(path), today, budget, pause,
                           first_run=first_run, waiting=set(waiting.get(spec.id, [])), created=created)
        except Exception as error:  # noqa: BLE001 - 1つのリストの失敗で全体を止めない
            reason = str(error) if isinstance(error, gbizinfo.ApiError) else describe_error(error)
            log.error("更新失敗: %s(%s)", spec.name, reason)
            failures.append((spec.name, reason))
            if previous:
                entries.append({**previous, "new_count": 0})  # 前回のリストを残す。今回の新着はない
            continue
        write_list(path, result.companies, result.added, with_links=args.source == "gbizinfo")
        results.append(result)
        waiting[spec.id] = sorted(result.waiting)
        entries.append(
            {
                "id": spec.id,
                "name": spec.name,
                "conditions": spec.describe(),
                "count": len(result.companies),
                "new_count": 0 if result.first_run else len(result.new),
                "pending": result.pending,
                "unavailable": result.unavailable,
                "searched": result.candidates if result.truncated else 0,  # 検索結果を途中で打ち切ったときだけ入る
                "over_limit": result.over_limit,
                "created": created,
                "file": f"lists/{spec.id}.csv",
            }
        )

    if args.source == "gbizinfo":
        write_cache(cache_path, cache)
        ids = {spec.id for spec in specs}
        write_state(waiting_path, {key: numbers for key, numbers in waiting.items() if numbers and key in ids})
    data_dir.mkdir(parents=True, exist_ok=True)
    index_path.write_text(
        json.dumps(
            {
                "mode": args.source,
                "updated_at": now.strftime("%Y-%m-%d %H:%M") if not args.today else f"{today} 06:00",
                "today": today,
                "lists": entries,
                "failed": [{"name": name, "reason": reason} for name, reason in failures],
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    message = notify.build_message(today, results, failures, os.environ.get("SITE_URL", ""))
    notify_failed: list[str] = []
    if message and args.dry_run:
        log.info("通知の内容(--dry-run のため送信しません):\n%s", message)
    elif message or unsent:
        notify_failed, unsent = notify.deliver(
            message,
            unsent,
            {"Slack": os.environ.get("SLACK_WEBHOOK_URL", ""), "Discord": os.environ.get("DISCORD_WEBHOOK_URL", "")},
        )
        if args.source == "gbizinfo":
            write_state(unsent_path, unsent)  # 送れなかった分は、次の回に送り直す

    # スプレッドシートへの書き出し(設定してある場合だけ)。確認のみの実行では送らない
    names = sheets.unique_names([(spec.id, spec.name) for spec in specs])
    if results and not args.dry_run and sheets.push_if_configured([sheet_tab(r, names[r.spec.id]) for r in results]):
        notify_failed.append("スプレッドシート")

    pending = sum(r.pending for r in results)
    memo = []
    if pending:
        memo.append(f"未調査 {pending}社(次回以降に調べます)")
    if sum(r.unavailable for r in results):
        memo.append(f"取得できず {sum(r.unavailable for r in results)}社")
    if sum(r.backfilled for r in results):
        memo.append(f"後から調べて追加 {sum(r.backfilled for r in results)}社")
    if any(r.truncated for r in results):
        memo.append("検索結果が多く、途中まで: " + "・".join(r.spec.name for r in results if r.truncated))
    if sum(r.over_limit for r in results):
        memo.append(f"上限をこえて載せていない {sum(r.over_limit for r in results)}社")
    if notify_failed:
        memo.append("送信失敗: " + "・".join(notify_failed))
    append_run_log(
        data_dir / "run_log.csv",
        {
            "実行日時": now.strftime("%Y-%m-%d %H:%M"),
            "取得元": args.source,
            "リスト数": str(len(results)),
            "掲載社数": str(sum(len(r.companies) for r in results)),
            "新着": str(sum(len(r.new) for r in results if not r.first_run)),
            "失敗": str(len(failures)),
            "メモ": " / ".join(memo),
        },
    )
    log.info("完了: リスト %s件 / 失敗 %s件", len(results), len(failures))
    return 1 if failures or notify_failed else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="営業リスト自動作成")
    parser.add_argument("--source", choices=["gbizinfo", "sample"], default="gbizinfo")
    parser.add_argument("--config", default="config/lists.toml")
    parser.add_argument("--data-dir", default="docs/data")
    parser.add_argument("--cache", default="data/cache.json", help="調査済みの会社の記録")
    parser.add_argument("--max-lookups", type=int, default=DEFAULT_MAX_LOOKUPS,
                        help="1回の実行で詳細を取得する会社数の上限")
    parser.add_argument("--today", help="記録する日付(YYYY-MM-DD)。省略時は今日(日本時間)")
    parser.add_argument("--dry-run", action="store_true", help="通知を送らず内容だけ表示する")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    load_dotenv(Path(".env"))

    try:
        return run(args)
    except Exception as error:  # noqa: BLE001 - 想定外の失敗も通知してから終了する
        log.exception("処理が途中で止まりました")
        if not args.dry_run:
            notify.send(
                f"【営業リスト】処理が途中で止まりました\n{describe_error(error)}",
                slack_url=os.environ.get("SLACK_WEBHOOK_URL", ""),
                discord_url=os.environ.get("DISCORD_WEBHOOK_URL", ""),
            )
        return 1


if __name__ == "__main__":
    sys.exit(main())
