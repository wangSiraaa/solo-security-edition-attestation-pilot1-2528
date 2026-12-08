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

# 清柜端处置/保全/回查演练
python3 -m draft_drill cabinet
```

测试：

```bash
python3 -m unittest discover -s tests -v
```

对照样例（逐个直接运行，需要本仓库在 `PYTHONPATH` 上）：

```bash
PYTHONPATH=. python3 baseline_checks/offline_read.py
PYTHONPATH=. python3 baseline_checks/registered_show.py
PYTHONPATH=. python3 baseline_checks/custody_sample.py
```

仓库带有一个另挂的 Git 基线 `baseline/original`，可用
`git worktree add /tmp/baseline_wt baseline/original` 单独对照：
旧阅览/断线样例在两处输出一致，而清柜端样例只在本分支存在。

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

## 清柜端：按次显示的持有事实、保全与处置

`draft_drill/custody.py` 在借阅路径之外新增一台**清柜端**，语义分三层：

- **持有事实** `CustodyFact`：由借稿端对**每一次实际发放副本**签发（
  `LoanDesk.issue_custody_fact`）。`copy_id = COPY-<delivery_id>` 唯一绑定
  *该次显示*，连同用途、到期时点和可处分范围（`delete / relocate / retain`）。
  相同稿号下不同副本各有独立事实，互不继承。
- **保全指令** `PreservationDirective`：由另一处理室依法针对**某一次显示**
  下达，只约束 `copy_id + delivery_id` 对应的那一份副本，不外溢到同稿他份。
- **清柜端** `ClearingCabinet`：自行管理终端代次（`generation`，与阅稿终端的
  `state_generation` 分开）、剩余存储、获准封存空间，并登记各保全库的接收资格。
  它按持有事实与保全指令**实际删除或迁置**副本，并留下窄回条 `DisposalReceipt`。

处置判定要点：

- 已依法纳入保全的副本 **不能直接删除** (`PreservationHoldBlocksDisposal`)；
  迁置须持目标库的**保全接收确认** (`PreservationReceiptRequired`)。
- 无权接收保全数据的库不能作为“已妥善存放”的去向 (`ReceivingLibraryNotEntitled`)。
- 仍在读访客会话的副本不能删除 (`ActiveReadingSessionProtected`)；未到期
  (`CopyNotExpired`)、超出可处分范围 (`DisposalNotInScope`)、不在柜
  (`CopyNotInCabinet`)、槽位满 (`CabinetFull`)、封存空间满
  (`SealedSpaceUnavailable`) 均显式拒绝。
- 回条 `DisposalReceipt` 只含处置所需窄字段（副本/交付/稿号/动作/去向/代次/
  原因），可按副本、按动作、按回条号独立回查，且签名可独立核验。

`python3 -m draft_drill cabinet` 演示的场景：

1. 已纳入保全的借阅件不能直接清除；保全以**该次显示**为单位落实；
2. 两件同稿不同份：用途/期限/可处分范围各自独立，处置按 `copy_id` 分别进行；
3. **原终端不换**，仅新增针对该次显示的保全许可，清理结果即由“可删”变为“阻断”；
4. 保全许可不变、切到**无权接收保全数据的库**，不能搬过去又报已妥善存放；
   有权库 + 接收确认则迁置成功；
5. 一件正常到期且清理完成的副本：结束会话后按到期删除并留回条；
6. 空位很紧时的**方案确定**：普通件今晚退柜、另一件已有保全义务，本班选择
   “经保全接收确认后即从清柜机撤件”，并安排迁读/退柜的在读访客会话，下班
   报告列出该做法的实际代价（保全库槽位消耗、两段会话中断、代次推进、对照
   方案 B 的代价）。

## 代码结构

```text
draft_drill/
  cabinet_demo.py # 清柜端处置/保全/回查与下班决策演练
  cli.py          # 命令行入口（demo / cabinet）
  clock.py        # 确定性逻辑时钟
  custody.py      # 持有事实、保全指令、保全库、清柜端与处置回条
  demo.py         # 完整借阅演练和两个重放
  desk.py         # 借稿台、正文释放、交付账、持有事实签发
  model.py        # 数据类型/异常
  policy.py       # 组件目录、批准组合和交互策略
  security.py     # 规范 JSON、SHA-256、本地 HMAC 虚构证明
  terminal.py     # 虚拟终端与 FICTIONAL 设备替身
  verifier.py     # nonce/询问绑定、启动回执、状态和策略核验
  world.py        # 标准事实与高层用例
baseline_checks/
  custody_sample.py     # 清柜端对照样例
  offline_read.py       # 断线样例
  registered_show.py    # 已显示样例
tests/
  test_custody.py
  test_drill.py
```

