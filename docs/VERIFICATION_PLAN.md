# INT8 Transformer Block Engine Verification Plan

| Field | Value |
|---|---|
| DUT | `xfmr_block_top` |
| Specification | [XFMR-SPEC 1.1](SPEC.md), frozen 2026-12-28 |
| Revision | 1.1 |
| Status | Implementation baseline. Sign-off requires closure under §10. |
| Keywords | Shall, shall not, should and may use [RFC 2119](https://www.rfc-editor.org/rfc/rfc2119) meanings. |

| Revision | Date | Scope |
|---|---|---|
| 1.0 | 2026-12-29 | Requirement, stimulus, checker and coverage baseline. |
| 1.1 | 2026-12-29 | Apply host writes on invalid starts and verify rows by address after completion. |

## 1. Introduction

| Item | Directive |
|---|---|
| Goal | Verification shall establish bit-exact results and cycle-exact port behavior for both PAR values. |
| Scope | Verification shall exercise all five operations, memory transactions, invalid configuration, reset and the complete Appendix B sequence. |
| Authority | The frozen XFMR-SPEC 1.1 shall define expected behavior. |
| Exclusions | §12 features and synthesis, STA, formal, gate-level, power-aware and FPGA verification are outside this environment. |
| References | The supplied SystemVerilog testbench template shall govern layout and message conventions. Testpoint organization follows the public [OpenTitan GPIO plan](https://opentitan.org/book/hw/ip/gpio/data/gpio_testplan.html) and [OpenTitan DV methodology](https://github.com/lowRISC/opentitan/blob/master/doc/contributing/dv/methodology/README.md). |

## 2. DUT and verification environment

| Component | Directive |
|---|---|
| DUT | Each simulation shall elaborate one `xfmr_block_top` at PAR 8 or 16. Compile the production file list `rtl/rtl.f`. |
| Testbench | `dv/tb_top.sv` shall use flat tasks, one negedge sampler and a transaction scoreboard. `+TEST`, `+SEED` and `+CFG` shall identify every run. |
| Stimulus | Each test shall start from reset. Random-lite tests shall use seeded `$urandom` and weighted legal values. Poison inputs during busy and vary idle gaps. |
| Scoreboard | Compare all defined outputs at the specified cycle using four-state equality. Read every known tensor and status location in integrity cases. Infer weight and parameter preservation through GEMM and LN probes. |
| Reference model | Python shall produce write stimuli and expected output vectors without RTL source dependencies. |
| Assertions | One black-box checker shall sample DUT pins at posedge. A second instance shall sample corrupted pins during checker self-test. Both shall count assertion attempts, passes and failures. |
| Coverage | Runtime counters shall track port events. Python shall classify datapath values and merge coverage for executed and checked vectors. |
| Isolation | The environment shall use public ports exclusively. Compilation shall use the supplied file list. |
| Undefined values | Scoreboard and SVA shall mask read data outside its validity window. Ignore post-abort contents until reloaded. Output X/Z checks shall apply to defined outputs only. |
| Technologies | Plain SystemVerilog, Python/pytest and manual counters shall implement the environment. Use file I/O for vectors, loops for constraints and antecedent counters for vacuity. |
| Diagnostics | Each failure shall record test, seed, configuration, address or lane, spec cycle, expected, observed and spec section. A failed run shall be repeated with waveforms. |

### Environment findings

| Item | Finding or qualification |
|---|---|
| RTL file list | `rtl/rtl.f` supplies the compile order and uses repository-relative paths. The runner resolves those paths in a generated list under `sim_out`. |
| Questa | Questa Altera Starter FPGA Edition 2025.2 compiles RTL with `+cover=sbft`, elaborates both PAR values and passes DV lint. The local license permits one active simulator session. |
| Verilator | Verilator 5.054 passes `-Wall` lint for both PAR values through the production file list. |
| Python | MSYS2 UCRT64 Python imports pytest, NumPy and PyTorch 2.15.0. |
| Testbench template | The workspace-local copy is absent. The supplied template at `D:/Projects/HW/(System)Verilog-docs/tb_template_systemverilog.md` applies. |
| License limits | No UVM, constrained-random constructs, covergroups, program blocks or DPI/DPI-C. |
| Assertions | A standalone Questa probe exercised A01–A14 with normal and corrupted pin samples for both PAR values. Integrated mutation runs require the DUT. The plan uses basic `assert property` and procedural counters. |
| Code coverage | Try Questa `vlog +cover` and `vsim -coverage`. If the license refuses, try `verilator --coverage` through the file list. Collect only summary percentages. Record “no code coverage” if both paths are unavailable. |

## 3. Traceability matrix

A dash denotes a datapath comparison, a build check or a documented observability limit. Each coverage family shall have one required bin per listed subcase and applicable configuration. T16 is a build and source-compliance test.

| Requirement or spec row | Check | Test | SVA | Coverage family |
|---|---|---|---|---|
| IF-001 | All 512 lane bits and row/slot endpoints | T01 | A11,A13 | tensor_layout |
| IF-002 | Weight column ordering, signed lanes, slot and column endpoints | T02 | — | weight_layout |
| IF-003 | Write gamma and bias together, isolate adjacent entries | T02,T06,T10 | — | param_pair |
| IF-004 | ATTN writes status, other operations preserve it | T03,T13,T14 | A12 | status_writer |
| FUNC-001 | Read and compare each row by destination address after completion. | T02,T03,T05,T06,T07,T15 | — | row_identity |
| FUNC-002 | Preserve destination tail and all other slots | T13,T14 | — | tensor_preserve |
| FUNC-003 | GEMM alias each active chunk, ADD alias A/B/both, LN and GELU in place | T02,T05,T06,T07 | — | alias_non_attn |
| FUNC-004 | Overwrite Q in causal and noncausal ATTN | T03 | — | alias_q |
| FUNC-005 | Poison every unused config field independently and jointly | T09,T14 | A03,A05,A06 | unused_fields |
| FUNC-010 | Bias, one to four chunks, signed dot product and wide accumulator | T02 | — | gemm_acc |
| FUNC-011 | GEMM requantization, ties and signed output clamp | T02 | — | gemm_requant |
| FUNC-020 | Initial m/l/acc, repeated rows and operations, min score | T03,T14 | — | attn_init |
| FUNC-021 | Causal prefix and full noncausal keys | T03,T15 | — | attn_mask |
| FUNC-022 | Tile boundaries and ascending tile effect, poison excluded keys | T03,T15 | — | attn_tile |
| FUNC-023 | Eight tile steps, score scale and clamp, maximum, both exp2 paths, l and acc rescale | T03,T04 | — | attn_update |
| FUNC-024 | Integer reciprocal and signed final requantization | T03,T04 | — | attn_normalize |
| FUNC-025 | Both status fields match every completed row | T03,T04,T15 | A12 | status_result |
| FUNC-026 | Status tail and all rows across non-ATTN operations | T13,T14 | — | status_preserve |
| FUNC-030 | Signed weighted sum, rounding and clamp | T05 | — | add_numeric |
| FUNC-040 | Sum, centered lanes and variance, constant and extreme rows | T06 | — | ln_variance |
| FUNC-041 | Exact and inexact square-root floor via output witnesses | T06 | — | ln_sqrt |
| FUNC-042 | Zero norm and reciprocal floor | T06 | — | ln_reciprocal |
| FUNC-043 | Normalization rounding including reachable ties | T06 | — | ln_z |
| FUNC-044 | Signed gamma and bias, final ties and limits | T06 | — | ln_affine |
| FUNC-050 | All input magnitudes, including -128 and b boundaries | T07 | — | gelu_abs |
| FUNC-051 | Negative, zero and positive polynomial cases | T07 | — | gelu_poly |
| FUNC-052 | All three signs and representable extremes of b/k | T07 | — | gelu_sign |
| FUNC-053 | GELU requantization, rounding and saturation | T07 | — | gelu_requant |
| NUM-001 | Sign extension, alternating patterns and walking ones | T01,T02,T05 | A11 | int8_bits |
| NUM-002 | Retain exact products, sums and prescribed rounding only | T02,T03,T04,T05,T06,T07 | — | numeric_edges |
| NUM-003 | Every u=0..575, zero region and maximum score difference | T04 | — | exp_u |
| NUM-004 | All 32 fractions at shifts 0..15 and shift 16 zero/tie boundary | T04 | — | exp_lut_shift |
| NUM-005 | Never-written rows above S and partial tiles cannot contaminate defined values | T08 | A04,A11,A12 | unwritten_tail |
| TIM-001 | GEMM runtime latency per PAR, S and kb | T02,T15 | A05,A06 | lat_gemm |
| TIM-002 | ATTN runtime latency per PAR, S and mask | T03,T04,T15 | A05,A06 | lat_attn |
| TIM-003 | ADD runtime latency | T05,T09 | A05,A06 | lat_add |
| TIM-004 | LN runtime latency | T06,T15 | A05,A06 | lat_ln |
| TIM-005 | GELU runtime latency | T07,T15 | A05,A06 | lat_gelu |
| TIM-006 | Exact busy interval and done/err on T_end+1 | T02,T03,T05,T06,T07,T09 | A03,A05,A06 | valid_timing |
| TIM-007 | No spurious/extended response, error only with done | T09,T11,T12 | A02,A07,A08 | completion_credit |
| TIM-008 | Pin config changes every busy cycle without affecting accepted operation | T09,T14 | A03,A05,A06 | cfg_capture |
| TIM-009 | Ignore every busy-start including last busy edge | T09,T14 | A05,A06,A08 | ignored_start |
| TIM-010 | Ignore tensor, weight and param writes during busy | T10,T14 | A05,A11 | ignored_write |
| TIM-011 | All write ports idle, launch-coincident and done-coincident | T10 | A03,A11,A13 | accepted_write |
| TIM-011 / ERR-004 | Accept tensor, weight and parameter writes alongside a rejected start from idle, valid completion and error completion. Check the old and new tensor values and probe the updated coefficients. | T10 | A07,A11,A13 | invalid_start_write |
| TIM-012 | Independent next-cycle read responses, both enabled, done reads | T01,T09,T10 | A11,A12 | read_response |
| TIM-013 | Busy read and absent request suppress comparison. Read data itself is undefined. | T09,T12 | A11,A12 | read_mask |
| TIM-014 | Same address old tensor word, then new word; different-address control | T01,T10 | A11,A13 | read_write_collision |
| ERR-001 | Illegal opcode 5/6/7 and S 0/65/127, isolate each reason | T11 | A07,A08 | invalid_common |
| ERR-002 | kb 0/5/6/7, src or weight sum >16, include carry and exactly 16 | T02,T11 | A07,A08 | invalid_gemm |
| ERR-003 | Destination aliases K, V or both. Legal alias with Q. | T03,T11 | A07,A08 | invalid_attn |
| ERR-004 | One-cycle error and no operation side effects. Preserve untouched memory and status with or without concurrent host writes. | T10,T11,T13 | A07,A08,A11,A12 | invalid_preserve |
| RST-001 | Asynchronous flags clear, start held through reset | T12 | A01,A09 | reset_flags |
| RST-002 | Abort early, late, pseudo-phase and random active cycles | T12 | A09,A10 | abort |
| RST-003 | Invalidate expectations and reload before a recovery probe | T12 | — | reload |
| RST-004 | Idle reset preserves known contents of all four memories | T12 | A11,A12 | idle_preserve |
| RST-005 | First eligible rising edge accepts a start | T12 | A03,A07,A10 | reset_relaunch |
| RST-006 | Agent keeps all writes low during reset | T12 | A14 | reset_host |
| RST-007 | Reset at request or response masks both read comparisons | T12 | A11,A12 | reset_read_mask |
| OBS-001 | S=2, Q lane 0=1 and two K lane values separated by u using up to 64 products; l−32768=E(u) | T04 | A12 | exp_status |
| OBS-002 | Score rounding/clipping and max through m | T03,T04 | A12 | score_status |
| OBS-003 | Rising maximum across two or more tiles. Compare m/l/tensor. | T03 | A11,A12 | rescale_probe |
| OBS-004 | All 256 inputs through tensor readback | T07 | A11 | gelu_input |
| OBS-005 | ATTN and LN floor witnesses through final tensors | T03,T06 | A11 | quotient_probe |
| OBS-006 | Measure sampled done cycle | T09,T15 | A06 | done_cycle |
| CON-001 | Elaborate both PAR values and lint latches. Synthesizability requires out-of-scope synthesis evidence. | T16 | — | build_latch |
| CON-002 | Questa compile and Verilator -Wall lint for both PAR values | T16 | — | build_tool_par |
| CON-003 | Source compliance check for excluded DV constructs | T16 | — | dv_compliance |
| CON-004 | Idle preservation, no assumptions about post-abort internals | T12 | — | memory_reset_contract |
| §3.1–3.2 | Both PAR values, named ports, widths, lane slices, unsigned configs and signed payloads | T01,T02,T03,T06,T16 | A01,A04,A11,A12 | port_contract |
| §7.1 | Start edge E0 and latency convention on every edge | T09 | A03,A05,A06,A11,A12 | edge_mapping |
| §7.4 c=0,1,12,13,14 | ADD S=4 exact normal trace, one bin per row | T09 | A03,A05,A06,A08 | normal_row |
| §7.5 c=0,1,2 | Invalid trace, one bin per row | T11 | A07,A08 | invalid_row |
| §7.6 C and C+1 | Valid→valid, valid→invalid, invalid→valid, invalid→invalid, held start | T09,T11 | A03,A05,A06,A07,A08 | done_overlap |
| §7.7 c,c+1,c+2 | Pipelined reads on each port, simultaneous reads and read on done | T01,T10 | A11,A12 | read_row |
| §8 a−1,a,a+1 | Busy before abort, flags clear before edge a, recovered idle or accepted start | T12 | A01,A09,A10 | abort_row |
| §7.3 GEMM chunk fetch | Reset at `j*(1+64/PAR)` for the first and final chunks. | T12 | A09,A10 | reset_offset |
| §7.3 GEMM chunk MAC | Reset in each selected MAC interval after the fetch offset. | T12 | A09,A10 | reset_offset |
| §7.3 GEMM final two cycles | Reset at both final offsets. | T12 | A09,A10 | reset_offset |
| §7.3 ATTN offset 0 | Reset at the first busy sample relative to Q fetch. | T12 | A09,A10 | reset_offset |
| §7.3 ATTN offsets 1+4t..4+4t | Reset at all four offsets of a tile. | T12 | A09,A10 | reset_offset |
| §7.3 ATTN offsets 1+4nt..37+4nt | Reset at the beginning, middle and end of the divider interval. | T12 | A09,A10 | reset_offset |
| §7.3 ATTN offsets 38+4nt and 39+4nt | Reset at the reciprocal-multiply and result/status write offsets. | T12 | A09,A10 | reset_offset |
| §7.3 ADD offsets 0..2 | Reset at each of the three offsets. | T12 | A09,A10 | reset_offset |
| §7.3 LN offsets 0 and 1 | Reset at both read and statistics offsets. | T12 | A09,A10 | reset_offset |
| §7.3 LN offsets 2..21 | Reset at the beginning, middle and end of the square-root interval. | T12 | A09,A10 | reset_offset |
| §7.3 LN offsets 22..58 | Reset at the beginning, middle and end of the divider interval. | T12 | A09,A10 | reset_offset |
| §7.3 LN offsets 59,60,61 | Reset at each normalization, affine and write offset. | T12 | A09,A10 | reset_offset |
| §7.3 GELU offsets 0..3 | Reset at each of the four offsets. | T12 | A09,A10 | reset_offset |
| Appendix A.1–A.7 | Each example and applicable published intermediate values in pytest | T02,T03,T04,T05,T06,T07 | A06 | example |
| Appendix B steps 1–18 | No host tensor copies between stages, compare every result and status | T15 | A05,A06,A11,A12 | block_step |

## 4. Test plan

| ID | Name | Objective | Stimulus | Checks | Requirements | Seeds per PAR |
|---|---|---|---|---|---|---|
| T01 | Memory pins | Establish tensor lane and read-port contract | All-zero, all-one, alternating and walking-one payloads. Walk 1024 tensor addresses. Seed status with ATTN. Read separately/together at consecutive edges and collide reads with writes. | Check old and new words and status at E+1. | IF-001, NUM-001, TIM-012–014 | 1 |
| T02 | GEMM | Cover accumulation, packing and requantization | Appendix A.6. Sweep kb=1..4 and S=1,64. Use distinct column signatures, end slots, signed INT8 and 32-bit bias extrema. Alias each chunk. | Every lane, no unintended writes, exact runtime latency. | IF-002–003, FUNC-001–003, FUNC-010–011, NUM-001–002, TIM-001 | 1 |
| T03 | ATTN | Verify tiled arithmetic and masking | Appendix A.1–A.3. For both mask settings use S=1,2,PAR−1,PAR,PAR+1,2PAR−1,2PAR,2PAR+1,63,64. Exercise rising, unchanged and initially minimum max, both score saturation directions, signed values and Q aliasing. Place poison in future causal keys. | Compare tensor, m, l, preserved slots and entries, and timing. | IF-004, FUNC-004, FUNC-020–026, NUM-002, TIM-002, OBS-002–003, OBS-005 | 1 |
| T04 | Exp2 sweep | Make every LUT value and shift observable | S=2 and Q lane pattern of ones. Encode u=0..575 in two K dot products at multiplier 1, shift 0. Add u=65535 via saturated scores. Use distinct V patterns. | Recover E(u) through status l for both rows. Check tensor, maximum and timing. | FUNC-023–025, NUM-003–004, OBS-001–002 | 1 |
| T05 | ADD | Verify residual arithmetic and aliases | Appendix A.7. Signed ties on both sides of even and odd quotients, below/above half, exact, saturation at and past endpoints, shifts 0 and 63, both multipliers 0 and max. Alias A/B/both. Sweep S=1,4,64. | Every output lane, timing and source preservation where applicable. | FUNC-001–003, FUNC-030, NUM-001–002, TIM-003 | 1 |
| T06 | LN | Check normalization and affine quantization | Appendix A.4. Constant 0, −128, 127 and nonzero middle rows. Extremal split, single outlier, imperfect square, signed min/max gamma/bias and zero gamma. Bias and gamma isolate reciprocal and z differences. | Exact integer outputs, retained slots, timing and affine pairing. | IF-003, FUNC-001–003, FUNC-040–044, NUM-002, TIM-004, OBS-005 | 1 |
| T07 | GELU | Sweep signed input domain and constants | Appendix A.5. Sweep −128..127 under nominal parameters and b=0,1,127,128,1023 with k=0,1,max as applicable. Select unsaturated witnesses on each sign and negative p. | Each input bin, exact lanes, in-place use and timing. | FUNC-001–003, FUNC-050–053, NUM-002, TIM-005, OBS-004 | 1 |
| T08 | Unwritten rows | Detect accidental propagation of uninitialized bytes | Fresh simulation. Initialize only rows read by each operation. Use a partial ATTN tile followed by causal and noncausal cases. Do not prefill unused rows. | All defined lanes/status known and exact. | NUM-005, FUNC-021–022 | 1 |
| T09 | Protocol timeline | Verify edge alignment, reference snapshot and back-to-back | Reproduce §7.4. Issue valid and invalid starts on completion cycles. Hold start through busy and idle. Poison configuration and assert read enables while busy. | Check every control sample and both read masks. | TIM-006–009, TIM-012–013, FUNC-005, OBS-006 | 1 |
| T10 | Write arbitration | Distinguish ignored writes from accepted writes at boundaries | Drive all three write ports during idle, accepted valid and invalid starts, last busy and done. Include invalid launches from idle, valid completion and error completion. Use same/different tensor read addresses. Probe weight and parameter writes independently through GEMM and LN. | Check data versions, preservation of untouched entries and exact error timing. | IF-003, TIM-010–014, ERR-004 | 1 |
| T11 | Reject and recover | Check all invalid predicates and error trains | Isolate each §8 predicate, combine multiple reasons, test nearest legal cases. Chain errors and valid operations on done. Read/sense preserved memories. | One response per accepted request, busy low during invalid response, no memory side effects. | ERR-001–004, TIM-007, §7.5–7.6 | 1 |
| T12 | Reset and reload | Cover port-visible behavior during idle and active reset | Assert initial and inter-operation reset. Abort each operation at first/last busy, row boundaries and §7.3 offsets, including LN square root/divider and ATTN divider offsets. Randomize abort offset. Reset at pending read request/response. | Asynchronous flags, memory preservation when idle, discarded read expectations, reload and first-edge launch. Observe beyond aborted deadline. | RST-001–007, CON-004, §8 reset rows | 10 minimum |
| T13 | State integrity | Detect any off-target writes | Fill all tensor locations and seed all status entries. Run shorter operations with sentinels and an invalid sequence. | Read all 1024 tensor words and all 64 status entries for each case. | IF-004, FUNC-002, FUNC-026, ERR-004 | 1 |
| T14 | Mixed soak | Stress shared state and transition pairs | At least 100 mixed operations per seed. Use weighted corners, randomized ordering and idle gaps, ignored writes and starts, valid aliases and invalid recovery. Drive all 25 ordered operation pairs across the suite. | Score all results, status and known untouched memory. | FUNC-002, FUNC-005, FUNC-026, TIM-007–011, ERR-004 | 10 minimum |
| T15 | Transformer block | Verify all Appendix B stages at S=64 | Drive LN, three projections, ATTN, output projection, residual, LN, four FFN projections, four in-place GELUs, four-chunk GEMM and final ADD. | Compare every intermediate and final row, status, stage latency and cumulative latency derived from §7.2. | FUNC-001–004, TIM-001–006, Appendix B | 1 |
| T16 | Build qualification | Verify both tool paths and DV restrictions | Compile and elaborate both PAR values, lint through the file list and check verification sources. | Report compile, lint and tool/license limits. | CON-001–003, §3 | N/A |

## 5. Assertion plan

| ID | Property | Requirements |
|---|---|---|
| A01 | Reset low at rising sample implies busy, done and err are zero. | RST-001 |
| A02 | Without reset, err requires done and busy excludes done. | TIM-006–007 |
| A03 | An accepted valid start enters busy at the following sample, unless interrupted by reset. Apply on an earlier completion and the first released edge. | TIM-006, TIM-008, TIM-011, RST-005 |
| A04 | Flags are known from reset onward. Enabled defined tensor/status responses are known. | NUM-005, §3 |
| A05 | Port-derived count of 1..T_end requires busy high and done/err low throughout. | TIM-001–006, TIM-008–010 |
| A06 | Port-derived T_end+1 requires done high, busy/err low and bounded completion for every accepted valid start. | TIM-001–006, OBS-006 |
| A07 | An accepted invalid start requires busy low, done and err high at E+1 unless reset intervenes. | ERR-001–004, RST-005 |
| A08 | Outside an expected completion slot, done and err are zero. Consecutive invalid starts provide separate completion credits. | TIM-007, TIM-009, ERR-004 |
| A09 | At the mid-cycle asynchronous reset check, control outputs have cleared before the next rising edge. | RST-001–002 |
| A10 | Reset cancels completion credit and allows first-edge relaunch. No canceled response may appear. | RST-002, RST-005 |
| A11 | Qualified tensor read at E shall match the port-derived expected known word at E+1. Ignore response when request or response is reset. Model host writes only on idle samples. Invalidate changed rows until re-established by checks. | IF-001, TIM-010–014, RST-004, RST-007 |
| A12 | Qualified status read at E shall have known m and l at E+1 for a known entry. Use observable fingerprints for unchanged entries seeded by previous checked reads. | IF-004, FUNC-025–026, TIM-012–013, RST-004, RST-007 |
| A13 | Same-edge same-address collision on a known tensor word shall return the pre-write word. | TIM-011, TIM-014 |
| A14 | All three host write enables shall stay low while reset is asserted. | RST-006 |

A01, A09 and A14 shall explicitly sample reset. Operation checks shall use asynchronous reset cancellation and suppress stale history after reset. Read checkers shall condition on values at the two sampled edges per §8. The port checker shall retain the tensor old word before applying an accepted write. Datapath comparisons shall remain in the independent scoreboard. Prove each assertion with one failing corrupted-pin case. Prove each scoreboard comparison kind with one intentionally corrupted expectation. Credit self-test only if the intended checker fires.

## 6. Coverage plan

| Family | Required bins and crosses | Evidence |
|---|---|---|
| Traceability | Each family in §3 shall enumerate its distinct stimulus subcases and applicable PAR values. | Machine-readable manifest and check of every spec code. |
| Operation and values | PAR × operation × source-A row class × reachable output class. A zero row has all lanes zero. A boundary row contains −128 or 127. An ordinary row has another nonzero pattern. Classify the final RNE and saturation separately. Track sign and remainder for each rounding site. | Python trace with coverage credit tied to scored vector. |
| Rounding sites | GEMM requant, ATTN score, exp2, ATTN l rescale, signed acc rescale, ATTN final, ADD, LN z, LN affine and GELU final. Use directed witnesses or search legal operands for reachable ties. | Site, quotient parity, sign, remainder and output observation. |
| Exhaustive | 256 GELU values per PAR. Every u=0..575 and 65535 per PAR. Cross LUT fraction with ip=0..16 and count cutoff ip=17. | Status and tensor scoreboard. |
| Timing | PAR × operation × latency class, §7 table row, done overlap class, idle/busy/read/write arbitration and reset-relative offset. Cross invalid-start writes by port and preceding sample context (idle, valid completion, error completion). | Sampled port counters and scored write probes. |
| Transition | PAR × previous valid operation × next valid operation for all 25 ordered pairs. | Accepted starts. |
| Config and state | Field endpoints, invalid reason, S/kb and tile boundaries, aliases, isolated unused fields, known versus unwritten memory. | Port counters and observed outcomes. |
| Assertions | Per label and PAR, count antecedent attempts, passes, failures and mutation detection. | Checker counters. |
| Code | Per-configuration line, branch, toggle and FSM summaries where the tools support them. | Tool summaries. |

| Excluded bin or observation | Reason |
|---|---|
| Tie with zero shift | No bits are discarded. |
| Negative rounding at unsigned l and exp2 sites | Their operands are nonnegative. |
| Nonzero E at ip≥16 | At ip=16 every LUT value is at most half and rounds to zero. At ip≥17 the function returns zero directly. |
| Individual u=576..65534 bins | The exhaustive cutoff tile covers u=544..575. The maximum representable score difference supplies the far-end zero witness. The remaining values follow the same unconditional cutoff. |
| Nonzero or inexact GELU output for zero source rows | The GELU polynomial is multiplied by the input lane x, which is zero for every lane in this class. |
| ATTN final saturation | In a tile, the independent RNE steps can increase the excess above `127*l` by at most 64 and below `-128*l` by at most 64.5. Across at most eight tiles the excess is at most 516. With `l >= 32768`, the normalized excess is below half an INT8 unit. The floored reciprocal cannot increase the magnitude. |
| Undefined read data and post-abort memory | The specification imposes no data value. Exercise the mask and reload paths. |
| Internal pipeline events and exact intermediate values | Ports expose end results and status. Internal timing and proof of every intermediate are unavailable. |
| Additional unreachable crosses | Record a mathematical or configuration-reachability argument per exclusion. A missed stimulus is a hole. |

The goal shall be 100% of required functional bins. The merge shall list missing bins and documented exclusions. An assertion with no applicable antecedent shall remain open unless a justified exclusion applies.

## 7. Reference model and cross-validation

| Area | Directive |
|---|---|
| Arithmetic | Use unbounded signed integers with explicit RNE, clamping, integer floor division and integer square root. Preserve exact intermediate precision. |
| State | Model tensor words, weight columns, parameter pairs and ATTN status. Use knownness separately from data. Apply writes before an accepted valid start and snapshot old content for a concurrent tensor read. |
| Attention | Keep exact per-tile m, l and signed accumulators. Use the literal §5 table and the specified update order. Use tile-dependent results for each PAR. |
| Independence | Use Appendix A constants as direct checks. Add hand-derived extremal and tie vectors, exhaustive exp2 and GELU domains, invariants and property-style pytest cases. |
| Floating-point sanity | Use NumPy and Torch where available to compare ordinary GEMM, ADD, LN, GELU and ATTN cases. Keep these diagnostics separate from integer acceptance. |
| Export | Use address-indexed packed words and explicit read expectation records. Include the knownness mask and operation/configuration metadata. |

## 8. Sampling and cycle mapping

Let N(c) be the falling edge immediately before spec rising edge E(c). The testbench shall drive inputs at N(c) and score settled outputs for E(c) before any DUT update from E(c). Hold inputs through E(c). Allow reset outputs to settle within the N(c) sampling window. The SVA shall sample at E(c) in the preponed region. The read scoreboard shall save the expected response for N(c+1) when the request is prepared at N(c).

| §7.4 cycle | Testbench sample | SVA sample | Start, busy, done, err |
|---|---|---|---|
| 0 | N(0), 95 ns | E0, 100 ns | 1, 0, 0, 0 |
| 1 | N(1), 105 ns | E1, 110 ns | 0, 1, 0, 0 |
| 12 | N(12), 215 ns | E12, 220 ns | 0, 1, 0, 0 |
| 13 | N(13), 225 ns | E13, 230 ns | 0, 0, 1, 0 |
| 14 | N(14), 235 ns | E14, 240 ns | 0, 0, 0, 0 |

For ADD with S=4, A03 shall check E1 from E0. The counter shall load T_end=12 at E0 and match busy at E1–E12. A06 shall match completion at E13. A08 shall forbid an uncredited completion at E14. At an invalid start the next edge shall instead be the error completion. Each new accepted start shall establish its own cycle 0, including a start on a previous completion edge.

## 9. Regression

| Item | Directive |
|---|---|
| Entry points | `dv/Makefile` shall expose compile, run, regress, golden, cov, report, selfcheck, lint, ci and clean. `make -C dv ci` shall run model tests, vectors, lint, checker self-test, full regression, traceability validation and report. |
| Matrix | Execute both configurations. Use at least 10 deterministic seeds for random tests by default. `SEEDS=N` shall override their count. |
| Reproduction | `make -C dv run TEST=Txx SEED=n CFG=par8` shall reproduce a specific case. Print seed and configuration. |
| Watchdogs | Use a simulation cycle ceiling and process/global watchdogs. Require the pass marker and successful process result. Detect `TEST FINISHED WITH`, `TIMEOUT` and missing results. |
| Logging | Use `[INFO]`, `[PASS]` and `[FAIL]` with the template result markers. Honor `+VERBOSE` and `+WAVE`. Re-run failures once with waveforms. |
| Paths | Run tools in `sim_out/`. Track only the generated `dv/results/summary.md` from the results directory. |
| Defects | File an RTL discrepancy under `bug_reports/BUG-NNN.md` with the spec citation, stimulus, expected/observed values and spec cycle. Recheck the original case and then the full regression after correction. |

## 10. Sign-off criteria

| Gate | Required evidence |
|---|---|
| Traceability | Every requirement and mandatory subcase shall map to an executable test and required coverage. Port-observable protocol rules shall also have assertions. |
| Correctness | All pytest and DUT runs shall pass in both configurations. No coverage-enabled run may suppress a planned check. |
| Checker qualification | All comparison classes and assertion labels shall detect the corresponding mutation. No unexplained vacuity shall remain. |
| Coverage | All required bins shall close. Every unavailable code metric and internal observation shall have an explicit reason. |
| Report | The generated summary shall include every test/seed/configuration, assertion counts, coverage totals by group, holes with reasons, open/closed bugs and limitations. |
| Disposition | Outstanding normative spec questions and DUT defects shall have written dispositions before sign-off. |

## 11. Risks, assumptions and open points

| Reference | Open point or limit | Required treatment |
|---|---|---|
| Appendix B and §7.2 | The published 22016-cycle total applies to PAR=8. The same sequence takes 17920 busy cycles at PAR=16. | Check both totals and all 18 stage latencies. |
| §7.3 | Row order and phase offsets describe an example schedule. | Use the offsets to select reset stimulus. Check final results by row address and enforce the port timing from §7.2. |
| FUNC-041–043 and OBS-005 | Quantized output can conceal an internal square-root, divider or normalization error. | Use output-sensitive witnesses and independently check intermediate arithmetic in pytest. |
| FUNC-023 and OBS-003 | The first-tile rescale operand multiplies zero accumulators. Its value has no independent port witness. | Exercise first-tile cases and use later nonzero-accumulator tiles to expose rescale behavior. |
| IF-002–003, TIM-010, ERR-004, RST-004 | No direct weight or parameter read port exists. | Probe through GEMM and LN. Track the entries that each probe distinguishes. |
| CON-001 and §11 | Build and lint evidence cannot establish full synthesizability or the RTL-side test results. | Record these as external acceptance evidence. |
| §7.7 and RST-007 | Idle, busy-request and reset-masked read outputs are undefined. | Verify the read qualification logic. Require known data only in defined windows. |
