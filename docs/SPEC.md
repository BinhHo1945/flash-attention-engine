# INT8 Transformer Block Engine (`xfmr_block_top`)

| Field | Value |
|---|---|
| Document ID | XFMR-SPEC |
| Version | 1.1 |
| Date | 2026-12-28 |
| Status | FROZEN |
| Audience | RTL design engineer, design verification (DV) engineer |

| Version | Date | Change |
|---|---|---|
| 1.0 | 2026-12-28 | Initial frozen specification. |
| 1.1 | 2026-12-28 | Host writes with a rejected start take effect (TIM-011, ERR-004). Row processing order is no longer a requirement (FUNC-001, 7.3). |

Any change requires a version bump and a new history row.

## 1. Introduction

### 1.1 Purpose
This document specifies an INT8 engine that runs the operations of one transformer block for inference: matrix multiply, tiled attention with online softmax, residual add, layer normalization and GELU.

### 1.2 Scope
Synthesizable SystemVerilog RTL and simulation only. Synthesis, timing analysis, FPGA, PPA and backend work are not in scope.

### 1.3 Conventions
- "shall", "shall not", "should" and "may" are used as defined in RFC 2119.
- Bit 0 is the least significant bit. Lane `i` of a tensor or weight word is `[8i+7 : 8i]`, two's complement.
- `floor(x)` rounds toward minus infinity.
- `sat8(v)` clamps to [-128, 127]. `sat16(v)` clamps to [-32768, 32767].
- `RNE(v, n)` is `v / 2^n` rounded to the nearest integer, ties to even, also for negative `v`. `RNE(v, 0) = v`.
- Requirement codes are stable. A removed requirement is marked "removed" and its code is not reused.
- This document is the only source of truth for arbitration.

### 1.4 Definitions

| Term | Meaning |
|---|---|
| D | Vector length, fixed at 64 |
| S | Number of rows (tokens) of an operation, `cfg_s`, 1 to 64 |
| PAR | Keys per attention tile and columns per matrix-multiply cycle, 8 or 16 |
| Slot | One 64 x D INT8 tensor in the tensor memory |
| Weight slot | One D x D INT8 matrix in the weight memory |
| Accepted start | `start = 1` sampled while `busy = 0` and `rst_n = 1` |

## 2. Overview

- Five operations, selected per start by `cfg_op`: GEMM, ATTN, ADD, LN, GELU.
- Every operation reads tensor slots and writes one tensor slot, row by row. A sequence of operations forms a transformer block without moving data through the host.
- One head of dimension 64. Feed-forward hidden size up to 256 by using four slots.
- ATTN processes keys in tiles and never stores the S x S score matrix.
- No backpressure. The host writes the memories, issues `start`, waits for `done` and reads results.

## 3. Interface

Single clock domain. All sequential logic uses the rising edge of `clk`.

### 3.1 Parameters

| Parameter | Default | Constraint |
|---|---|---|
| `PAR` | 8 | Shall work for 8 and 16 |

D = 64, 64 rows per slot, 16 tensor slots, 16 weight slots and 16 parameter sets are fixed.

### 3.2 Ports

All `cfg_*` fields are unsigned.

| Port | Dir | Width | Reset value | Description |
|---|---|---|---|---|
| `clk` | in | 1 | - | Clock |
| `rst_n` | in | 1 | - | Active-low reset. Asynchronous assert, de-assert synchronous to `clk` |
| `start` | in | 1 | - | Start request |
| `cfg_op` | in | 3 | - | 0 GEMM, 1 ATTN, 2 ADD, 3 LN, 4 GELU |
| `cfg_s` | in | 7 | - | S |
| `cfg_causal` | in | 1 | - | ATTN: 1 = causal mask |
| `cfg_src_a` | in | 4 | - | Source slot A (ATTN: Q) |
| `cfg_src_b` | in | 4 | - | Source slot B (ATTN: K) |
| `cfg_src_c` | in | 4 | - | ATTN: V slot |
| `cfg_dst` | in | 4 | - | Destination slot |
| `cfg_wsel` | in | 4 | - | GEMM: first weight slot |
| `cfg_kb` | in | 3 | - | GEMM: number of input chunks of D, 1 to 4 |
| `cfg_psel` | in | 4 | - | GEMM, LN: parameter set |
| `cfg_mult` | in | 16 | - | GEMM, ATTN, GELU: multiplier. ADD: multiplier of A |
| `cfg_mult_b` | in | 16 | - | ADD: multiplier of B |
| `cfg_shift` | in | 6 | - | GEMM, ATTN, ADD, LN, GELU: right shift, 0 to 63 |
| `cfg_gelu_b` | in | 10 | - | GELU constant `b` |
| `cfg_gelu_k` | in | 20 | - | GELU constant `k` |
| `busy` | out | 1 | 0 | Operation in progress |
| `done` | out | 1 | 0 | Completion pulse |
| `err` | out | 1 | 0 | Invalid configuration, valid with `done` |
| `t_wr_en` | in | 1 | - | Tensor write enable |
| `t_wr_addr` | in | 10 | - | `{slot[3:0], row[5:0]}` |
| `t_wr_data` | in | 512 | - | Tensor row |
| `w_wr_en` | in | 1 | - | Weight write enable |
| `w_wr_addr` | in | 10 | - | `{wslot[3:0], n[5:0]}` |
| `w_wr_data` | in | 512 | - | Weight column |
| `p_wr_en` | in | 1 | - | Parameter write enable |
| `p_wr_addr` | in | 10 | - | `{pset[3:0], n[5:0]}` |
| `p_wr_gamma` | in | 16, signed | - | `gamma[pset][n]` |
| `p_wr_bias` | in | 32, signed | - | `bias[pset][n]` |
| `t_rd_en` | in | 1 | - | Tensor read request |
| `t_rd_addr` | in | 10 | - | `{slot[3:0], row[5:0]}` |
| `t_rd_data` | out | 512 | undefined | Tensor row |
| `st_rd_en` | in | 1 | - | Status read request |
| `st_rd_addr` | in | 6 | - | Row |
| `st_rd_m` | out | 16, signed | undefined | Running maximum `m` of the row |
| `st_rd_l` | out | 22 | undefined | Running sum `l` of the row |

### 3.3 Memories

| Code | Requirement |
|---|---|
| IF-001 | Tensor word `{slot, i}`: lane `d` is `T[slot][i][d]`. |
| IF-002 | Weight word `{w, n}`: lane `k` is `W[w][k][n]` (column storage). |
| IF-003 | One parameter write shall set `gamma` and `bias` of the addressed entry together. |
| IF-004 | The status memory holds `(m, l)` of each row and is written only by ATTN. |

## 4. Functional description

### 4.1 Common

| Code | Requirement |
|---|---|
| FUNC-001 | After `done`, every destination row `i = 0 .. S-1` shall hold the result defined in section 4. |
| FUNC-002 | Destination rows `i >= S` shall not change. No other tensor slot shall change. |
| FUNC-003 | GEMM, ADD, LN and GELU shall give correct results when the destination slot is also a source slot. |
| FUNC-004 | ATTN shall give correct results when `cfg_dst = cfg_src_a`. |
| FUNC-005 | Configuration fields that an operation does not use shall have no effect. |

### 4.2 GEMM (`cfg_op = 0`)

| Code | Requirement |
|---|---|
| FUNC-010 | `acc[n] = bias[cfg_psel][n] + sum over j in 0..cfg_kb-1 and k in 0..63 of T[cfg_src_a+j][i][k] * W[cfg_wsel+j][k][n]`. |
| FUNC-011 | `dst[i][n] = sat8(RNE(acc[n] * cfg_mult, cfg_shift))` for `n = 0 .. 63`. |

### 4.3 ATTN (`cfg_op = 1`)

Q is slot `cfg_src_a`, K is slot `cfg_src_b`, V is slot `cfg_src_c`.

| Code | Requirement |
|---|---|
| FUNC-020 | Each row shall start with `m = -32768`, `l = 0` and `acc[d] = 0`. |
| FUNC-021 | Row `i` uses keys `j < valid`, where `valid = i+1` if `cfg_causal = 1`, else `S`. |
| FUNC-022 | Keys shall be processed in `nt = ceil(valid / PAR)` tiles in ascending order. Keys `j >= valid` shall not contribute to the maximum or to any sum. |
| FUNC-023 | Each tile shall apply the steps below, in order. |
| FUNC-024 | After the last tile: `rc = floor(2^36 / l)` and `dst[i][d] = sat8(RNE(acc[d] * rc, 36))`. |
| FUNC-025 | After the last tile, `(m, l)` shall be stored as the status of row `i`. |
| FUNC-026 | Status entries of rows `>= S` and the status memory during other operations shall not change. |

Steps of one tile:

1. `score[j] = sum over d of Q[i][d] * K[j][d]`
2. `x[j] = sat16(RNE(score[j] * cfg_mult, cfg_shift))`
3. `m_new = max(m, max over j of x[j])`
4. `r = E(m_new - m)`
5. `e[j] = E(m_new - x[j])`
6. `l = RNE(l * r, 15) + sum over j of e[j]`
7. `acc[d] = RNE(acc[d] * r, 15) + sum over j of e[j] * V[j][d]`
8. `m = m_new`

`x` and `m` are signed fixed-point log2-domain values with 5 fraction bits.

### 4.4 ADD (`cfg_op = 2`)

| Code | Requirement |
|---|---|
| FUNC-030 | `dst[i][d] = sat8(RNE(A[i][d] * cfg_mult + B[i][d] * cfg_mult_b, cfg_shift))`, A = slot `cfg_src_a`, B = slot `cfg_src_b`. |

### 4.5 LN (`cfg_op = 3`)

| Code | Requirement |
|---|---|
| FUNC-040 | For row `x` of slot `cfg_src_a`: `sum = sum of x[d]`, `c[d] = 64*x[d] - sum`, `var = sum of c[d]^2`. |
| FUNC-041 | `r = floor(sqrt(var * 256))`. |
| FUNC-042 | `rc = floor(2^36 / r)`. If `r = 0`, `rc = 0`. |
| FUNC-043 | `z[d] = RNE(c[d] * rc, 19)`. `z` has 10 fraction bits. |
| FUNC-044 | `dst[i][d] = sat8(RNE(z[d] * gamma[cfg_psel][d] + bias[cfg_psel][d], cfg_shift))`. |

### 4.6 GELU (`cfg_op = 4`)

For each element `x` of slot `cfg_src_a`:

| Code | Requirement |
|---|---|
| FUNC-050 | `a = min(abs(x), cfg_gelu_b)`, with `abs(-128) = 128`. |
| FUNC-051 | `p = cfg_gelu_k - (cfg_gelu_b - a)^2`. `p` may be negative. |
| FUNC-052 | `y = x * (cfg_gelu_k + sign(x) * p)`, with `sign(0) = 0`. |
| FUNC-053 | `dst = sat8(RNE(y * cfg_mult, cfg_shift))`. |

### 4.7 Microarchitecture

This section is informative. Internal signals are not an interface and are not verified directly.

- `PAR` dot-product units, each with 64 multipliers and an adder tree, shared by GEMM and the attention score step.
- One attention update unit for the 64 accumulators.
- One exp2 function, used for `r` and `e[j]`.
- One sequential divider (37 cycles) and one sequential integer square root (20 cycles).
- One FSM: IDLE, then the phases of the selected operation repeated per row, then DONE.

## 5. Numerics

| Code | Requirement |
|---|---|
| NUM-001 | All tensor and weight elements are INT8 two's complement. |
| NUM-002 | All intermediate results shall be exact. Precision is lost only in `floor`, `RNE`, `sat8` and `sat16` as written in section 4. |
| NUM-003 | `E(u)` for `u >= 0`: `ip = floor(u / 32)`, `fp = u mod 32`. `E = 0` if `ip >= 17`, else `E = RNE(LUT[fp], ip)`. |
| NUM-004 | `LUT` shall hold the 32 values of the table below. |

`E(u)` approximates `2^15 * 2^(-u/32)`.

| fp | LUT | fp | LUT | fp | LUT | fp | LUT |
|---|---|---|---|---|---|---|---|
| 0 | 32768 | 8 | 27554 | 16 | 23170 | 24 | 19484 |
| 1 | 32066 | 9 | 26964 | 17 | 22674 | 25 | 19066 |
| 2 | 31379 | 10 | 26386 | 18 | 22188 | 26 | 18658 |
| 3 | 30706 | 11 | 25821 | 19 | 21713 | 27 | 18258 |
| 4 | 30048 | 12 | 25268 | 20 | 21247 | 28 | 17867 |
| 5 | 29405 | 13 | 24726 | 21 | 20792 | 29 | 17484 |
| 6 | 28774 | 14 | 24196 | 22 | 20347 | 30 | 17109 |
| 7 | 28158 | 15 | 23678 | 23 | 19911 | 31 | 16743 |

Informative bounds, sufficient for exact results:

| Value | Bound |
|---|---|
| GEMM `acc` | 33 bits signed |
| `score[j]` | magnitude <= 2^20 |
| `l` | 32768 to 2^21 after the first tile, so division by zero cannot occur |
| Attention `acc[d]` | 30 bits signed |
| `var * 256` | below 2^40 |
| `r`, `rc` in LN | `r` below 2^20, `rc` below 2^27 |
| GELU `y * cfg_mult` | magnitude below 2^46 |

## 6. Host-side constants

This section is informative. `s_q`, `s_k`, `s_x`, `s_y` are real quantization scales.

| Operation | Guidance |
|---|---|
| ATTN | `cfg_mult / 2^cfg_shift = s_q * s_k * 32 / (sqrt(64) * ln 2)`. The output has the scale of V |
| LN | `gamma = round(g * 2^shift / (s_y * 1024))`, `bias = round(beta * 2^shift / s_y)` |
| GELU | `b` is about `1.769 * sqrt(2) / s_x`, `k` is about `(sqrt(2) / s_x)^2 / 0.2888` |

## 7. Timing

### 7.1 Cycle numbering and sampling

- A signal "in cycle c" is its value at the rising edge that ends cycle c. All ports use this convention.
- **At each rising edge, sample all ports before any register updates caused by that edge. A request sampled at edge E produces a response sampled at edge E+L.**
- "Sampled at edge E" is the value just before edge E. It does not include updates caused by edge E.
- Cycle 0 is the cycle of an accepted start. It ends at edge `E0`. `Ec` is the c-th edge after `E0`.
- The testbench and SVA shall sample the value before the edge (mid-cycle negedge, or preponed values).
- Cycle numbers are defined by this section. They shall not be inferred from waveforms.

L is `T_end + 1` for `done` after a valid start, 1 for `done` after an invalid start, and 1 for read data.

### 7.2 Latency

| Code | Operation | `T_end` |
|---|---|---|
| TIM-001 | GEMM | `S * (cfg_kb * (1 + 64/PAR) + 2)` |
| TIM-002 | ATTN | sum over `i` in 0..S-1 of `40 + 4 * ceil(valid_i / PAR)` |
| TIM-003 | ADD | `3 * S` |
| TIM-004 | LN | `62 * S` |
| TIM-005 | GELU | `4 * S` |

| Code | Requirement |
|---|---|
| TIM-006 | For a valid configuration, `busy` shall be 1 in cycles 1..T_end. In cycle `T_end+1`, `done = 1`, `busy = 0`, `err = 0`. The cycle shall match exactly. |
| TIM-007 | `done` shall be 1 for exactly one cycle per operation. `err` shall be 0 whenever `done` is 0. |
| TIM-008 | `cfg_*` shall be sampled only at the edge of an accepted start. |
| TIM-009 | `start` while `busy = 1` shall be ignored. |
| TIM-010 | Writes while `busy = 1` shall be ignored. |
| TIM-011 | Writes on the tensor, weight and parameter ports while `busy = 0` shall take effect, independently of `start` and of the validity of the configuration. This includes the `done` cycle and the cycle of an accepted start. An operation started in that cycle shall use the new data. |
| TIM-012 | For `t_rd_en` or `st_rd_en` sampled at edge E with `busy = 0` and `rst_n = 1`, the read data shall be valid when sampled at edge E+1, provided `rst_n = 1` at E+1. The two read ports are independent. |
| TIM-013 | Read data is undefined for a read issued while `busy = 1`, and in any cycle that does not follow a read. |
| TIM-014 | A tensor read and a tensor write to the same address at the same edge: the read shall return the previous content. |

`T_end` depends on run-time values. SVA `##N` needs a constant delay, so a check of TIM-006 shall use a cycle counter or equivalent.

### 7.3 Schedule per row

This section is informative. It shows one schedule that meets section 7.2. Cycle offsets start at 0 for each row. Rows are processed in ascending order and follow each other with no gap. Row 0 offset 0 is cycle 1.

| Operation | Offsets | Action |
|---|---|---|
| GEMM, chunk `j` | `j*(1+64/PAR)` | Read row of slot `src_a+j` |
| | next `64/PAR` cycles | Multiply-accumulate, `PAR` columns per cycle |
| GEMM, end | 2 cycles | Bias and multiply; round, saturate, write row |
| ATTN | 0 | Read Q row |
| ATTN, tile `t` | `1+4t` to `4+4t` | Scores; scale and maximum; exp2; update `l` and `acc` |
| ATTN, end | `1+4nt` to `37+4nt` | Divide |
| | `38+4nt` | Multiply by `rc` |
| | `39+4nt` | Round, saturate, write row and status |
| ADD | 0, 1, 2 | Read; compute; write |
| LN | 0, 1 | Read; `sum`, `c`, `var` |
| | 2 to 21 | Square root |
| | 22 to 58 | Divide |
| | 59, 60, 61 | `z`; gamma and bias; round, saturate, write |
| GELU | 0, 1, 2, 3 | Read; polynomial; multiply; round, saturate, write |

### 7.4 Normal operation

ADD with S = 4, so `T_end = 12`. 10 ns clock, `E0` at 100 ns.

| Cycle | Sampled at | `start` | `busy` | `done` | Register update after this edge |
|---|---|---|---|---|---|
| 0 | E0, 100 ns | 1 | 0 | 0 | `busy` rises |
| 1 | E1, 110 ns | 0 | 1 | 0 | - |
| 12 | E12, 220 ns | 0 | 1 | 0 | `busy` falls, `done` rises |
| 13 | E13, 230 ns | 0 | 0 | 1 | `done` falls |
| 14 | E14, 240 ns | 0 | 0 | 0 | - |

### 7.5 Invalid configuration

| Cycle | `start` | `busy` | `done` | `err` |
|---|---|---|---|---|
| 0 | 1 (invalid) | 0 | 0 | 0 |
| 1 | 0 | 0 | 1 | 1 |
| 2 | 0 | 0 | 0 | 0 |

### 7.6 Start in the `done` cycle

Let C be a cycle with `done = 1`. C counts as idle. A `start` sampled in C is accepted and C becomes cycle 0 of the new operation. In C, `err` still belongs to the finished operation.

| Cycle | New configuration valid | New configuration invalid |
|---|---|---|
| C | `start=1`, `done=1`, `busy=0` | `start=1`, `done=1`, `busy=0` |
| C+1 | `busy=1`, `done=0` | `busy=0`, `done=1`, `err=1` |

A `start` held high is accepted in every cycle with `busy = 0`. Invalid starts in consecutive cycles give `done = 1` in consecutive cycles.

### 7.7 Reads

| Cycle | `t_rd_en` | `t_rd_addr` | `t_rd_data` |
|---|---|---|---|
| c | 1 | X | - |
| c+1 | 1 | Z | Row X |
| c+2 | 0 | - | Row Z |

The status port behaves the same way. A read in the `done` cycle returns the final result.

## 8. Errors and reset

| Code | Requirement |
|---|---|
| ERR-001 | A configuration is invalid if `cfg_op > 4`, `cfg_s = 0` or `cfg_s > 64`. |
| ERR-002 | A GEMM configuration is also invalid if `cfg_kb = 0`, `cfg_kb > 4`, `cfg_src_a + cfg_kb > 16` or `cfg_wsel + cfg_kb > 16`. |
| ERR-003 | An ATTN configuration is also invalid if `cfg_dst = cfg_src_b` or `cfg_dst = cfg_src_c`. |
| ERR-004 | For an invalid configuration the DUT shall not compute, the rejected operation shall not change any memory, `busy` shall stay 0 and the response shall be as in 7.5. Host writes follow TIM-011. |
| RST-001 | While `rst_n = 0`, `busy`, `done` and `err` shall be 0 and `start` shall be ignored. |
| RST-002 | A reset during an operation shall abort it. No `done` shall be issued for it. |
| RST-003 | After an abort, the contents of the tensor, weight, parameter and status memories are undefined. The host shall reload them. |
| RST-004 | A reset while idle shall keep the memory contents. |
| RST-005 | The first rising edge with `rst_n = 1` may accept a start. |
| RST-006 | The host shall not assert any write enable while `rst_n = 0`. |
| RST-007 | Read data is undefined if `rst_n = 0` at the request edge or at the response edge. Verification shall not check it. |

Reset during operation:

| Cycle | `rst_n` | `busy` | `done` | Note |
|---|---|---|---|---|
| a-1 | 1 | 1 | 0 | Running |
| a | 0 | 0 | 0 | Aborted at once (asynchronous) |
| a+1 | 1 | 0 | 0 | A start may be accepted |

Reading memory that was never written returns unknown data. The host shall write every location that an operation reads. Keys `j >= valid` and rows `>= S` are not read for any result, so unknown data there shall not reach a result (NUM-005).

| Code | Requirement |
|---|---|
| NUM-005 | Unknown contents of tensor rows `>= S` shall not reach any result or status value. |

## 9. Controllability and observability

| Code | Feature | Method through the top-level ports |
|---|---|---|
| OBS-001 | exp2 | ATTN with S = 2: `l = 32768 + E(u)`, with `u` set through K, `cfg_mult` and `cfg_shift` |
| OBS-002 | Score scaling and maximum | Read `st_rd_m` |
| OBS-003 | Rescaling | ATTN with more than one tile and a rising maximum; read `m`, `l` and the output |
| OBS-004 | GELU | All 256 input values, read the tensor |
| OBS-005 | Square root and divider | LN and ATTN with chosen rows (constant, extreme), read the tensor |
| OBS-006 | Latency | Measure the `done` cycle |

## 10. Implementation constraints

| Code | Requirement |
|---|---|
| CON-001 | The RTL shall be synthesizable, parameterized and free of unintended latches. |
| CON-002 | The RTL shall compile on Verilator and on Questa Altera Starter FSE, and shall pass `-Wall` lint, for `PAR` = 8 and 16. |
| CON-003 | Verification shall not depend on UVM, `randomize`, `covergroup`, `program` blocks or DPI. |
| CON-004 | Memories and datapath registers need no reset. |

## 11. Acceptance criteria and deliverables

| Deliverable | Acceptance |
|---|---|
| RTL | Top module matches section 3; lint and compile clean for `PAR` = 8 and 16; basic RTL tests pass |
| DV | Bit-accurate golden model; testbench and SVA cover every requirement code; regression passes for `PAR` = 8 and 16 |

A floating-point comparison is a sanity check only. It is not a pass/fail criterion.

## 12. Out of scope

Backpressure, soft abort, DMA, multi-head in hardware, key/value cache, dropout, zero-points, data widths other than INT8, batching.

## Appendix A: Worked examples

Elements that are not listed are 0. Latency values are for `PAR = 8`.

### A.1 ATTN with two tiles

S = 16, `cfg_causal = 0`, `cfg_mult = 32`, `cfg_shift = 0`. For all rows `i`: `Q[i][0] = 1`. `K[j][0]` is 3 for `j < 8` and 5 for `j >= 8`. `V[j][0]` is 10 for `j < 8` and 30 for `j >= 8`.

| Tile | `x` | `m_new` | `r` | `l` | `acc[0]` |
|---|---|---|---|---|---|
| 0 | 96 | 96 | 0 | 262144 | 2621440 |
| 1 | 160 | 160 | 8192 | 327680 | 8519680 |

`rc = 209715`. Every row: `dst[i][0] = 26`, other lanes 0, `m = 160`, `l = 327680`. `T_end = 768`, `done` in cycle 769.

### A.2 ATTN causal

Same data with `cfg_causal = 1`. `dst[i][0]` for rows 0 to 15: 10, 10, 10, 10, 10, 10, 10, 10, 17, 20, 22, 23, 24, 25, 26, 26. Row 8: `m = 160`, `l = 98304`. `T_end = 736`.

### A.3 ATTN with a fraction

S = 2, `cfg_causal = 0`, `cfg_mult = 16`, `cfg_shift = 0`, `Q[0][0] = Q[1][0] = 1`, `K[0][0] = 0`, `K[1][0] = 1`, `V[0][0] = 100`.

`x = (0, 16)`, `m = 16`, `e = (E(16), E(0)) = (23170, 32768)`, `l = 55938`, `acc[0] = 2317000`, `rc = 1228493`, `dst[i][0] = 41`. `T_end = 88`, `done` in cycle 89.

### A.4 LN

Row: lanes 0 to 31 are 10, lanes 32 to 63 are -10. All `gamma = 64`, `bias = 0`, `cfg_shift = 10`.

`sum = 0`, `c = +640 / -640`, `var = 26214400`, `r = 81920`, `rc = 838860`, `z = +1024 / -1024`. Lanes 0 to 31 give 64, lanes 32 to 63 give -64. `T_end = 62*S`.

### A.5 GELU

`cfg_gelu_b = 80`, `cfg_gelu_k = 7092`, `cfg_mult = 37`, `cfg_shift = 19`.

| `x` | `y` | `dst` |
|---|---|---|
| 32 | 380160 | 27 |
| -32 | -73728 | -5 |
| 0 | 0 | 0 |

`T_end = 4*S`.

### A.6 GEMM

`cfg_kb = 1`. `A[i][k] = 1` for all `k`. Column 0 of the weight slot is all 1, the other columns are 0. `bias[0] = 36`, other biases 0, `cfg_mult = 1`, `cfg_shift = 1`.

`acc[0] = 100`, `dst[i][0] = 50`, other lanes 0. `T_end = 11*S`.

### A.7 ADD

`cfg_mult = cfg_mult_b = 1`, `cfg_shift = 1`.

| A | B | `dst` |
|---|---|---|
| 5 | 2 | 4 (3.5 to even) |
| -3 | -2 | -2 (-2.5 to even) |
| 100 | 100 | 100 |
| 127 | 127 | 127 |

`T_end = 3*S`.

## Appendix B: One transformer block (informative)

Pre-norm block with S = 64. `x` is in slot 0.

| Step | Operation | Source slots | Destination | Weight slots |
|---|---|---|---|---|
| 1 | LN | 0 | 1 | - |
| 2-4 | GEMM (Q, K, V) | 1 | 2, 3, 4 | 0, 1, 2 |
| 5 | ATTN | 2, 3, 4 | 5 | - |
| 6 | GEMM (output projection) | 5 | 6 | 3 |
| 7 | ADD | 0, 6 | 7 | - |
| 8 | LN | 7 | 8 | - |
| 9-12 | GEMM (first FFN layer) | 8 | 9, 10, 11, 12 | 4, 5, 6, 7 |
| 13-16 | GELU | 9 to 12 | in place | - |
| 17 | GEMM, `cfg_kb = 4` (second FFN layer) | 9 to 12 | 13 | 8 to 11 |
| 18 | ADD | 7, 13 | 14 | - |

With `PAR = 8` and no causal mask, the sum of `T_end` over the 18 operations is 22016 cycles.

## Appendix C: Requirement summary

| Group | Codes |
|---|---|
| Interface | IF-001 to IF-004 |
| Function | FUNC-001 to FUNC-005, FUNC-010, FUNC-011, FUNC-020 to FUNC-026, FUNC-030, FUNC-040 to FUNC-044, FUNC-050 to FUNC-053 |
| Numerics | NUM-001 to NUM-005 |
| Timing | TIM-001 to TIM-014 |
| Errors | ERR-001 to ERR-004 |
| Reset | RST-001 to RST-007 |
| Observability | OBS-001 to OBS-006 |
| Constraints | CON-001 to CON-004 |

The parameter table, port table (section 3) and the LUT (section 5) are also normative.