# 服务器定时部署说明（MySQL 8 版）

以下模板按单台 Linux 服务器设计：

- **MySQL 8** 存储全部数据（前复权日线、沪深 300 基准、实盘持仓、扫描批次、买入候选、卖出检查与持仓快照），默认不生成本地 CSV/SQLite/HTML 文件
- **FastAPI** 常驻监听 `127.0.0.1:8000`
- **Vue 3** 构建后的静态文件由 Nginx 提供，并通过 **Basic Auth + HTTPS** 保护
- **systemd timer** 在服务器本地时间周一至周五 `06:30` 触发扫描，并在 `07:30` 自动补跑一次（若 `06:30` 已成功则自动跳过）
- 扫描任务使用 MySQL `GET_LOCK` 分布式锁，并再次核验交易所交易日历，节假日自动跳过

详细零基础部署教程见项目根目录的 `SERVER_DEPLOY_UBUNTU_SEOUL.md`。

## 目录约定

```text
/opt/main-board-signal/current/          项目代码（无本地运行数据，可安全同步/拉取）
/opt/main-board-signal/venv/             Python 虚拟环境
/etc/main-board-signal/env               服务环境变量（含 DATABASE_URL，权限 640）
/etc/nginx/.main-board-signal.htpasswd   Nginx Basic Auth 账号密码
```

## 首次安装速查

```bash
sudo useradd --system --create-home --home-dir /opt/main-board-signal --shell /usr/sbin/nologin stockscan
sudo mkdir -p /opt/main-board-signal/current /etc/main-board-signal
sudo chown -R stockscan:stockscan /opt/main-board-signal

sudo cp deploy/env.example /etc/main-board-signal/env
sudo chown root:stockscan /etc/main-board-signal/env
sudo chmod 640 /etc/main-board-signal/env

sudo cp deploy/systemd/main-board-signal-api.service /etc/systemd/system/
sudo cp deploy/systemd/main-board-signal-scan.service /etc/systemd/system/
sudo cp deploy/systemd/main-board-signal-scan.timer /etc/systemd/system/
sudo cp deploy/nginx/main-board-signal.conf /etc/nginx/sites-available/main-board-signal.conf
sudo ln -sf /etc/nginx/sites-available/main-board-signal.conf /etc/nginx/sites-enabled/main-board-signal.conf

sudo apt-get install -y apache2-utils
sudo htpasswd -c /etc/nginx/.main-board-signal.htpasswd your_username
```

安装 Python 与前端依赖：

```bash
cd /opt/main-board-signal/current
sudo -u stockscan python3 -m venv /opt/main-board-signal/venv
sudo -u stockscan /opt/main-board-signal/venv/bin/pip install -r requirements-web.txt
sudo -u stockscan /opt/main-board-signal/venv/bin/pip install pandas numpy akshare requests tabulate

cd frontend
sudo -u stockscan npm ci
sudo -u stockscan npm run build
```

> 如果服务器需要代理访问行情接口，直接在 `/etc/main-board-signal/env` 配置 `HTTP_PROXY` / `HTTPS_PROXY` 即可（Linux 下会自动保留）。生产环境请配合 Certbot 启用 HTTPS。

## 启动与检查

```bash
sudo systemctl daemon-reload
sudo nginx -t && sudo systemctl reload nginx

sudo systemctl enable --now main-board-signal-api.service
sudo systemctl enable --now main-board-signal-scan.timer

curl http://127.0.0.1:8000/api/v1/healthz
systemctl list-timers main-board-signal-scan.timer --no-pager
```

## 手动试跑与维护

```bash
# 正式触发一次扫描
sudo systemctl start main-board-signal-scan.service

# 查看扫描/API 日志
journalctl -u main-board-signal-scan.service -n 100 --no-pager
journalctl -u main-board-signal-api.service -n 100 --no-pager

# 备份核心业务表（持仓 + 扫描归档）
mysqldump -h 127.0.0.1 -u stockscan -p --single-transaction \
  main_board_signal positions scan_runs buy_signals sell_checks position_snapshots \
  | gzip > main-board-signal-biz-backup.sql.gz
```
