# ASTRA — 自主金融研究与投资决策实验

**0.1.0 · OFFLINE RC2**（替代首个候选包，修复时间错配与风险锁审计不一致问题；见 [系统验收](docs/progress/013-verification.md) 和 [未启动的前向登记草案](docs/experiment/REGISTRATION.md)）。仅在回环地址运行，模拟模型只会核对虚构现金流样本并给出 NO_ACTION，不具备真实金融问答、数据采集或交易能力。价格与字符计数只用于估算演示。见 [恢复点](docs/progress/STATUS.md) 和 [接口](docs/decisions/001-offline.md)。

**市场时点回放**：登录后点击「市场时点」或访问 `/astra/market`。在 3 月、4 月样本间切换，查看模拟甲 2023 年经营现金流 100 元到 80 元的修订，观察更名、停牌与退市。选择「委托现金流研究」会将当前查询时点传到 Worker，而非用提交时的最新财报。仅三个虚构企业，日历和报价不连续；样本外不推断正常开市。

**公告事件时间线**：Worker 启动时回放三份本地生成的结构化公告与转载，重复启动不会重复登记。市场页查询 3 月样本可展开两个来源、查看独立模拟持仓提醒；4 月样本还会显示同一事件链的后续修订。提醒只对虚构公司集合匹配，不代表证券持仓或已发送消息。未启动过 Worker 的新库没有事件。紧急停止期间不导入，解除后再回放。

**记忆与画像**：`/astra/memory` 显示报告归档、证据、待处理任务和数据等待意图，可切换当前、3 月与 4 月样本，查看 L0–L3 公司画像。报告按实际完成时刻归档，今天研究历史数据不会改写历史知识。点击「盘点资源」只读统计工作区和当前离线数据目录，不做文件清理。目录盘点不完整或安全空间不足会暂停新研究；请检查目录权限、磁盘空间与项目阈值，不要删除账本或审计记录。

**研究实验与开发建议**：`/astra/development` →「启动自主探索」或填写与模拟甲现金流修订相关的人工问题。Worker 冻结 3 月可见的假设和反证，首轮进入等待后点「推进模拟时钟」。仅在 4 月同链修订可见时才执行第二轮；可追溯原始判断及关联报告，审核或导出建议不触发部署。此为固定的双时点离线实验，不是任意问题的真实自主研究，也不产生任何投资提案。

**预测校准**：使用新的隔离库运行研究实验，首轮等待后，在「记忆与画像 → 当前」查看模拟首版 0.60、基准 0.50，可输入 0.2 和原因追加修订。回到实验推进时钟，再查看主报告与修订报告。模拟概率为固定演示参数，非实际模型预测；项目多次回放共用一个统计事件。若升级前已推进该事件，不会补造预测；请另用空的开发数据根进行验证，不删除旧库。

**交割回放**：`/astra/portfolio` 仅接受 SIM-A-1 和两个样本交易日的虚构记录，不要填写真实账户、凭证、成交或个人信息。空库没有余额；输入期初、成交、分红、对账、冲正均须本地密码复验。交割费用填本笔合计，预估佣金不重复扣。成交号等标识使用 `SIM-` 前缀。异常或未核对时保持新增风险锁，紧急停止不阻止录入。核对一致不代表允许实盘。详见 [离线口径](docs/decisions/008-ledger.md)。

**风控演练**：`/astra/trades` 仅有不可执行的固定 SIM 试件。先在交割回放页用 2024-03-05 北京时间 09:30–10:00 登记虚构期初并逐项对账。创建固定试件、确认已读、记录已人工提交后，交割回放以同一 SIM 委托号录入实际样本分笔，刷新演练看部分成交。推进模拟时钟不可回退，不会抹掉人工记录。回撤注入与净值回升只用于验证，回升后仍需人工复位，不改变账本或紧急锁。详见 [009](docs/decisions/009-guardian.md)。

**飞书演练**：在「ASTRA 对话」下方的本地模拟面板，试发 `/status`，点击「模拟断线」后输入 `/research 虚构样本现金流`，等待 Worker 生成回复并「模拟重连」「刷新投递」。结果卡可确认收到并打开站内报告。演练只切换本地出站状态；模拟输入框不是真实客户端。仅精确 `/pause`、`/pause_ai`、`/freeze`、`/stop` 写入本地暂停位，恢复请到 Web 设置逐项复验。不要填写任何真实身份、凭据或文件链接。

## Windows 本地运行（项目根目录，PowerShell）
首次准备需访问开发依赖源，或提前提供缓存；业务与验收不需要外部服务。实测 uv 0.13.16、CPython 3.13.18 / 3.14.7、Node 26.7.0、pnpm 11.23.0。已准备的本工作区可直接用 `.venv` 和已构建前端。

```powershell
python -m pip install --target .tools uv==0.13.16  # 仅未安装时
$env:UV_PYTHON_INSTALL_DIR="$pwd\.tools\python"
.tools\bin\uv.exe sync --locked --python 3.13
pnpm.cmd --dir frontend install --frozen-lockfile --ignore-scripts
pnpm.cmd --dir frontend build
$env:PYTHONPATH="$pwd\backend"
.venv\Scripts\python -m astra.web --init  # 仅首次，终端输入独立的本地密码，不可覆盖
.venv\Scripts\python -m astra.web
```
另开终端，在同一项目根目录：
```powershell
$env:PYTHONPATH="$pwd\backend"
.venv\Scripts\python -m astra.worker
```
访问 http://127.0.0.1:8765/astra/ ，登录后默认进入总览。桌面用左侧导航，手机用底栏及「更多」。在「系统监控」查看 Web 进程与模拟用量，「系统设置」分范围暂停；「ASTRA 对话」发送离线问题后由 Worker 异步回复，不可输入个人信息。进入「研究工作台」提交“虚构样本经营现金流有什么反证？”，查看报告、引用、检查点、模拟费用。两端 Ctrl+C 退出；停机前先暂停，重启后核对状态，恢复需理由和密码。意外失租的任务在 Worker 检测后进入「需复核」，不自动重放。仅在确认上次操作无未知副作用后，在详情点击「复核并重新入队」，输入原因与密码。运行状态 → 模型设置可选择两种离线模拟配置并调整估算价格；配置在研究入队时冻结，不影响在途或恢复任务。数据位于 `runtime/offline`；可设置 `ASTRA_DATA_ROOT` 到空的私有开发目录，两端须一致。仅支持 `ASTRA_MODE=OFFLINE`。不使用公网代理，不把目录共享给其他用户。

## 验收
```powershell
.venv\Scripts\python -m pytest -q
.venv\Scripts\mypy backend
.venv\Scripts\ruff check backend tests scripts
pnpm.cmd --dir frontend test
pnpm.cmd --dir frontend build
python scripts/browser_smoke.py  # 可选：系统 Python 有 playwright 1.66.0 和本机 Edge；调用 .venv 服务
```
测试临时建库、临时本地口令，真实启停两个子进程。无需预先运行服务。缓存齐备后可用 uv sync --offline --locked 与 pnpm install --offline --frozen-lockfile --ignore-scripts。迁移升级前用 SQLite backup 做一致副本；演练恢复仅向新隔离根还原副本并校验，不覆盖活动库。无生产回滚授权。

## 离线打包与隔离恢复
前端构建后用 `python scripts/package_release.py --output release/astra-offline-rc2.zip`，目标须不存在；复建请改用新文件名。用 `python scripts/package_release.py --verify release/astra-offline-rc2.zip` 核对摘要。包不含 Python、依赖缓存或数据。详见 [发行与备份手册](deploy/RUNBOOK.md) 和 [隔离验收](docs/progress/012-verification.md)。仅允许新目录恢复，禁止原地覆盖。

## 如何交接
1. 把 [总工程师启动提示词](LEAD_AGENT_PROMPT.md) 全文交给可以访问本仓库的代码 Agent。未授权部署、联网付费、发送消息或连接真实账户。
2. 先读 [AGENTS.md](AGENTS.md)、[路线图](ROADMAP.md)、[变更记录](CHANGELOG.md)。按里程碑查看下方规格，验收条件见最后一篇。
3. 本地开发目录 `D:\projects\stoketrade`；生产目标是北京 ECS 上已有站点的 `/astra/` 子路径。正式版本须补充可复现的实际安装、测试、运行及回滚命令，不要猜测当前存在启动脚本。

## 文档索引
- [00 项目总览](docs/00_PROJECT_OVERVIEW.md) · [01 需求与边界](docs/01_REQUIREMENTS.md) · [02 架构](docs/02_ARCHITECTURE.md)
- [03 大脑](docs/03_AI_CORE.md) · [04 运行时](docs/04_AGENT_RUNTIME.md) · [05 工具](docs/05_FINANCIAL_TOOLS.md)
- [06 数据源](docs/06_MARKET_DATA.md) · [07 数据库](docs/07_DATABASE.md) · [08 记忆与存储](docs/08_MEMORY.md)
- [09 研究](docs/09_RESEARCH.md) · [10 预测](docs/10_PREDICTION.md) · [11 账户](docs/11_PORTFOLIO.md)
- [12 风控](docs/12_RISK_CONTROL.md) · [13 提案与成交](docs/13_TRADING.md) · [14 后台](docs/14_FRONTEND.md)
- [15 飞书](docs/15_FEISHU.md) · [16 API](docs/16_API.md) · [17 部署运维](docs/17_DEPLOYMENT.md)
- [18 测试](docs/18_TESTING.md) · [19 实验](docs/19_EXPERIMENT.md) · [20 验收](docs/20_ACCEPTANCE.md)

数字口径：资金人民币，价格/费率精确十进制；项目容量 5 GB = 5,000,000,000 字节；服务器内存 2 GiB；市场时间 Asia/Shanghai。所有消息和界面默认简体中文。
