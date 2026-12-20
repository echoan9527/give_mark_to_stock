import tempfile
import unittest
from unittest.mock import patch

import pandas as pd

import ai_back_test_all_stock as bt
import today_buy_signal_main as live


def _build_position_df(closes, ma20_values):
    dates = pd.date_range("2026-08-03", periods=len(closes), freq="B")
    return pd.DataFrame(
        {
            "开盘": closes,
            "最高": closes,
            "最低": closes,
            "收盘": closes,
            "成交量": [1_000_000] * len(closes),
            "MA20": ma20_values,
            "RSI14": [55.0] * len(closes),
        },
        index=dates,
    )


class LiveBreakdownAlignmentTest(unittest.TestCase):
    def test_prev_three_days_below_ma20_triggers_even_if_scan_day_recovers(self):
        # Days 0..2 are strictly below MA20; Day 3 (scan_date) recovers above MA20.
        # Backtest is_ma20_breakdown checks the 3 days strictly before scan_date -> True.
        df = _build_position_df([9.8, 9.7, 9.6, 10.2], [10.0, 10.0, 10.0, 10.0])
        scan_date = df.index[-1]
        market_context = {d: {"regime": "强"} for d in df.index}
        pos = {
            "代码": "601998",
            "名称": "中信银行",
            "买入日": df.index[0].strftime("%Y-%m-%d"),
            "买入价": 10.0,
            "买入数量": 1000,
            "信号日市场环境": "强",
            "备注": "",
        }

        self.assertTrue(bt.is_ma20_breakdown(df, scan_date, "强"))
        self.assertEqual(
            live.live_ma20_breakdown(df, scan_date, "强"),
            bt.is_ma20_breakdown(df, scan_date, "强"),
        )

        result = live.evaluate_position(pos, df, scan_date, market_context, {"601998": "中信银行"})
        self.assertEqual(result["操作建议"], "明日开盘卖出")
        self.assertEqual(result["触发原因"], "破位防守")
        self.assertEqual(result["近3日破位天数"], 3)

    def test_two_prev_days_plus_scan_day_below_ma20_does_not_trigger_yet(self):
        # Day 0 above MA20; Days 1, 2, 3 below MA20.
        # Backtest checks Days 0, 1, 2 (excluding scan_date Day 3) -> only 2 broken days -> False.
        df = _build_position_df([10.2, 9.8, 9.7, 9.6], [10.0, 10.0, 10.0, 10.0])
        scan_date = df.index[-1]
        market_context = {d: {"regime": "强"} for d in df.index}
        pos = {
            "代码": "601998",
            "名称": "中信银行",
            "买入日": df.index[0].strftime("%Y-%m-%d"),
            "买入价": 10.0,
            "买入数量": 1000,
            "信号日市场环境": "强",
            "备注": "",
        }

        self.assertFalse(bt.is_ma20_breakdown(df, scan_date, "强"))
        self.assertEqual(
            live.live_ma20_breakdown(df, scan_date, "强"),
            bt.is_ma20_breakdown(df, scan_date, "强"),
        )

        result = live.evaluate_position(pos, df, scan_date, market_context, {"601998": "中信银行"})
        self.assertEqual(result["操作建议"], "继续持有")
        self.assertEqual(result["触发原因"], "")
        self.assertEqual(result["近3日破位天数"], 2)

    def test_evaluate_position_shares_exit_config_switches_with_backtest(self):
        # 5 consecutive weak days on non-weak entry with return <= 10% triggers 转弱持仓退出
        # unless ENABLE_WEAK_HOLDING_EXIT is False.
        df = _build_position_df([10.0, 10.1, 10.2, 10.3, 10.4], [9.5, 9.5, 9.5, 9.5, 9.5])
        scan_date = df.index[-1]
        market_context = {d: {"regime": "弱"} for d in df.index}
        pos = {
            "代码": "601998",
            "名称": "中信银行",
            "买入日": df.index[0].strftime("%Y-%m-%d"),
            "买入价": 10.0,
            "买入数量": 1000,
            "信号日市场环境": "强",
            "备注": "",
        }

        with patch.dict(bt.CONFIG, {"ENABLE_WEAK_HOLDING_EXIT": True}):
            res_on = live.evaluate_position(pos, df, scan_date, market_context, {"601998": "中信银行"})
        with patch.dict(bt.CONFIG, {"ENABLE_WEAK_HOLDING_EXIT": False}):
            res_off = live.evaluate_position(pos, df, scan_date, market_context, {"601998": "中信银行"})

        self.assertEqual(res_on["触发原因"], "转弱持仓退出")
        self.assertEqual(res_off["操作建议"], "继续持有")
        self.assertEqual(res_off["触发原因"], "")

    def test_run_scan_excludes_held_symbols_and_tracks_remaining_slots(self):
        dates = pd.date_range("2026-06-01", periods=30, freq="B")
        scan_date = dates[-1]

        def make_candidate_df():
            closes = [10.0 + i * 0.05 for i in range(30)]
            return pd.DataFrame(
                {
                    "开盘": [c - 0.1 for c in closes],
                    "最高": [c + 0.1 for c in closes],
                    "最低": [c - 0.2 for c in closes],
                    "收盘": closes,
                    "成交量": [2_000_000] * 30,
                    "MA5": [c - 0.05 for c in closes],
                    "MA10": [c - 0.10 for c in closes],
                    "MA20": [c - 0.15 for c in closes],
                    "MA60": [c - 0.30 for c in closes],
                    "MA60_prev5": [c - 0.40 for c in closes],
                    "MA20_prev5": [c - 0.20 for c in closes],
                    "RSI14": [60.0] * 30,
                    "Vol_MA20": [1_000_000] * 30,
                    "High_20": [c - 0.01 for c in closes],
                    "Amount_MA20": [100_000_000.0] * 30,
                },
                index=dates,
            )

        market_data = {"601998": make_candidate_df(), "000001": make_candidate_df()}
        stock_pool = {"601998": "中信银行", "000001": "平安银行"}
        benchmark = pd.DataFrame(
            {"收盘": [3000.0] * 30, "MA20": [3200.0] * 30, "MA60": [3300.0] * 30, "MA20_prev5": [3250.0] * 30},
            index=dates,
        )
        positions = pd.DataFrame(
            [
                {
                    "代码": "601998",
                    "名称": "中信银行",
                    "买入日": dates[10].strftime("%Y-%m-%d"),
                    "买入价": 10.5,
                    "买入数量": 1000,
                    "信号日市场环境": "弱",
                    "备注": "",
                }
            ]
        )

        with tempfile.TemporaryDirectory() as temp_dir:
            with (
                patch.dict(live.LIVE_CONFIG, {"OUTPUT_ROOT": temp_dir}),
                patch.object(live, "load_positions", return_value=positions),
                patch.object(live, "load_live_benchmark", return_value=benchmark),
                patch.object(
                    live,
                    "load_live_market_data",
                    side_effect=lambda scan_end, stats=None, **_kwargs: (
                        stats.update({"pool_count": 2}) if stats is not None else None,
                        (market_data, stock_pool),
                    )[1],
                ),
            ):
                result = live.run_scan(scan_date.strftime("%Y%m%d"), publish=False, run_stamp="test_slots")

        # Weak market max_holdings is 1; holding 601998 ("继续持有") leaves 0 remaining slots,
        # excludes 601998 from candidates, and marks 000001 as observation-only.
        self.assertEqual(result.regime_controls["regime"], "弱")
        self.assertEqual(result.regime_controls["current_holdings"], 1)
        self.assertEqual(result.regime_controls["scheduled_sells"], 0)
        self.assertEqual(result.regime_controls["remaining_slots"], 0)
        self.assertFalse(result.regime_controls["can_open_new_positions"])
        self.assertEqual(result.signals["代码"].tolist(), ["000001"])
        self.assertIn("仅观察不开仓", result.signals["执行说明"].iloc[0])

    def test_configure_network_proxy_preserves_linux_and_opt_in_proxy(self):
        linux_env = {"HTTPS_PROXY": "http://127.0.0.1:7890"}
        self.assertFalse(bt.configure_network_proxy(platform="linux", environ=linux_env))
        self.assertEqual(linux_env["HTTPS_PROXY"], "http://127.0.0.1:7890")
        self.assertNotIn("NO_PROXY", linux_env)

        mac_opt_in = {"HTTPS_PROXY": "http://127.0.0.1:7890", "ALLOW_PROXY": "1"}
        self.assertFalse(bt.configure_network_proxy(platform="darwin", environ=mac_opt_in))
        self.assertEqual(mac_opt_in["HTTPS_PROXY"], "http://127.0.0.1:7890")

        mac_default = {"HTTPS_PROXY": "http://127.0.0.1:7890"}
        self.assertTrue(bt.configure_network_proxy(platform="darwin", environ=mac_default))
        self.assertNotIn("HTTPS_PROXY", mac_default)
        self.assertEqual(mac_default["NO_PROXY"], "*")

    def test_vectorized_build_market_context_matches_expected_breadth_and_window(self):
        dates = pd.date_range("2026-08-03", periods=4, freq="B")
        benchmark = pd.DataFrame(
            {
                "收盘": [3500.0, 3500.0, 3500.0, 3000.0],
                "MA20": [3400.0, 3400.0, 3400.0, 3400.0],
                "MA60": [3300.0, 3300.0, 3300.0, 3300.0],
                "MA20_prev5": [3350.0, 3350.0, 3350.0, 3450.0],
            },
            index=dates,
        )
        stock_a = pd.DataFrame(
            {
                "收盘": [11.0, 11.0, 9.0, 9.0],
                "MA20": [10.0, 10.0, 10.0, 10.0],
                "MA60": [10.0, 10.0, 10.0, 10.0],
                "MA60_prev5": [9.5, 9.5, 10.5, 10.5],
            },
            index=dates,
        )
        # Stock B only trades on days 1..3 and has NaN MA60_prev5 on day 1
        stock_b = pd.DataFrame(
            {
                "收盘": [12.0, 12.0, 8.0],
                "MA20": [10.0, 10.0, 10.0],
                "MA60": [10.0, 10.0, 10.0],
                "MA60_prev5": [float("nan"), 9.0, 10.5],
            },
            index=dates[1:],
        )

        ctx = bt.build_market_context(
            benchmark,
            {"000001": stock_a, "000002": stock_b},
            start_date=dates[1],
            end_date=dates[-1],
        )

        self.assertEqual(list(ctx.keys()), list(dates[1:]))
        # Day 1: both stocks above MA20/MA60 -> 1.0; only stock A has MA60 >= MA60_prev5 -> 0.5
        self.assertAlmostEqual(ctx[dates[1]]["ma20_ratio"], 1.0)
        self.assertAlmostEqual(ctx[dates[1]]["ma60_ratio"], 1.0)
        self.assertAlmostEqual(ctx[dates[1]]["ma60_up_ratio"], 0.5)
        self.assertEqual(ctx[dates[1]]["regime"], "强")
        # Day 2: stock A below, stock B above -> 0.5 -> neutral
        self.assertAlmostEqual(ctx[dates[2]]["ma20_ratio"], 0.5)
        self.assertEqual(ctx[dates[2]]["regime"], "中")
        # Day 3: benchmark below MA20 & stocks below -> weak
        self.assertAlmostEqual(ctx[dates[3]]["ma20_ratio"], 0.0)
        self.assertEqual(ctx[dates[3]]["regime"], "弱")

    def test_resolve_market_context_start_extends_to_earliest_position_buy_date(self):
        scan_date = pd.Timestamp("2026-09-28")
        empty_start = live.resolve_market_context_start(pd.DataFrame(), scan_date, lookback_days=90)
        self.assertEqual(empty_start, pd.Timestamp("2026-06-30"))

        old_positions = pd.DataFrame([{"代码": "601998", "买入日": "2026-01-15"}])
        extended_start = live.resolve_market_context_start(old_positions, scan_date, lookback_days=90)
        self.assertEqual(extended_start, pd.Timestamp("2026-01-15"))


if __name__ == "__main__":
    unittest.main()
