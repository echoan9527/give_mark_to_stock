import unittest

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


if __name__ == "__main__":
    unittest.main()
