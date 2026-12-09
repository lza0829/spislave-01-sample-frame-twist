# 片从证据说明（红/绿两份，时刻先后可辨）

所有文件带时刻前缀；最早一组 `red_*` 是修复**前**在原始 RTL 上抓的真实现象，
`RED-*` / `GREEN-*` 是修复**后**同机重跑的对照片况，`rNNN-*` 是后端按轮次落盘的快照。

## 红态（墙值与串入整字节拧花 / 保护失败）

- `red_version_overwrite.log`（最早，修复前）：向只读版本格 addr7 写 `EE`，
  原始 RTL 得到 `ver=ee flags=00`——版本被覆盖且未置禁写标志。四档皆然，见
  `RED-*-edge-protect.log` 的 `FAIL m0..m3 ver overwritten`。
- `RED-*-bit-twist.log`：同一字节 `5C`，标准 MSB-first 主端墙面/读回均 `5C`（GREEN）；
  错位 LSB-first 主端因装帧位序相反，墙面 `00`、读回 `ff`（RED_TWIST），
  即“墙值与串入整字节拧花”的红态片况，四个时序档并排可核。
- `red_edge_raw.log`（修复前）：四档只读/越界/半截/忙灯边角，版本保护 4 条 FAIL。
- `red_sim_raw.log`（修复前）：原始测试台仅覆盖零档且恰好 PASS——
  说明旧测试台存在覆盖盲区，看不到一档等档位与版本保护缺陷，勿当作绿态结论。

## 绿态（五面同拍齐）

- `GREEN-*-four-mode-sim.log`：四档（mode0..3）同拍回归，`MODE_DONE ... fail=0` 且 `PASS all`。
- `GREEN-*-synth.log`：综合 0 条 `inferred latch` / `$_DLATCH`，与 `synth/check_latches.ys` 同流程。
- `rNNN-sim-*/sim_result.json`、`rNNN-synth-*/synth_result.json`：后端按轮次落盘，
  含 `轮次`、`分档` 末态、失败条数、锁存告警，供线态板/节拍卷/寄存墙/片况摘要/综合闸同轮对拍。
- `acceptance-*.json`：双路径（甲：仿真起手；乙：摘要起手）验收，`"通过": true`、
  五门齐绿、五面同轮、运行灯计数盖过本轮开始。

## 复现命令

```sh
# 四档回归（绿态）
iverilog -g2012 -o /tmp/tb.vvp rtl/spi_slave.v rtl/spi_slave_top.v tb/tb_spi_slave.v
vvp /tmp/tb.vvp
# 红/绿位序与保护对照
iverilog -g2012 -o /tmp/tw.vvp rtl/spi_slave.v rtl/spi_slave_top.v tb/tb_twist_evidence.v
vvp /tmp/tw.vvp
# 综合锁存
yosys -Q -s synth/check_latches.ys
# 双路径验收与证据固化
python -I scripts/acceptance.py
python -I scripts/make_evidence.py
```
