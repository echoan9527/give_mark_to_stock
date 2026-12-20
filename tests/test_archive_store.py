import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import pandas as pd

from scan_service import store
from scan_service.import_outputs import import_output_dir, normalize_stock_code, read_csv_or_empty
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

    def test_validate_returns_warning_for_uncheckable_position_unless_strict(self):
        result = SimpleNamespace(
            signal_date=pd.Timestamp("2026-09-23"),
            benchmark_date=pd.Timestamp("2026-09-23"),
            pool_count=100,
            active_count=100,
            signal_day_count=100,
            sells=pd.DataFrame([{"代码": "601998", "操作建议": "检查行情数据"}]),
        )

        warnings = validate(result, pd.Timestamp("2026-09-23").date())
        self.assertEqual(len(warnings), 1)
        self.assertIn("601998", warnings[0])

        with self.assertRaises(ValueError):
            validate(result, pd.Timestamp("2026-09-23").date(), strict_positions=True)

    def test_publish_run_records_optional_warning_on_succeeded_run(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "runs.sqlite3"
            conn = store.connect(db_path)
            try:
                store.begin_run(conn, "run-warn", "2026-09-24", "20260923", "2026-09-24T06:30:00+08:00", "run.log")
                result = SimpleNamespace(
                    signal_date=pd.Timestamp("2026-09-23"),
                    benchmark_date=pd.Timestamp("2026-09-23"),
                    output_paths=("live_outputs/MAIN_20260923_run-warn", "b.csv", "b.html", "s.csv", "s.html"),
                    pool_count=100,
                    active_count=100,
                    signal_day_count=100,
                    market_state={"ma20_ratio": 0.3},
                    regime_controls={"regime": "弱"},
                    params={"BUY_SCORE_THRESHOLD": 70},
                    signals=pd.DataFrame(),
                    sells=pd.DataFrame([{"代码": "601998", "操作建议": "检查行情数据"}]),
                    positions=pd.DataFrame([{"代码": "601998"}]),
                )
                store.publish_run(conn, "run-warn", "2026-09-24T06:40:00+08:00", result, warning="警告：持仓停牌")
                run = store.get_run(conn, "run-warn")
            finally:
                conn.dispose()

            self.assertEqual(run["status"], "succeeded")
            self.assertEqual(run["error"], "警告：持仓停牌")

    def test_get_latest_reports_stale_notice_for_past_or_failed_runs(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "runs.sqlite3"
            conn = store.connect(db_path)
            try:
                store.begin_run(conn, "run-ok", "2026-09-24", "20260923", "2026-09-24T06:30:00+08:00", "ok.log")
                result = SimpleNamespace(
                    signal_date=pd.Timestamp("2026-09-23"),
                    benchmark_date=pd.Timestamp("2026-09-23"),
                    output_paths=("live_outputs/MAIN_20260923_run-ok", "b.csv", "b.html", "s.csv", "s.html"),
                    pool_count=100,
                    active_count=100,
                    signal_day_count=100,
                    market_state={"ma20_ratio": 0.4},
                    regime_controls={"regime": "中"},
                    params={"BUY_SCORE_THRESHOLD": 70},
                    signals=pd.DataFrame(),
                    sells=pd.DataFrame(),
                    positions=pd.DataFrame(),
                )
                store.publish_run(conn, "run-ok", "2026-09-24T06:40:00+08:00", result)

                fresh = store.get_latest(conn, today="2026-09-24")
                self.assertTrue(fresh["is_today_execution"])
                self.assertIsNone(fresh["stale_notice"])

                past = store.get_latest(conn, today="2026-09-25")
                self.assertFalse(past["is_today_execution"])
                self.assertIn("2026-09-24", past["stale_notice"])

                store.begin_run(conn, "run-fail", "2026-09-25", "20260924", "2026-09-25T06:30:00+08:00", "fail.log")
                store.fail_run(conn, "run-fail", "2026-09-25T06:31:00+08:00", RuntimeError("timeout"))
                after_fail = store.get_latest(conn, today="2026-09-25")
                self.assertEqual(after_fail["result"]["run_id"], "run-ok")
                self.assertEqual(after_fail["recent_run"]["run_id"], "run-fail")
                self.assertIn("执行失败", after_fail["stale_notice"])
            finally:
                conn.dispose()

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

    def _write_mock_output_dir(
        self,
        base_dir,
        dir_name,
        *,
        regime="弱",
        ma20="23.73%",
        ma60="44.49%",
        stock_count=3007,
        buy_rows=None,
        sell_rows=None,
    ):
        output_dir = Path(base_dir) / dir_name
        output_dir.mkdir(parents=True, exist_ok=True)
        suffix = dir_name[len("MAIN_") :]
        buy_df = pd.DataFrame(buy_rows or [])
        sell_df = pd.DataFrame(sell_rows or [])
        buy_df.to_csv(output_dir / f"Today_Buy_Signals_MAIN_{suffix}.csv", index=False, encoding="utf-8-sig")
        sell_df.to_csv(output_dir / f"Today_Sell_Check_MAIN_{suffix}.csv", index=False, encoding="utf-8-sig")
        html = (
            f'<div class="meta">市场环境：{regime} | MA20宽度：{ma20} | MA60宽度：{ma60} | '
            f"可用股票数：{stock_count} | 当前环境最多持仓：1 | 建议单票仓位：4.00%</div>"
        )
        (output_dir / f"Today_Buy_Signals_MAIN_{suffix}.html").write_text(html, encoding="utf-8")
        (output_dir / f"Today_Sell_Check_MAIN_{suffix}.html").write_text("<html></html>", encoding="utf-8")
        return output_dir

    def test_import_valid_output_leaves_unknown_counts_null(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            output_dir = self._write_mock_output_dir(
                temp_dir,
                "MAIN_20260928_20260929_105027",
                buy_rows=[{"代码": "002879", "名称": "长缆科技", "信号日": "2026-09-28", "买入分数": 86}],
                sell_rows=[{"代码": "601998", "操作建议": "继续持有"}],
            )
            conn = store.connect(Path(temp_dir) / "runs.sqlite3")
            try:
                run_id, status = import_output_dir(conn, output_dir)
                run = store.get_run(conn, run_id)
            finally:
                conn.dispose()

            self.assertEqual(status, "imported")
            self.assertEqual(run["active_count"], 3007)
            self.assertIsNone(run["pool_count"])
            self.assertIsNone(run["signal_day_count"])

    def test_import_rejects_zero_breadth_and_low_stock_count(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            zero_dir = self._write_mock_output_dir(
                temp_dir,
                "MAIN_20260924_20260928_172753",
                ma20="0.00%",
                ma60="0.00%",
                stock_count=2967,
            )
            tiny_dir = self._write_mock_output_dir(
                temp_dir,
                "MAIN_20260923_20260924_173136_c8def776",
                ma20="25.00%",
                ma60="40.00%",
                stock_count=2,
            )
            bad_sell_dir = self._write_mock_output_dir(
                temp_dir,
                "MAIN_20260928_20260929_111111",
                sell_rows=[{"代码": "601998", "操作建议": "检查行情数据"}],
            )
            conn = store.connect(Path(temp_dir) / "runs.sqlite3")
            try:
                for bad_dir in (zero_dir, tiny_dir, bad_sell_dir):
                    with self.assertRaises(ValueError):
                        import_output_dir(conn, bad_dir)
                self.assertEqual(store.get_dates(conn), [])
            finally:
                conn.dispose()


if __name__ == "__main__":
    unittest.main()
