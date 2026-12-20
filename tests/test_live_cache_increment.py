import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

import today_buy_signal_main as live


def _make_daily_frame(dates, closes, volumes=None):
    if volumes is None:
        volumes = [1_000_000 + i * 1000 for i in range(len(dates))]
    return pd.DataFrame(
        {
            "开盘": closes,
            "最高": [value + 0.5 for value in closes],
            "最低": [value - 0.5 for value in closes],
            "收盘": closes,
            "成交量": volumes,
        },
        index=pd.DatetimeIndex(dates, name="日期"),
    )


def _to_raw_ak_frame(df):
    raw = df[["开盘", "最高", "最低", "收盘", "成交量"]].copy()
    raw.insert(0, "date", raw.index.strftime("%Y-%m-%d"))
    raw.rename(
        columns={
            "开盘": "open",
            "最高": "high",
            "最低": "low",
            "收盘": "close",
            "成交量": "volume",
        },
        inplace=True,
    )
    return raw.reset_index(drop=True)


class LiveCacheIncrementTest(unittest.TestCase):
    def test_recalc_refreshes_amount_columns_for_increment_rows(self):
        dates = pd.date_range("2026-01-01", periods=220, freq="B")
        closes = [100 + i * 0.1 + (1 if i % 2 == 0 else -1) for i in range(220)]
        base = pd.DataFrame(
            {
                "开盘": closes,
                "最高": [value + 1 for value in closes],
                "最低": [value - 1 for value in closes],
                "收盘": closes,
                "成交量": range(1000, 1220),
            },
            index=pd.DatetimeIndex(dates, name="日期"),
        )
        cached = live.recalc_stock_indicators(base.iloc[:170])
        increment = base.iloc[170:].copy()

        combined = pd.concat([cached, increment])
        combined = combined[~combined.index.duplicated(keep="last")].sort_index()

        refreshed = live.recalc_stock_indicators(combined)

        self.assertEqual(refreshed.index[-1], dates[-1])
        self.assertGreater(len(refreshed), len(cached))
        self.assertFalse(refreshed.tail(30)["成交额估算"].isna().any())
        self.assertFalse(refreshed.tail(30)["Amount_MA20"].isna().any())

    def test_incremental_fetch_uses_overlap_and_appends_when_qfq_matches(self):
        dates = pd.date_range("2025-01-01", periods=150, freq="B")
        closes = [round(10.0 + i * 0.02, 2) for i in range(150)]
        full_df = _make_daily_frame(dates, closes)
        cached_df = live.recalc_stock_indicators(full_df.iloc[:145])
        calls = []

        def fake_fetch(symbol, start_date, end_date):
            calls.append((symbol, start_date, end_date))
            mask = (full_df.index >= pd.to_datetime(start_date)) & (full_df.index <= pd.to_datetime(end_date))
            return _to_raw_ak_frame(full_df.loc[mask])

        with tempfile.TemporaryDirectory() as temp_dir:
            cache_path = Path(temp_dir) / "sz000001.csv"
            cached_df.to_csv(cache_path, encoding="utf-8-sig")
            with (
                patch.dict(live.LIVE_CONFIG, {"CACHE_DIR": temp_dir, "CACHE_OVERLAP_BARS": 5}),
                patch.object(live, "fetch_stock_increment", side_effect=fake_fetch),
                patch.object(live.time, "sleep"),
            ):
                loaded = live.load_live_stock_data("000001", "平安银行", dates[-1].strftime("%Y%m%d"))

        self.assertIsNotNone(loaded)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][1], dates[140].strftime("%Y%m%d"))
        self.assertEqual(loaded.index[-1], dates[-1])
        self.assertEqual(len(loaded), len(full_df))

    def test_qfq_mismatch_triggers_full_refetch_and_replaces_cache(self):
        dates = pd.date_range("2025-01-01", periods=150, freq="B")
        old_closes = [round(10.0 + i * 0.02, 2) for i in range(150)]
        # Simulate an ex-dividend shift reducing historical qfq prices by 0.50 RMB
        adjusted_closes = [round(c - 0.50, 2) for c in old_closes]
        old_cached = live.recalc_stock_indicators(_make_daily_frame(dates[:145], old_closes[:145]))
        new_full = _make_daily_frame(dates, adjusted_closes)
        calls = []

        def fake_fetch(symbol, start_date, end_date):
            calls.append((symbol, start_date, end_date))
            mask = (new_full.index >= pd.to_datetime(start_date)) & (new_full.index <= pd.to_datetime(end_date))
            return _to_raw_ak_frame(new_full.loc[mask])

        with tempfile.TemporaryDirectory() as temp_dir:
            cache_path = Path(temp_dir) / "sz000001.csv"
            old_cached.to_csv(cache_path, encoding="utf-8-sig")
            with (
                patch.dict(
                    live.LIVE_CONFIG,
                    {"CACHE_DIR": temp_dir, "CACHE_OVERLAP_BARS": 5, "HISTORY_START": "20250101"},
                ),
                patch.object(live, "fetch_stock_increment", side_effect=fake_fetch),
                patch.object(live.time, "sleep"),
            ):
                loaded = live.load_live_stock_data("000001", "平安银行", dates[-1].strftime("%Y%m%d"))
                saved = pd.read_csv(cache_path, index_col="日期", parse_dates=True)

        self.assertIsNotNone(loaded)
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0][1], dates[140].strftime("%Y%m%d"))
        self.assertEqual(calls[1][1], "20250101")
        # Historical price in cache must reflect the new qfq series, not the stale pre-dividend price
        self.assertAlmostEqual(loaded.loc[dates[0], "收盘"], adjusted_closes[0], places=4)
        self.assertAlmostEqual(saved.loc[dates[0], "收盘"], adjusted_closes[0], places=4)
        self.assertAlmostEqual(saved.loc[dates[-1], "收盘"], adjusted_closes[-1], places=4)

    def test_qfq_mismatch_full_refetch_failure_skips_without_corrupting_cache(self):
        dates = pd.date_range("2025-01-01", periods=150, freq="B")
        old_closes = [round(10.0 + i * 0.02, 2) for i in range(150)]
        adjusted_closes = [round(c - 0.50, 2) for c in old_closes]
        old_cached = live.recalc_stock_indicators(_make_daily_frame(dates[:145], old_closes[:145]))
        new_full = _make_daily_frame(dates, adjusted_closes)

        def fake_fetch(symbol, start_date, end_date):
            if start_date == "20250101":
                raise RuntimeError("network timeout")
            mask = (new_full.index >= pd.to_datetime(start_date)) & (new_full.index <= pd.to_datetime(end_date))
            return _to_raw_ak_frame(new_full.loc[mask])

        with tempfile.TemporaryDirectory() as temp_dir:
            cache_path = Path(temp_dir) / "sz000001.csv"
            old_cached.to_csv(cache_path, encoding="utf-8-sig")
            original_bytes = cache_path.read_bytes()
            with (
                patch.dict(
                    live.LIVE_CONFIG,
                    {"CACHE_DIR": temp_dir, "CACHE_OVERLAP_BARS": 5, "HISTORY_START": "20250101"},
                ),
                patch.object(live, "fetch_stock_increment", side_effect=fake_fetch),
                patch.object(live.time, "sleep"),
            ):
                loaded = live.load_live_stock_data("000001", "平安银行", dates[-1].strftime("%Y%m%d"))
            after_bytes = cache_path.read_bytes()

        self.assertIsNone(loaded)
        self.assertEqual(original_bytes, after_bytes)

    def test_no_new_bars_does_not_rewrite_cache_file(self):
        dates = pd.date_range("2025-01-01", periods=150, freq="B")
        closes = [round(10.0 + i * 0.02, 2) for i in range(150)]
        cached_df = live.recalc_stock_indicators(_make_daily_frame(dates[:145], closes[:145]))

        def fake_fetch(symbol, start_date, end_date):
            # Simulate suspended stock: no bars newer than dates[144]
            mask = cached_df.index >= pd.to_datetime(start_date)
            return _to_raw_ak_frame(cached_df.loc[mask])

        with tempfile.TemporaryDirectory() as temp_dir:
            cache_path = Path(temp_dir) / "sz000001.csv"
            cached_df.to_csv(cache_path, encoding="utf-8-sig")
            mtime_before = cache_path.stat().st_mtime_ns
            with (
                patch.dict(live.LIVE_CONFIG, {"CACHE_DIR": temp_dir, "CACHE_OVERLAP_BARS": 5}),
                patch.object(live, "fetch_stock_increment", side_effect=fake_fetch),
                patch.object(live.time, "sleep"),
            ):
                loaded = live.load_live_stock_data("000001", "平安银行", dates[-1].strftime("%Y%m%d"))
            mtime_after = cache_path.stat().st_mtime_ns

        self.assertIsNotNone(loaded)
        self.assertEqual(mtime_before, mtime_after)

    def test_load_live_market_data_concurrent_returns_deterministic_sorted_order(self):
        pool = {"600000": "浦发银行", "000001": "平安银行", "000002": "万科A", "601998": "中信银行"}

        def fake_load(code, name, scan_end, **_kwargs):
            if code == "000002":
                return None
            return pd.DataFrame({"收盘": [10.0]})

        with tempfile.TemporaryDirectory() as temp_dir:
            with (
                patch.dict(live.LIVE_CONFIG, {"CACHE_DIR": temp_dir, "FETCH_MAX_WORKERS": 4}),
                patch.object(live.bt, "get_filtered_market_pool", return_value=pool),
                patch.object(live, "load_live_stock_data", side_effect=fake_load),
                patch.object(live, "_warmup_js_runtime"),
            ):
                stats = {}
                market_data, active_pool = live.load_live_market_data("20260928", stats)

        self.assertEqual(stats["pool_count"], 4)
        self.assertEqual(list(market_data.keys()), ["000001", "600000", "601998"])
        self.assertEqual(list(active_pool.keys()), ["000001", "600000", "601998"])

    def test_default_http_timeout_injects_and_restores_requests_timeout(self):
        captured = []
        original_method = live.requests.Session.request

        def fake_request(self, method, url, **kwargs):
            captured.append(kwargs.get("timeout"))
            return "ok"

        with patch.object(live.requests.Session, "request", fake_request):
            session = live.requests.Session()
            with live.default_http_timeout(15):
                session.request("GET", "https://example.com")
                session.request("GET", "https://example.com", timeout=3)
            # Restored after context manager exits
            session.request("GET", "https://example.com")

        self.assertEqual(captured, [15, 3, None])
        self.assertIs(live.requests.Session.request, original_method)


if __name__ == "__main__":
    unittest.main()
