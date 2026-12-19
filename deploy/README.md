# 服务器定时部署说明

以下模板按单台 Linux 服务器设计：

- FastAPI 常驻监听 `127.0.0.1:8000`
- Vue 构建后的静态文件由 Nginx 提供
- systemd timer 在服务器本地时间周一至周五 `06:30` 触发扫描，并在 `07:30` 自动补跑一次（若 `06:30` 已成功则自动跳过）
- 扫描任务内部再次检查交易日历，节假日会跳过
- Web 请求只读取 SQLite 归档，不触发全量扫描，并通过 Nginx Basic Auth + HTTPS 保护持仓数据

## 目录约定

```text
/opt/main-board-signal/current/     项目代码（不含运行数据，可安全同步覆盖）
/opt/main-board-signal/venv/        Python 虚拟环境
/var/lib/main-board-signal/         SQLite、锁文件、扫描日志、行情缓存、历史批次、持仓文件
/etc/main-board-signal/env          服务环境变量
/etc/nginx/.main-board-signal.htpasswd  Nginx Basic Auth 账号密码
```

## 首次安装

```bash
sudo useradd --system --create-home --home-dir /opt/main-board-signal --shell /usr/sbin/nologin stockscan
sudo mkdir -p /opt/main-board-signal/current /var/lib/main-board-signal /etc/main-board-signal
sudo chown -R stockscan:stockscan /opt/main-board-signal /var/lib/main-board-signal

sudo cp deploy/env.example /etc/main-board-signal/env
sudo cp deploy/systemd/main-board-signal-api.service /etc/systemd/system/
sudo cp deploy/systemd/main-board-signal-scan.service /etc/systemd/system/
sudo cp deploy/systemd/main-board-signal-scan.timer /etc/systemd/system/
sudo cp deploy/nginx/main-board-signal.conf /etc/nginx/sites-available/main-board-signal.conf
sudo ln -sf /etc/nginx/sites-available/main-board-signal.conf /etc/nginx/sites-enabled/main-board-signal.conf
sudo apt-get install -y apache2-utils
sudo htpasswd -c /etc/nginx/.main-board-signal.htpasswd your_username
```

把项目代码放到 `/opt/main-board-signal/current` 后安装依赖：

```bash
cd /opt/main-board-signal/current
sudo -u stockscan python3 -m venv /opt/main-board-signal/venv
sudo -u stockscan /opt/main-board-signal/venv/bin/pip install -r requirements-web.txt
sudo -u stockscan /opt/main-board-signal/venv/bin/pip install pandas numpy akshare requests tabulate

cd frontend
npm ci
npm run build
```

如果服务器需要代理访问行情接口，不要在代码里写死代理，优先写入 `/etc/main-board-signal/env`（Linux 服务器会自动保留环境变量中的代理配置）。
生产环境请搭配域名与 Certbot 启用 HTTPS，避免 Basic Auth 凭据明文传输。

## 启动服务

```bash
sudo systemctl daemon-reload
sudo nginx -t
sudo systemctl reload nginx

sudo systemctl enable --now main-board-signal-api.service
sudo systemctl enable --now main-board-signal-scan.timer
```

检查状态：

```bash
systemctl status main-board-signal-api.service
systemctl list-timers main-board-signal-scan.timer
curl http://127.0.0.1:8000/api/v1/healthz
```

## 手动试跑扫描

先用非发布日历校验模式确认链路：

```bash
sudo -u stockscan /opt/main-board-signal/venv/bin/python -m scan_service.job --db /var/lib/main-board-signal/scan_runs.sqlite3 --no-calendar-check
```

正式手动触发定时任务：

```bash
sudo systemctl start main-board-signal-scan.service
```

查看日志：

```bash
journalctl -u main-board-signal-scan.service -n 100 --no-pager
ls -lh /var/lib/main-board-signal/logs/
```

## 常用维护

重启 API：

```bash
sudo systemctl restart main-board-signal-api.service
```

查看下一次扫描时间：

```bash
systemctl list-timers main-board-signal-scan.timer
```

备份归档数据库、批次报告和持仓文件（运行数据均在 `/var/lib/main-board-signal`）：

```bash
sudo tar -czf main-board-signal-backup.tgz --exclude='stock_data_cache_live_main' /var/lib/main-board-signal
```

