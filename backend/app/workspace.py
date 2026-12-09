# -*- coding: utf-8 -*-
"""跑 iverilog 仿真与 yosys 综合；解析节拍表、分档摘要、锁存告警与轮次证据。

五面（线态板/节拍卷/寄存墙/片况摘要/综合闸）全部取自同一轮快照，
保证同轮结论一致；切换时序档或邻试炼都不会冲掉本轮数据格结论。
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .catalog import DRILLS, INSTANCES, REGISTERS

ROW_RE = re.compile(
    r"ROW\s+(\d+)\s+mode=(\d+)\s+cs=(\d+)\s+sclk=(\d+)\s+mosi=(\d+)\s+miso=(\d+)\s+busy=(\d+)\s+"
    r"id=([0-9a-fA-F]+)\s+st=([0-9a-fA-F]+)\s+ct=([0-9a-fA-F]+)\s+da=([0-9a-fA-F]+)\s+"
    r"cn=([0-9a-fA-F]+)\s+fl=([0-9a-fA-F]+)\s+sh=([0-9a-fA-F]+)\s+ve=([0-9a-fA-F]+)"
)
MODE_NAME = {0: "零档", 1: "一档", 2: "二档", 3: "三档"}
# 综合流程与 synth/check_latches.ys 保持一致（不依赖 ABC，避免环境缺件异常退出）
SYNTH_FLOW = (
    "read_verilog {rtl0} {rtl1}; "
    "hierarchy -check -top spi_slave_top; "
    "proc; opt; fsm; opt; memory; opt; techmap; opt; stat"
)


@dataclass
class RunStats:
    sim_count: int = 0
    synth_count: int = 0
    drill_count: int = 0
    process_faults: int = 0
    last_sim_ms: float = 0.0
    last_synth_ms: float = 0.0
    history: list[dict[str, Any]] = field(default_factory=list)


class SpiWorkspace:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.rtl = self.root / "rtl"
        self.tb = self.root / "tb"
        self.synth_dir = self.root / "synth"
        self.evidence_dir = self.root / "evidence"
        self.evidence_dir.mkdir(parents=True, exist_ok=True)
        self.stats = RunStats()
        self.round_seq = 0
        self._last_sim: dict[str, Any] | None = None
        self._last_synth: dict[str, Any] | None = None
        self._snapshots: dict[int, dict[str, Any]] = {}
        self._iverilog = shutil.which("iverilog")
        self._vvp = shutil.which("vvp")
        self._yosys = shutil.which("yosys")

    # ------------------------------------------------------------------ 基础
    def catalog_view(self) -> dict[str, Any]:
        return {
            "实例": INSTANCES,
            "寄存器": REGISTERS,
            "说明": "四套时序档与八格寄存器册可供试炼。",
        }

    def tool_status(self) -> dict[str, Any]:
        return {
            "仿真器": bool(self._iverilog and self._vvp),
            "综合器": bool(self._yosys),
            "说明": "缺工具时门闩记为未过，须在容器内安装工具链。",
        }

    def _new_round(self, kind: str) -> int:
        self.round_seq += 1
        return self.round_seq

    def _parse_rows(self, log: str) -> list[dict[str, Any]]:
        rows = []
        for m in ROW_RE.finditer(log):
            rows.append(
                {
                    "节拍": int(m.group(1)),
                    "时序档": int(m.group(2)),
                    "片选": "释放" if m.group(3) == "1" else "选中",
                    "时钟": m.group(4),
                    "串入": m.group(5),
                    "串出": m.group(6),
                    "忙": "是" if m.group(7) == "1" else "否",
                    "身份": m.group(8).upper(),
                    "状态": m.group(9).upper(),
                    "控制": m.group(10).upper(),
                    "数据": m.group(11).upper(),
                    "计数": m.group(12).upper(),
                    "标志": m.group(13).upper(),
                    "影子": m.group(14).upper(),
                    "版本": m.group(15).upper(),
                }
            )
        return rows

    def _mode_summary(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """每个时序档取该档最后一行作为末态，并给出该档覆盖到的关键证据。"""
        last_by_mode: dict[int, dict[str, Any]] = {}
        for r in rows:
            last_by_mode[r["时序档"]] = r
        out = []
        for mode in sorted(last_by_mode):
            r = last_by_mode[mode]
            out.append(
                {
                    "时序档": mode,
                    "档名": MODE_NAME.get(mode, str(mode)),
                    "末态身份": r["身份"],
                    "末态数据": r["数据"],
                    "末态影子": r["影子"],
                    "末态版本": r["版本"],
                    "末态标志": r["标志"],
                    "末态忙": r["忙"],
                    "末态片选": r["片选"],
                }
            )
        return out

    def _fail_result(self, t0: float, summary: str) -> dict[str, Any]:
        self.stats.process_faults += 1
        self.stats.sim_count += 1
        ms = (time.perf_counter() - t0) * 1000
        self.stats.last_sim_ms = ms
        return {
            "通过": False,
            "失败条数": 1,
            "耗时毫秒": round(ms, 2),
            "节拍": [],
            "分档": [],
            "日志摘要": summary,
            "末态数据": None,
            "末态身份": None,
            "末态标志": None,
            "末态忙": None,
        }

    # ------------------------------------------------------------------ 仿真
    def run_sim(self) -> dict[str, Any]:
        t0 = time.perf_counter()
        round_id = self._new_round("仿真")
        stamp = time.strftime("%Y%m%d-%H%M%S")
        if not (self._iverilog and self._vvp):
            out = self._fail_result(t0, "未找到仿真器，无法跑波形对拍")
            out["轮次"] = round_id
            self._store_sim(round_id, stamp, out, "")
            return out

        with tempfile.TemporaryDirectory(prefix="spislave-sim-") as td:
            out_vvp = Path(td) / "tb.vvp"
            cmd_c = [
                self._iverilog,
                "-g2012",
                "-o",
                str(out_vvp),
                str(self.rtl / "spi_slave.v"),
                str(self.rtl / "spi_slave_top.v"),
                str(self.tb / "tb_spi_slave.v"),
            ]
            try:
                c = subprocess.run(cmd_c, capture_output=True, text=True, timeout=120)
                if c.returncode != 0:
                    raise RuntimeError((c.stdout or "") + (c.stderr or ""))
                r = subprocess.run([self._vvp, str(out_vvp)], capture_output=True, text=True, timeout=120)
                log = (r.stdout or "") + (r.stderr or "")
            except Exception as ex:  # noqa: BLE001
                out = self._fail_result(t0, f"仿真异常: {ex}")
                out["轮次"] = round_id
                self._store_sim(round_id, stamp, out, str(ex))
                return out

        rows = self._parse_rows(log)
        fail_n = 0
        mfail = re.search(r"FAIL\s+count=(\d+)", log)
        if mfail:
            fail_n = int(mfail.group(1))
        elif "PASS all" not in log:
            fail_n = max(1, len(re.findall(r"^FAIL", log, re.M)))
        last = rows[-1] if rows else None
        ms = (time.perf_counter() - t0) * 1000
        self.stats.last_sim_ms = ms
        self.stats.sim_count += 1
        out = {
            "轮次": round_id,
            "时间戳": stamp,
            "通过": fail_n == 0 and bool(rows),
            "失败条数": fail_n,
            "耗时毫秒": round(ms, 2),
            "节拍": rows,
            "分档": self._mode_summary(rows),
            "日志摘要": "仿真通过" if fail_n == 0 else f"仿真未过，失败 {fail_n} 条",
            "末态数据": last["数据"] if last else None,
            "末态身份": last["身份"] if last else None,
            "末态标志": last["标志"] if last else None,
            "末态忙": last["忙"] if last else None,
            "末态控制": last["控制"] if last else None,
            "末态计数": last["计数"] if last else None,
            "末态影子": last["影子"] if last else None,
            "末态版本": last["版本"] if last else None,
        }
        self._store_sim(round_id, stamp, out, log)
        return out

    def _store_sim(self, round_id: int, stamp: str, out: dict[str, Any], log: str) -> None:
        self._last_sim = out
        self.stats.history.append(
            {
                "轮次": round_id,
                "时间": time.strftime("%Y-%m-%d %H:%M:%S"),
                "动作": "仿真",
                "耗时毫秒": out.get("耗时毫秒"),
                "结果": "通过" if out.get("通过") else "未过",
            }
        )
        rec_dir = self.evidence_dir / f"r{round_id:03d}-sim-{stamp}"
        rec_dir.mkdir(parents=True, exist_ok=True)
        (rec_dir / "sim_raw.log").write_text(log, encoding="utf-8")
        (rec_dir / "sim_result.json").write_text(
            json.dumps({k: v for k, v in out.items() if k != "节拍"}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        self._snapshots[round_id] = {"仿真": out, "dir": str(rec_dir), "时间戳": stamp}

    # ------------------------------------------------------------------ 综合
    def run_synth(self) -> dict[str, Any]:
        t0 = time.perf_counter()
        round_id = self._new_round("综合")
        stamp = time.strftime("%Y%m%d-%H%M%S")
        if not self._yosys:
            self.stats.process_faults += 1
            self.stats.synth_count += 1
            ms = (time.perf_counter() - t0) * 1000
            self.stats.last_synth_ms = ms
            out = {"轮次": round_id, "通过": False, "锁存告警": 1, "耗时毫秒": round(ms, 2),
                   "说明": "未找到综合器，无法检查锁存"}
            self._store_synth(round_id, stamp, out, "")
            return out

        script = SYNTH_FLOW.format(
            rtl0=self.rtl / "spi_slave.v", rtl1=self.rtl / "spi_slave_top.v"
        )
        try:
            r = subprocess.run(
                [self._yosys, "-Q", "-p", script],
                capture_output=True,
                text=True,
                timeout=180,
                cwd=str(self.root),
            )
            log = (r.stdout or "") + (r.stderr or "")
        except Exception as ex:  # noqa: BLE001
            self.stats.process_faults += 1
            ms = (time.perf_counter() - t0) * 1000
            self.stats.synth_count += 1
            out = {"轮次": round_id, "通过": False, "锁存告警": 1, "耗时毫秒": round(ms, 2),
                   "说明": f"综合异常: {ex}"}
            self._store_synth(round_id, stamp, out, str(ex))
            return out

        latch_hits = len(re.findall(r"inferred latch", log, re.I))
        latch_hits += len(re.findall(r"\$_DLATCH", log))
        ms = (time.perf_counter() - t0) * 1000
        self.stats.last_synth_ms = ms
        self.stats.synth_count += 1
        ok = r.returncode == 0 and latch_hits == 0
        out = {
            "轮次": round_id,
            "时间戳": stamp,
            "通过": ok,
            "锁存告警": latch_hits,
            "耗时毫秒": round(ms, 2),
            "说明": "综合无锁存告警" if ok else f"综合未过或出现锁存告警 {latch_hits}",
        }
        self._store_synth(round_id, stamp, out, log)
        return out

    def _store_synth(self, round_id: int, stamp: str, out: dict[str, Any], log: str) -> None:
        self._last_synth = out
        self.stats.history.append(
            {
                "轮次": round_id,
                "时间": time.strftime("%Y-%m-%d %H:%M:%S"),
                "动作": "综合",
                "耗时毫秒": out.get("耗时毫秒"),
                "结果": "通过" if out.get("通过") else "未过",
            }
        )
        rec_dir = self.evidence_dir / f"r{round_id:03d}-synth-{stamp}"
        rec_dir.mkdir(parents=True, exist_ok=True)
        (rec_dir / "synth_raw.log").write_text(log, encoding="utf-8")
        (rec_dir / "synth_result.json").write_text(
            json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    # ----------------------------------------------------------- 同轮快照取数
    def _require_sim(self) -> dict[str, Any]:
        if self._last_sim is None:
            self.run_sim()
        return self._last_sim  # type: ignore[return-value]

    def line_view(self) -> dict[str, Any]:
        sim = self._require_sim()
        rows = sim.get("节拍") or []
        last = rows[-1] if rows else {}
        return {
            "轮次": sim.get("轮次"),
            "片选": last.get("片选"),
            "时钟": last.get("时钟"),
            "串入": last.get("串入"),
            "串出": last.get("串出"),
            "忙": sim.get("末态忙") or last.get("忙"),
            "说明": "取最近一轮仿真末态线电平；五面同轮。",
            "仿真通过": sim.get("通过"),
        }

    def regs_view(self) -> dict[str, Any]:
        sim = self._require_sim()
        rows = sim.get("节拍") or []
        last = rows[-1] if rows else {}
        return {
            "轮次": sim.get("轮次"),
            "身份": sim.get("末态身份"),
            "状态": last.get("状态"),
            "数据": sim.get("末态数据"),
            "控制": sim.get("末态控制"),
            "计数": sim.get("末态计数"),
            "标志": sim.get("末态标志"),
            "影子": sim.get("末态影子"),
            "版本": sim.get("末态版本"),
            "分档": sim.get("分档"),
            "册": REGISTERS,
            "仿真通过": sim.get("通过"),
            "说明": "取最近一轮仿真末态寄存器；分档给出四档各自末态。",
        }

    def wave_view(self) -> dict[str, Any]:
        sim = self._require_sim()
        return {
            "轮次": sim.get("轮次"),
            "节拍": sim.get("节拍") or [],
            "分档": sim.get("分档") or [],
            "摘要": sim.get("日志摘要"),
            "通过": sim.get("通过"),
        }

    def mode_view(self, mode: int) -> dict[str, Any]:
        """单档抽测：从同一轮仿真快照里取指定档末态，不重跑、不冲掉零档结论。"""
        if not 0 <= mode <= 3:
            raise ValueError("时序档须在 0..3")
        sim = self._require_sim()
        hit = next((d for d in (sim.get("分档") or []) if d["时序档"] == mode), None)
        return {
            "轮次": sim.get("轮次"),
            "时序档": mode,
            "档名": MODE_NAME[mode],
            "快照": hit,
            "仿真通过": sim.get("通过"),
            "说明": "同一轮快照内的单档末态；切档不触发新仿真，零档怪码不会被抹掉。",
        }

    # ------------------------------------------------------------- 试炼（同轮）
    def run_drill(self, code: str, round_id: int | None = None) -> dict[str, Any]:
        meta = next((d for d in DRILLS if d["编号"] == code), None)
        if not meta:
            raise ValueError(f"未知试炼 {code}")
        # 试炼默认对拍最近一轮仿真快照；显式 round_id 则核历史同轮，绝不重跑冲数据
        if round_id is not None and round_id in self._snapshots:
            sim = self._snapshots[round_id]["仿真"]
        else:
            sim = self._require_sim()
        self.stats.drill_count += 1
        rows = sim.get("节拍") or []
        ok = False
        detail = ""
        if code == "B08":
            ok = bool(sim.get("通过"))
            detail = sim.get("日志摘要") or ""
        elif code == "B01":
            ok = any(r["身份"] == "A5" for r in rows)
            detail = "身份可见" if ok else "未见身份"
        elif code == "B02":
            ok = any(r["数据"] == "5C" for r in rows) or any(r["数据"] == "A6" for r in rows)
            detail = "写读数据可见" if ok else "未见数据写读"
        elif code == "B03":
            ok = any(r["数据"] == r["影子"] and r["数据"] not in ("00", None) for r in rows)
            detail = "影子跟随可见" if ok else "未见影子跟随"
        elif code == "B04":
            ok = any((int(r["标志"], 16) & 0x02) != 0 for r in rows if r.get("标志"))
            detail = "禁写标志可见" if ok else "未见禁写标志"
        elif code == "B05":
            ok = any((int(r["标志"], 16) & 0x01) != 0 for r in rows if r.get("标志"))
            detail = "半截标志可见" if ok else "未见半截标志"
        elif code == "B06":
            ok = any(r["数据"] == "00" and r["身份"] == "A5" for r in rows)
            detail = "复位清零可见" if ok else "未见复位清零"
        elif code == "B07":
            ok = any(r["控制"] in ("11", "22") for r in rows)
            detail = "控制写通可见" if ok else "未见控制写通"
        elif code == "B09":
            ok = any(int(r["计数"], 16) > 0 for r in rows if r.get("计数"))
            detail = "计数前进可见" if ok else "计数未前进"
        elif code == "B10":
            ok = any(r["版本"] == "31" for r in rows)
            detail = "版本可见" if ok else "未见版本"
        elif code == "B11":
            ok = any(r["控制"] == "22" for r in rows) and any(r["数据"] == "33" for r in rows)
            detail = "连续两笔可见" if ok else "未见连续两笔"
        elif code == "B12":
            ok = any(r["片选"] == "释放" and r["忙"] == "否" for r in rows)
            detail = "忙灯收口可见" if ok else "忙灯未收口"
        else:
            ok = bool(sim.get("通过"))
            detail = "整包仿真口径"
        passed = bool(ok) and int(sim.get("失败条数") or 0) == 0
        return {
            "编号": code,
            "标题": meta["标题"],
            "核对通过": passed,
            "说明": detail,
            "轮次": sim.get("轮次"),
            "耗时毫秒": sim.get("耗时毫秒"),
            "进程异常": 0,
        }

    def run_all_drills(self) -> dict[str, Any]:
        t0 = time.perf_counter()
        sim = self._require_sim()
        # 全部试炼在同一轮快照上对拍，邻试炼写控制也不会重跑仿真冲掉数据格结论
        rows = [self.run_drill(d["编号"], round_id=sim.get("轮次")) for d in DRILLS]
        ms = (time.perf_counter() - t0) * 1000
        fails = sum(1 for r in rows if not r["核对通过"])
        return {
            "轮次": sim.get("轮次"),
            "明细": rows,
            "未过条数": fails,
            "耗时毫秒": round(ms, 2),
            "进程异常合计": self.stats.process_faults,
            "整批通过": fails == 0,
        }

    # ------------------------------------------------------------- 统一摘要
    def summary_payload(self) -> dict[str, Any]:
        """片况摘要页面与导出接口共用同一份构造，保证字面同轮一致。"""
        sim = self._require_sim()
        if self._last_synth is None:
            self.run_synth()
        synth = self._last_synth or {}
        lines = [
            "片从 · 片况摘要",
            f"轮次：仿真 R{sim.get('轮次')} · 综合 R{synth.get('轮次')} · 时间 {time.strftime('%Y-%m-%d %H:%M:%S')}",
            f"仿真：{'通过' if sim.get('通过') else '未过'} · 失败 {sim.get('失败条数')}",
            f"末态身份：{sim.get('末态身份')} · 数据：{sim.get('末态数据')} · 标志：{sim.get('末态标志')} · 版本：{sim.get('末态版本')}",
            "分档末态：",
        ]
        for d in sim.get("分档") or []:
            lines.append(
                f"- {d['档名']}(mode{d['时序档']})：身份 {d['末态身份']} 数据 {d['末态数据']} "
                f"影子 {d['末态影子']} 版本 {d['末态版本']} 标志 {d['末态标志']} 忙 {d['末态忙']}"
            )
        lines.append(f"综合：{'通过' if synth.get('通过') else '未过'} · 锁存告警 {synth.get('锁存告警')}")
        return {
            "标题": "片况摘要",
            "仿真轮次": sim.get("轮次"),
            "综合轮次": synth.get("轮次"),
            "行": lines,
            "正文": "\n".join(lines),
        }
