# 受限底稿借稿 / 状态核验本地演练

这是一个**纯 Python 标准库**的本地虚拟演练，包含：

- `VirtualTerminal`：虚拟阅稿终端、开机回执、班中换件、绑定询问的状态证明、钉住代次的阅读会话；
- `StateVerifier`：验签、核对 inquiry/nonce、校验启动代次与模块清单、按管理员批准的**组件组合和交互能力**判定；
- `LoanDesk`：借稿台，保存底稿正文，办成借据，并在每次真正开稿时要求新鲜证明后才释放正文；
- `DeliveryLedger`：交付账，接班人可按稿号查询实际显示版本和当时的核验代次。

设备证明明确标记为：

```text
FICTIONAL_LOCAL_DEVICE_DOUBLE
```

即“只能出具虚构证明的本地设备替身”。代码中的 HMAC 只防止演练消息被随手篡改，**不是真实 TPM、硬件证明或对抗本机管理员的安全边界**。

## 运行

```bash
python3 drill.py
# 或
python3 -m draft_drill demo
```

测试：

```bash
python3 -m unittest discover -s tests -v
```

## 本方案选择：新机模式——借稿台在开稿时交正文

题目给了两种办法，本实现明确选择第二种：

> 借稿台逐次对活跃代次打包，只在真正开稿时交正文；允许班中更新，但失联时不能新开一份。

因此：

- **开稿能力归借稿台/核验路径**。
- `GRT-...` 借据只证明订单和终端资格，scope 是 `request-fresh-open`，**不是正文，也不是可直接兑现的开稿密钥**。
- 每次开稿都重新发放 `INQ-.../NONCE-...`；设备替身必须回一张绑定本次询问、订单和用途的新证明。
- 借稿台核验当前活跃组件代次、批准组合、交互能力和订单要求的附件后，才签发含正文的一次性 `REL-...` 包。
- 终端显示后生成 `DSP-...` 显示回执；借稿台据此写 `DLV-...` 交付记录。环境核验单本身永远不能换成交付记录。

## 换件和失联时分别能做什么

| 情形 | 已打开并显示的订单 | 刚到 / 再次请求新开的订单 |
| --- | --- | --- |
| 合格组合 `FONT-SONG + RENDERER-PRESS + ATTACH-SCREEN` | 阅读固定在当时的 `state-r00-...` | 新鲜证明通过，借稿台释放真正正文 |
| 换成 `FONT-KAI@9.0.0 + RENDERER-XIN@6.1.0` | 可继续查看已经释放、已经渲染并钉住旧代次的会话；不能用新组件重新渲染/导出 | 两组件虽分别合格，但无批准组合，返回 `NO_APPROVED_COMBINATION`；旧询问回条返回 `INQUIRY_BINDING_MISMATCH`；原借据直接取正文返回 `FreshAttestationRequired` |
| 恢复 `FONT-SONG + RENDERER-PRESS`，但撤走隔屏附件 | 旧的钉住会话仍可查看 | 返回 `MISSING_REQUIRED_ATTACHMENT`；即使另开的环境核验为 `ENVIRONMENT_APPROVED`，也不能记为订单交付 |
| 装回隔屏附件 | 旧会话仍保留旧代次 | 重新取证通过后可新开；新显示固定到新的 `state-r03-...` |
| 短暂失联 | 可继续本地钉住的已显示会话 | `DeskUnreachable`，不能新取正文、不能新开；不写交付记录 |
| 恢复连接 | 原会话不变 | 新询问、新证明、新交付记录 |

这里的“继续阅读”仅指继续查看已经释放并渲染的静态/钉住内容；若要重新排版、重新渲染、导出或形成一次新的开稿交付，仍必须按当前活跃代次重新取证。真实实现中，旧代次应位于不可变、已度量的并行槽位；若换件会覆盖旧代次，则终端应挂起而非继续显示。

## 同一初始订单的两个重放

演示先建立同一个标准世界：

1. 开机回执包含 `BOOT-20261127-0001` 和开机模块；
2. 合格组合通过借稿询问；
3. 同一订单 `ORD-2026-1127-014` 真正读到稿号 `GAO-2026-014` 的 `v3` 正文；
4. 写入第一条交付记录；
5. 用 `copy.deepcopy(world)` 从**同一初始订单、同一借据、同一交付快照**分叉：
   - 分支 A：换件 → 旧回条顶替失败 → 原借据直取失败 → 坏组合拒绝 → 撤附件拒绝 → 环境证明不能记交付 → 装回附件后成功；
   - 分支 B：断线 → 已打开内容可继续 → 新开请求失败 → 复连后成功。

## 接班人查询

代码接口：

```python
world.desk.ledger.for_manuscript("GAO-2026-014")
```

每条 `DeliveryRecord` 包含：

- 稿号、订单号、交付编号；
- **真正显示的版本** `displayed_version`；
- 正文 SHA-256；
- **当时的核验代次** `state_generation`；
- 核验单编号 `verification_id`；
- 批准组合、终端和显示会话编号。

演示末尾会直接打印接班人按稿号查询到的记录。

## 代码结构

```text
draft_drill/
  cli.py          # 命令行入口（demo / fault 两个子命令）
  clock.py        # 确定性逻辑时钟
  demo.py         # 完整演练和两个重放
  desk.py         # 借稿台、正文释放、交付账
  model.py        # 数据类型/异常
  policy.py       # 组件目录、批准组合和交互策略
  security.py     # 规范 JSON、SHA-256、本地 HMAC 虚构证明
  terminal.py     # 虚拟终端与 FICTIONAL 设备替身
  verifier.py     # nonce/询问绑定、启动回执、状态和策略核验
  world.py        # 标准事实与高层用例
fault_drill/      # 续题：故障台 / 维护台受限诊断（复用 draft_drill 的只读原证）
  catalog.py      # 准许的显示诊断目录、工位能力、对外告示口径
  desk.py         # 维护台：受理、授权门控、改派、封存、跨班重建
  dossier.py      # 可核对来路的工单材料构建与核验
  errors.py       # 各道授权门的拒绝代码
  intake.py       # 故障台来件登记（接单终端可登记）
  journal.py      # 只追加、哈希链防篡改的当班日志
  model.py        # 终端/工位/维护员/只读原证/工单/授权/诊断运行/告示
  station.py      # 工位登记（人—工位—终端三者一致）
  world.py        # 从旧系统两类观察投影标准故障事实
  demo.py         # 四个端到端场景
tests/test_drill.py
tests/test_fault_drill.py
baseline_checks/
  registered_show.py          # 旧观察1：办成的开稿确会入账
  offline_read.py             # 旧观察2：断线只能续读已打开部分
  fault_evidence_split.py     # 已显示回条与未显示成果可区分、材料可核来路
  fault_handover_readonly.py  # 备查机凭能力接手；接单终端只读；禁止开稿
```

# 续题：故障台 / 维护台（fault_drill）

运行：

```bash
python3 -m draft_drill fault      # 或 python3 fault_drill.py
python3 -m unittest discover -s tests -v
```

## 备查机凭什么接手，而不是凭来件本身

来件（工单）只登记事实，不授予任何动作能力。接手“某页显示不完整”调查必须同时满足：

1. **维护员资格**：合格维护员（`Maintainer.qualified`）；不合格者在资格门即被拒，与显示事实无关；
2. **工位登记**：人—工位—终端三者在 `StationRegistry` 登记一致；
3. **终端类型**：接单终端（`intake-only-terminal`）只能登记来件，受理和专人动作返回 `INTAKE_TERMINAL_CANNOT_ACT`；
4. **实际受理**：维护台 `accept_ticket` 之后工单才进入可调查状态；
5. **调查范围 + 授权范围**：诊断必须在工单 `investigation_scope` 内，且有一张覆盖该诊断、同人员同工位的 `Authorization`；
6. **事实支持**：需要“实际显示”的诊断，在没有显示回条的工单上返回 `FACT_DOES_NOT_SUPPORT_DIAGNOSTIC`；
7. **工位能力**：`DGN-PINNED-GENERATION-REVIEW`（重新查看旧代次）需要 `review-old-generation` 能力，**只有备查工位 B 具备**。这就是“只有那处能重新查看旧代次”的落点。

## 已发生显示与未发生成果的区分

两类只读原证都不含底稿正文，只有标识与摘要，并以 `occurred` 明确区分：

| 原证 | 来源（旧系统观察） | occurred | 适用诊断 |
| --- | --- | --- | --- |
| `ReadonlyDisplayEvidence` | 一次办成的开稿确会入账（DSP/REL/DLV 投影） | `True` | 旧代次重看、链路审计、症状核对 |
| `NoDisplayEvent` | 断线后新开被 `DeskUnreachable` 拒绝、无新交付 | `False` | 症状核对、未显示成因追溯 |

工单材料 `DossierSpec` 把**当班真实代次、是否实际显示、允许转出的有限诊断、每条原证摘要**绑成一个带 HMAC 签名、可复核的整体；篡改任一字段或签名都会在 `DossierVerifier` 处失败。

## 两道正交的对照实验

- **改显示事实、不动维护员资格**：同一名合格维护员，在“有显示”工单可做链路审计/旧代次重看，在“无显示”工单上这两条被事实门拒绝，只剩症状核对与未显示追溯——能取得的诊断有差别。
- **事实不改、把终端换成只负责接单的终端**：来件照常登记，但任何需专人访问的受理/诊断都被终端类型门拒绝。
- 另有资格门对照：显示事实完全不变，仅换成不合格维护员，仍被 `MAINTAINER_NOT_QUALIFIED` 拒绝，证明资格与事实是两个独立维度。

## 两种处理方式都实现，封存材料不得成为再次开稿理由

- **方式一（当班立即处理）**：`scenario A` 先放行一份范围受限诊断（仅症状核对），未授权的专人诊断在同一工位被拒。
- **方式二（跨班重建）**：当班封存原证后，新班在备查机 `rebuild_from_sealed` 从现地证物与材料哈希链重建，而不是重新开稿。

只读纪律由 `attempt_open_draft` 集中强制：故障调查全程不持有借稿台的开稿能力，任何新开底稿都抛 `DraftOpenForbidden` 并写 `DRAFT_OPEN_DENIED`；封存后的追加/改写抛 `EvidenceSealed`。所有放行与拒绝都进入只追加、哈希链的 `FaultJournal`，改写任一记录即 `BrokenChain`，后续人员可凭 `work_summary` 知道哪项工作已作。维护员专见诊断与对外 `BulletinEntry` 告示分开发布，专人诊断编号不得进入告示。

> 全部“设备/工位证明”仍是 `FICTIONAL_LOCAL_DEVICE_DOUBLE` 虚构替身；HMAC 只防演练消息被随手篡改，不是真实硬件安全边界。
