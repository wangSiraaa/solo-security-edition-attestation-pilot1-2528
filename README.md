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
  cli.py          # 命令行入口
  clock.py        # 确定性逻辑时钟
  demo.py         # 完整演练和两个重放
  desk.py         # 借稿台、正文释放、交付账
  model.py        # 数据类型/异常
  policy.py       # 组件目录、批准组合和交互策略
  security.py     # 规范 JSON、SHA-256、本地 HMAC 虚构证明
  terminal.py     # 虚拟终端与 FICTIONAL 设备替身
  verifier.py     # nonce/询问绑定、启动回执、状态和策略核验
  world.py        # 标准事实与高层用例
tests/test_drill.py
```

---

## 新开发线：合成朗读样件夜班交班（分支 `新开发`）

本仓库按任务要求把两条线分挂在 Git 中：

- `借稿初版`（别名 `loan-draft-initial`）：上面这套初始材料，固定在提交 `db1625e`，不掺入新代码；
- `新开发`（别名 `audio-handover-dev`，当前检出）：在其之上新增 `audio_drill/` 子系统、
  根入口 `audio_handover.py`、`tests/test_audio_handover.py` 与完整结论报告
  **[`AUDIO_HANDOVER.md`](AUDIO_HANDOVER.md)**。

新线参照两份随附短测还原出的实显事实——交付记录 `DLV-001`、实显版 **`v3`**、
核准组合 `COMBO-SONG-PRESS-RESTRICTED-2026Q4`
（`FONT-SONG@2.4.1 + RENDERER-PRESS@4.0.2 + ATTACH-SCREEN@1.1.0`）——
实现“为指定一小段制作临时合成朗读样声 → 样件归属与可用期 →
断联下已批准交班（签收/暂存核放或本地受限转交）→ 唯一接领与重复提交幂等 →
未授权副本与全文顶替件隔离 → 许可切换/未交班接收端核验 →
午夜缩短与迟到销毁命令的生效边界 → 交付侧凭真实 WAV 与签名侧车复验”。

```bash
python3 audio_handover.py          # 端到端演示（产物在 ./.audio-handover-state/）
python3 -m unittest discover -s tests -v   # 基线 13 项 + 新线 16 项，共 29 项
```

**结论速览**：晚班接手后唯一可留到明早（至 2026-12-08 08:00）的是
`SMP-20261207-SEG01-001`（GAO-2026-014 实显 v3 第一段的合成样声），
经 `HO-20261207-001` 合规交班后归属认可接班人 `NIGHT-HEIR-02`（`HT-NIGHT-02`），
交付侧 07:30 凭实际文件核验通过；详见 `AUDIO_HANDOVER.md`。

