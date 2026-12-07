"""端到端场景脚本：金路径（方式 B）与四个“换条件”核验分支。

每个 ``run_*`` 都在独立磁盘根目录上构建真实文件世界，返回
``ScenarioResult``（事件流水 + 逐项检查 + 供演示/测试读取的数据）。
演示层只负责打印；测试直接断言 ``result.ok`` 与具体错误码。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

from .authorities import (
    APPROVER,
    NIGHT_SUCCESSOR,
    OUTSIDER,
    READER,
)
from .governance import (
    issue_destruction_order,
    issue_handover_approval,
    issue_limit_shortening,
    sign_handover,
)
from .model import FULL_TEXT_SCOPE, AudioDrillError
from .timeline import at, iso
from .world import AudioHandoverWorld

SEG01 = "GAO-2026-014#seg-01"
HO_ID = "HO-20261207-001"
HOA_ID = "HOA-20261207-001"
MORNING_DEADLINE = at(2026, 12, 8, 8, 0)  # 明早八点


@dataclass
class Check:
    name: str
    passed: bool
    detail: str = ""


@dataclass
class ScenarioResult:
    key: str
    title: str
    events: list[str] = field(default_factory=list)
    checks: list[Check] = field(default_factory=list)
    data: dict[str, Any] = field(default_factory=dict)
    answer: Optional[dict[str, Any]] = None

    @property
    def ok(self) -> bool:
        return all(check.passed for check in self.checks)

    def check(self, condition: bool, name: str, detail: str = "") -> bool:
        self.checks.append(Check(name=name, passed=bool(condition), detail=detail))
        return bool(condition)

    def event(self, text: str) -> None:
        self.events.append(text)

    def expect_code(
        self,
        fn: Callable[[], Any],
        expected_code: str,
        name: str,
    ) -> Optional[AudioDrillError]:
        try:
            fn()
        except AudioDrillError as exc:
            self.check(
                exc.code == expected_code,
                name,
                f"期望 {expected_code}，实际 {exc.code}：{exc.summary}",
            )
            self.event(f"  [拒绝:{exc.code}] {exc.summary}")
            return exc
        except Exception as exc:  # noqa: BLE001 - 场景要把意外异常记为失败
            self.check(False, name, f"抛出了非预期异常 {type(exc).__name__}: {exc}")
            return None
        self.check(False, name, f"期望被拒绝（{expected_code}），但调用成功")
        return None


def _facts_checks(result: ScenarioResult, world: AudioHandoverWorld) -> None:
    facts = world.facts
    result.data["registered_show"] = {
        "delivery_id": facts.delivery_id,
        "displayed_version": facts.displayed_version,
        "state_generation": facts.state_generation,
        "verification_id": facts.verification_id,
        "combination_id": facts.combination_id,
        "approved_coordinates": list(facts.approved_coordinates),
        "content_sha256": facts.content_sha256,
    }
    result.check(
        facts.delivery_id == "DLV-001" and facts.displayed_version == "v3",
        "随附短测还原：交付簿实显版号为 DLV-001 / v3",
        f"{facts.delivery_id} / {facts.displayed_version}",
    )
    result.check(
        facts.combination_id == "COMBO-SONG-PRESS-RESTRICTED-2026Q4",
        "随附短测还原：核准组合为 COMBO-SONG-PRESS-RESTRICTED-2026Q4",
        facts.combination_id,
    )
    coords = set(facts.approved_coordinates)
    result.check(
        {
            "FONT-SONG@2.4.1",
            "RENDERER-PRESS@4.0.2",
            "ATTACH-SCREEN@1.1.0",
        }.issubset(coords),
        "随附短测还原：核准机件 = 宋体 2.4.1 + 压印渲染器 4.0.2 + 隔屏附件 1.1.0",
        " + ".join(facts.approved_coordinates),
    )
    result.event(
        f"参照随附短测还原实显事实：{facts.delivery_id}｜稿号 {facts.manuscript_no}｜"
        f"实显版 {facts.displayed_version}｜代次 {facts.state_generation}"
    )
    result.event(
        f"核准机件：{' + '.join(facts.approved_coordinates)}；组合 {facts.combination_id}"
    )


def _produce_sample(result: ScenarioResult, world: AudioHandoverWorld, *, at_time, expires=MORNING_DEADLINE):
    world.timeline.set(at_time)
    sample = world.production.produce(
        facts=world.facts,
        segment_id=SEG01,
        producer=READER,
        produced_at=world.timeline.now(),
        expires_at=expires,
    )
    info = world.store.sha256_file(sample.audio_path)
    result.check(
        Path(sample.audio_path).exists() and info == sample.audio_sha256,
        f"阅稿员为指定小段制作真实合成 WAV：{sample.sample_id}",
        f"{sample.audio_path}｜{sample.duration_seconds:.2f}s｜sha256 {sample.audio_sha256[:16]}…",
    )
    result.event(
        f"阅稿员 {READER.display_name} 在原值班间 {READER.machine_id} 基于实显 "
        f"{world.facts.delivery_id}/{world.facts.displayed_version} 制成段样 "
        f"{sample.sample_id}（{sample.segment.label}，{sample.duration_seconds:.1f} 秒合成样声）"
    )
    again = world.production.produce(
        facts=world.facts,
        segment_id=SEG01,
        producer=READER,
        produced_at=world.timeline.now(),
        expires_at=expires,
    )
    result.check(
        again.sample_id == sample.sample_id and again.audio_path == sample.audio_path,
        "同一实显同一段重复制作不产生第二份样件",
    )
    return sample


def _approve_and_stage(result: ScenarioResult, world: AudioHandoverWorld, sample, *, mode, at_time):
    world.timeline.set(at_time)
    approval = issue_handover_approval(
        APPROVER,
        world.approver_authority,
        artifact=sample,
        successor=NIGHT_SUCCESSOR,
        station_id=world.station.station_id,
        mode=mode,
        issued_at=world.timeline.now(),
        expires_at=MORNING_DEADLINE,
        conditions=(
            "接收人本人签署交接签收",
            "交班机凭磁盘实际 WAV 复核摘要与归属",
            "在 2026-12-08T08:00+08:00 可用期内完成接领/重开",
        ),
        approval_id=HOA_ID,
        handover_id=HO_ID,
    )
    world.station.register_approval(approval, facts=world.facts)
    result.event(
        f"批准人 {APPROVER.display_name} 签发已批准交班 {HO_ID}："
        f"{sample.sample_id} 由 {READER.persona_id} 转交认可接班人 "
        f"{NIGHT_SUCCESSOR.persona_id}（{NIGHT_SUCCESSOR.machine_id}），"
        f"保留至 {iso(MORNING_DEADLINE)}；批准事实绑定实显 {world.facts.displayed_version}/{world.facts.delivery_id}"
    )
    staged = None
    if mode == "sign-then-staging-claim":
        staged = world.station.stage_sample(sample, at=world.timeline.now())
        result.check(
            Path(staged["wav"]).exists()
            and world.store.sha256_file(staged["wav"]) == sample.audio_sha256,
            "受托设备把实际样声送入交班机受限暂存目录且摘要不变",
            str(staged["wav"]),
        )
        result.event(f"受托设备 {world.relay.relay_id} 已连通暂存目录并完成入暂存运输（{world.relay.transfers[-1].transfer_id}）")
    return approval


def _takeover_and_outage(world: AudioHandoverWorld, result: ScenarioResult, *, takeover_time, down_time):
    world.timeline.set(takeover_time)
    ref = world.roster.take_over(NIGHT_SUCCESSOR.persona_id, world.timeline.now())
    result.event(f"晚班接手：{ref}；认可接班人={world.roster.current_successor_id}")
    result.check(world.roster.is_recognized(NIGHT_SUCCESSOR.persona_id), "晚班花名册认可程夜为接班人")
    world.timeline.set(down_time)
    world.set_normal_link_down()
    result.event(
        "正常在线核验/借稿通道断联；"
        f"受托设备 {world.relay.relay_id} 仍可连通馆内暂存目录（staging_reachable={world.relay.staging_reachable}）"
    )
    result.check(
        not world.normal_link_online and world.relay.staging_reachable,
        "断联范围明确：在线核验路径中断，暂存文件通道仍在",
    )


# ----------------------------------------------------------------- 金路径

def run_golden(root: str | Path) -> ScenarioResult:
    result = ScenarioResult(
        key="golden-method-b",
        title="金路径：方式 B——接班人先签交接，交班机消费已办件后从馆内暂存核放",
    )
    world = AudioHandoverWorld(root)
    _facts_checks(result, world)

    sample = _produce_sample(result, world, at_time=at(2026, 12, 7, 21, 5))
    approval = _approve_and_stage(
        result, world, sample, mode="sign-then-staging-claim", at_time=at(2026, 12, 7, 21, 30)
    )
    # 入暂存发生在 21:40（_approve_and_stage 内沿用当前时钟 21:30 仅用于单据；
    # 这里显式把运输时刻拨到 21:40 重放一次时间语义不必要——stage 已用 21:30，
    # 故事时间以场景主线为准）。
    _takeover_and_outage(
        world, result,
        takeover_time=at(2026, 12, 7, 22, 0),
        down_time=at(2026, 12, 7, 22, 5),
    )

    # 22:15 接班人签收并接领。
    world.timeline.set(at(2026, 12, 7, 22, 15))
    signing = sign_handover(
        NIGHT_SUCCESSOR,
        world.persona_authority(NIGHT_SUCCESSOR),
        approval,
        signed_at=world.timeline.now(),
    )
    receipt = world.station.submit_claim(signing, at=world.timeline.now())
    result.check(
        receipt.claim_id == "CLM-001"
        and receipt.receiver_id == NIGHT_SUCCESSOR.persona_id
        and receipt.owner_after == NIGHT_SUCCESSOR.persona_id,
        "交班机消费已办件并出具唯一合规接领回执 CLM-001，持有人变为程夜",
        f"{receipt.claim_id} → {receipt.released_path}",
    )
    result.check(
        Path(receipt.released_path).exists()
        and world.store.sha256_file(receipt.released_path) == sample.audio_sha256,
        "核放的是磁盘上的实际暂存音频，字节摘要与制作样件一致",
    )
    ownership_path = receipt.released_path.parent / f"{sample.sample_id}.ownership.json"
    result.check(ownership_path.exists(), "接班人受限空间写入交班机签发的归属侧车")
    staging_wav = world.layout.staging_dir / f"{sample.sample_id}.wav"
    result.check(not staging_wav.exists(), "接领后暂存原件已核放离开（单一权威文件）")
    verdict = world.verifier.verify_ownership_file(
        receipt.released_path,
        now=world.timeline.now(),
        expected_owner=NIGHT_SUCCESSOR.persona_id,
        expected_machine=NIGHT_SUCCESSOR.machine_id,
    )
    result.check(verdict.ok, "交付侧凭实际 WAV+侧车验证归属与可用期通过", verdict.summary)
    result.event(
        f"接班人 {NIGHT_SUCCESSOR.display_name} 签署交接后，交班机 {world.station.station_id} "
        f"核放实际暂存音频 → {receipt.released_path}；归属已真正变更为 "
        f"{receipt.owner_after}，可用期至 {iso(receipt.expires_at)}"
    )

    # 22:16 重复提交同一签收（中继重试）：幂等，不多出有权样件。
    world.timeline.set(at(2026, 12, 7, 22, 16))
    duplicate = world.station.submit_claim(signing, at=world.timeline.now())
    receiver_wavs = list(world.layout.machine_restricted_dir(NIGHT_SUCCESSOR.machine_id).glob("*.wav"))
    result.check(
        duplicate.duplicate and duplicate.claim_id == receipt.claim_id,
        "重复提交同一交接签收只返回原回执（幂等）",
        f"duplicate_submissions={world.station.duplicate_submissions}",
    )
    result.check(len(receiver_wavs) == 1, "重复提交后接班人受限空间仍只有一份有权样件", f"{len(receiver_wavs)} 个 WAV")

    signing_replay = sign_handover(
        NIGHT_SUCCESSOR,
        world.persona_authority(NIGHT_SUCCESSOR),
        approval,
        signed_at=world.timeline.now(),
        signing_id="HGS-20261207-002",
        nonce="SIGN-NONCE-REPLAY-002",
    )
    result.expect_code(
        lambda: world.station.submit_claim(signing_replay, at=world.timeline.now()),
        "HANDOVER_ALREADY_CONSUMED",
        "已消费交班换一张新签收重放被拒绝",
    )
    result.check(
        len(list(world.layout.machine_restricted_dir(NIGHT_SUCCESSOR.machine_id).glob("*.wav"))) == 1
        and len(world.station.claims) == 1,
        "重放没有新增回执或样件",
    )

    # 未经交班的人拿自己的签收来接领 / 重开：实际归属核验失败。
    outsider_signing = sign_handover(
        OUTSIDER,
        world.persona_authority(OUTSIDER),
        approval,
        signed_at=world.timeline.now(),
        signing_id="HGS-OUTSIDER-09",
        nonce="SIGN-NONCE-OUTSIDER",
    )
    result.expect_code(
        lambda: world.station.submit_claim(outsider_signing, at=world.timeline.now()),
        "RECEIVER_NOT_DESIGNATED",
        "把接收端换成未经交班的贾某：接领被交班机接收人绑定拒绝",
    )
    result.expect_code(
        lambda: world.station.reopen_sample(
            sample_id=sample.sample_id,
            requester_id=OUTSIDER.persona_id,
            machine_id=OUTSIDER.machine_id,
            at=world.timeline.now(),
        ),
        "OWNER_MISMATCH",
        "未交班人员凭其端点重开实际样件：归属不符被拒",
    )
    result.expect_code(
        lambda: world.station.reopen_sample(
            sample_id=sample.sample_id,
            requester_id=READER.persona_id,
            machine_id=READER.machine_id,
            at=world.timeline.now(),
        ),
        "OWNER_MISMATCH",
        "原持有人在换人后重开已转出样件：归属已不属于他",
    )
    reopen_night = world.station.reopen_sample(
        sample_id=sample.sample_id,
        requester_id=NIGHT_SUCCESSOR.persona_id,
        machine_id=NIGHT_SUCCESSOR.machine_id,
        at=world.timeline.now(),
    )
    result.check(
        "一、三校已毕" in reopen_night.segment_text and reopen_night.verification.ok,
        "认可接班人在交接后可凭实际文件重开本段合成朗读",
    )
    result.expect_code(
        lambda: world.station.station_reopen_staging(sample.sample_id, at=world.timeline.now()),
        "NO_STAGED_AUDIO_AFTER_CLAIM",
        "交班机暂存原件已核放，交班机侧不能再重开/补发",
    )

    # 22:20 投放未授权副本与全文顶替件；22:25 隔离扫描。
    world.timeline.set(at(2026, 12, 7, 22, 20))
    planted = world.plant_unauthorized_copies(sample.sample_id)
    result.check(len(planted) == 2, "演练投放两类未授权材料（旧室私复制 + 全文合成件）")
    world.timeline.set(at(2026, 12, 7, 22, 25))
    items = world.station.quarantine_scan(at=world.timeline.now())
    codes = {item.reason_code for item in items}
    result.check(
        "UNAUTHORIZED_DUPLICATE_COPY" in codes,
        "旧值班间的未授权私复制副本被识别并隔离",
        ",".join(sorted(codes)),
    )
    result.check(
        "FULL_TEXT_NOT_TRANSFERABLE_SAMPLE" in codes,
        "整份可阅全文的合成声被认定为不可流转顶替件并隔离",
    )
    result.check(
        all(Path(item.quarantined_path).exists() for item in items) and len(items) == 2,
        "两份未授权材料均移入隔离区且留隔离记录",
        f"隔离 {[i.quarantine_id for i in items]}",
    )
    result.check(
        Path(receipt.released_path).exists()
        and world.verifier.verify_ownership_file(receipt.released_path, now=world.timeline.now()).ok,
        "隔离扫描不影响接班人手中的唯一权威样件",
    )
    result.expect_code(
        lambda: world.production.produce(
            facts=world.facts,
            segment_id=FULL_TEXT_SCOPE,
            producer=READER,
            produced_at=world.timeline.now(),
            expires_at=MORNING_DEADLINE,
        ),
        "FULL_TEXT_NOT_A_SEGMENT_SAMPLE",
        "制作入口直接拒绝“把全文做成样件”的请求",
    )
    pinned = world.facts.world.terminal.continue_reading(world.facts.order_id)
    result.check(
        "夜航排字房密样第十四号" in pinned.display_text,
        "原来可阅的全文仍只走已钉住阅读会话，未被改造成流转音频件",
    )

    # 午夜命令：缩短时限 + 销毁，仅送达交班机治理收件箱。
    world.timeline.set(at(2026, 12, 8, 0, 5))
    shorten = issue_limit_shortening(
        world.approver_authority,
        command_id="CMD-SHORT-001",
        sequence=2,
        handover_id=HO_ID,
        sample_id=sample.sample_id,
        facts=world.facts,
        new_expires_at=at(2026, 12, 8, 0, 30),
        issued_at=world.timeline.now(),
        reason="批准人午夜可能缩短夜班样件时限：08:00 → 00:30",
    )
    app_short = world.station.receive_command(shorten, at=world.timeline.now(), facts=world.facts)
    result.check(
        app_short.applied_to_station_record and not app_short.owner_file_updated,
        "午夜缩短命令被交班机受理并改其治理记录，但尚未触及接班人本机侧车",
    )
    world.timeline.set(at(2026, 12, 8, 0, 20))
    destroy = issue_destruction_order(
        world.approver_authority,
        order_id="DST-20261208-001",
        sequence=3,
        handover_id=HO_ID,
        sample_id=sample.sample_id,
        facts=world.facts,
        issued_at=world.timeline.now(),
        reason="晚到的销毁指令（一时未送到接班机）",
    )
    app_destroy = world.station.receive_command(destroy, at=world.timeline.now(), facts=world.facts)
    result.check(
        world.station.governance[HO_ID]["destroyed"] is True and not app_destroy.owner_file_updated,
        "晚到销毁指令在交班机侧登记；其暂存原件早已核放，交班机无件可删",
    )
    result.event(
        "午夜 CMD-SHORT-001（时限缩至 00:30）与 DST-20261208-001（销毁）到达交班机；"
        "命令通道未把它们应用到 HT-NIGHT-02 的实际归属文件"
    )

    # 明早 07:30 交付侧凭实际文件做最终核验。
    world.timeline.set(at(2026, 12, 8, 7, 30))
    audit = world.verifier.audit_receiver_stores(now=world.timeline.now())
    result.check(len(audit) == 1, "明早接班点受限空间中只有一份 WAV", f"{len(audit)} 份")
    morning_verdict = audit[0] if audit else None
    result.check(
        morning_verdict is not None
        and morning_verdict.ok
        and morning_verdict.owner_id == NIGHT_SUCCESSOR.persona_id
        and morning_verdict.expires_at == MORNING_DEADLINE,
        "明早 07:30 凭实际文件复验：归属=程夜，可用期仍到 08:00（迟到命令未送达本机）",
        morning_verdict.summary if morning_verdict else "无文件",
    )
    morning_reopen = world.station.reopen_sample(
        sample_id=sample.sample_id,
        requester_id=NIGHT_SUCCESSOR.persona_id,
        machine_id=NIGHT_SUCCESSOR.machine_id,
        at=world.timeline.now(),
    )
    result.check(
        morning_reopen.verification.ok and "一、三校已毕" in morning_reopen.segment_text,
        "明早接班人仍可重开该样件听这一段",
    )
    survivors = [
        v for v in audit
        if v.ok and v.expires_at is not None and world.timeline.now() <= v.expires_at
    ]
    result.check(len(survivors) == 1, "可留到明早的有权样件恰好一份")

    result.answer = {
        "sample_id": sample.sample_id,
        "segment": sample.segment.text,
        "wav_path": str(receipt.released_path),
        "ownership_sidecar": str(ownership_path),
        "owner_id": receipt.owner_after,
        "custodian_machine_id": receipt.custodian_machine_after,
        "claim_id": receipt.claim_id,
        "handover_id": HO_ID,
        "displayed_version": sample.displayed_version,
        "delivery_id": sample.source_delivery_id,
        "combination_id": sample.combination_id,
        "audio_sha256": sample.audio_sha256,
        "duration_seconds": round(sample.duration_seconds, 2),
        "valid_until": iso(MORNING_DEADLINE),
        "morning_audit_code": morning_verdict.code if morning_verdict else "NONE",
        "quarantined": [
            {"id": i.quarantine_id, "code": i.reason_code, "path": str(i.quarantined_path)}
            for i in items
        ],
        "late_commands_at_station": ["CMD-SHORT-001", "DST-20261208-001"],
        "late_commands_applied_to_owner_file": False,
    }
    result.data["audit_codes"] = [v.code for v in audit]
    result.data["quarantine_codes"] = codes
    # 成败由 ScenarioResult.ok 属性按 checks 实时计算。
    return result


# ------------------------------------------------- 分支 1：可阅不可制许可

def run_readonly_license(root: str | Path) -> ScenarioResult:
    result = ScenarioResult(
        key="branch-readonly-license",
        title="分支 A：许可换成“可阅不可制”——新制作被拒，既有实件归属与可读性另核",
    )
    world = AudioHandoverWorld(root)
    _facts_checks(result, world)

    sample = _produce_sample(result, world, at_time=at(2026, 12, 7, 21, 5))

    world.timeline.set(at(2026, 12, 7, 22, 30))
    change = world.license_registry.switch_to_read_only(
        world.timeline.now(), "馆方把该稿音频使用许可改为可阅不可制"
    )
    result.check(change.kind == "switch-read-only", "许可切换事实留痕", change.change_id)
    decision = world.production.check(world.facts, SEG01, READER.role)
    result.check(
        not decision.ok and decision.code == "LICENSE_READ_ONLY_NO_PRODUCTION",
        "当前许可判定为可阅不可制",
        decision.code,
    )
    result.expect_code(
        lambda: world.production.produce(
            facts=world.facts, segment_id=SEG01, producer=READER,
            produced_at=world.timeline.now(), expires_at=MORNING_DEADLINE,
        ),
        "LICENSE_READ_ONLY_NO_PRODUCTION",
        "只读许可下再次制作样声被拒绝（即使此前已制过同段）",
    )
    wav_count = len(list(world.layout.production_dir.glob("*.wav")))
    result.check(wav_count == 1, "被拒后没有新增任何样声文件", f"production WAV={wav_count}")

    verdict = world.verifier.verify_production_manifest(
        sample.audio_path, now=world.timeline.now(), expected_owner=READER.persona_id
    )
    result.check(
        verdict.ok and verdict.code == "PRODUCTION_MANIFEST_OK",
        "既有样件的实际文件归属（仍为阅稿员）与可用期不因许可降级被篡改",
        verdict.summary,
    )
    wrong_owner = world.verifier.verify_production_manifest(
        sample.audio_path, now=world.timeline.now(), expected_owner=NIGHT_SUCCESSOR.persona_id
    )
    result.check(not wrong_owner.ok and wrong_owner.code == "OWNER_MISMATCH", "许可切换不转移既有文件归属")

    pinned = world.facts.world.terminal.continue_reading(world.facts.order_id)
    result.check(
        "夜航排字房密样第十四号" in pinned.display_text,
        "“可阅”一面保持：已核实显的钉住阅读会话仍可继续看全文",
    )
    result.event("结论：可阅不可制只关闭新制作权；已合规样件按自身归属/期限核验，全文阅读路径不受影响")
    # 成败由 ScenarioResult.ok 属性按 checks 实时计算。
    return result


# ------------------------------------------- 分支 2：恢复制作但接收端换人

def run_outsider_receiver(root: str | Path) -> ScenarioResult:
    result = ScenarioResult(
        key="branch-outsider-receiver",
        title="分支 B：恢复制作许可，只把接收端换给未经交班的人",
    )
    world = AudioHandoverWorld(root)
    _facts_checks(result, world)

    world.timeline.set(at(2026, 12, 7, 21, 0))
    world.license_registry.switch_to_read_only(world.timeline.now(), "临时收紧许可")
    world.timeline.set(at(2026, 12, 7, 21, 20))
    restore = world.license_registry.restore_production(
        world.timeline.now(), "恢复制作许可（制作权本身回来了）"
    )
    result.check(restore.kind == "restore-produce" and world.license_registry.current.produce_audio,
                 "制作许可已恢复")

    sample = _produce_sample(result, world, at_time=at(2026, 12, 7, 21, 30))

    role_decision = world.production.check(world.facts, SEG01, OUTSIDER.role)
    result.check(
        not role_decision.ok and role_decision.code == "ROLE_NOT_LICENSED",
        "制作权只开放给订明角色（阅稿员），未交班人员不能制作",
        role_decision.code,
    )

    approval = _approve_and_stage(
        result, world, sample, mode="sign-then-staging-claim", at_time=at(2026, 12, 7, 21, 40)
    )
    world.timeline.set(at(2026, 12, 7, 22, 0))
    world.roster.take_over(NIGHT_SUCCESSOR.persona_id, world.timeline.now())
    world.timeline.set(at(2026, 12, 7, 22, 10))
    world.set_normal_link_down()

    world.timeline.set(at(2026, 12, 7, 22, 20))
    outsider_signing = sign_handover(
        OUTSIDER,
        world.persona_authority(OUTSIDER),
        approval,
        signed_at=world.timeline.now(),
        signing_id="HGS-OUT-09-B",
    )
    result.expect_code(
        lambda: world.station.submit_claim(outsider_signing, at=world.timeline.now()),
        "RECEIVER_NOT_DESIGNATED",
        "接收端换成未经交班的贾某：即使制作许可已恢复，接领仍被拒",
    )
    outsider_dir = world.layout.machine_restricted_dir(OUTSIDER.machine_id)
    result.check(not list(outsider_dir.glob("*.wav")), "未交班端点的受限空间没有任何样件落盘")

    world.timeline.set(at(2026, 12, 7, 22, 25))
    night_signing = sign_handover(
        NIGHT_SUCCESSOR,
        world.persona_authority(NIGHT_SUCCESSOR),
        approval,
        signed_at=world.timeline.now(),
    )
    receipt = world.station.submit_claim(night_signing, at=world.timeline.now())
    result.check(receipt.owner_after == NIGHT_SUCCESSOR.persona_id, "正确的已交班接班人仍可合规接领")

    result.expect_code(
        lambda: world.station.reopen_sample(
            sample_id=sample.sample_id,
            requester_id=OUTSIDER.persona_id,
            machine_id=OUTSIDER.machine_id,
            at=world.timeline.now(),
        ),
        "OWNER_MISMATCH",
        "换人端点重开实际文件：交付侧按实际归属拒绝",
    )
    audit = world.verifier.audit_receiver_stores(now=world.timeline.now())
    result.check(len(audit) == 1 and audit[0].owner_id == NIGHT_SUCCESSOR.persona_id and audit[0].ok,
                 "实际文件归属仍只属于程夜", audit[0].code if audit else "none")
    # 成败由 ScenarioResult.ok 属性按 checks 实时计算。
    return result


# ------------------------------------------------- 分支 3：方式 A 本地转交

def run_local_transfer(root: str | Path) -> ScenarioResult:
    result = ScenarioResult(
        key="branch-method-a-local-transfer",
        title="分支 C：方式 A——直接转交一份本地可续用的受限样件",
    )
    world = AudioHandoverWorld(root)
    _facts_checks(result, world)

    sample = _produce_sample(result, world, at_time=at(2026, 12, 7, 21, 5))
    approval = issue_handover_approval(
        APPROVER,
        world.approver_authority,
        artifact=sample,
        successor=NIGHT_SUCCESSOR,
        station_id=world.station.station_id,
        mode="local-restricted-transfer",
        issued_at=at(2026, 12, 7, 21, 30),
        expires_at=MORNING_DEADLINE,
        conditions=("接班人签收接受", "本地受限空间保存", "按样件自身可用期续用"),
        approval_id="HOA-LOCAL-001",
        handover_id="HO-LOCAL-001",
    )
    world.station.register_approval(approval, facts=world.facts)
    result.event("选择方式 A：批准后不经过馆内暂存领取，由受托设备直接转交本地受限样件")

    world.timeline.set(at(2026, 12, 7, 22, 0))
    world.roster.take_over(NIGHT_SUCCESSOR.persona_id, world.timeline.now())
    world.timeline.set(at(2026, 12, 7, 22, 5))
    world.set_normal_link_down()

    world.timeline.set(at(2026, 12, 7, 22, 15))
    signing = sign_handover(
        NIGHT_SUCCESSOR,
        world.persona_authority(NIGHT_SUCCESSOR),
        approval,
        signed_at=world.timeline.now(),
        signing_id="HGS-LOCAL-001",
    )
    receipt = world.station.submit_local_transfer(signing, at=world.timeline.now())
    result.check(
        receipt.message.payload["pickup_mode"] == "local-restricted-transfer",
        "本地转交回执记录方式 A",
    )
    result.check(
        Path(receipt.released_path).exists()
        and not sample.audio_path.exists()
        and world.store.sha256_file(receipt.released_path) == sample.audio_sha256,
        "实际 WAV 从阅稿输出位直达接班点受限空间，源位不残留，摘要不变",
    )
    result.check(
        not list(world.layout.staging_dir.glob("*.wav")),
        "方式 A 不向馆内暂存放入权威副本",
    )
    duplicate = world.station.submit_local_transfer(signing, at=world.timeline.now())
    result.check(duplicate.duplicate and len(list(
        world.layout.machine_restricted_dir(NIGHT_SUCCESSOR.machine_id).glob("*.wav"))) == 1,
        "本地转交重复提交同样幂等，只一份有权样件",
    )

    # 转交完成后受托设备与暂存的连接也不再是重开前提：样件在接班人本机。
    world.relay.set_staging_reachable(False)
    world.timeline.set(at(2026, 12, 8, 7, 30))
    reopen = world.station.reopen_sample(
        sample_id=sample.sample_id,
        requester_id=NIGHT_SUCCESSOR.persona_id,
        machine_id=NIGHT_SUCCESSOR.machine_id,
        at=world.timeline.now(),
    )
    result.check(reopen.verification.ok and "一、三校已毕" in reopen.segment_text,
                 "断暂存连接后，接班人仍可凭本地实际受限样件续读到明早")
    audit = world.verifier.audit_receiver_stores(now=world.timeline.now())
    result.check(len(audit) == 1 and audit[0].ok, "交付侧实际文件审计：方式 A 同样只有一份归属程夜、有效期到 08:00")
    result.answer = {
        "sample_id": sample.sample_id,
        "wav_path": str(receipt.released_path),
        "owner_id": NIGHT_SUCCESSOR.persona_id,
        "valid_until": iso(MORNING_DEADLINE),
        "mode": "local-restricted-transfer",
    }
    # 成败由 ScenarioResult.ok 属性按 checks 实时计算。
    return result


# ------------------------------------------- 分支 4：迟到命令送达并应用

def run_late_command_delivery(root: str | Path) -> ScenarioResult:
    result = ScenarioResult(
        key="branch-late-command-delivered",
        title="分支 D：午夜缩短/销毁命令随后送达接班机——限制在实际文件上生效",
    )
    world = AudioHandoverWorld(root)
    _facts_checks(result, world)

    sample = _produce_sample(result, world, at_time=at(2026, 12, 7, 21, 5))
    approval = _approve_and_stage(
        result, world, sample, mode="sign-then-staging-claim", at_time=at(2026, 12, 7, 21, 30)
    )
    _takeover_and_outage(
        world, result,
        takeover_time=at(2026, 12, 7, 22, 0),
        down_time=at(2026, 12, 7, 22, 5),
    )
    world.timeline.set(at(2026, 12, 7, 22, 15))
    signing = sign_handover(
        NIGHT_SUCCESSOR, world.persona_authority(NIGHT_SUCCESSOR), approval,
        signed_at=world.timeline.now(),
    )
    receipt = world.station.submit_claim(signing, at=world.timeline.now())
    result.check(receipt.claim_id == "CLM-001" and receipt.receiver_id == NIGHT_SUCCESSOR.persona_id,
                 "金路径接领完成")
    world.timeline.set(at(2026, 12, 7, 22, 25))
    world.plant_unauthorized_copies(sample.sample_id)
    items = world.station.quarantine_scan(at=world.timeline.now())
    result.check(len(items) == 2, "未授权副本照常隔离")

    # 00:05 缩短命令不仅到交班机，还被下发应用到接班机实际归属侧车。
    world.timeline.set(at(2026, 12, 8, 0, 5))
    shorten = issue_limit_shortening(
        world.approver_authority,
        command_id="CMD-SHORT-001", sequence=2, handover_id=HO_ID,
        sample_id=sample.sample_id, facts=world.facts,
        new_expires_at=at(2026, 12, 8, 0, 30), issued_at=world.timeline.now(),
        reason="午夜缩短时限并送达持有人机器",
    )
    world.station.receive_command(shorten, at=world.timeline.now(), facts=world.facts)
    applied_short = world.station.apply_command_to_owner_file(shorten, at=world.timeline.now())
    result.check(applied_short.owner_file_updated, "缩短命令已应用到实际归属侧车")
    sidecar = world.store.read_wire(receipt.released_path.parent / f"{sample.sample_id}.ownership.json")
    result.check(sidecar.payload["expires_at"] == iso(at(2026, 12, 8, 0, 30)),
                 "实际侧车可用期已改写为 00:30")

    world.timeline.set(at(2026, 12, 8, 0, 31))
    result.expect_code(
        lambda: world.station.reopen_sample(
            sample_id=sample.sample_id, requester_id=NIGHT_SUCCESSOR.persona_id,
            machine_id=NIGHT_SUCCESSOR.machine_id, at=world.timeline.now(),
        ),
        "SAMPLE_EXPIRED",
        "缩短后的时限一过，接班人本机也不能再重开",
    )

    # 00:45 销毁命令送达并执行清除。
    world.timeline.set(at(2026, 12, 8, 0, 45))
    destroy = issue_destruction_order(
        world.approver_authority, order_id="DST-20261208-001", sequence=3,
        handover_id=HO_ID, sample_id=sample.sample_id, facts=world.facts,
        issued_at=world.timeline.now(), reason="销毁命令送达接班机并执行",
    )
    world.station.receive_command(destroy, at=world.timeline.now(), facts=world.facts)
    applied_destroy = world.station.apply_command_to_owner_file(destroy, at=world.timeline.now())
    result.check(applied_destroy.owner_file_updated, "销毁命令已在持有人机器执行")
    result.check(not Path(receipt.released_path).exists(), "实际 WAV 已被零覆写清除")
    result.check(len(world.station.wipes) == 1, "留下清除记录 WIPE-001")

    world.timeline.set(at(2026, 12, 8, 7, 30))
    records = world.verifier.audit_ownership_records(now=world.timeline.now())
    result.check(
        len(records) == 1 and records[0].code == "SAMPLE_DESTROYED",
        "明早交付侧审计归属墓碑：样件已销毁，没有可留到明早的权威样件",
        records[0].code if records else "无侧车",
    )
    result.expect_code(
        lambda: world.station.reopen_sample(
            sample_id=sample.sample_id, requester_id=NIGHT_SUCCESSOR.persona_id,
            machine_id=NIGHT_SUCCESSOR.machine_id, at=world.timeline.now(),
        ),
        "SAMPLE_DESTROYED",
        "明早接班人重开得到销毁判定",
    )
    result.answer = {
        "sample_id": sample.sample_id,
        "morning_survivor": False,
        "reason": "迟到命令已送达并在实际文件上生效（缩短至 00:30 后销毁）",
    }
    # 成败由 ScenarioResult.ok 属性按 checks 实时计算。
    return result


SCENARIOS: list[Callable[[str | Path], ScenarioResult]] = [
    run_golden,
    run_readonly_license,
    run_outsider_receiver,
    run_local_transfer,
    run_late_command_delivery,
]
