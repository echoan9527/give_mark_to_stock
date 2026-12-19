import unittest

import pandas as pd

import today_buy_signal_main as live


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
            index=dates,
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


if __name__ == "__main__":
    unittest.main()
