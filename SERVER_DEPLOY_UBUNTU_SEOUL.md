# Ubuntu 22.04 首尔云服务器部署教程（MySQL 8 全量版）

本教程将当前主板实盘信号项目（**MySQL 8 + FastAPI + Vue 3 前后端分离架构**）部署到 Ubuntu 22.04 服务器。

部署完成后的运行方式：

- 所有数据（3,000+ 只主板前复权日线、沪深 300 基准、实盘持仓、扫描批次、买卖结果）全部存入 **MySQL 8**，服务器上不再生成本地 CSV/SQLite/HTML 垃圾文件。
- FastAPI 后端常驻监听 `127.0.0.1:8000`，提供看板、持仓 CRUD、网页触发扫描、实时进度与 CSV 流式导出。
- Nginx 对外提供 Vue 3 静态页面并将 `/api/` 转发到 FastAPI，并通过 **HTTP Basic Auth + HTTPS** 保护你的个人持仓和信号数据。
- `systemd timer` 在北京时间周一至周五 `06:30` 自动执行扫描，并在 `07:30` 自动补跑一次（若 `06:30` 已成功则由 `scan_service.job` 自动跳过；节假日自动跳过）。

---

## 1. 本地与服务器约定

请先把下面命令中的占位符替换成你的真实信息：

```text
SERVER_IP   你的云服务器公网 IP
YOUR_DOMAIN 你的域名（没有域名可先用 IP，后续启用 HTTPS 时需要域名）
DB_PASS     你为 MySQL 专用账号 stockscan 设置的强密码
```

服务器目录约定：

```text
/opt/main-board-signal/current/          项目代码（无本地数据文件，可放心 git pull / rsync）
/opt/main-board-signal/venv/             Python 虚拟环境
/etc/main-board-signal/env               服务环境变量（含 DATABASE_URL，权限 600）
/etc/nginx/.main-board-signal.htpasswd   网页 Basic Auth 登录账号密码
MySQL 数据库 main_board_signal           全量业务与行情数据（仅监听 127.0.0.1:3306）
```

---

## 2. 云服务器安全组

在云厂商控制台的“安全组 / 防火墙”仅放行以下入站端口：

```text
22/tcp    SSH 登录
80/tcp    HTTP 访问（用于初始验证及 Let's Encrypt 证书签发）
443/tcp   HTTPS 访问
```

**不要对外放行 `8000` 和 `3306` 端口**（FastAPI 与 MySQL 仅限本机 `127.0.0.1` 访问）。

---

## 3. 登录服务器并设置北京时间

```bash
ssh ubuntu@SERVER_IP
sudo timedatectl set-timezone Asia/Shanghai
timedatectl
```

确认输出包含 `Time zone: Asia/Shanghai (CST, +0800)`。

---

## 4. 安装系统依赖、MySQL 8 与 Node.js 20

```bash
sudo apt-get update
sudo apt-get install -y \
  git curl rsync nginx apache2-utils \
  python3 python3-venv python3-pip \
  mysql-server
```

安装 Node.js 20（用于构建 Vue 3 前端）：

```bash
curl -fsSL https://deb.nodesource.com/setup_20.x | sudo -E bash -
sudo apt-get install -y nodejs
node -v
npm -v
```

确认 MySQL 8 已启动且仅监听本地回环地址：

```bash
sudo systemctl enable --now mysql
sudo systemctl status mysql --no-pager
ss -tlnp | grep 3306
```

---

## 5. 初始化 MySQL 数据库与专用账号

登录本机 MySQL（Ubuntu 默认 `sudo mysql` 免密登录 root）：

```bash
sudo mysql
```

在 `mysql>` 中执行（把 `YOUR_STRONG_DB_PASS` 替换为你自己设定的密码）：

```sql
CREATE DATABASE IF NOT EXISTS main_board_signal
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;

CREATE USER IF NOT EXISTS 'stockscan'@'127.0.0.1'
  IDENTIFIED BY 'YOUR_STRONG_DB_PASS';

GRANT ALL PRIVILEGES ON main_board_signal.* TO 'stockscan'@'127.0.0.1';
FLUSH PRIVILEGES;
EXIT;
```

验证专用账号能否正常登录：

```bash
mysql -h 127.0.0.1 -u stockscan -p main_board_signal -e "SELECT VERSION();"
```

---

## 6. 创建运行用户与目录

```bash
sudo useradd --system --create-home --home-dir /opt/main-board-signal --shell /usr/sbin/nologin stockscan
sudo mkdir -p /opt/main-board-signal/current /etc/main-board-signal
sudo chown -R stockscan:stockscan /opt/main-board-signal
```

---

## 7. 上传或拉取项目代码

### 方式 A（推荐）：直接在服务器从 GitHub 拉取

```bash
sudo -u stockscan git clone -b feature_2.0 https://github.com/echoan9527/give_mark_to_stock.git /opt/main-board-signal/current
```

### 方式 B：从 Mac 本地 `rsync` 上传（不传 `.env` 与本地缓存）

在 Mac 本地项目目录执行：

```bash
cd /Users/ancheng/Desktop/mySpace/AI尝试和应用/MyApplication/每日股票评分/give_mark_to_stock
rsync -av --delete \
  --exclude '.git' \
  --exclude '.env' \
  --exclude 'frontend/node_modules' \
  --exclude 'frontend/dist' \
  --exclude '__pycache__' \
  --exclude 'data' \
  --exclude 'live_outputs' \
  --exclude 'stock_data_cache*' \
  --exclude 'Today_*' \
  ./ ubuntu@SERVER_IP:/tmp/give_mark_to_stock/
```

然后在服务器同步到部署目录：

```bash
sudo rsync -av --delete \
  --exclude '.env' \
  /tmp/give_mark_to_stock/ /opt/main-board-signal/current/
sudo chown -R stockscan:stockscan /opt/main-board-signal/current
```

---

## 8. 可选：把本机 MySQL 已跑好的全量数据迁移到服务器

如果你本机已经跑完 3,000+ 只主板日线和持仓，可以直接导出后导入服务器，省去服务器首次 15–25 分钟全量建库。

在 Mac 本地导出并压缩上传：

```bash
/usr/local/mysql/bin/mysqldump -h 127.0.0.1 -u stockscan -p \
  --single-transaction --routines=0 --triggers=0 \
  main_board_signal | gzip > /tmp/main_board_signal.sql.gz

scp /tmp/main_board_signal.sql.gz ubuntu@SERVER_IP:/tmp/
rm -f /tmp/main_board_signal.sql.gz
```

在服务器导入：

```bash
gunzip -c /tmp/main_board_signal.sql.gz | mysql -h 127.0.0.1 -u stockscan -p main_board_signal
rm -f /tmp/main_board_signal.sql.gz
```

---

## 9. 安装 Python 依赖

```bash
cd /opt/main-board-signal/current
sudo -u stockscan python3 -m venv /opt/main-board-signal/venv
sudo -u stockscan /opt/main-board-signal/venv/bin/pip install --upgrade pip
sudo -u stockscan /opt/main-board-signal/venv/bin/pip install -r requirements-web.txt
sudo -u stockscan /opt/main-board-signal/venv/bin/pip install pandas numpy akshare requests tabulate
```

简单验证依赖：

```bash
sudo -u stockscan /opt/main-board-signal/venv/bin/python - <<'PY'
import pandas, numpy, akshare, fastapi, sqlalchemy, pymysql, cryptography
print("python deps ok")
PY
```

---

## 10. 构建 Vue 3 前端

```bash
cd /opt/main-board-signal/current/frontend
sudo -u stockscan npm ci
sudo -u stockscan npm run build
```

构建完成后会生成 `/opt/main-board-signal/current/frontend/dist`。

---

## 11. 配置服务环境变量

```bash
sudo cp /opt/main-board-signal/current/deploy/env.example /etc/main-board-signal/env
sudo nano /etc/main-board-signal/env
```

修改 `DATABASE_URL` 中的密码为第 5 步设置的 `YOUR_STRONG_DB_PASS`：

```bash
TZ=Asia/Shanghai
PYTHONUNBUFFERED=1
DATABASE_URL=mysql+pymysql://stockscan:YOUR_STRONG_DB_PASS@127.0.0.1:3306/main_board_signal?charset=utf8mb4
CORS_ORIGINS=
SCAN_MIN_COVERAGE=0.8
LIVE_FETCH_WORKERS=4
LIVE_FETCH_TIMEOUT=20
LIVE_WRITE_LOCAL_FILES=0
```

收紧权限（防止其他系统用户读取数据库密码）：

```bash
sudo chown root:stockscan /etc/main-board-signal/env
sudo chmod 640 /etc/main-board-signal/env
```

> 若首尔服务器访问新浪行情需要代理，直接在 `/etc/main-board-signal/env` 追加 `HTTP_PROXY` / `HTTPS_PROXY` 即可（Linux 环境会自动保留代理变量）。

---

## 12. 测试 MySQL 自动建表与新浪数据源连通性

测试连接 MySQL 并自动初始化全部 8 张表：

```bash
cd /opt/main-board-signal/current
sudo -u stockscan bash -c 'set -a; source /etc/main-board-signal/env; set +a; /opt/main-board-signal/venv/bin/python - <<PY
from sqlalchemy import inspect
from scan_service import db
engine = db.get_engine()
print("dialect:", engine.dialect.name)
print("tables:", sorted(inspect(engine).get_table_names()))
PY'
```

预期输出包含 8 张表：`benchmark_daily_bars`、`buy_signals`、`position_snapshots`、`positions`、`scan_runs`、`sell_checks`、`stock_daily_bars`、`stock_meta`。

再测试新浪日线连通性：

```bash
curl -I --connect-timeout 8 https://stock.finance.sina.com.cn
sudo -u stockscan /opt/main-board-signal/venv/bin/python - <<'PY'
import akshare as ak
df = ak.stock_zh_a_daily(symbol="sz000001", adjust="qfq", start_date="20261101", end_date="20261231")
print("sina rows:", len(df))
PY
```

---

## 13. 安装并启动 systemd 服务

```bash
sudo cp /opt/main-board-signal/current/deploy/systemd/main-board-signal-api.service /etc/systemd/system/
sudo cp /opt/main-board-signal/current/deploy/systemd/main-board-signal-scan.service /etc/systemd/system/
sudo cp /opt/main-board-signal/current/deploy/systemd/main-board-signal-scan.timer /etc/systemd/system/

sudo systemctl daemon-reload
sudo systemctl enable --now main-board-signal-api.service
sudo systemctl enable --now main-board-signal-scan.timer
```

验证后端 API 健康检查（应返回 `{"status":"ok","dialect":"mysql"}`）：

```bash
curl http://127.0.0.1:8000/api/v1/healthz
systemctl list-timers main-board-signal-scan.timer --no-pager
```

---

## 14. 配置 Nginx（Basic Auth + HTTPS）

先创建网页登录账号密码（保护你的个人持仓和信号数据）：

```bash
sudo htpasswd -c /etc/nginx/.main-board-signal.htpasswd your_username
```

部署 Nginx 配置：

```bash
sudo cp /opt/main-board-signal/current/deploy/nginx/main-board-signal.conf /etc/nginx/sites-available/main-board-signal.conf
sudo nano /etc/nginx/sites-available/main-board-signal.conf
```

将 `server_name example.com;` 改为你的域名（暂无域名时可先改 `server_name _;`），然后启用：

```bash
sudo ln -sf /etc/nginx/sites-available/main-board-signal.conf /etc/nginx/sites-enabled/main-board-signal.conf
sudo rm -f /etc/nginx/sites-enabled/default
sudo nginx -t
sudo systemctl reload nginx
```

绑定域名后，强烈建议用 Certbot 一键开启 HTTPS（Basic Auth 需配合 HTTPS 防止密码明文传输）：

```bash
sudo apt-get install -y certbot python3-certbot-nginx
sudo certbot --nginx -d YOUR_DOMAIN --redirect
```

现在打开 `https://YOUR_DOMAIN/`（或 `http://SERVER_IP/`），输入刚设的 Basic Auth 账号密码即可进入系统！

---

## 15. 首次试跑扫描

如果第 8 步没有迁移本机数据，可以直接在网页右上角点「**立即扫描**」（查看实时进度条），或在服务器命令行试跑一次：

```bash
sudo systemctl start main-board-signal-scan.service
journalctl -u main-board-signal-scan.service -f
```

*(非交易日想强制试跑一次，可运行：)*

```bash
cd /opt/main-board-signal/current
sudo -u stockscan bash -c 'set -a; source /etc/main-board-signal/env; set +a; /opt/main-board-signal/venv/bin/python -m scan_service.job --no-calendar-check --force'
```

---

## 16. 日常更新部署

如果服务器是用 `git clone` 部署的，更新非常轻量（不动 MySQL 数据）：

```bash
cd /opt/main-board-signal/current
sudo -u stockscan git pull origin feature_2.0
sudo -u stockscan /opt/main-board-signal/venv/bin/pip install -r requirements-web.txt

cd frontend
sudo -u stockscan npm ci
sudo -u stockscan npm run build

sudo systemctl restart main-board-signal-api.service
```

如修改了 `deploy/systemd/` 或 `deploy/nginx/` 模板，记得重新复制到 `/etc/` 并执行 `systemctl daemon-reload` / `nginx -t && systemctl reload nginx`。

---

## 17. MySQL 备份

因为所有业务与持仓数据都在 MySQL 中，备份只需一条 `mysqldump`（可按需只备份轻量的业务表，或全库备份）：

```bash
# 仅备份持仓、扫描批次和买卖结果（体积很小，建议每天备份）
mysqldump -h 127.0.0.1 -u stockscan -p --single-transaction \
  main_board_signal positions scan_runs buy_signals sell_checks position_snapshots \
  | gzip > /opt/main-board-signal/backup-biz-$(date +%F).sql.gz

# 全库备份（含全量日线行情表）
mysqldump -h 127.0.0.1 -u stockscan -p --single-transaction \
  main_board_signal | gzip > /opt/main-board-signal/backup-full-$(date +%F).sql.gz
```

---

## 18. 常用排障命令

```bash
# 查看 API 服务状态与日志
systemctl status main-board-signal-api.service --no-pager
journalctl -u main-board-signal-api.service -n 100 --no-pager

# 查看定时扫描日志与下次触发时间
journalctl -u main-board-signal-scan.service -n 100 --no-pager
systemctl list-timers main-board-signal-scan.timer --no-pager

# 检查 MySQL 各表行数
mysql -h 127.0.0.1 -u stockscan -p main_board_signal -e "
SELECT 'stock_meta' t, COUNT(*) c FROM stock_meta
UNION ALL SELECT 'stock_daily_bars', COUNT(*) FROM stock_daily_bars
UNION ALL SELECT 'positions', COUNT(*) FROM positions
UNION ALL SELECT 'scan_runs', COUNT(*) FROM scan_runs;
"
```
