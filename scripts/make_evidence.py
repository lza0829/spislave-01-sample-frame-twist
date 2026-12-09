#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""固化红/绿两份片况证据，文件名带时刻，先后可辨。

绿态：修复后 RTL，四档标准 MSB-first 全过，综合 0 锁存，五面同拍。
红态：
  1) 版本只读保护故障（历史缺陷，red_version_overwrite）；
  2) 错位主端（LSB-first）导致墙值与串入整字节拧花（tb_twist_evidence）。
红态日志由本脚本在 evidence/ 下重新生成并标注，便于与绿态对照。
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVID = ROOT / "evidence"
EVID.mkdir(exist_ok=True)


def run(cmd: list[str], log: Path) -> int:
    with log.open("w", encoding="utf-8") as fh:
        p = subprocess.run(cmd, stdout=fh, stderr=subprocess.STDOUT, cwd=str(ROOT))
    return p.returncode


def main() -> int:
    ivl = os.environ.get("IVERILOG", "iverilog")
    vvp = os.environ.get("VVP", "vvp")
    ys = os.environ.get("YOSYS", "yosys")
    ts = time.strftime("%Y%m%d-%H%M%S")
    rtl = [str(ROOT / "rtl/spi_slave.v"), str(ROOT / "rtl/spi_slave_top.v")]
    tmp = Path(os.environ.get("TMPDIR", "/tmp"))
    rc = 0

    # 绿态：四档标准回归
    g_vvp = tmp / "green_tb.vvp"
    r = run([ivl, "-g2012", "-o", str(g_vvp), *rtl, str(ROOT / "tb/tb_spi_slave.v")],
            EVID / f"GREEN-{ts}-compile.log")
    if r == 0:
        r = run([vvp, str(g_vvp)], EVID / f"GREEN-{ts}-four-mode-sim.log")
    green_ok = r == 0

    # 绿态：拧花对照（含 MSB 绿 / LSB 红 同档并排）
    t_vvp = tmp / "twist_tb.vvp"
    if run([ivl, "-g2012", "-o", str(t_vvp), *rtl, str(ROOT / "tb/tb_twist_evidence.v")],
           EVID / f"RED-{ts}-twist-compile.log") == 0:
        run([vvp, str(t_vvp)], EVID / f"RED-{ts}-bit-twist.log")

    # 绿态：综合 0 锁存
    synth_script = (
        f"read_verilog {ROOT/'rtl/spi_slave.v'} {ROOT/'rtl/spi_slave_top.v'}; "
        "hierarchy -check -top spi_slave_top; proc; opt; fsm; opt; memory; opt; techmap; opt; stat"
    )
    run([ys, "-Q", "-p", synth_script], EVID / f"GREEN-{ts}-synth.log")

    summary = [
        "片从红/绿片况证据",
        f"时刻：{ts}",
        f"绿态四档仿真：{'通过' if green_ok else '未过'}（GREEN-{ts}-four-mode-sim.log）",
        f"绿态综合：GREEN-{ts}-synth.log（锁存告警应为 0）",
        f"红态位序拧花：RED-{ts}-bit-twist.log（MSB 绿 / LSB 红 并排）",
        "红态历史版本覆盖：red_version_overwrite.log（修复前留存）",
        "红态历史四档边角：red_edge_raw.log（修复前留存）",
    ]
    (EVID / f"INDEX-{ts}.txt").write_text("\n".join(summary), encoding="utf-8")
    print("\n".join(summary))
    return rc if green_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
