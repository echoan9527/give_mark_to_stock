import tempfile
import unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pandas as pd

import today_buy_signal_main as live
from scan_service import auth_repo, db, market_repo, position_repo, store
from web_api import app as api_module


def _make_daily_df(dates, closes):
    return pd.DataFrame(
        {
            "开盘": closes,
            "最高": [c + 0.3 for c in closes],
            "最低": [c - 0.3 for c in closes],
            "收盘": closes,
            "成交量": [2_000_000.0] * len(dates),
        },
        index=pd.DatetimeIndex(dates, name="日期"),
    )


def _to_raw_ak(df):
    raw = df[["开盘", "最高", "最低", "收盘", "成交量"]].copy()
    raw.insert(0, "date", raw.index.strftime("%Y-%m-%d"))
    raw.rename(
        columns={"开盘": "open", "最高": "high", "最低": "low", "收盘": "close", "成交量": "volume"},
        inplace=True,
    )
    return raw.reset_index(drop=True)


class MySQLRepoAndWebApiTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_url = f"sqlite:///{Path(self.temp_dir.name) / 'app_test.sqlite3'}"
        self.engine = db.get_engine(self.db_url)

    def tearDown(self):
        db.dispose_engine(self.db_url)
        self.temp_dir.cleanup()

    def test_market_repo_and_qfq_mismatch_atomic_replace_in_db(self):
        dates = pd.date_range("2025-01-01", periods=150, freq="B")
        old_closes = [round(10.0 + i * 0.02, 2) for i in range(150)]
        adjusted_closes = [round(c - 0.60, 2) for c in old_closes]

        market_repo.save_stock_bars(self.engine, "000001", _make_daily_df(dates[:145], old_closes[:145]))
        new_full = _make_daily_df(dates, adjusted_closes)
        calls = []

        def fake_fetch(symbol, start_date, end_date):
            calls.append((symbol, start_date, end_date))
            mask = (new_full.index >= pd.to_datetime(start_date)) & (new_full.index <= pd.to_datetime(end_date))
            return _to_raw_ak(new_full.loc[mask])

        with (
            patch.dict(live.LIVE_CONFIG, {"CACHE_OVERLAP_BARS": 5, "HISTORY_START": "20250101"}),
            patch.object(live, "fetch_stock_increment", side_effect=fake_fetch),
            patch.object(live.time, "sleep"),
        ):
            loaded = live.load_live_stock_data("000001", "平安银行", dates[-1].strftime("%Y%m%d"), db_engine=self.engine)

        self.assertIsNotNone(loaded)
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0][1], dates[140].strftime("%Y%m%d"))
        self.assertEqual(calls[1][1], "20250101")

        persisted = market_repo.load_stock_bars(self.engine, "000001")
        self.assertEqual(len(persisted), 150)
        self.assertAlmostEqual(persisted.loc[dates[0], "收盘"], adjusted_closes[0], places=4)
        self.assertAlmostEqual(persisted.loc[dates[-1], "收盘"], adjusted_closes[-1], places=4)

    def test_position_repo_crud_and_stock_meta_autofill(self):
        market_repo.upsert_stock_meta(self.engine, {"601998": "中信银行"})

        created = position_repo.create_position(
            self.engine,
            symbol="601998",
            name="",
            buy_date=date(2026, 8, 20),
            buy_price=8.393,
            shares=30000,
            signal_regime="弱",
            note="1/4仓位",
        )
        self.assertEqual(created["symbol"], "601998")
        self.assertEqual(created["name"], "中信银行")
        self.assertEqual(created["status"], "open")

        df = position_repo.load_open_positions_df(self.engine)
        self.assertEqual(len(df), 1)
        self.assertEqual(df.iloc[0]["代码"], "601998")
        self.assertEqual(df.iloc[0]["名称"], "中信银行")

        closed = position_repo.update_position(self.engine, created["id"], {"status": "closed", "note": "已止盈"})
        self.assertEqual(closed["status"], "closed")
        self.assertEqual(len(position_repo.list_positions(self.engine, status="open")), 0)
        self.assertEqual(len(position_repo.list_positions(self.engine, status="closed")), 1)

        self.assertTrue(position_repo.delete_position(self.engine, created["id"]))
        self.assertIsNone(position_repo.get_position(self.engine, created["id"]))

    def test_web_api_positions_trigger_conflict_and_csv_export(self):
        with patch.object(api_module, "get_db_engine", return_value=self.engine):
            health = api_module.healthz()
            self.assertEqual(health["status"], "ok")

            # Position CRUD via API route handlers
            pos = api_module.create_position(
                api_module.PositionCreate(
                    symbol="000001",
                    name="平安银行",
                    buy_date=date(2026, 9, 10),
                    buy_price=11.5,
                    shares=2000,
                    signal_regime="中",
                    note="测试",
                )
            )
            self.assertEqual(len(api_module.list_positions("open")["positions"]), 1)
            updated = api_module.update_position(pos["id"], api_module.PositionUpdate(shares=1000))
            self.assertEqual(updated["shares"], 1000)

            # Trigger scan spawns background job and prevents concurrent duplicate trigger (409)
            spawned = []
            with (
                patch.object(api_module, "_spawn_scan_process", side_effect=lambda cmd: spawned.append(cmd)),
                patch.object(api_module.db, "resolve_database_url", return_value=self.db_url),
            ):
                triggered = api_module.trigger_scan(api_module.ScanTriggerRequest(target_date="2026-09-28"))
                self.assertEqual(triggered["status"], "running")
                self.assertEqual(len(spawned), 1)
                self.assertIn("--run-id", spawned[0])

                active = api_module.active_scan()["active"]
                self.assertEqual(active["run_id"], triggered["run_id"])

                with self.assertRaises(api_module.HTTPException) as ctx:
                    api_module.trigger_scan(api_module.ScanTriggerRequest())
                self.assertEqual(ctx.exception.status_code, 409)

            # Publish run and test CSV export
            result = SimpleNamespace(
                signal_date=pd.Timestamp("2026-09-28"),
                benchmark_date=pd.Timestamp("2026-09-28"),
                output_paths=(),
                pool_count=100,
                active_count=100,
                signal_day_count=100,
                market_state={"ma20_ratio": 0.45, "ma60_ratio": 0.50},
                regime_controls={"regime": "中", "max_holdings": 2, "remaining_slots": 1},
                params={"BUY_SCORE_THRESHOLD": 70},
                signals=pd.DataFrame([{"代码": "600000", "名称": "浦发银行", "买入分数": 82}]),
                sells=pd.DataFrame([{"代码": "000001", "操作建议": "继续持有"}]),
                positions=pd.DataFrame([{"代码": "000001"}]),
            )
            store.publish_run(self.engine, triggered["run_id"], "2026-09-29T06:45:00+08:00", result)

            resp = api_module.export_run(triggered["run_id"], kind="buy")
            self.assertEqual(resp.media_type, "text/csv; charset=utf-8")
            body = resp.body.decode("utf-8-sig")
            self.assertIn("600000", body)
            self.assertIn("浦发银行", body)

            # Delete run removes batch and returns 404 thereafter
            deleted = api_module.delete_run(triggered["run_id"])
            self.assertTrue(deleted["deleted"])
            with self.assertRaises(api_module.HTTPException) as not_found_ctx:
                api_module.run_detail(triggered["run_id"])
            self.assertEqual(not_found_ctx.exception.status_code, 404)

    def test_positions_include_latest_quotes_and_market_breadth_history(self):
        dates = pd.date_range("2026-01-05", periods=80, freq="B")
        # Stock A rises monotonically (above MA20 & MA60 at end); Stock B falls (below MA20 & MA60)
        closes_a = [round(10.0 + i * 0.1, 2) for i in range(80)]
        closes_b = [round(20.0 - i * 0.1, 2) for i in range(80)]
        market_repo.save_stock_bars(self.engine, "600000", _make_daily_df(dates, closes_a))
        market_repo.save_stock_bars(self.engine, "000001", _make_daily_df(dates, closes_b))
        bench_df = pd.DataFrame({"收盘": [3500.0 + i * 2.0 for i in range(80)]}, index=dates)
        market_repo.save_benchmark_bars(self.engine, bench_df)

        position_repo.create_position(
            self.engine,
            symbol="600000",
            name="浦发银行",
            buy_date=date(2026, 2, 1),
            buy_price=10.0,
            shares=1000,
            signal_regime="强",
        )

        with patch.object(api_module, "get_db_engine", return_value=self.engine):
            pos_list = api_module.list_positions("open")["positions"]
            self.assertEqual(len(pos_list), 1)
            self.assertAlmostEqual(pos_list[0]["latest_close"], closes_a[-1], places=3)
            self.assertAlmostEqual(pos_list[0]["market_value"], closes_a[-1] * 1000, places=2)
            self.assertAlmostEqual(pos_list[0]["unrealized_pnl"], (closes_a[-1] - 10.0) * 1000, places=2)
            self.assertGreater(pos_list[0]["unrealized_pnl_rate"], 0)

            breadth = api_module.market_breadth(days=20)
            self.assertEqual(len(breadth["series"]), 20)
            last_pt = breadth["series"][-1]
            self.assertEqual(last_pt["date"], dates[-1].strftime("%Y-%m-%d"))
            # 1 of 2 stocks above MA20/MA60 -> 0.5, benchmark trending up -> 中
            self.assertAlmostEqual(last_pt["ma20_ratio"], 0.5)
            self.assertAlmostEqual(last_pt["ma60_ratio"], 0.5)
            self.assertEqual(last_pt["regime"], "中")

    def test_auth_login_session_change_password_and_guard(self):
        user = auth_repo.create_or_update_user(self.engine, "admin", "OldPass123", display_name="管理员")
        self.assertEqual(user["username"], "admin")
        self.assertIsNone(auth_repo.authenticate_user(self.engine, "admin", "wrong"))
        self.assertEqual(auth_repo.authenticate_user(self.engine, "admin", "OldPass123")["id"], user["id"])

        token1 = auth_repo.create_session(self.engine, user["id"])
        token2 = auth_repo.create_session(self.engine, user["id"])
        self.assertEqual(auth_repo.get_user_by_session(self.engine, token1)["username"], "admin")

        # Change password keeps current session token1 and revokes other session token2
        auth_repo.change_password(self.engine, user["id"], "OldPass123", "NewPass456", keep_token=token1)
        self.assertIsNotNone(auth_repo.get_user_by_session(self.engine, token1))
        self.assertIsNone(auth_repo.get_user_by_session(self.engine, token2))
        self.assertIsNone(auth_repo.authenticate_user(self.engine, "admin", "OldPass123"))
        self.assertIsNotNone(auth_repo.authenticate_user(self.engine, "admin", "NewPass456"))

        # Revoke session logs user out
        auth_repo.revoke_session(self.engine, token1)
        self.assertIsNone(auth_repo.get_user_by_session(self.engine, token1))

        # require_user rejects unauthenticated requests with 401
        fake_req = SimpleNamespace(cookies={})
        with patch.object(api_module, "get_db_engine", return_value=self.engine):
            with self.assertRaises(api_module.HTTPException) as ctx:
                api_module.require_user(fake_req)
            self.assertEqual(ctx.exception.status_code, 401)


if __name__ == "__main__":
    unittest.main()
