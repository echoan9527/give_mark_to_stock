# 项目说明

本项目是一个面向 A 股主板的量化策略研究、每日实盘扫描与 Web 归档展示项目，核心能力包括历史回测、策略稳定性验证、每日实盘买入候选扫描、当前持仓卖出检查，以及面向个人访问的定时扫描与只读网页归档。

当前实盘候选策略已在 `LIVE_STRATEGY_FREEZE.md` 中冻结。日常既可以本机直接运行 `today_buy_signal_main.py`，也可以在 Linux 服务器上通过 `systemd timer` 定时执行 `scan_service/job.py` 并在浏览器查看归档结果。

## 整体架构

```text
AkShare / 新浪前复权日线
    -> today_buy_signal_main.py（并发增量更新 + 前复权重叠校验，复用 ai_back_test_all_stock.py 策略与退出规则）
       -> 本地模式：输出 live_outputs/ 批次报告 + 根目录 Today_* 别名
       -> 服务模式：scan_service/job.py（交易日历校验、互斥锁、覆盖率校验、持仓警告）
          -> SQLite（scan_runs / buy_signals / sell_checks / position_snapshots）
             -> web_api/app.py（FastAPI 只读接口）
                -> frontend/（Vue 3 单页应用，Nginx Basic Auth + HTTPS）
```

## 目录与文件说明

### 1. 核心策略与实盘扫描

- **`ai_back_test_all_stock.py`**：策略与回测核心引擎。
  - 构建多板块股票池（`MAIN` / `CYB` / `KCB` / `ALL`）与历史行情缓存。
  - 计算均线、RSI14、成交量均线、20 日均成交额等指标。
  - 向量化计算市场宽度与强/中/弱市场环境分级（`build_market_context`）。
  - 提供买入打分、候选排序、入场质量过滤及回测/实盘共用的卖出退出规则 `evaluate_exit()`。
  - 执行参数寻优、样本外盲测、稳定性验证、消融对照测试并生成 HTML 报告。
- **`today_buy_signal_main.py`**：主板实盘扫描入口（支持命令行直接运行及 `run_scan()` 模块化调用）。
  - 增量更新行情缓存（支持 `LIVE_FETCH_WORKERS` 有上限并发拉取、`LIVE_FETCH_TIMEOUT` 单次请求默认超时，以及 5 根 K 线前复权重叠校验，检测到除权除息价格漂移时自动全量重拉）。
  - 先读取持仓文件并调用共用 `evaluate_exit()` 执行卖出检查，再计算剩余可开仓名额、排除已持仓标的并生成买入候选。
  - 生成买入候选与卖出检查的 CSV/HTML 报告；缓存、输出、持仓和最新别名路径均可通过环境变量（`LIVE_CACHE_DIR`、`LIVE_OUTPUT_ROOT`、`LIVE_POSITION_FILE`、`LIVE_LATEST_DIR`）解耦配置。

### 2. 定时扫描与归档层（`scan_service/`）

- **`scan_service/job.py`**：服务器定时扫描入口（`python -m scan_service.job`）。
  - 负责文件互斥锁防重入、交易日历校验（节假日自动跳过）、推算目标信号日、数据覆盖率门禁校验、单只持仓停牌/异常降级为带警告发布（支持 `--strict-positions` 严格拦截）、落库归档与日志重定向。
- **`scan_service/store.py`**：SQLite 归档存储层（WAL 模式）。
  - 管理 `scan_runs`、`buy_signals`、`sell_checks`、`position_snapshots` 四张表。
  - `get_latest()` 返回最新成功批次、最近任务状态，以及用于前端提示的 `server_date`、`is_today_execution`、`stale_notice`。
- **`scan_service/import_outputs.py`**：历史批次导入工具。
  - 将 `live_outputs/` 下既有 CSV/HTML 目录经过质量校验后导入 SQLite（自动拦截股票数不足、市场宽度全为 0%、持仓异常或日期不一致的坏批次，不伪造未知的 `pool_count` / `signal_day_count`）。

### 3. Web 后端接口（`web_api/`）

- **`web_api/app.py`**：FastAPI 只读接口服务。
  - 提供 `/api/v1/healthz`、`/api/v1/runs/latest`、`/api/v1/runs/dates`、`/api/v1/runs?execution_date=YYYY-MM-DD`、`/api/v1/runs/{run_id}`。
  - 只读取 SQLite 归档，绝不在页面请求中触发全量扫描。
- **`requirements-web.txt`**：Web 服务依赖（`fastapi`、`uvicorn`）。

### 4. Web 前端（`frontend/`，Vue 3 + TypeScript + Vite）

- **`frontend/package.json` / `vite.config.ts` / `tsconfig.json`**：前端依赖、TypeScript 检查与 Vite 构建/本地 `/api` 代理配置。
- **`frontend/src/App.vue` / `main.ts` / `api.ts` / `types.ts` / `format.ts` / `styles.css`**：导航框架、路由、API 客户端、类型定义、北京时间格式化及全局样式。
- **`frontend/src/views/LatestView.vue`**：首页，展示最新归档结果、数据过期/运行/失败提示横幅、买卖标签页计数及红色“需卖 N”徽标。
- **`frontend/src/views/HistoryView.vue`**：历史归档页，按执行日期与批次切换查看过往已归档结果。
- **`frontend/src/components/RunSummary.vue`**：批次概要卡片（执行日、信号日、市场环境、MA20/MA60 宽度、覆盖率、剩余可开仓数、风控冷却提示与告警信息）。
- **`frontend/src/components/DataTable.vue`**：支持搜索与列排序的通用表格，对“明日开盘卖出”行、异常持仓行及盈亏率（红涨绿跌）做视觉高亮。
- **`frontend/node_modules/` & `frontend/dist/`**：本地依赖与生产构建产物（已加入 `.gitignore`）。

### 5. 服务器部署模板（`deploy/`）

- **`deploy/README.md`**：Linux 服务器部署与日常运维速查手册。
- **`deploy/env.example`**：服务环境变量模板（数据库路径、解耦后的 `/var/lib/main-board-signal/` 运行数据路径、并发数、请求超时、覆盖率门槛与代理说明）。
- **`deploy/nginx/main-board-signal.conf`**：Nginx 静态站与 `/api/` 反向代理配置，内置 HTTP Basic Auth 鉴权（仅放行 `/api/v1/healthz`）、安全响应头及 Certbot HTTPS 说明。
- **`deploy/systemd/`**：
  - `main-board-signal-api.service`：FastAPI 常驻服务。
  - `main-board-signal-scan.service`：一次性扫描任务服务。
  - `main-board-signal-scan.timer`：工作日 `06:30` 主跑 + `07:30` 自动补跑定时器（`06:30` 已成功时 `07:30` 会由 `job.py` 自动跳过）。

### 6. 单元测试（`tests/`）

- **`tests/test_archive_store.py`**：覆盖 SQLite 归档读写、历史导入校验、日期推算、持仓告警与数据时效提示。
- **`tests/test_live_breakdown_alignment.py`**：覆盖实盘与回测的破位/退出规则一致性、已持仓剔除与剩余名额计算、向量化市场宽度及代理配置。
- **`tests/test_live_cache_increment.py`**：覆盖前复权重叠校验、除权全量重拉、无新数据免重写、并发拉取顺序及 HTTP 默认超时注入。

### 7. 项目文档

- **`LIVE_STRATEGY_FREEZE.md`**：当前候选实盘策略冻结说明（固定参数、市场分级、退出规则、风控冷却与执行纪律）。
- **`WEB_MIGRATION_PLAN.md`**：主板实盘扫描 Web 化改造方案与边界约定。
- **`BACKTEST_REFACTOR_PLAN.md`**：回测引擎后续重构规划（成交可行性、涨跌停约束、滚动验证等）。
- **`SERVER_DEPLOY_UBUNTU_SEOUL.md`**：Ubuntu 22.04 云服务器从零部署与维护完整教程。
- **`.gitignore`**：忽略运行数据、行情缓存、前端构建产物等文件。

### 8. 运行数据与本地缓存（默认不入 Git）

- **`Live_Positions_MAIN.csv`**：当前实盘持仓文件（标准英文逗号分隔 CSV，包含 `代码`、`名称`、`买入日`、`买入价`、`买入数量`、`当前收盘`、`持仓市值`、`止损线`、`止盈启动线`、`信号日市场环境`、`备注`）。
- **`Today_Buy_Signals_MAIN.{csv,html}` & `Today_Sell_Check_MAIN.{csv,html}`**：本地最新一次成功扫描的结果别名，每次成功运行后覆盖。
- **`live_outputs/`**：按批次归档的历史报告目录（`MAIN_YYYYMMDD_YYYYMMDD_HHMMSS/`）。
- **`data/`**：本地归档运行目录，包含 `scan_runs.sqlite3`（SQLite 数据库及 WAL 文件）、`scan_runs.lock`（任务互斥锁）和 `logs/`（扫描日志）。
- **`stock_data_cache_live_main/`**：主板实盘日线行情缓存目录（约 3,000+ 只股票 CSV 与 `sh000300_benchmark.csv`，项目体积最大的目录）。
- **`stock_data_cache_main/`**：主板回测专用缓存目录（现已改为按需惰性创建，平时若为空可删除）。

## 常用运行方式

### 本机直接运行实盘扫描

1. 更新持仓文件 `Live_Positions_MAIN.csv`。
2. 执行扫描：

```bash
python3 today_buy_signal_main.py
```

3. 查看输出：`Today_Buy_Signals_MAIN.html`、`Today_Sell_Check_MAIN.html` 或 `live_outputs/` 对应批次目录。

### 运行归档任务与本地 Web 预览

```bash
# 运行带归档的扫描任务（本地调试可加 --no-calendar-check）
python3 -m scan_service.job --db data/scan_runs.sqlite3

# 启动只读后端 API
python3 -m uvicorn web_api.app:app --host 127.0.0.1 --port 8000

# 启动前端开发服务（需 Node.js 20+）
cd frontend && npm run dev
```

### 运行单元测试

```bash
python3 -m unittest discover -s tests -v
```

## 有效与跳过

运行扫描时会输出类似进度：

```text
进度 300/3052 | 当前 000605 渤海股份 | 有效 295 | 跳过 5 | 耗时 42s
```

- **`有效`**：已成功加载并通过数据质量过滤的股票数量。
- **`跳过`**：当前已处理但未进入候选扫描的股票数量，常见原因包括：行情拉取失败、前复权变化后全量重拉失败、缓存为空、历史 K 线少于 120 根、最新收盘价低于 2 元或近 20 日成交量异常。

## 注意事项

- 实盘脚本依赖 AkShare/新浪前复权接口；macOS 本地默认自动屏蔽系统代理直连（如需走代理可设 `ALLOW_PROXY=1`），Linux 服务器则自动保留环境变量中的 `HTTP_PROXY`/`HTTPS_PROXY`。
- 服务器部署时运行数据建议统一放到 `/var/lib/main-board-signal/`，与 `/opt/main-board-signal/current/` 代码目录解耦，避免更新代码时误删缓存、历史批次或覆盖持仓。
- `Live_Positions_MAIN.csv` 含个人真实持仓，日常维护时保持标准 CSV 格式，注意不要提交到公开仓库。
- 如需调整策略参数或买卖口径，应先同步更新 `LIVE_STRATEGY_FREEZE.md`，确保文档、回测与实盘口径一致。
