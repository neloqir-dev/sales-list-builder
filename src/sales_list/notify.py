"""SlackとDiscordへの通知(どちらもWebhook)。"""

from __future__ import annotations

import json
import logging
import urllib.request
from typing import Callable

from .builder import Result
from .retry import call_with_retry, describe_error

log = logging.getLogger(__name__)

DISCORD_LIMIT = 1900  # Discordは1通2,000文字まで
USER_AGENT = "sales-list-builder/1.0"
NAMES_SHOWN = 8  # 1つのリストにつき、通知に載せる新着の社数
MAX_UNSENT = 5  # 送れなかった通知を、宛先ごとにいくつまで取っておくか


def _limits(result: Result) -> list[str]:
    """上限のために載せていない会社があれば、だまって捨てずに知らせる。"""
    lines = []
    if result.truncated:
        lines.append(f"※ 検索結果が多いため、先頭の {result.candidates:,}社だけを調べています(条件をしぼると、残りも調べられます)")
    if result.over_limit:
        lines.append(f"※ 上限の {result.spec.max_companies:,}社をこえた {result.over_limit:,}社は、載せていません")
    return lines


def build_message(
    today: str,
    results: list[Result],
    failures: list[tuple[str, str]],
    site_url: str = "",
) -> str | None:
    """通知文を作る。新着も失敗もなければ None(通知しない)。"""
    noteworthy = [r for r in results if r.new]
    if not noteworthy and not failures:
        return None

    lines = [f"【営業リスト】{today} 更新"]
    for result in noteworthy:
        total = len(result.companies)
        if result.first_run:
            lines.append(f"■ {result.spec.name}: {total}社のリストを作成しました")
            lines.extend(_limits(result))
            continue
        lines.append(f"■ {result.spec.name}: 新着 {len(result.new)}社(全 {total}社)")
        for company in result.new[:NAMES_SHOWN]:
            lines.append(f"・{company.name}({company.location})")
        if len(result.new) > NAMES_SHOWN:
            lines.append(f"…ほか {len(result.new) - NAMES_SHOWN}社")
        if result.backfilled:
            lines.append(f"(ほかに、前からあって後から調べた会社を {result.backfilled}社 加えました)")
        lines.extend(_limits(result))
    if failures:
        lines.append(f"⚠ 更新できなかったリスト {len(failures)}件")
        lines.extend(f"・{name}({reason})" for name, reason in failures)
    if site_url:
        lines.append(f"一覧画面: {site_url}")
    return "\n".join(lines)


def http_post_json(url: str, payload: dict, timeout: float = 15.0) -> None:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "User-Agent": USER_AGENT},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout):
        pass


def send(
    text: str,
    *,
    slack_url: str = "",
    discord_url: str = "",
    post_json: Callable[[str, dict], None] = http_post_json,
    sleep: Callable[[float], None] | None = None,
) -> list[str]:
    """登録されている宛先すべてに送る。送れなかった宛先の名前を返す。"""
    targets = []
    if slack_url:
        targets.append(("Slack", slack_url, {"text": text}))
    if discord_url:
        content = text if len(text) <= DISCORD_LIMIT else text[:DISCORD_LIMIT] + "\n…(以下省略)"
        targets.append(("Discord", discord_url, {"content": content}))
    if not targets:
        log.info("通知先が未登録のため、通知は送りません")
        return []

    retry_options = {"sleep": sleep} if sleep else {}
    failed: list[str] = []
    for name, url, payload in targets:
        try:
            call_with_retry(lambda: post_json(url, payload), **retry_options)
            log.info("%s に通知しました", name)
        except Exception as error:  # noqa: BLE001 - 通知の失敗で全体を止めない
            log.error("%s への通知に失敗しました(%s)", name, describe_error(error))
            failed.append(name)
    return failed


def deliver(message: str | None, unsent: dict[str, list[str]], urls: dict[str, str], **options):
    """前回送れなかった通知を先に送り、続けて今回の通知を送る。

    urls は 宛先の名前("Slack" / "Discord")→ URL。
    送れなかった宛先の名前と、次の回に送り直す通知を返す。
    """
    failed: list[str] = []
    left: dict[str, list[str]] = {}
    if message and not any(urls.values()):
        log.info("通知先が未登録のため、通知は送りません")
    for name, url in urls.items():
        if not url:
            continue
        queue = [*unsent.get(name, []), *([message] if message else [])]
        while queue and not send(queue[0], **{f"{name.lower()}_url": url}, **options):
            queue.pop(0)
        if queue:
            failed.append(name)
            left[name] = queue[-MAX_UNSENT:]
    return failed, left
