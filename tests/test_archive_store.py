import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import pandas as pd

from scan_service import store
from scan_service.import_outputs import normalize_stock_code, read_csv_or_empty
from scan_service.job import parse_day, resolve_run_dates, validate


class ArchiveStoreTest(unittest.TestCase):
    def test_normalize_stock_code_preserves_six_digits(self):
        self.assertEqual(normalize_stock_code("0002879"), "0002879")
        self.assertEqual(normalize_stock_code(2879), "002879")
        self.assertEqual(normalize_stock_code(592), "000592")

    def test_publish_and_read_latest_run(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "runs.sqlite3"
            conn = store.connect(db_path)
            store.begin_run(conn, "run-1", "2026-09-24", "20260923", "2026-09-24T06:30:00+08:00", "run.log")
            result = SimpleNamespace(
                signal_date=pd.Timestamp("2026-09-23"),
                benchmark_date=pd.Timestamp("2026-09-23"),
                output_paths=("live_outputs/MAIN_20260923_run-1", "buy.csv", "buy.html", "sell.csv", "sell.html"),
                pool_count=2,
                active_count=2,
                signal_day_count=2,
                market_state={"ma20_ratio": 0.6},
                regime_controls={"regime": "中性", "allow_new_positions": True},
                params={"BUY_SCORE_THRESHOLD": 70},
                signals=pd.DataFrame([{"代码": "000001", "名称": "平安银行", "买入分数": 72}]),
                sells=pd.DataFrame([{"代码": "601998", "操作建议": "继续持有"}]),
                positions=pd.DataFrame([{"代码": "601998", "买入价": 8.393}]),
            )

            store.publish_run(conn, "run-1", "2026-09-24T06:40:00+08:00", result)

            latest = store.get_latest(conn)
            self.assertEqual(latest["result"]["run_id"], "run-1")
            self.assertEqual(latest["result"]["signal_date"], "2026-09-23")
            self.assertEqual(latest["result"]["buy_signals"][0]["代码"], "000001")
            self.assertEqual(store.get_success_for_signal_date(conn, "2026-09-23")["run_id"], "run-1")
            self.assertEqual(store.get_dates(conn), ["2026-09-24"])

    def test_validate_rejects_stale_signal_date(self):
        result = SimpleNamespace(
            signal_date=pd.Timestamp("2026-09-22"),
            benchmark_date=pd.Timestamp("2026-09-23"),
            pool_count=100,
            active_count=100,
            signal_day_count=100,
            sells=pd.DataFrame(),
        )

        with self.assertRaises(ValueError):
            validate(result, pd.Timestamp("2026-09-23").date())

    def test_resolve_run_dates_uses_previous_trading_day(self):
        target, expected = resolve_run_dates(
            pd.Timestamp("2026-09-28").date(),
            {
                pd.Timestamp("2026-09-23").date(),
                pd.Timestamp("2026-09-24").date(),
                pd.Timestamp("2026-09-25").date(),
                pd.Timestamp("2026-09-28").date(),
            },
        )

        self.assertEqual(target, "20260925")
        self.assertEqual(expected, pd.Timestamp("2026-09-25").date())

    def test_resolve_run_dates_honors_manual_target(self):
        target, expected = resolve_run_dates(
            pd.Timestamp("2026-09-24").date(),
            {pd.Timestamp("2026-09-24").date()},
            target_date="2026-09-22",
        )

        self.assertEqual(target, "20260922")
        self.assertEqual(expected, pd.Timestamp("2026-09-22").date())

    def test_parse_day_accepts_compact_date(self):
        self.assertEqual(parse_day("20260923"), pd.Timestamp("2026-09-23").date())

    def test_skip_run_records_reason(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "runs.sqlite3"
            conn = store.connect(db_path)
            store.begin_run(conn, "run-skip", "2026-09-24", "20260923", "2026-09-24T06:30:00+08:00", "run.log")

            store.skip_run(conn, "run-skip", "2026-09-24T06:30:01+08:00", "已有成功批次")

            run = store.get_run(conn, "run-skip")
            self.assertEqual(run["status"], "skipped")
            self.assertEqual(run["error"], "已有成功批次")

    def test_empty_csv_file_imports_as_empty_frame(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "empty.csv"
            path.write_text("\ufeff", encoding="utf-8")

            frame = read_csv_or_empty(path)

            self.assertTrue(frame.empty)


if __name__ == "__main__":
    unittest.main()
