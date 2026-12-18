# 本机运行与配置

使用 Python 3.12。Windows 用户可以用随附的批处理脚本，其他平台请参考[仓库首页](README.md)的命令。

## Windows 快速启动

1. 在原来启动网页的 CMD 窗口按 Ctrl+C，停止旧服务。只关闭浏览器标签页会保留服务。
2. 把压缩包完整解压到一个新目录，例如 `D:\Travel\travelmind-agent`。不要覆盖旧项目，不要在压缩包预览中运行。
3. 双击 `1_setup.bat`。它会在新目录创建项目独立的 `.venv`，安装并检查依赖。看到“安装完成”后按任意键。
4. 需要在线规划时，双击 `2_import.bat`。它从 `D:\Travel\TravelMind\TravelMind` 读取旧配置，只在新目录创建 `.env`，保留旧文件。如果旧目录在其他位置，把含旧版 main.py 的文件夹拖到这个脚本上。新目录已有 .env 时不会覆盖。没有旧项目时按下节手动填写。
5. 先双击 `6_accounts.bat`，输入 1 创建账号，再双击 `8_check.bat` 检查配置。双击 `3_start.bat`，保留命令行窗口。浏览器一般会打开 http://127.0.0.1:8501 。未打开时复制窗口显示的 URL。用刚才创建的账号登录，以后只需运行这个启动脚本。
6. 先在「离线演示」选连续两天，点击「开始规划」，应看到杭州行程及 440 元总额。展开「规划过程」，第一次多写 100 元是故意设计的纠错演示。
7. 切到「在线规划」，输入合肥按回车。首次建议 1 人 1 天、公共交通、预算填 0，点击「开始规划」。正常会出现地点、费用、建议时段与数据来源。连续再次点击相同条件应提示复用，显示本次地图和模型各 0 次。

| 辅助脚本 | 使用时机 |
|---|---|
| `4_test.bat` | 跑自动化测试。地图和模型使用固定响应，正常结尾显示 OK。无需填 Key。 |
| `5_check_amap.bat` | 可选，单独联网查询杭州西湖。会使用高德额度，短时限流或临时超时时最多再查一次。成功只验证地点搜索。 |
| `6_accounts.bat` | 创建、重置、停用和查看账号。 |
| `7_load.bat` | 通过 Edge 运行本地并发测试。首次需联网安装测试依赖。 |
| `8_check.bat` | 检查本机配置。 |

## 在线配置

将 `.env.example` 复制为 `.env` 后编辑，避免生成 `.env.txt`。使用导入脚本时跳过复制步骤。修改后停止并重启网页。系统中已有的同名环境变量优先。

| 字段 | 用途 |
|---|---|
| DASHSCOPE_API_KEY | 百炼业务空间的 API Key。即使模型选 DeepSeek，百炼托管的高德 MCP 仍需该项。 |
| AMAP_MCP_URL | 从百炼对应地域和工作空间的 Amap Maps 服务，复制完整 HTTPS 地址，末尾为 `/api/v1/mcps/amap-maps/mcp`。原先报过 404 时请优先核对这项。 |
| TRAVEL_MODEL_PROVIDER | 用原先的 DeepSeek 额度填 `deepseek`，用百炼模型填 `dashscope`。 |
| TRAVEL_MODEL | 填相应服务商控制台当前可用、支持聊天补全的模型 ID。 |
| DEEPSEEK_API_KEY | 选 DeepSeek 时填写自己的 DeepSeek API Key。 |

请在百炼的高德地图服务中保留已绑定的个人 Web 服务 Key。它与上表的两个密钥各有用途。不要把密钥、完整 .env、个人行程和未遮挡的后台截图发到公开场所。导入工具只读取白名单字段和已知的服务地址。若旧项目通过自定义代码设定模型名或动态构造地址，需在新目录手动核对。保留本包新版 `config.py`。

## 手动运行与诊断

在资源管理器打开新目录，点击地址栏输入 `cmd` 后按回车。依次运行以下命令，与双击脚本任选一种即可。

```bat
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe import_config.py
.venv\Scripts\python.exe accounts.py
.venv\Scripts\python.exe preflight.py
.venv\Scripts\python.exe -m streamlit run app.py
```

没有旧配置或只跑离线版时跳过第 3 行。PyCharm 请选择新目录里的 `.venv\Scripts\python.exe`。用下面的命令可分别查看离线示例、自测、统计。

```bat
.venv\Scripts\python.exe main.py
.venv\Scripts\python.exe -m unittest discover -v
.venv\Scripts\python.exe telemetry.py
```

在线命令行示例为 `.venv\Scripts\python.exe Agent.py 合肥 --days 1 --people 2 --budget 800`。默认显示阶段进度，只在校验通过后展示行程。可选 `--no-stream` 隐藏进度。在线规划会消耗地图和模型额度，可能产生费用。

## 报错时先看请求编号和错误类型

| 提示 | 怎么处理 |
|---|---|
| CUQPS_HAS_EXCEEDED_THE_LIMIT | 高德短时限流。停止连续点击，可将新目录 .env 的 AMAP_INTERVAL_MS 调为 1800 或更高，重启后再测。 |
| USER_DAILY_QUERY_OVER_LIMIT | 高德当前 Key 当日额度受限。检查百炼绑定和高德控制台用量，等实际配额恢复。项目暂停新查询 5 分钟，计时结束不代表上游已恢复。 |
| HTTP_401、HTTP_403、HTTP_404 | 核对百炼授权、空间与地图地址。带 MODEL_ 前缀的错误请检查模型侧。 |
| TOO_FEW_PLACES | 确认城市输入、缩短天数，运行地图单项检查。若响应字段发生变化，先核对 agents/specialist.py 中的解析逻辑。 |
| AMAP_TIMEOUT | 已自动尝试恢复符合条件的查询。检查规划过程和请求编号。若仍有行程，请留意缺失项并稍后再试。 |
| PLAN_TIMEOUT 或 AMAP_QUEUE_TIMEOUT | 缩短行程，等待队列释放。检查网络和地图调用速度。 |
| 行程未通过校验 | 看「规划过程」，核对日期、预算和节奏。修正次数用尽会停止。 |

更多内容见 [十项优化及验收方案](OPTIMIZATION.md)。回退时在新窗口按 Ctrl+C，然后回到原项目按原方式启动。两个项目的依赖、配置和运行记录相互独立。
