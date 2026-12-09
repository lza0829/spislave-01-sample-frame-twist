#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""片从全流程验收（路径甲/路径乙双入口，核同轮结论）。

路径甲：仿真起手 -> 线态板/节拍卷/寄存墙/片况摘要/综合闸
路径乙：片况摘要起手 -> 仿真/综合闸/寄存墙/节拍卷
两条路径都必须核到同一轮结论；红/绿片况写入 evidence/。
仅依赖标准库 + 后端类，可用 `python -I` 运行。
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.workspace import SpiWorkspace  # noqa: E402

EVID = ROOT / "evidence"
EVID.mkdir(exist_ok=True)


def stamp() -> str:
    return time.strftime("%Y%m%d-%H%M%S")


def gate_all_green(gates: dict) -> bool:
    return all(g["通过"] for g in gates.values())


def main() -> int:
    os.environ.setdefault("仿真耗时上限毫秒", "15000")
    os.environ.setdefault("综合耗时上限毫秒", "60000")
    ws = SpiWorkspace(ROOT)
    report: dict = {"开始": {"仿真": ws.stats.sim_count, "综合": ws.stats.synth_count,
                             "试炼": ws.stats.drill_count}}
    failures: list[str] = []

    # ---------------- 路径甲：仿真起手 ----------------
    sim = ws.run_sim()
    if not sim["通过"] or sim["失败条数"] != 0:
        failures.append("路径甲-仿真未过")
    lines = ws.line_view()
    wave = ws.wave_view()
    regs = ws.regs_view()
    # 五面里的线态/节拍/寄存墙必须与仿真同轮
    for name, view in (("线态板", lines), ("节拍卷", wave), ("寄存墙", regs)):
        if view.get("轮次") != sim["轮次"]:
            failures.append(f"路径甲-{name}轮次不一致 {view.get('轮次')} != {sim['轮次']}")
    # 数据格写读：墙面=整字节，且分档四档末态可读
    if not sim["分档"] or len(sim["分档"]) != 4:
        failures.append("路径甲-分档摘要缺四档")
    synth = ws.run_synth()
    if not synth["通过"] or synth["锁存告警"] != 0:
        failures.append("路径甲-综合锁存未清零")
    batch = ws.run_all_drills()
    if batch["未过条数"] != 0 or not batch["整批通过"]:
        failures.append("路径甲-试炼存在未过")

    # ---------------- 路径乙：片况摘要起手 ----------------
    payload_b = ws.summary_payload()
    # 摘要起手后再取仿真/综合/寄存墙/节拍卷，轮次必须与摘要一致
    sim_round = ws._last_sim["轮次"]
    synth_round = ws._last_synth["轮次"]
    if payload_b["仿真轮次"] != sim_round or payload_b["综合轮次"] != synth_round:
        failures.append("路径乙-摘要轮次与仿真/综合不一致")
    if ws.regs_view()["轮次"] != sim_round or ws.wave_view()["轮次"] != sim_round:
        failures.append("路径乙-寄存墙/节拍卷轮次不一致")

    # ---------------- 页面与导出口径一致 ----------------
    # 直接比对 summary 构造的正文（main.py 的 /api/summary 与 /api/export/summary 共用它）
    payload_again = ws.summary_payload()
    if payload_b["正文"] != payload_again["正文"]:
        failures.append("片况摘要两次构造字面不一致")

    # ---------------- 负例防线：仿真失败不得整包通过 ----------------
    if not sim["通过"] and batch["整批通过"]:
        failures.append("负例失守：仿真失败却整包通过")

    # ---------------- 一档抽测不冲零档 ----------------
    m0_before = ws.mode_view(0)["快照"]["末态数据"]
    m1 = ws.mode_view(1)
    m0_after = ws.mode_view(0)["快照"]["末态数据"]
    if m0_before != m0_after or m1["轮次"] != sim_round:
        failures.append("一档抽测冲掉零档结论或触发新轮次")

    # ---------------- 门闩与五面 ----------------
    # 让 main 模块的门闩函数复用本脚本同一个 workspace 实例（同轮快照）
    from app import main as main_mod  # noqa: E402
    main_mod.ws = ws
    _gates = main_mod._gates
    _five_faces = main_mod._five_faces
    gates = _gates({})
    five = _five_faces()
    if not gate_all_green(gates):
        failures.append("门闩未全绿")
    if not five["同轮"]:
        failures.append(f"五面未同拍: {five['问题']}")

    report["结束"] = {"仿真": ws.stats.sim_count, "综合": ws.stats.synth_count,
                      "试炼": ws.stats.drill_count, "进程异常": ws.stats.process_faults}
    # 运行灯计数须盖过本轮开始
    for k in ("仿真", "综合", "试炼"):
        if report["结束"][k] <= report["开始"][k]:
            failures.append(f"运行灯{k}次数未增长")
    if ws.stats.process_faults != 0:
        failures.append("存在进程异常退出")

    report["门闩"] = {k: g["通过"] for k, g in gates.items()}
    report["五面"] = five
    report["分档"] = sim["分档"]
    report["失败"] = failures
    report["通过"] = not failures

    out = EVID / f"acceptance-{stamp()}.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"\n验收报告: {out}")
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
