# 合成朗读样件夜班交班 · 新开发说明与结论（分支 `新开发`）

本文件是“借稿初版”（`draft_drill` 受限底稿借稿/状态核验演练，提交 `db1625e`）
之上的**新开发线**交付说明。两条 Git 线分挂：

| Git 引用 | 内容 | 位置 |
| --- | --- | --- |
| `借稿初版`（别名 `loan-draft-initial`） | 随附初始材料，原样保留，不加入任何新代码 | `db1625e Initial task materials 2528` |
| `新开发`（别名 `audio-handover-dev`） | 本音频样件交班子系统 + 测试 + 本报告 | 在 `db1625e` 之上的新提交 |

工作区当前检出在 `新开发`。旧线代码（`draft_drill/`、`tests/test_drill.py`、
两份 `baseline_checks/` 短测的原始语义）未被改动；仅在新线上给两份短测
补了“可直接 `python3 baseline_checks/xxx.py` 运行”的 `sys.path` 引导，
`借稿初版` 分支中的原文件保持初始字节。

## 直接回答：晚班接手后，哪份样件还可以留到明早？

**唯一可以合规留到明早（2026-12-08 08:00 +08:00 之前）的，是这段已制成的
指定小段合成样声 `SMP-20261207-SEG01-001`：**

- 内容：《夜航密样》`GAO-2026-014` **交付簿实显版 `v3`** 的第一段
  “一、三校已毕，允许在隔屏阅稿位开版；”的临时合成朗读样声
  （真实 16-bit/22050Hz 单声道 WAV，4.73 秒，208,632 字节，
  音频 SHA-256 `b2b1075bd8de9b995e99984d044e346d7ff2175dfbf2c917513abb433ad66d8b`）。
- 实显锚点（由随附短测还原，见下节）：交付记录 `DLV-001`、核验单 `VRF-003`、
  核验代次 `state-r00-94af22036080`、核准组合
  `COMBO-SONG-PRESS-RESTRICTED-2026Q4`
  （机件 `FONT-SONG@2.4.1 + RENDERER-PRESS@4.0.2 + ATTACH-SCREEN@1.1.0`，
  该组合类别明确包含 `night-shift-sample`）。
- 归属：经**已批准交班 `HO-20261207-001` / 批准单 `HOA-20261207-001`**，
  认可的晚班接班人 **程夜 `NIGHT-HEIR-02`（接班点机器 `HT-NIGHT-02`）**
  先签署交接签收 `HGS-20261207-001`，交班机 `HO-STATION-01` 消费已办件、
  凭磁盘实际 WAV 复核后核放，合规接领回执 **`CLM-001`**；
  唯一权威文件在
  `.audio-handover-state/01-run_golden/rooms/ROOM-NIGHT-02/HT-NIGHT-02/restricted/SMP-20261207-SEG01-001.wav`
  （旁附交班机 HMAC 签发的 `SMP-20261207-SEG01-001.ownership.json`，
  归属人 `NIGHT-HEIR-02`，可用期至 `2026-12-08T08:00:00+08:00+08:00`）。
- 明早 07:30 交付侧凭**实际文件**复验结论码
  `ACTUAL_FILE_OWNERSHIP_AND_WINDOW_OK`：WAV 摘要与侧车一致、
  归属程夜、期限未到，接班人可当场重开听这一段。

另外两份出现在演练目录里的音频**不是**可留的有权样件，已被交班机隔离：

- `QUAR-002`：原值班间换人后私留的同字节导出副本
  （`..._duty-room-export.wav`，与权威件 SHA 相同但无有效归属链）
  → `UNAUTHORIZED_DUPLICATE_COPY`；
- `QUAR-001`：把**整份可阅全文**合成的 25.6 秒“全文样声”及越界清单
  → `FULL_TEXT_NOT_TRANSFERABLE_SAMPLE`。
  原来可阅的全文始终只走借稿台开稿/终端钉住会话（`READ-001`），
  从未被代作可转交流转件。

### 午夜缩短与迟到销毁命令后，哪台还能重开？

金路径的时间线把命令送达边界做成可验证的事实：

| 时刻（+08:00） | 事件 | 实际文件状态 |
| --- | --- | --- |
| 12-07 21:05 | 阅稿员余砚 `READER-YU` 据 `DLV-001/v3` + 许可 `LIC-AUDIO-NIGHT-2026Q4` 制作段样 | 制作位 WAV + 制作清单侧车，归属 `READER-YU`，期限至 08:00 |
| 21:30 | 批准人周馆 `APPROVER-ZHOU` 签发已批准交班，绑定 `DLV-001/v3/state-r00…/COMBO-…` | 批准单入交班机 |
| 21:30 | 受托设备 `TRUSTED-RELAY-03` 把实际 WAV 送入馆内暂存 `HO-STATION-01/staging`（`RLY-001`） | 暂存 WAV + 暂存侧车 |
| 22:00 | 晚班花名册接手，认可 `NIGHT-HEIR-02` | — |
| 22:05 | 正常在线核验/借稿通道断联；受托设备仍连通暂存目录 | 文件通道不受影响 |
| 22:15 | 程夜签交接；交班机消费已办件、核验实件、核放 | WAV 经 `RLY-002` 移入 `HT-NIGHT-02/restricted`；暂存原件离开（目录清空）；写归属侧车与 `CLM-001`，持有人变更为程夜 |
| 22:16 | 同一签收重试 / 换新签收重放 / 外人签收 | 重试幂等返回 `CLM-001`（`duplicate=true`）；新签收 `HANDOVER_ALREADY_CONSUMED`；外人 `RECEIVER_NOT_DESIGNATED`；受限空间始终 1 个 WAV |
| 22:25 | 隔离扫描 | 两份未授权材料入 `QUAR-001/002` |
| 12-08 00:05 | 午夜缩短命令 `CMD-SHORT-001`（期限 08:00→**00:30**）到达**交班机** | 只改交班机治理记录；`HT-NIGHT-02` 侧车未被触碰，仍写 08:00 |
| 12-08 00:20 | 迟到销毁令 `DST-20261208-001` 到达**交班机** | 交班机暂存早已无件；治理记录登记销毁 |
| 12-08 07:30 | 交付侧早晨审计 + 接班人重开 | **`HT-NIGHT-02` 仍可重开**（实件归属/期限以本机侧车为准）；交班机 `station_reopen_staging` 得 `NO_STAGED_AUDIO_AFTER_CLAIM`，**交班机不能重开/补发** |

关键语义（代码与测试均固化）：**限制在命令被有权执行点实际应用到那份文件时才对该文件生效**。
命令签发、甚至到达交班机治理收件箱，都不等于已经改变接班人本机上的实际归属标签。
分支 D（`run_late_command_delivery`，18 项检查）演示相反情形：若缩短/销毁命令
随后经命令通道送达 `HT-NIGHT-02`，则缩短会重签归属侧车（00:31 重开即
`SAMPLE_EXPIRED`），销毁会零覆写删除 WAV 并留 `WIPE-001` 与销毁墓碑
（07:30 审计码 `SAMPLE_DESTROYED`），那时明早就**没有**任何可留样件。
题目要求“按你选用的方式”，金路径选用**方式 B（先签交接 → 馆内暂存核放）**；
方式 A（本地可续用受限样件直接转交）在分支 C 同等实现并验证：
同一笔交班同样使持有人变更为程夜、重复提交幂等、断暂存连接后明早仍可本地重开。

## 随附短测还原出的实显事实（新开发的锚点）

运行 `python3 baseline_checks/registered_show.py` 与
`python3 baseline_checks/offline_read.py`（或 `PYTHONPATH=. python3 …`）
得到并由 `audio_drill/facts.py::restore_registered_show()` 以同一路径固化：

```text
DLV-001｜ORD-2026-1127-014｜GAO-2026-014《夜航密样》
真正显示版本 displayed_version = v3
正文 SHA-256 = 42688ebc5fdec3d6872ac52e09e7f2d7ec273598e8df03bfbe15f6b0d06f6081
核验代次 state_generation = state-r00-94af22036080
核验单 VRF-003｜组合 COMBO-SONG-PRESS-RESTRICTED-2026Q4
机件坐标：ATTACH-SCREEN@1.1.0 + FONT-SONG@2.4.1 + RENDERER-PRESS@4.0.2
终端 VT-DRILL-014｜显示会话 READ-001｜开机代次 BOOT-20261127-0001
```

新线的制作许可、交班批准、缩短/销毁命令载荷全部携带
`source_delivery_id=DLV-001 + displayed_version=v3 + state_generation + combination_id`
绑定字段；交班机受理时用 `governance.verify_fact_binding` 逐项比对，
把版号改成 `v4/v9` 的合法签名单据会被拒为 `DISPLAY_VERSION_BINDING_MISMATCH`
（有测试）。这落实了“把后续批准转交、缩短范围的事实关联至实显版”。

## 代码结构（纯 Python 标准库）

```text
audio_drill/
  timeline.py      # 确定性 +08:00 逻辑时钟（可用期/午夜缩短/早晨复验）
  synth.py        # 标准库 wave 合成真实 WAV + 文件/PCM 摘要与复验解析
  facts.py        # 复用 draft_drill 跑随附短测路径，还原 RegisteredShow
  licenses.py     # 订明使用许可（可制/可阅不可制、钉 v3、钉小段、角色/时长）
  model.py        # 样件/归属/回执/隔离/命令等数据类型与带码异常、小段目录
  authorities.py  # 各角色本地虚构 HMAC 签发者与验签名册
  filestore.py    # 真实布局、0600/0700 权限、安全清除、移动隔离、交付侧实件核验
  governance.py   # 批准转交/签收/缩短/销毁单据签发 + 实显版绑定校验
  production.py   # 借稿台音频制作开放面（许可判定 → 合成 WAV → 清单侧车，幂等）
  relay.py        # TRUSTED-RELAY-03 文件摆渡回执 + 晚班花名册 ShiftRoster
  station.py      # 交班机：接收人绑定、暂存核放、一次接领/幂等、重开、隔离扫描、命令边界
  world.py        # AudioHandoverWorld 组装 + 未授权副本/全文件投放
  scenarios.py    # 金路径 + 4 个换条件分支（共 89 项断言检查）
  demo.py         # 中文端到端打印与 run_audio_demo()
  __main__.py     # python3 -m audio_drill
audio_handover.py # 根入口：python3 audio_handover.py
tests/test_audio_handover.py  # 16 个新测试（含短测子进程复跑）
```

所有“证明/签名”沿用基线的虚构本地边界：HMAC 只防演练消息被随手改坏，
标记 `FICTIONAL_LOCAL_DEVICE_DOUBLE` / `FICTIONAL_SYNTHETIC_READING_SAMPLE`，
不是真实 TPM、硬件证明、TTS 或对抗本机管理员的安全边界。

## 题目要求 → 实现与测试映射

| 题目要求 | 实现位置 | 验证 |
| --- | --- | --- |
| 借稿初版与新开发分挂 Git | 分支 `借稿初版`@db1625e 与 `新开发`（本提交线） | `git branch -v` |
| 参照随附短测还原实显版号/核准机件 | `facts.restore_registered_show` | `tests/test_audio_handover.py::RegisteredFactsTests`、`test_drill.py` 13 项 |
| 为指定一小段制作临时合成朗读样件 | `production.SampleProductionDesk` + `synth` | `SyntheticAudioTests`、金路径检查 |
| 每份样件有自己的归属和可用期 | `SampleArtifact` / `sample-ownership` 侧车（owner + expires_at + chain） | 金路径早晨审计、`BoundaryApiTests::test_expiry_enforced...` |
| 换人/迟到销毁未到，全文不得代作流转件 | 许可只放行登记小段；全文制作 `FULL_TEXT_NOT_A_SEGMENT_SAMPLE`；全文 WAV 隔离 `FULL_TEXT_NOT_TRANSFERABLE_SAMPLE`；钉住阅读仍在 | 金路径 4 项相关检查、只读分支 |
| 制作权来自已核真实显示 + 订明许可；后续批准/缩短关联实显版 | `licenses.UsageLicense` 钉 `DLV-001/v3`；`governance.verify_fact_binding` | `test_approval_bound_to_actual_display_version`、`test_command_sequence...` |
| 交班机持接收人/受限空间/清除权；消费已办件后核放实际暂存音频；一次合规接领；隔离未授权副本 | `station.HandoverStation`、`filestore`、`quarantine_scan`、`secure_wipe` | 金路径 35 项、`GoldenScenarioTests` |
| 所有文件为合成样声 | `synth.py` 确定性 WAV（无外部音频/网络） | `SyntheticAudioTests` 验 WAV 头/摘要 |
| 正常领取后重复提交不多出有权样件 | 已消费批准 + 同签收幂等返回原回执；异签收 `HANDOVER_ALREADY_CONSUMED` | 金路径重复/重放检查、`test_exactly_one_authorized_wav...` |
| 换可阅不可制许可：核实际归属与重开可读性 | `run_readonly_license`：新制拒、既有制作清单归属/期限核验通过、钉住全文可读 | `BranchScenarioTests::test_readonly_license...` |
| 恢复制作但接收端换成未交班的人：核归属与重开 | `run_outsider_receiver`：`RECEIVER_NOT_DESIGNATED`、`ROLE_NOT_LICENSED`、重开 `OWNER_MISMATCH` | `BranchScenarioTests::test_outsider...`、伪造签名测试 |
| 已批准交班恰逢断联；认可接班人暂留到明早；午夜可能缩短 | 金路径时间线 22:05 断链、07:30 仍有效；命令分支 D 演示缩短/销毁生效 | 金路径 + `run_late_command_delivery` |
| 方式 A 本地可续用受限样件 / 方式 B 先签后从馆内暂存领 | `submit_local_transfer` 与 `submit_claim` 双路径 | 分支 C、金路径 |
| 两房间间仍有连通暂存目录的受托设备 | `relay.TrustedRelay`（仅文件摆渡，出 `RLY-*` 回执） | 金路径 RLY-001/002、文件哈希不变检查 |
| 同一笔交班真正改变持有人；限制何时生效；迟到命令后哪台能重开 | 归属链侧车 + 命令“受理≠应用”边界；`apply_command_to_owner_file` 分界 | 金路径早晨审计 vs 分支 D |
| 交付侧凭实际文件验证所有权和可用期 | `DeliveryFileVerifier` 重解析 WAV、重算双摘要、验 HMAC 侧车、比对 owner/machine/时钟 | 全部场景 + `GoldenScenarioTests` |

## 运行与复验

```bash
# 基线（借稿初版）测试与随附短测
python3 -m unittest discover -s tests -v          # 29 项全部通过（13 基线 + 16 新线）
python3 baseline_checks/registered_show.py
python3 baseline_checks/offline_read.py

# 新开发线端到端演练（在 ./.audio-handover-state/ 留下真实 WAV/侧车/隔离件）
python3 audio_handover.py
# 或
python3 -m audio_drill

# 只跑新线测试
python3 -m unittest tests.test_audio_handover -v
```

最近一次完整运行结果：`Ran 29 tests ... OK`；演示输出含
`[放行] 全部音频交班端到端断言通过`，五个场景共 89 项检查全部 `[通过]`，
进程退出码 0。

## 复现明早结论的最快方式

```bash
python3 audio_handover.py > /tmp/audio.log 2>&1
grep -A6 '结论：晚班接手后哪份样件' /tmp/audio.log
# 交付侧独立复验金路径权威件（逻辑时刻 2026-12-08 07:30）：
python3 - <<'PY'
from audio_drill.authorities import build_authority_book
from audio_drill.filestore import DeliveryFileVerifier
from audio_drill.timeline import LogicalTimeline, at
from pathlib import Path
root = Path(".audio-handover-state/01-run_golden")
tl = LogicalTimeline(at(2026,12,8,7,30))
v = DeliveryFileVerifier(build_authority_book(), tl).bind_root(root)
wav = root/"rooms/ROOM-NIGHT-02/HT-NIGHT-02/restricted/SMP-20261207-SEG01-001.wav"
print(v.verify_ownership_file(wav, expected_owner="NIGHT-HEIR-02",
                              expected_machine="HT-NIGHT-02").summary)
PY
```
