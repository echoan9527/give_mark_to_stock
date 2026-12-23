---
description: 主板实盘信号项目（give_mark_to_stock）的本机环境、MySQL 架构、冻结策略不变量与已知避坑约束
---

# 项目开发与维护规则（give_mark_to_stock）

## 1. 本机工具链路径（macOS 必守）

- **Python**：必须使用 `/Library/Frameworks/Python.framework/Versions/3.11/bin/python3` 运行脚本、单测与 Uvicorn（默认 `/opt/homebrew/bin/python3` 为 Python 3.15，未安装 `pandas` / `akshare` / `sqlalchemy`）。
- **Node.js**：运行 `npm` / `vue-tsc` / `vite` 时必须显式前置 Node 20：
  `PATH="/Users/ancheng/.nvm/versions/node/v20.20.2/bin:$PATH"`（默认 `nvm` 为 Node v14，不支持 `??=` 语法）。
- **单测与构建验收**：每次改动后端/策略后跑 `/Library/Frameworks/Python.framework/Versions/3.11/bin/python3 -m unittest discover -s tests -v`；每次改动前端后跑 `PATH="/Users/ancheng/.nvm/versions/node/v20.20.2/bin:$PATH" npm --prefix frontend run build`。

## 2. 架构与数据边界

- **全量 MySQL 8 存储**：行情日线（`stock_daily_bars`）、沪深 300 基准（`benchmark_daily_bars`）、股票名录（`stock_meta`）、实盘持仓（`positions`）、扫描归档与进度（`scan_runs` / `buy_signals` / `sell_checks` / `position_snapshots`）、登录用户与会话（`users` / `user_sessions`）全部存储在 MySQL `main_board_signal` 库。
- **零本地运行文件**：保持 `LIVE_WRITE_LOCAL_FILES=0`，默认不在项目目录生成 CSV/HTML/SQLite 文件；不要重新引入 `Live_Positions_MAIN.csv` 或本地缓存目录。
- **环境隔离与隐私**：本地开发通过根目录 `.env` 连本机 Mac MySQL（`8.4.7`），线上通过 `/etc/main-board-signal/env` 连云服务器 MySQL（`8.0.46`）。严禁将 `.env`、真实密码、服务器私密信息或个人持仓提交到 Git。
- **访问控制**：本项目为个人私有系统，通过应用内登录页 + PBKDF2-SHA256 + `HttpOnly` Cookie 会话保护；除 `/api/v1/healthz` 与 `/api/v1/auth/{login,me,logout}` 外，所有 API 必须挂载 `Depends(require_user)`。

## 3. 策略一致性与已验证工程避坑

- **破位防守口径**：以回测引擎 `ai_back_test_all_stock.py` 中的 `is_ma20_breakdown()` 为准（扫描日之前**不含当日**的连续 3 个交易日收盘 < MA20）。实盘卖出检查必须复用 `bt.evaluate_exit()`，严禁在 `today_buy_signal_main.py` 另写一套卖出逻辑。
- **前复权（qfq）缓存保护**：
  - 增量拉取必须向前重叠 `CACHE_OVERLAP_BARS=5` 根 K 线比对开盘/收盘价；发现除权偏移时必须在单事务内全量重拉并原子替换该股历史，失败则跳过本轮，绝不拼接错位复权数据。
  - 指标重算只能 `dropna(subset=["开盘", "最高", "最低", "收盘", "成交量"])`，**严禁调用无参 `df.dropna()`**（会因 `MA60_prev5` 每次削掉最旧 64 个交易日）。
- **`py_mini_racer` 多线程崩溃**：`ak.stock_zh_a_daily` 底层依赖 `py_mini_racer`，启动 `ThreadPoolExecutor` 并发拉取前必须在主线程预热一次 `MiniRacer().eval("1+1")`，否则 V8 地址池竞争初始化会触发 SIGTRAP（exit 133）崩溃。
- **代理环境变量**：`configure_network_proxy()` 仅在 macOS 且未设置 `ALLOW_PROXY=1` 时清理系统代理；不得在 Linux 服务器上清空 `HTTP_PROXY` / `HTTPS_PROXY`。
- **前端布局约束**：
  - `.content` 必须保持 `overflow-y: auto`（禁止 `height: 100vh; overflow: hidden`），避免图表或卡片挤压导致下方 `DataTable` 被裁切为 `0px`。
  - SVG 走势图需用 `ResizeObserver` 动态跟随容器宽度并固定高度，切换周期时保留旧图半透明过渡，避免布局跳动与左右大片留白。
