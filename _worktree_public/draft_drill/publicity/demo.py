"""公示核验端到端演练。

场景（医疗阅稿室隐喻）：

- 室内登记姓名、具体诊断、未展出的页、查看班次——留在固定馆端，不出馆；
- 借稿端分别记住“实际交付”和“后来正式公示”的页，只有公示事件可对外查证；
- 门厅核验窗只持公钥、现场公示号和受理窗口，独立给出可核结论；
- 一块正常展牌供两个合成展厅（厅甲/厅乙）使用，其中厅甲公示后被更正，
  厅乙的同号旧牌仍在有效期；
- 离线时段：预发凭据可离线核验，实时给证按离线表拒绝。
"""

from __future__ import annotations

import copy
from typing import Any

from ..clock import Clock
from ..security import sha256_hex
from .archive import ArchiveOffice
from .booth import VerificationBooth
from .crypto import PublicKey
from .model import (
    BOARD_ACTIVE,
    BOARD_INTERNAL_ONLY,
    BOARD_WITHDRAWN,
    HALL_MISMATCH,
    NOTICE_HISTORICAL_ONLY,
    SAMPLE_MISMATCH,
    SIGNATURE_INVALID,
    UNKNOWN_NOTICE,
    VERIFIED,
    WINDOW_UNAVAILABLE,
    Board,
    OfflineWindow,
    SampleChapter,
    SignedEnvelope,
)

WIDTH = 96
HALL_A = "合成展厅·甲"
HALL_B = "合成展厅·乙"


def rule(char: str = "─") -> None:
    print(char * WIDTH)


def heading(text: str) -> None:
    print("\n" + "=" * WIDTH)
    print(text)
    print("=" * WIDTH)


def subheading(text: str) -> None:
    print("\n" + text)
    print("-" * len(text))


def good(text: str) -> None:
    print(f"  [确认] {text}")


def denied(text: str) -> None:
    print(f"  [拒绝] {text}")


def info(text: str) -> None:
    print(f"  [信息] {text}")


def print_outcome(outcome: Any) -> None:
    tag = good if outcome.ok else denied
    tag(f"{outcome.code}：{outcome.summary}")
    for reason in outcome.reasons:
        print(f"         · {reason}")


# ── 样章与事实构造 ────────────────────────────────────────────────
def sample_v1() -> SampleChapter:
    text = "\n".join(
        [
            "【公开样章·非真实病历】",
            "夜航门诊·健康教育展页（第一版）",
            "第 3 页：复诊流程示意；第 7 页：用药时间轴。",
            "本样章仅含已批准公开的科普页，不含任何就诊人资料。",
        ]
    )
    return SampleChapter(
        sample_id="SMP-2026-031-v1",
        manuscript_no="GAO-2026-014",
        version="v1",
        title="夜航健康教育展页",
        pages=("p3", "p7"),
        sample_text=text,
    )


def sample_v2() -> SampleChapter:
    # 订正后的新版：同一项目，更正了第 7 页内容
    text = "\n".join(
        [
            "【公开样章·非真实病历】",
            "夜航门诊·健康教育展页（第二版·已订正）",
            "第 3 页：复诊流程示意；第 7 页：用药时间轴（剂量表述已更正）。",
            "本样章仅含已批准公开的科普页，不含任何就诊人资料。",
        ]
    )
    return SampleChapter(
        sample_id="SMP-2026-031-v2",
        manuscript_no="GAO-2026-014",
        version="v2",
        title="夜航健康教育展页",
        pages=("p3", "p7"),
        sample_text=text,
    )


def build_world() -> dict[str, Any]:
    clock = Clock()
    archive = ArchiveOffice(clock)
    pair = archive.enable_signing_key()
    public_key = PublicKey.from_keypair(pair)

    # 门厅核验窗：受理窗口 tick 1–100；只拿到公钥，没有私钥
    booth = VerificationBooth(
        public_key, clock, reception_from=1, reception_to=100
    )

    v1 = sample_v1()
    v2 = sample_v2()
    archive.stock_sample(v1)
    archive.stock_sample(v2)

    # 场地离线表：厅甲 tick 40–45 不提供实时给证
    booth.add_offline_window(
        OfflineWindow(HALL_A, from_tick=40, to_tick=45, reason="厅甲场地网络维护")
    )

    return {
        "clock": clock,
        "archive": archive,
        "booth": booth,
        "public_key": public_key,
        "v1": v1,
        "v2": v2,
    }


def setup_indoor_and_publicity(world: dict[str, Any]) -> dict[str, Any]:
    archive: ArchiveOffice = world["archive"]
    booth: VerificationBooth = world["booth"]
    v1: SampleChapter = world["v1"]
    v2: SampleChapter = world["v2"]

    # ── 室内：一次真实借阅（实际交付），登记私密信息 ──────────────
    delivery = archive.record_delivery(
        manuscript_no=v1.manuscript_no,
        version="v1",
        content_sha256=sha256_hex("完整室内底稿（含未公开页）的演练摘要"),
        delivered_pages=("p1", "p2", "p3", "p5", "p7", "p9"),
    )
    registration = archive.register_indoor_reading(
        reader_name="周某某",
        diagnosis="睡眠节律障碍（演练虚构诊断）",
        viewed_pages=("p1", "p2", "p3", "p5", "p7", "p9"),
        unshown_pages=("p4", "p6", "p8"),
        shift="夜班 22:00–06:00",
        delivery=delivery,
    )
    world["registration"] = registration
    world["delivery"] = delivery

    # ── 公示办公室立档：只有 p3/p7 两页有公示效力 ─────────────────
    notice_a = archive.publish_notice(
        sample=v1,
        hall_id=HALL_A,
        board_no="ZP-07",
        valid_from=10,
        valid_to=80,
    )
    notice_b = archive.publish_notice(
        sample=v1,
        hall_id=HALL_B,
        board_no="ZP-07",  # 同一块正常展牌，两个合成展厅各自现场启用
        valid_from=10,
        valid_to=90,
    )
    world["notice_a"] = notice_a
    world["notice_b"] = notice_b

    # 现场启用：同号展牌在两个厅各启用一次
    booth.enable_board(
        Board(
            board_no="ZP-07",
            hall_id=HALL_A,
            notice_no=notice_a.notice_no,
            enabled_tick=10,
            status=BOARD_ACTIVE,
        )
    )
    booth.enable_board(
        Board(
            board_no="ZP-07",
            hall_id=HALL_B,
            notice_no=notice_b.notice_no,
            enabled_tick=10,
            status=BOARD_ACTIVE,
        )
    )

    # 预发对外凭据（不含阅览人资料），供离线/自助核验
    cred_a = archive.preissue_credential(notice_a)
    cred_b = archive.preissue_credential(notice_b)
    archive.assert_no_private_leak(cred_a)
    archive.assert_no_private_leak(cred_b)
    world["cred_a"] = cred_a
    world["cred_b"] = cred_b
    return world


# ── 各幕 ──────────────────────────────────────────────────────────
def act_normal_visitor(world: dict[str, Any]) -> None:
    heading("第一幕：普通访客——不认识阅稿人，凭公开样章和公示编号核验")
    booth: VerificationBooth = world["booth"]
    v1: SampleChapter = world["v1"]
    cred_a: SignedEnvelope = world["cred_a"]

    subheading("1.1 离线自助：用节目册里的公钥核验预发凭据 + 手中样章")
    outcome = booth.verify_preissued(
        cred_a.to_wire(), v1.sample_text, hall_id=HALL_A
    )
    print_outcome(outcome)
    assert outcome.ok and outcome.code == VERIFIED

    subheading("1.2 实时窗口：按公示项目向馆端取证后给结论")
    outcome = booth.verify_realtime(
        notice_no=world["notice_a"].notice_no,
        presented_sample_text=v1.sample_text,
        hall_id=HALL_A,
        archive=world["archive"],
    )
    print_outcome(outcome)
    assert outcome.ok and outcome.code == VERIFIED and outcome.attestation is not None
    info(
        "实时凭据编号 "
        f"{outcome.attestation.payload['credential_id']}，"
        "载荷中只有公示事实，没有姓名/诊断/班次。"
    )

    subheading("1.3 私密字段自检：室内登记确实留在馆端，对外载荷拿不到")
    leaked = {"reader_name", "diagnosis", "unshown_pages", "shift"} & set(
        outcome.attestation.payload.keys()
    )
    assert not leaked
    good(f"对外载荷不含任何室内私密字段（交集={sorted(leaked)}）")
    info(
        "馆端室内登记仍完整保留："
        f"{world['registration'].registration_id}｜"
        f"{world['registration'].reader_name}｜"
        f"{world['registration'].shift}｜未展出页 "
        f"{list(world['registration'].unshown_pages)}"
    )


def act_tampered_and_wrong_version(world: dict[str, Any]) -> None:
    heading("第二幕：篡改凭据与样章不符——必须拒绝")
    booth: VerificationBooth = world["booth"]
    v1: SampleChapter = world["v1"]
    cred_a: SignedEnvelope = world["cred_a"]

    subheading("2.1 篡改预发凭据里的版本号，签名立即失效")
    wire = cred_a.to_wire()
    wire["payload"]["version"] = "v99-fake"
    outcome = booth.verify_preissued(wire, v1.sample_text, hall_id=HALL_A)
    print_outcome(outcome)
    assert not outcome.ok and outcome.code == SIGNATURE_INVALID

    subheading("2.2 凭据真实但访客手里是另一版样章，摘要不一致")
    # 用未篡改的原始凭据：签名通过，失败点落在样章摘要上
    outcome = booth.verify_preissued(
        world["cred_a"].to_wire(), world["v2"].sample_text, hall_id=HALL_A
    )
    print_outcome(outcome)
    assert not outcome.ok and outcome.code == SAMPLE_MISMATCH

    subheading("2.3 编造一个展牌上不存在的公示号")
    outcome = booth.verify_realtime(
        notice_no="GS-9999",
        presented_sample_text=v1.sample_text,
        hall_id=HALL_A,
        archive=world["archive"],
    )
    print_outcome(outcome)
    assert not outcome.ok and outcome.code == UNKNOWN_NOTICE


def act_correction_and_shared_board(world: dict[str, Any]) -> None:
    heading("第三幕：一块展牌两个厅——厅甲公示被更正，厅乙旧牌仍在有效期")
    archive: ArchiveOffice = world["archive"]
    booth: VerificationBooth = world["booth"]
    v1: SampleChapter = world["v1"]
    v2: SampleChapter = world["v2"]
    old_notice_a = world["notice_a"]

    subheading("3.1 厅甲订正生效：旧号冻结为历史，另立新公示号（新版样章 v2）")
    frozen, new_notice_a = archive.correct_notice(
        old_notice_no=old_notice_a.notice_no,
        new_sample=v2,
        hall_id=HALL_A,
        board_no="ZP-07",
        valid_from=50,
        valid_to=95,
    )
    # 现场：厅甲展牌换绑到新公示号（仍为启用状态）
    booth.update_board_status(HALL_A, "ZP-07", BOARD_WITHDRAWN, "厅甲旧版公示订正，旧号撤下")
    booth.enable_board(
        Board(
            board_no="ZP-07",
            hall_id=HALL_A,
            notice_no=new_notice_a.notice_no,
            enabled_tick=50,
            status=BOARD_ACTIVE,
        )
    )
    new_cred_a = archive.preissue_credential(new_notice_a)
    world["new_notice_a"] = new_notice_a
    world["new_cred_a"] = new_cred_a
    good(
        f"厅甲：旧号 {frozen.notice_no} 状态={frozen.status}，"
        f"接续新号 {new_notice_a.notice_no}（样章 {new_notice_a.version}）"
    )

    subheading("3.2 厅乙不受订正影响：同一展牌编号下厅乙旧牌仍在有效期")
    outcome_b = booth.verify_preissued(
        world["cred_b"].to_wire(), v1.sample_text, hall_id=HALL_B
    )
    print_outcome(outcome_b)
    assert outcome_b.ok and outcome_b.code == VERIFIED
    info("厅乙公示账条目仍为 active，有效期 tick 10–90。")

    subheading("3.3 厅甲旧号：按既有承诺可查历史，但不得再签成当前")
    history = booth.lookup_history(old_notice_a.notice_no, HALL_A, archive)
    print_outcome(history)
    assert not history.ok and history.code == NOTICE_HISTORICAL_ONLY

    # 旧的预发凭据现在也不能在厅甲得到“当前有效”确认
    old_wire = world["cred_a"].to_wire()
    outcome_old = booth.verify_preissued(old_wire, v1.sample_text, hall_id=HALL_A)
    print_outcome(outcome_old)
    assert not outcome_old.ok and outcome_old.code == UNKNOWN_NOTICE

    subheading("3.4 厅甲用新版样章 + 新公示号：重新获得确认")
    outcome_new = booth.verify_preissued(
        new_cred_a.to_wire(), v2.sample_text, hall_id=HALL_A
    )
    print_outcome(outcome_new)
    assert outcome_new.ok and outcome_new.code == VERIFIED

    subheading("3.5 跨厅冒认：拿厅乙凭据到厅甲核验，厅号不符")
    outcome_cross = booth.verify_preissued(
        world["cred_b"].to_wire(), v1.sample_text, hall_id=HALL_A
    )
    print_outcome(outcome_cross)
    assert not outcome_cross.ok and outcome_cross.code == HALL_MISMATCH


def act_withdrawn_and_internal(world: dict[str, Any]) -> None:
    heading("第四幕：撤下未换新版的展牌，与改成未公示馆内显示的展牌")
    archive: ArchiveOffice = world["archive"]
    booth: VerificationBooth = world["booth"]
    v1: SampleChapter = world["v1"]

    # 另立一块独立展牌 ZP-09 演示两种结局
    notice_c = archive.publish_notice(
        sample=v1,
        hall_id="专题厅·丙",
        board_no="ZP-09",
        valid_from=12,
        valid_to=70,
    )
    booth.enable_board(
        Board(
            board_no="ZP-09",
            hall_id="专题厅·丙",
            notice_no=notice_c.notice_no,
            enabled_tick=12,
            status=BOARD_ACTIVE,
        )
    )
    cred_c = archive.preissue_credential(notice_c)

    subheading("4.1 撤下且未换新版：旧号可查历史，不能再签成当前")
    booth.update_board_status(
        "专题厅·丙", "ZP-09", BOARD_WITHDRAWN, "展期结束撤下，未换新版"
    )
    outcome = booth.verify_preissued(
        cred_c.to_wire(), v1.sample_text, hall_id="专题厅·丙"
    )
    print_outcome(outcome)
    assert not outcome.ok
    history = booth.lookup_history(notice_c.notice_no, "专题厅·丙", archive)
    print_outcome(history)
    assert not history.ok and history.code == NOTICE_HISTORICAL_ONLY

    subheading("4.2 同一块展牌改成未公示的合法馆内显示：访客不能获得公示确认")
    booth.update_board_status(
        "专题厅·丙",
        "ZP-09",
        BOARD_INTERNAL_ONLY,
        "改为馆内合规培训显示，不再对外公示",
    )
    outcome = booth.verify_preissued(
        cred_c.to_wire(), v1.sample_text, hall_id="专题厅·丙"
    )
    print_outcome(outcome)
    assert not outcome.ok and outcome.code == "BOARD_HAS_NO_PUBLIC_CONFIRMATION"
    info("馆内显示本身合法，但它不在公示账的对外确认范围内。")


def act_offline_schedule(world: dict[str, Any]) -> None:
    heading("第五幕：场地离线表——预发凭据可离线核验，实时给证受限")
    archive: ArchiveOffice = world["archive"]
    booth: VerificationBooth = world["booth"]
    v2: SampleChapter = world["v2"]
    new_notice_a = world["new_notice_a"]
    new_cred_a: SignedEnvelope = world["new_cred_a"]

    # 把时钟推进到厅甲离线时段 tick 40–45（Clock 已走过若干 tick，用受控副本演示）
    offline_world = copy.deepcopy(world)
    offline_booth: VerificationBooth = offline_world["booth"]
    offline_archive: ArchiveOffice = offline_world["archive"]
    offline_clock: Clock = offline_world["clock"]
    while offline_clock.current() < 41:
        offline_clock.now()

    subheading(f"5.1 tick={offline_clock.current()} 厅甲离线：实时给证返回窗口不可用")
    outcome = offline_booth.verify_realtime(
        notice_no=new_notice_a.notice_no,
        presented_sample_text=v2.sample_text,
        hall_id=HALL_A,
        archive=offline_archive,
    )
    print_outcome(outcome)
    assert not outcome.ok and outcome.code == WINDOW_UNAVAILABLE

    subheading("5.2 同一离线时刻：预发凭据只依赖公钥和样章，仍可离线核验通过")
    outcome = offline_booth.verify_preissued(
        new_cred_a.to_wire(), v2.sample_text, hall_id=HALL_A
    )
    print_outcome(outcome)
    assert outcome.ok and outcome.code == VERIFIED


def act_independent_verifier_with_only_public_key(world: dict[str, Any]) -> None:
    heading("第六幕：独立第三方只拿节目册公钥，离线复核整条签名链")
    from .crypto import Verifier as StandaloneVerifier

    public_key = world["public_key"]
    cred: SignedEnvelope = world["new_cred_a"]
    standalone = StandaloneVerifier(public_key)

    subheading("6.1 仅公钥 + 凭据信封，不接触馆端/核验窗/私钥")
    ok = standalone.verify(cred.payload, cred.signature)
    good(f"独立验签结果：{ok}（密钥 {public_key.key_id}）")
    assert ok

    subheading("6.2 改一个字节即拒")
    tampered = cred.payload.copy()
    tampered["title"] = tampered["title"] + "（被涂改）"
    assert not standalone.verify(tampered, cred.signature)
    denied("涂改后的载荷验签失败，证明签名绑定了完整公示事实。")


def run_demo() -> int:
    print("公示核验演练：室内登记留室内，门厅凭公开样章与公示编号独立核验")
    print("签名为真实 Ed25519（经本机 OpenSSL）；馆端持私钥，核验窗/节目册只持公钥。")

    world = build_world()
    setup_indoor_and_publicity(world)

    info(
        "实际交付账与公示账分离：交付 "
        f"{world['delivery'].delivery_id} 含 6 页，"
        f"公示只开放 {list(world['v1'].pages)} 两页；未公示页不会出现在任何凭据里。"
    )

    act_normal_visitor(world)
    act_tampered_and_wrong_version(world)
    act_correction_and_shared_board(world)
    act_withdrawn_and_internal(world)
    act_offline_schedule(world)
    act_independent_verifier_with_only_public_key(world)

    heading("结论")
    print("  1. 室内登记（姓名/诊断/未展出页/班次）只在固定馆端，对外载荷经自检无私密字段。")
    print("  2. 实际交付与正式公示分账；只有公示立档事件能产出对外可核凭据。")
    print("  3. 核验窗只持公钥、现场公示号与受理窗口，独立验签并核对样章摘要后才出确认。")
    print("  4. 订正生效后旧号历史可查但不得再签当前；同展牌另一厅的旧牌在有效期内仍确认。")
    print("  5. 撤下未换新版→旧号仅历史；改成馆内显示→无公示确认；离线表只限制实时给证。")
    print("  6. 预发凭据可离线核验；独立第三方仅用节目册公钥即可复核整条签名链。")
    good("全部端到端断言通过。")
    return 0
