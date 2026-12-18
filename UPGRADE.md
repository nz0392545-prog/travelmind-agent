# TravelMind 升级指南

本文仅供已运行旧邀请版的 Ubuntu ECS 主机迁移时参考。首次本地启动请阅读仓库首页。原目录为 `/opt/travelmind`，原服务账号为 `travelmind`，已能用 SSH 隧道登录。升级后沿用原登录账号、模型设置、密钥和虚拟环境。服务只在服务器本机的 8501 端口监听，日常使用可以关闭 Workbench。

## 1　先检查，保留正在运行的窗口

准备根文件夹为 `travelmind-agent/` 的源码归档 `travelmind-agent.zip`。GitHub 下载的归档可能带有分支后缀，请对应调整下面的解压路径。通过阿里云 Workbench 文件管理上传到服务器的 `/root/`，保持文件名不变。无需上传 .env、账号库或本机的 SSH 密钥。

**在 Workbench 新建一个连接**，以 root 登录到同一实例，逐行执行。下列命令用新的暂存目录解压。若有报错就停在该步，避免用旧目录继续。

```bash
cd /root
stage=$(mktemp -d /root/travelmind-upgrade-XXXXXXXX)
unzip -q /root/travelmind-agent.zip -d "$stage"
cd "$stage/travelmind-agent"
pwd
python3 -I deploy/upgrade.py --check
```

保留这个新终端，记下 `pwd` 输出。如果出现“现有文件与邀请版不一致”，表示服务器上有不同版本或本地改动。先核对提示的文件，不要直接解压到线上目录。若提示已有同名服务，先查看 `systemctl status travelmind --no-pager`。此工具针对从手动启动切换到 systemd 的首次升级。

## 2　应用更新

先保存需要的行程。看到“升级前检查通过”后，切回正在显示 Streamlit 运行信息的旧 Workbench 终端，按一次 **Ctrl+C** 停止前台服务。原 Windows PowerShell 隧道保持打开。

回到上一步的新终端，在解压目录中执行以下命令。升级期间网页会短暂中断，需要重新登录。

```bash
python3 -I deploy/upgrade.py --apply
```

保存输出中的 `/root/travelmind-backup-…` 路径。脚本核对文件清单和权限，备份即将更换的文件，以原服务账号检查应用导入，再安装 systemd 服务。通过健康检查后启用开机启动。安装或启动遇到错误时会尝试恢复原代码。备份只含这次涉及的文件，不包含账号、运行日志或密钥。原有数据库和配置继续留在原目录，请另外妥善备份。

## 3　验证和日常使用

```bash
systemctl is-active travelmind
systemctl is-enabled travelmind
curl -fsS http://127.0.0.1:8501/_stcore/health
ss -H -lnt 'sport = :8501'
```

依次应看到 `active`、`enabled`、`ok`，以及仅有 `127.0.0.1:8501` 一行。此时可以关闭 Workbench。保持电脑上的 SSH 隧道运行，在 Edge 打开 `http://127.0.0.1:18501`。电脑关机或隧道窗口关闭后，需要在 Windows 上重新连接隧道。无需再在 Workbench 手动启动 Streamlit。不要对公网开放 8501。

先登录试一次杭州离线演示。需要验证在线规划时，再试武汉、1 天、2 人、预算 1000 元，核对天气、转场、总价及下载内容。真实地图和模型调用会占用配额，可能产生费用。若显示地图部分缺失，稍后可勾选“查询与隐私”中的“强制刷新相同计划”。

如有异常，在 Workbench 检查服务状态和近期日志。不要公开分享未脱敏的日志。

```bash
systemctl status travelmind --no-pager
journalctl -u travelmind -n 40 --no-pager
```

服务异常退出后等待 10 秒重启，5 分钟最多启动 4 次。修复持续报错的原因后再执行 `systemctl reset-failed travelmind` 和 `systemctl restart travelmind`。变更 .env 后也需重启。

## 4　评测与日志

在 ECS 用下面的命令查看本机已有日志汇总。这些命令本身不发起规划。新规划统计排除了缓存命中、容量限制、配置和输入错误。耗时取成功请求的中位数和第 95 百分位。缺失地图数据但仍返回行程的次数有单独统计。日志覆盖当前保留的历史，升级前后的记录可能混在一起，做版本对比时要区分时间段。

```bash
cd /opt/travelmind
runuser -u travelmind -- .venv/bin/python telemetry.py
```

完整功能测试和固定场景评测建议在独立测试副本内执行。安装依赖后，在 Windows 可双击 `4_test.bat`。Linux 环境使用以下两行。两项测试都使用模拟接口。不要把模拟耗时当作真实在线响应时间。

```bash
.venv/bin/python -m unittest discover -v
.venv/bin/python evaluate.py
```

评测结果写入 `.runtime/evaluation.json`。包内附本次的 `SAMPLE-EVALUATION.json` 和 `SAMPLE-LOAD.json`。真实的成功率、速度提升或公网承载能力需另行实测。

## 5　需要恢复手动版时

下面的回退适用于还没有增加公网代理配置的阶段。回到第 1 步记下的解压目录，在命令中换成实际备份路径。若没有备份，请勿运行。

```bash
python3 -I deploy/upgrade.py --rollback /root/travelmind-backup-替换为实际后缀
```

回退将停用升级安装的服务并恢复原代码。若提示已恢复原代码，重新使用原启动方式。

```bash
cd /opt/travelmind
runuser -u travelmind -- .venv/bin/python -m streamlit run app.py --server.address=127.0.0.1 --server.port=8501 --server.headless=true
```

## 6　可选的 HTTPS 域名访问

当前私有使用到第 3 步即可。若以后要邀请朋友通过域名访问，先确认域名注册和实名、所需 ICP 备案、访问策略、预算及服务商对外使用许可。域名 A 记录需指向服务器。保留邀请制登录，给每位受邀者创建单独账号。确认 Caddy 2 已安装，80 和 443 可由 Caddy 使用。仅在准备好开放时调整安全组和防火墙。

在服务器运行下面的命令，按提示输入自己的域名。它只生成待审核文件。

```bash
cd /opt/travelmind
read -r -p '网站域名（不含协议和路径） ' domain
python3 -I deploy/prepare_https.py "$domain" /root/travelmind-site
cat /root/travelmind-site/site.conf
cat /root/travelmind-site/Caddyfile
```

确认无误后，先安装 systemd 的域名设置。若已存在同名覆盖文件或其他站点，先检查现有配置。Caddy 支持 WebSocket，继续保留 Streamlit 的 CORS 和 XSRF 防护。

```bash
install -d -m 0755 /etc/systemd/system/travelmind.service.d
install -m 0644 /root/travelmind-site/site.conf /etc/systemd/system/travelmind.service.d/site.conf
systemctl daemon-reload
systemctl restart travelmind
cp -p /etc/caddy/Caddyfile /root/travelmind-site/Caddyfile.before
```

将生成的完整站点块合并到 `/etc/caddy/Caddyfile`。保留其他站点和全局设置，同域名只保留一份站点配置。确认没有把项目目录用作静态文件目录。验证通过后再启用或重载 Caddy。

```bash
caddy validate --config /etc/caddy/Caddyfile && systemctl enable --now caddy && systemctl reload caddy
```

在另一台设备通过 HTTPS 访问域名，确认证书有效、HTTP 自动跳转、未登录看不到计划，登录后可生成、导出与退出。保留私有 SSH 管理入口。回退前先移除新增站点块并验证重载 Caddy，再撤下本次创建的 site.conf，重载 systemd 并重启服务。
