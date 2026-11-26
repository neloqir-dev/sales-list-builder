"""架空のサンプルリスト(5週分の動き)を作り、sample/ と docs/data/(公開画面)に置く。

使い方:
    PYTHONPATH=src python scripts/make_sample_data.py
"""

from __future__ import annotations

import shutil
from datetime import timedelta
from pathlib import Path

from sales_list import main as app
from sales_list.sample_source import BASE_DATE

ROOT = Path(__file__).resolve().parent.parent
WEEKS = 5


def main() -> None:
    sample_dir = ROOT / "sample"
    shutil.rmtree(sample_dir, ignore_errors=True)
    for week in range(WEEKS):
        day = (BASE_DATE + timedelta(weeks=week)).isoformat()
        app.main(["--source", "sample", "--data-dir", str(sample_dir), "--today", day, "--dry-run"])
    (sample_dir / "run_log.csv").unlink()

    data_dir = ROOT / "docs" / "data"
    shutil.rmtree(data_dir, ignore_errors=True)
    shutil.copytree(sample_dir, data_dir)
    print("サンプルデータを作成しました")


if __name__ == "__main__":
    main()
