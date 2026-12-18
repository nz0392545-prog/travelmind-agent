# TravelMind 上线前操作指南

已有 ECS 手动启动版请先看 [升级指南](UPGRADE.md)。以下安装流程仅适用于新目录。

**目标是先给少数受邀者试用。** 如果你只在电脑上演示，做完前三节就可以了。公开网站还需要服务器、域名、证书、访问控制和持续运维。本包不会自动发布网站，也不包含真实密钥或默认密码。

## 1　Windows 本机创建登录账号

1. 旧 CMD 窗口按 Ctrl+C 停止旧网页。保留旧项目。把 ZIP 解压到新的目录，进入同时有 main.py、app.py 和八个批处理文件的文件夹。
2. 双击 `1_setup.bat`，等待安装完成。需要 Python 3.12，首次安装需要网络。
3. 双击 `6_accounts.bat`，输入 `1` 后回车。输入账号名，例如 `demo01`。用密码管理器生成一组 15 到 128 位的独立密码，按提示输入两次。键入时看不到星号也正常。请勿发送密码或 Key 给他人。
4. 需要用线上服务时再双击 `2_import.bat`。原始项目默认路径为 `D:\Travel\TravelMind\TravelMind`。如果你上次把配置改在别的地方，把那个含 .env 的目录拖到脚本上。它不会覆盖新目录中已有的 .env。按 README.md 核对服务商与地址。离线可跳过。
5. 双击 `8_check.bat`。没有在线配置时只检查本地条件。出现「待处理」时参照下表。双击 `3_start.bat`，浏览器打开后用刚创建的账号登录。若 8501 被占用，请使用 CMD 中显示的实际地址。
6. 选择杭州离线两日游，确认预算 440 元。点击「下载 Markdown」，打开文件核对行程。点击右上角「退出登录」，确认回到登录页。新开一个隐私窗口，未登录时只能看到登录表单。

| 本机检查结果 | 处理方法 |
|---|---|
| 缺少账号 | 双击 6_accounts.bat，选 4 查看账号是否启用。选 1 创建，选 2 重置并启用，选 3 停用。 |
| 账号或协调存储不可用 | 解压到本人可写的新目录。不要在 ZIP、网络共享盘或同步中的目录直接运行。配置过 Redis 时检查 Redis 服务。 |
| 百炼或模型配置异常 | 按 LOCAL.md 核对 .env。使用 DeepSeek 时保留百炼地图的独立凭据。8_check 仅检查格式。 |
| 防护设置异常 | 核对新包 .streamlit/config.toml。检查本机环境变量及启动参数，不要关闭 CORS 或 XSRF 防护。 |

登录采用邀请制。每人单独一个账号，账号数据库在 `.runtime/accounts.sqlite`，密码经独立随机盐和 scrypt 处理。无网页注册、找回密码或管理员面板。获得项目文件写权限的人可通过本机脚本管理账号，需限制主机访问。网页账号与模型 Key 分开保管。

同一账号半小时无交互或登录满 8 小时，下次交互需重新登录。重置或停用会撤销旧会话，下次交互和结果返回时检查。在途调用可能已经计费，已下载文件或已显示在屏幕上的内容无法撤回。离开公用电脑前主动退出并处理下载文件。5 分钟内同账号连续 5 次失败后暂时限制登录，整机 60 秒内最多接受 40 次登录尝试。等待窗口结束或由管理员重置密码。

## 2　先验证真实浏览器并发，不消耗付费 API

- 双击 `4_test.bat` 跑功能测试，正常结尾是 OK。Linux 文件权限测试在 Windows 自动跳过。
- 双击 `7_load.bat`。第一次会安装 Playwright，Windows 需要已安装的 Microsoft Edge。测试启动隔离的本机网页，使用临时账号和独立数据库。浏览器在后台运行，看到测试结果前请保留 CMD。每个账号经过登录、选合肥、同步提交、检查行程或繁忙提示、退出。模型和高德仅在测试副本中替换为模拟响应。
- 正常结束会输出「通过」并保存 `.runtime/load-report.json`。检查报告中的时间，启动失败时之前的报告可能还在。默认测试固定并发上限 3，地图间隔 1.1 秒，独立于真实配置。
- 若 Edge 启动失败，检查 Edge 安装、企业策略和本机可用内存。若提示「未达到预期」，先看各轮成功数、繁忙数、后台计数。不要通过取消限流来提高数字。

| 同时规划人数 | 预期成功 | 预期繁忙 | 验证目的 |
|---:|---:|---:|---|
| 1 | 1 | 0 | 单人正常返回 |
| 3 | 3 | 0 | 名额内的请求都能完成 |
| 6 | 3 | 3 | 拒绝超额任务，且被拒请求不产生地图或模型调用 |
| 1 | 1 | 0 | 高峰后释放名额 |

单次实验共 11 次提交，成功 8 次，按策略提示繁忙 3 次，其他异常为 0。详见包内 `SAMPLE-LOAD.json`。小样本用于复现和验收，无法据此推断公网可承载人数。报告中的成功耗时从浏览器点击到看到景点，不含登录和填表。

## 3　实测自己的高德和模型账号

这一步会使用额度。先在供应商侧核对使用许可、调用配额与费用告警。日限额、QPS 和服务商余额是不同限制。不要向供应商集中发送大量测试请求。

1. 可选双击 `5_check_amap.bat`，它会真实查询杭州西湖，短时限流或超时可能再查一次。
2. 用一个账号在网页试合肥一日游，1 人、预算 0、公共交通。展开「规划过程」记下耗时、请求编号和调用量。相同条件 5 分钟内再次提交，若未勾选强制刷新，应提示复用且新增调用为 0。
3. 如果有权限并接受费用，用 6_accounts 分别建两个测试账号。在普通窗口、隐私窗口和另一浏览器各登录一个不同账号。先两人，再三人同时提交一日游，确认各自的城市、预算和导出文件正确。两个隐私标签页不代表两个独立浏览器身份。不要共用同一账号测三人吞吐量。
4. 单次最多发起 2 次模型请求和 16 次地图工具调用，含重试，不含工具发现。3 个新任务最多发起 6 次模型请求和 48 次工具调用。默认每个账号同一时间 1 个在线任务，60 秒至多 5 个，北京时间每日最多启动 10 个，失败也可能占用名额。全局模型默认每天最多 100 次。保护值可在 .env 调整后重启。
5. 如果看到 CUQPS_HAS_EXCEEDED_THE_LIMIT，先暂停，尝试把 AMAP_INTERVAL_MS 调到 1800。若是 USER_DAILY_QUERY_OVER_LIMIT，先到高德控制台核对账号和日配额，等待实际恢复。不要连续重试。用 CMD 在项目目录执行 `.venv\Scripts\python.exe telemetry.py` 看本机累计用量和耗时。日志含已复用、繁忙和失败的提交，不能直接当作纯生成耗时。

## 4　部署到一台独立的 Linux 测试服务器

下面以一台新的 Ubuntu 24.04 主机、Python 3.12、systemd、Caddy 2 和自己的域名为例。不要在存有其他业务的服务器上直接套用。测试期优先使用受保护的测试网络或配置受邀访问策略。若使用云服务器，先核对账号资费、域名和所在地的备案、服务许可等要求。

| 入口 | 处理方式 |
|---|---|
| SSH 管理端口 | 云安全组和主机防火墙仅允许管理员来源，先确认可用的管理通道 |
| TCP 80、443 | Caddy 处理证书、跳转和 HTTPS。只在准备好域名和访问策略后按证书验证要求开放 |
| TCP 8501 | 只允许服务器自身访问 127.0.0.1，安全组不要开放 |
| Redis | 单机版无需 Redis，禁止将数据库端口直接暴露给公网 |

把域名的 A 记录指向该主机公网 IPv4。只有主机实际支持 IPv6 时才设置 AAAA。在测试机上只上传本次的干净 ZIP，不要上传本地 .env、.venv、.runtime 或带密钥的旧包。以下命令假设 ZIP 位于登录用户主目录，`/opt/travelmind` 尚不存在。按小节执行，遇到报错先停止处理。

### 4.1　安装和准备目录

```bash
sudo apt-get update
sudo apt-get install python3.12-venv unzip caddy
sudo useradd --system --user-group --home-dir /opt/travelmind/.runtime --shell /usr/sbin/nologin travelmind
mkdir -p ~/travelmind-stage
unzip -n ~/travelmind-agent.zip -d ~/travelmind-stage
cd ~/travelmind-stage/travelmind-agent
sudo install -d -m 0750 -o "$USER" -g travelmind /opt/travelmind
cp -R . /opt/travelmind/
cd /opt/travelmind
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m pip check
cd /
sudo chown -R root:travelmind /opt/travelmind
sudo chmod -R u=rwX,g=rX,o= /opt/travelmind
sudo install -d -m 0700 -o travelmind -g travelmind /opt/travelmind/.runtime
sudo install -m 0640 -o root -g travelmind /opt/travelmind/.env.example /opt/travelmind/.env
```

接着运行 `sudoedit /opt/travelmind/.env`，在服务器本机填写专用配置并保存。不要把密钥直接写在命令行中。这些 install 命令只适用于首次部署，升级时保留已有的账号库和 .env。

### 4.2　创建服务器账号并检查权限

```bash
cd /
sudo -u travelmind /opt/travelmind/.venv/bin/python /opt/travelmind/accounts.py
sudo -u travelmind /opt/travelmind/.venv/bin/python /opt/travelmind/preflight.py --server
```

输入 1，新建测试账号。本机创建的 Windows 账号不会自动迁移。服务器检查还会核对非 root 运行、关键文件只读和数据库权限。服务启动时会重复检查，失败即停止。

### 4.3　启动与 HTTPS

默认先用私有连接启动，使用域名时再按 [升级指南第 6 节](UPGRADE.md) 生成配套的服务和代理配置。

```bash
sudo install -m 0644 /opt/travelmind/deploy/travelmind.service /etc/systemd/system/travelmind.service
sudo systemd-analyze verify /etc/systemd/system/travelmind.service
sudo systemctl daemon-reload
sudo systemctl enable --now travelmind
sudo systemctl status travelmind --no-pager
curl -fsS http://127.0.0.1:8501/_stcore/health
sudo ss -lntp | grep 8501
```

健康检查应返回 ok，监听地址应为 127.0.0.1。用现有 SSH 隧道访问，或在域名和备案就绪后按 [HTTPS 域名访问](UPGRADE.md) 配置 Caddy。

若已有全局代理、负载均衡或 CDN，需单独核对 Host、WebSocket、空闲超时和缓存策略。保留 CORS 与 XSRF。域名无法使用时检查 DNS、证书签发、云安全组以及 `sudo journalctl -u travelmind -n 50 --no-pager` 和 Caddy 日志。不要公开粘贴未经检查的日志。

### 4.4　验收与回退

- 在受邀者设备打开自己的 HTTPS 域名，确认证书无警告，匿名只能看到登录页。从 HTTP 访问应跳转 HTTPS。浏览器开发者工具 Network 中确认页面收到 X-Frame-Options、Strict-Transport-Security 和 no-store，WebSocket 正常。云安全组和主机监听表再次核对 8501。
- 让两名测试者分别登录，生成不同计划，互相看不到对方行程。退出后新的会话需重新登录。管理员停用其中一个账号后，该账号下次交互需重新登录。若出现串号、匿名可见信息或密钥泄露，立即停止测试并处理。
- 停止服务可运行 `sudo systemctl stop travelmind`。撤下该站点的 Caddy 配置，验证后重载。回退时用上一个可信的邀请版代码包，先备份 .env 和整个 .runtime 到加密且权限受限的位置，数据库备份前停服务。旧的无登录版本仅在本机使用。

## 5　从受邀测试到公开服务

此版提供单机邀请制登录。开放自由注册前，建议接入托管身份服务或 OIDC，补上账号验证、找回、撤销、注销和管理员多因素认证。Redis 可共享任务配额，不负责共享本机账号库。多实例还需集中身份服务和会话黏性。

只对自己有权限的预发布环境逐档测试。把测试流量和真实供应商隔离，在拟上线的主机规格和入口上重测常态、突发、持续运行与故障恢复。持续观察真实账号费用、任务等待、失败分类、进程内存和 CPU。登录限次无法替代网关的连接数与来源限流。根据真实数据决定可接待人数和可接受延迟，不能把 6 个测试账号的数字直接套到公网。

发布前还需落实密钥轮换、依赖安全更新、费用和错误告警、备份恢复演练、用户数据保留与删除规则、隐私告知，以及地图和模型的对外服务许可。在线请求会把必要的目的地或偏好传给相应供应商。

本包在 Linux、Python 3.12 与 Chromium 中完成自动化测试和本机并发测试，并用本机临时证书验证 Caddy 的 HTTPS、WebSocket、登录、离线行程、下载和退出。尚未在 Windows 执行脚本，未连接你的真实付费账号，未部署正式域名或运行公网长期压测。服务器命令是部署示例，需要在目标主机验证。
