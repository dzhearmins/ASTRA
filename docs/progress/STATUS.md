# ASTRA 恢复点 · 2026-12-16 · 0.1.0 开发中

依据：用户授权 → 01 → 各专项 → ROADMAP；执行 LEAD_AGENT_PROMPT。初始目录仅五文档、00–20、规格 zip，无 Git / worktree。Windows Python 3.14.7/3.11、Node 26.7、npm.cmd 11.19，ps1 受限，初始无 uv/3.13。禁止真实业务外联、生产、实盘及付费。组员共享目录，不递归派工。

|门|依赖|负责人/独占范围|状态和证据|
|---|---|---|---|
|G00|无|lead 文档|VERIFIED_OFFLINE 文档与链接检查通过|
|G01|00|lead 根配置、依赖锁、双入口|VERIFIED_OFFLINE 双环境与双进程|
|G02|01|lead database、api、迁移清单、集成测试|VERIFIED_OFFLINE 迁移、认证、状态、控制审计|
|G03|02|queue scheduler、迁移 0001/0003、队列及复核测试|VERIFIED_OFFLINE 失租、复核、崩溃恢复|
|G04|02–03|brain agent、lead assignments 与 0004|VERIFIED_OFFLINE 研究模拟配置与价格版本|
|G05|03–04|brain 同上，lead 集成|VERIFIED_OFFLINE 受控工具与报告|
|G06|02–03|brain market、lead 财报/历史/工具、ui 市场页|VERIFIED_OFFLINE [时点样本与恢复](003-verification.md)|
|G07|04、06|brain 提取、ui 事件面板、lead 管道和集成|VERIFIED_OFFLINE [聚合及提醒](004-verification.md)|
|G08|05–07|queue 配额、brain 画像、ui 页面、lead 归档与集成|VERIFIED_OFFLINE [记忆与保护](005-verification.md)|
|G09|08|brain 探索、queue 建议、ui 实验、lead 集成|VERIFIED_OFFLINE [固定双时点实验](006-verification.md)|
|G10|09|brain 统计、queue 判定、lead 登记与界面|VERIFIED_OFFLINE [单事件校准](007-verification.md)|
|G11|02、06|brain 数学、desk 界面、audit 独立审查、lead 持久化|VERIFIED_OFFLINE [SIM 交割回放](008-verification.md)|
|G12|09、11|brain 规则、desk 页面、audit 独立反例、lead 集成|VERIFIED_OFFLINE [风险演练](009-verification.md)|
|G13|02 起|lead、desk、brain、queue|VERIFIED_OFFLINE [十页工作台](010-verification.md)|
|G14|03 起|brain 命令、queue 投递、desk 界面、lead 集成|VERIFIED_OFFLINE [模拟飞书](011-verification.md)|
|G15|13–14|brain 发行、queue 模板、lead 恢复与验收|VERIFIED_OFFLINE [发行和恢复](012-verification.md)|
|G16|以上|lead 采样、audit 独立复核、queue 压力、brain 统计|VERIFIED_OFFLINE [RC2 故障矩阵和资源实测](013-verification.md)，仅已实现隔离范围|
|G17|16、本人批准|本人|BLOCKED [登记和验收草案](../experiment/REGISTRATION.md) 已交付，未批准、未启动|

[契约](../decisions/001-offline.md) · [本轮验收证据、命令及限制](001-verification.md)。[增量 002 证据](002-verification.md)：失租复核、手动映射和价格版本已集成，所有文件已交还 lead，无常驻服务。增量 003 已接入 ORACLE，完成市场页与研究时点联调，迁移至 0006。增量 004 已完成 HERMES SIM 回放、市场时间线与独立提醒，迁移至 0007，任务板均交还 lead。增量 005 已接入 ATLAS、VAULT 和记忆页，迁移至 0008；仅 DATA 等待登记，未自动唤醒。增量 006 新增双时点项目实验、EVENT 唤醒和建议审核导出，迁移至 0010，所有任务已交还 lead。增量 007 完成单事件预测登记和校准、记忆页修订，迁移至 0011；ui 中断后由 lead 接管，后续前端可新分配。增量 008 已完成 SIM 交割回放与独立审查，迁移至 0012，任务交还 lead。增量 009 已完成固定试件 GUARDIAN、人工记录关联与独立审查，迁移至 0013，任务交还 lead。增量 010 已完成十页导航、监控、总览、设置与共享会话，迁移至 0015，文件交还 lead。增量 011 完成模拟飞书身份、私聊、控制、异步 outbox 与重连演练，迁移至 0017，文件已交还 lead。增量 012 完成发行包、日志、模板与另目录恢复升级，release/astra-offline.zip 已在临时目录离线安装验证，旧候选包勿覆盖。2026-12-17 增量 013：G16 已完成离线系统验证，当前使用 release/astra-offline-rc2.zip，旧候选包有风险锁及时间匹配缺陷，不再使用。无活跃开发锁和测试服务。G17 仅准备完成，待独立批准。下一次可先复跑 python scripts/system_probe.py、核验 RC2 摘要及隔离安装；扩大样本、日志轮转、历史分区与重任务治理按 013 未验清单推进。不得启动任何真实业务服务。
