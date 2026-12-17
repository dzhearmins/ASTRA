# ASTRA 0.1.0 · OFFLINE 发行与恢复手册

仅用于本地隔离演练，不是生产安装指令。不要输入真实金融数据、个人资料或任何外部凭据。程序不含 Python、uv、wheel 缓存或真实适配器；离线安装须预备匹配平台的 CPython 3.13、uv 和锁定包缓存。前端已构建，运行无需 Node。不要将目录放在公共静态根目录下。

## 1. 验证来源与新装（Windows PowerShell）

在可信渠道核对整个 ZIP 的 SHA-256，用 `Get-FileHash -Algorithm SHA256 <发行包>`；有源码时可另运行 `python scripts/package_release.py --verify <发行包>`。内部 SHA256SUMS 仅防意外损坏，不能验证发布人。只解压经过校验的包到全新私有目录。下面在解压根执行：

```powershell
uv sync --offline --locked --no-dev --python 3.13
$env:PYTHONPATH="$pwd\backend"
$env:ASTRA_MODE='OFFLINE'
$env:ASTRA_DATA_ROOT="$pwd\runtime"
.venv\Scripts\python -m astra.web --init
.venv\Scripts\python -m astra.web
```

首次在终端创建 12–128 字符独立本地口令。不得覆盖已有凭据。访问 http://127.0.0.1:8765/astra/ ：确认离线标记、空账本、登录和维护按钮，确认 `/` 不提供页面。另开终端，在相同目录设相同三个环境变量，执行 `.venv\Scripts\python -m astra.worker`。确认系统监控心跳、研究任务、报告和事件。缺少缓存、端口冲突、静态资源或配置异常须停止，不要改为公网监听。服务仅向 stderr 输出最小诊断，不开访问日志。检查设置和路径权限而非输出秘密排障。

## 2. 维护、备份与只读验证

1. 设置 → 进入维护，刷新核实锁保持，记录其他锁、任务/检查点、未知投递、交割版本和未决人工记录；暂停不会改变任何外部状态。Worker 停止用 Ctrl+C，核对无 running 后停止 Web。确认没有其他写入者。不要复制活跃库的单个主文件。备份程序仅支持 0015 至当前版本且已有维护锁的离线库，不能自动开启维护。
2. 在原发行目录和原环境执行：

```powershell
$copy = .venv\Scripts\python -m astra.maintenance.recovery backup
if ($LASTEXITCODE -ne 0) { throw '备份失败，停止升级' }
.venv\Scripts\python -m astra.maintenance.recovery verify $copy
if ($LASTEXITCODE -ne 0) { throw '校验失败，停止升级' }
```

成功打印 OK、迁移号和交割版本。SQLite Online Backup 生成 `*.bak` 与相邻 `.manifest.json`，包含敏感模拟账本和数据摘要，须在私有受保护目录成对保存，禁止发到聊天、日志或 Git。只信任本人创建、经独立摘要核验的文件。预留恢复峰值、同盘至少 100 MB 与 5 GB 总配额；失败残件没有通过验证就不可用。仅本机副本有单点风险；加密异机备份另需批准。密码文件不在备份中，恢复结果删除旧会话。

## 3. 隔离预演与回退

将 `$copy` 作为绝对路径传给拟升级版本；在其解压根按步骤 1 设置解释器环境。每个目标目录必须未存在，父目录须私有可写。禁止使用生产目录。失败后不要复用未完成的目录。

```powershell
.venv\Scripts\python -m astra.maintenance.recovery rehearse $copy "$pwd\isolated-upgrade"
if ($LASTEXITCODE -ne 0) { throw '预演失败，不得切换' }
.venv\Scripts\python -m astra.maintenance.recovery restore $copy "$pwd\isolated-rollback"
if ($LASTEXITCODE -ne 0) { throw '回退演练失败' }
```

`rehearse` 仅迁移隔离副本；`restore` 保留旧迁移版本。对比源与副本完整性、外键、迁移摘要、账本重放、持仓、配置和预测历史。回退验证只用对应旧程序，不用新版启动旧库。检查副本时指定 `ASTRA_DATA_ROOT` 为目标新根并在该根单独 `--init` 后仅启动 Web，确认维护锁与各项记录。核对完毕才可人工决定是否启动本地 Worker 及复验后解除维护。任何新流水或未知状态须先逐笔核对，不能用旧快照覆盖。没有切换指针、自动降级或原地还原命令。

## 4. 故障与生产边界

出现重复事实、资料缺失、校验失败或锁异常，停止新研究和变更，保留故障证据、记录版本和核对时间。Web 整体不可用时不能承诺在线暂停。不要把模拟建议或投递当成真实操作。升级、TLS、同源信任、代理和系统服务均须另行审批；模板说明见 [templates/README.md](templates/README.md)，没有加载或安装任何模板。禁止在真实原站直接套用。
