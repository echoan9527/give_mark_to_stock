# Ubuntu 22.04 首尔云服务器部署教程

本文用于把当前项目部署到你的韩国首尔 Ubuntu 22.04 云服务器，实现：

- 前端 Vue 页面通过浏览器访问
- 后端 FastAPI 常驻提供只读归档接口
- 每个交易日前北京时间 `06:30` 自动扫描
- 页面请求不触发全量股票扫描
- 扫描结果写入 SQLite，并保留 CSV/HTML 报告

服务器配置：`2 vCPU / 2 GiB 内存 / 40 GiB 云盘` 可以作为第一版使用。扫描耗时主要取决于服务器访问新浪/AkShare 数据源的网络质量，上线前必须手动试跑一次。

## 1. 本地与服务器约定

本文假设：

```text
服务器系统：Ubuntu 22.04
服务器用户：ubuntu
项目部署目录：/opt/main-board-signal/current
Python 虚拟环境：/opt/main-board-signal/venv
运行服务用户：stockscan
SQLite 与日志目录：/var/lib/main-board-signal
环境变量文件：/etc/main-board-signal/env
FastAPI 地址：127.0.0.1:8000
Nginx 对外端口：80
```

把下面命令里的 `SERVER_IP` 替换成你的公网 IP。

## 2. 云服务器安全组

在云厂商控制台放行：

```text
22/tcp    SSH 登录
80/tcp    Web 页面
443/tcp   后续启用 HTTPS 时使用，可先放行
```

不要对公网开放 `8000`。FastAPI 只监听 `127.0.0.1:8000`，由 Nginx 反向代理 `/api/`。

## 3. 登录服务器

```bash
ssh ubuntu@SERVER_IP
```

更新系统：

```bash
sudo apt update
sudo apt upgrade -y
```

## 4. 设置北京时间

你的服务器在韩国首尔，默认可能是 `Asia/Seoul`，比北京时间快 1 小时。定时任务要按北京时间执行，所以建议改成上海时区：

```bash
sudo timedatectl set-timezone Asia/Shanghai
timedatectl
```

确认输出里包含：

```text
Time zone: Asia/Shanghai
```

这样 systemd timer 的 `06:30` 就是北京时间 `06:30`。

## 5. 安装系统依赖

```bash
sudo apt install -y \
  python3 python3-venv python3-pip \
  nginx curl git rsync \
  build-essential pkg-config
```

2 GiB 内存够用，但安装依赖或构建前端时可能吃紧。建议加一个 2 GiB swap：

```bash
sudo fallocate -l 2G /swapfile
sudo chmod 600 /swapfile
sudo mkswap /swapfile
sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
free -h
```

## 6. 安装 Node.js 20

前端 Vite/Vue 建议使用 Node 20。

```bash
curl -fsSL https://deb.nodesource.com/setup_20.x | sudo -E bash -
sudo apt install -y nodejs
node -v
npm -v
```

确认 `node -v` 是 `v20.x`。

## 7. 创建运行用户和目录

```bash
sudo useradd --system --create-home --home-dir /opt/main-board-signal --shell /usr/sbin/nologin stockscan
sudo mkdir -p /opt/main-board-signal/current
sudo mkdir -p /var/lib/main-board-signal
sudo mkdir -p /etc/main-board-signal
sudo chown -R stockscan:stockscan /opt/main-board-signal /var/lib/main-board-signal
```

## 8. 上传项目代码

在你的 Mac 本地项目目录执行（排除运行数据，避免覆盖服务器上的缓存、批次和持仓）：

```bash
cd /Users/ancheng/Desktop/mySpace/AI尝试和应用/MyApplication/每日股票评分/give_mark_to_stock
rsync -av --delete \
  --exclude '.git' \
  --exclude 'frontend/node_modules' \
  --exclude 'frontend/dist' \
  --exclude '__pycache__' \
  --exclude 'data' \
  --exclude 'live_outputs' \
  --exclude 'stock_data_cache*' \
  --exclude 'Live_Positions_MAIN.csv' \
  --exclude 'Today_*' \
  ./ ubuntu@SERVER_IP:/tmp/give_mark_to_stock/
```

然后登录服务器，把代码放入部署目录：

```bash
ssh ubuntu@SERVER_IP
sudo rsync -av --delete \
  --exclude 'data' \
  --exclude 'live_outputs' \
  --exclude 'stock_data_cache*' \
  --exclude 'Live_Positions_MAIN.csv' \
  --exclude 'Today_*' \
  /tmp/give_mark_to_stock/ /opt/main-board-signal/current/
sudo chown -R stockscan:stockscan /opt/main-board-signal/current
```

## 9. 可选：上传本地股票缓存与运行数据

运行数据统一存放在 `/var/lib/main-board-signal/`，与代码目录完全隔离。强烈建议上传本地已有缓存和持仓文件：

在 Mac 本地执行：

```bash
cd /Users/ancheng/Desktop/mySpace/AI尝试和应用/MyApplication/每日股票评分/give_mark_to_stock
rsync -av stock_data_cache_live_main/ ubuntu@SERVER_IP:/tmp/stock_data_cache_live_main/
rsync -av Live_Positions_MAIN.csv ubuntu@SERVER_IP:/tmp/Live_Positions_MAIN.csv
```

在服务器执行：

```bash
sudo mkdir -p /var/lib/main-board-signal/stock_data_cache_live_main /var/lib/main-board-signal/live_outputs /var/lib/main-board-signal/latest
sudo rsync -av /tmp/stock_data_cache_live_main/ /var/lib/main-board-signal/stock_data_cache_live_main/
sudo cp /tmp/Live_Positions_MAIN.csv /var/lib/main-board-signal/Live_Positions_MAIN.csv
sudo chown -R stockscan:stockscan /var/lib/main-board-signal
```

如需保留你本地已有归档，也可以上传：

```bash
rsync -av live_outputs/ ubuntu@SERVER_IP:/tmp/live_outputs/
rsync -av data/scan_runs.sqlite3 ubuntu@SERVER_IP:/tmp/scan_runs.sqlite3
```

服务器上再执行：

```bash
sudo rsync -av /tmp/live_outputs/ /var/lib/main-board-signal/live_outputs/
sudo cp /tmp/scan_runs.sqlite3 /var/lib/main-board-signal/scan_runs.sqlite3
sudo chown -R stockscan:stockscan /var/lib/main-board-signal
```

如果不上传 SQLite，也可以后面在服务器重新导入 `live_outputs`。

## 10. 安装 Python 依赖

```bash
cd /opt/main-board-signal/current
sudo -u stockscan python3 -m venv /opt/main-board-signal/venv
sudo -u stockscan /opt/main-board-signal/venv/bin/pip install --upgrade pip
sudo -u stockscan /opt/main-board-signal/venv/bin/pip install -r requirements-web.txt
sudo -u stockscan /opt/main-board-signal/venv/bin/pip install pandas numpy akshare requests tabulate
```

简单验证：

```bash
sudo -u stockscan /opt/main-board-signal/venv/bin/python - <<'PY'
import pandas, numpy, akshare, fastapi
print("python deps ok")
PY
```

## 11. 构建前端

```bash
cd /opt/main-board-signal/current/frontend
sudo -u stockscan npm ci
sudo -u stockscan npm run build
```

构建完成后应该出现：

```text
/opt/main-board-signal/current/frontend/dist
```

## 12. 配置服务环境变量

```bash
sudo cp /opt/main-board-signal/current/deploy/env.example /etc/main-board-signal/env
sudo nano /etc/main-board-signal/env
```

推荐内容：

```bash
TZ=Asia/Shanghai
PYTHONUNBUFFERED=1
SCAN_DB_PATH=/var/lib/main-board-signal/scan_runs.sqlite3
LIVE_CACHE_DIR=/var/lib/main-board-signal/stock_data_cache_live_main
LIVE_OUTPUT_ROOT=/var/lib/main-board-signal/live_outputs
LIVE_POSITION_FILE=/var/lib/main-board-signal/Live_Positions_MAIN.csv
LIVE_LATEST_DIR=/var/lib/main-board-signal/latest
SCAN_MIN_COVERAGE=0.8
```

如果服务器访问数据源必须走代理，再追加代理变量，例如：

```bash
HTTP_PROXY=http://127.0.0.1:7890
HTTPS_PROXY=http://127.0.0.1:7890
```

没有代理就不要加。

## 13. 测试服务器访问数据源

先测试新浪域名连通性：

```bash
curl -I --connect-timeout 8 https://stock.finance.sina.com.cn
```

再测试 AkShare 能否拿交易日历：

```bash
cd /opt/main-board-signal/current
sudo -u stockscan /opt/main-board-signal/venv/bin/python - <<'PY'
import akshare as ak
df = ak.tool_trade_date_hist_sina()
print(df.tail())
print("trade calendar ok:", len(df))
PY
```

再测试一只股票日线：

```bash
cd /opt/main-board-signal/current
sudo -u stockscan /opt/main-board-signal/venv/bin/python - <<'PY'
import akshare as ak
df = ak.stock_zh_a_daily(symbol="sz000001", adjust="qfq", start_date="20260901", end_date="20260929")
print(df.tail())
print("rows:", len(df))
PY
```

如果这里超时，先不要启动定时任务，优先排查服务器网络或代理。

## 14. 初始化或导入历史归档

如果你上传了 `live_outputs` 但没有上传 SQLite，可以导入历史结果：

```bash
cd /opt/main-board-signal/current
sudo -u stockscan /opt/main-board-signal/venv/bin/python -m scan_service.import_outputs /var/lib/main-board-signal/live_outputs --db /var/lib/main-board-signal/scan_runs.sqlite3 --replace
```

确认数据库可读取：

```bash
cd /opt/main-board-signal/current
sudo -u stockscan /opt/main-board-signal/venv/bin/python - <<'PY'
from scan_service import store
conn = store.connect("/var/lib/main-board-signal/scan_runs.sqlite3")
print(store.get_dates(conn))
print(store.get_latest(conn)["result"]["run_id"] if store.get_latest(conn)["result"] else "no result")
conn.close()
PY
```

## 15. 安装 systemd 服务

```bash
sudo cp /opt/main-board-signal/current/deploy/systemd/main-board-signal-api.service /etc/systemd/system/
sudo cp /opt/main-board-signal/current/deploy/systemd/main-board-signal-scan.service /etc/systemd/system/
sudo cp /opt/main-board-signal/current/deploy/systemd/main-board-signal-scan.timer /etc/systemd/system/
sudo systemctl daemon-reload
```

启动 API：

```bash
sudo systemctl enable --now main-board-signal-api.service
systemctl status main-board-signal-api.service --no-pager
curl http://127.0.0.1:8000/api/v1/healthz
```

正常应返回：

```json
{"status":"ok"}
```

## 16. 配置 Nginx（含 Basic Auth 与 HTTPS）

先创建访问账号密码（保护个人持仓与归档结果）：

```bash
sudo apt-get install -y apache2-utils
sudo htpasswd -c /etc/nginx/.main-board-signal.htpasswd your_username
```

复制配置：

```bash
sudo cp /opt/main-board-signal/current/deploy/nginx/main-board-signal.conf /etc/nginx/sites-available/main-board-signal.conf
sudo nano /etc/nginx/sites-available/main-board-signal.conf
```

把：

```nginx
server_name example.com;
```

改成你的域名；如果暂时没有域名，可以改成：

```nginx
server_name _;
```

启用站点：

```bash
sudo ln -sf /etc/nginx/sites-available/main-board-signal.conf /etc/nginx/sites-enabled/main-board-signal.conf
sudo nginx -t
sudo systemctl reload nginx
```

强烈建议绑定域名并启用 Let's Encrypt HTTPS（Basic Auth 需配合 HTTPS 使用）：

```bash
sudo apt-get install -y certbot python3-certbot-nginx
sudo certbot --nginx -d 你的域名 --redirect
```

浏览器访问：

```text
http://SERVER_IP/
```

如果使用域名，则访问：

```text
http://你的域名/
```

## 17. 手动试跑扫描

首次不要直接等定时任务，先手动跑一次。

如果只想确认链路能跑通，可跳过交易日校验：

```bash
cd /opt/main-board-signal/current
sudo -u stockscan /opt/main-board-signal/venv/bin/python -m scan_service.job \
  --db /var/lib/main-board-signal/scan_runs.sqlite3 \
  --no-calendar-check
```

正式按交易日规则手动触发：

```bash
sudo systemctl start main-board-signal-scan.service
```

查看 systemd 日志：

```bash
journalctl -u main-board-signal-scan.service -n 100 --no-pager
```

查看扫描详细日志：

```bash
ls -lh /var/lib/main-board-signal/logs/
tail -n 120 /var/lib/main-board-signal/logs/*.log
```

扫描完成后刷新页面，看最新结果是否出现。

## 18. 启用每天 06:30 自动扫描

确认服务器时区已是 `Asia/Shanghai` 后启用 timer：

```bash
sudo systemctl enable --now main-board-signal-scan.timer
systemctl list-timers main-board-signal-scan.timer
```

timer 配置为：

```text
Mon..Fri *-*-* 06:30:00
```

它会在北京时间周一到周五 `06:30` 触发。扫描任务内部会再次用交易日历检查，节假日会跳过。

## 19. 常用维护命令

查看 API：

```bash
systemctl status main-board-signal-api.service --no-pager
journalctl -u main-board-signal-api.service -n 100 --no-pager
```

重启 API：

```bash
sudo systemctl restart main-board-signal-api.service
```

查看定时任务：

```bash
systemctl list-timers main-board-signal-scan.timer
systemctl status main-board-signal-scan.timer --no-pager
```

手动跑扫描：

```bash
sudo systemctl start main-board-signal-scan.service
```

查看扫描日志：

```bash
journalctl -u main-board-signal-scan.service -n 100 --no-pager
ls -lh /var/lib/main-board-signal/logs/
```

查看磁盘：

```bash
df -h
du -sh /var/lib/main-board-signal/stock_data_cache_live_main
du -sh /var/lib/main-board-signal/live_outputs
du -sh /var/lib/main-board-signal
```

## 20. 更新部署

本地改完代码后重新上传（排除运行数据）：

```bash
cd /Users/ancheng/Desktop/mySpace/AI尝试和应用/MyApplication/每日股票评分/give_mark_to_stock
rsync -av --delete \
  --exclude '.git' \
  --exclude 'frontend/node_modules' \
  --exclude 'frontend/dist' \
  --exclude '__pycache__' \
  --exclude 'data' \
  --exclude 'live_outputs' \
  --exclude 'stock_data_cache*' \
  --exclude 'Live_Positions_MAIN.csv' \
  --exclude 'Today_*' \
  ./ ubuntu@SERVER_IP:/tmp/give_mark_to_stock/
```

服务器上更新：

```bash
sudo rsync -av --delete \
  --exclude 'data' \
  --exclude 'live_outputs' \
  --exclude 'stock_data_cache*' \
  --exclude 'Live_Positions_MAIN.csv' \
  --exclude 'Today_*' \
  /tmp/give_mark_to_stock/ /opt/main-board-signal/current/
sudo chown -R stockscan:stockscan /opt/main-board-signal/current

cd /opt/main-board-signal/current
sudo -u stockscan /opt/main-board-signal/venv/bin/pip install -r requirements-web.txt

cd frontend
sudo -u stockscan npm ci
sudo -u stockscan npm run build

sudo systemctl restart main-board-signal-api.service
sudo systemctl daemon-reload
```

如果改了 Nginx 配置：

```bash
sudo nginx -t
sudo systemctl reload nginx
```

如果改了 systemd 配置：

```bash
sudo systemctl daemon-reload
sudo systemctl restart main-board-signal-api.service
sudo systemctl restart main-board-signal-scan.timer
```

## 21. 备份

运行数据已统一收敛在 `/var/lib/main-board-signal/`：

```text
/var/lib/main-board-signal/scan_runs.sqlite3
/var/lib/main-board-signal/logs/
/var/lib/main-board-signal/live_outputs/
/var/lib/main-board-signal/Live_Positions_MAIN.csv
```

备份命令示例（排除体积较大的行情缓存目录）：

```bash
sudo tar -czf /opt/main-board-signal/backup-$(date +%F).tgz \
  --exclude='stock_data_cache_live_main' \
  /var/lib/main-board-signal
```

## 22. 常见问题

### 页面能打开，但没有数据

检查 API：

```bash
curl http://127.0.0.1:8000/api/v1/runs/latest
systemctl status main-board-signal-api.service --no-pager
```

检查 SQLite 是否有记录：

```bash
cd /opt/main-board-signal/current
sudo -u stockscan /opt/main-board-signal/venv/bin/python - <<'PY'
from scan_service import store
conn = store.connect("/var/lib/main-board-signal/scan_runs.sqlite3")
print(store.get_dates(conn))
print(store.get_latest(conn))
conn.close()
PY
```

### 扫描卡住或很慢

看详细日志：

```bash
tail -n 200 /var/lib/main-board-signal/logs/*.log
```

重点看是否大量出现 `ConnectTimeout`。如果首尔服务器访问新浪不稳定，需要考虑代理或更换部署地区，但不要直接改策略数据源。

### 06:30 没有执行

检查时区和 timer：

```bash
timedatectl
systemctl list-timers main-board-signal-scan.timer
journalctl -u main-board-signal-scan.timer -n 50 --no-pager
```

### 节假日没有结果

这是预期行为。timer 可能触发，但 `scan_service.job` 会通过交易日历判断非交易日并跳过。

### 端口 80 无法访问

检查云服务器安全组、Nginx 状态和配置：

```bash
sudo nginx -t
systemctl status nginx --no-pager
curl http://127.0.0.1/
```

## 23. 上线验收清单

- `timedatectl` 显示 `Asia/Shanghai`
- `curl http://127.0.0.1:8000/api/v1/healthz` 返回 `{"status":"ok"}`
- `http://SERVER_IP/` 能打开前端页面
- `curl -I --connect-timeout 8 https://stock.finance.sina.com.cn` 不长期超时
- AkShare 交易日历测试通过
- 单只股票日线测试通过
- 手动扫描能完成，页面能看到最新归档
- `systemctl list-timers main-board-signal-scan.timer` 显示下一次 `06:30`
- `/var/lib/main-board-signal/scan_runs.sqlite3` 存在且归属 `stockscan`
- 没有对公网暴露 `8000` 端口

