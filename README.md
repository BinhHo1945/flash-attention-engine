# flash-attention-engine

INT8 engine for the operations of one transformer block: matrix multiply (GEMM), tiled attention with
online softmax, residual add, layer normalization and GELU. SystemVerilog RTL and simulation only.
The specification is [docs/SPEC.md](docs/SPEC.md) (XFMR-SPEC 1.1).

## Status

The RTL passes the verification regression for `PAR` = 8 and 16: 102 of 102 runs pass, functional
coverage is 1810 of 1810 bins for each `PAR` and no assertion fails. Details: [dv/results/summary.md](dv/results/summary.md).

## Layout

| Path | Content |
|---|---|
| `rtl/` | Synthesizable RTL, file list `rtl.f`, lint and compile targets |
| `dv/` | Golden model, vector generator, testbench, assertions, regression runner |
| `docs/` | Specification and [verification plan](docs/VERIFICATION_PLAN.md) |

## RTL

Top module `xfmr_block_top`, parameter `PAR` = 8 or 16 (keys per attention tile and weight columns
per GEMM cycle). The host writes the tensor, weight and parameter memories, pulses `start`, waits for
`done` and reads the results.

| Module | Content |
|---|---|
| `xfmr_pkg` | Sizes, operation and state types, rounding, saturation, exp2 table |
| `xfmr_ctrl` | Configuration check, per-row schedule, `busy` / `done` / `err` |
| `xfmr_bank_mem` | Banked 512-bit memory for tensors and weights |
| `xfmr_param_mem`, `xfmr_status_mem` | LN / GEMM parameters and attention status |
| `xfmr_dot_array` | `PAR` dot-product units shared by GEMM and attention |
| `xfmr_softmax` | Score scaling, running maximum and sum, exp2 factors |
| `xfmr_vec_unit` | 64-lane accumulate, scale, round and saturate datapath |
| `xfmr_isqrt`, `xfmr_divider` | Sequential square root and reciprocal |

## Running

Tools: Verilator 5.054 or later, Questa Altera Starter FSE 2025.2, GNU Make, Python 3 with pytest
(MSYS2 UCRT64 on Windows). NumPy and PyTorch are optional and enable extra floating-point sanity tests.

Run from the repository root with the tools on the path:

```
make -C rtl lint      # verilator --lint-only -Wall, PAR = 8 and 16
make -C rtl questa    # compile rtl/rtl.f with vlog -sv
make -C dv ci         # model tests, lint, checker self-test, full regression, report
make -C dv run TEST=T03 SEED=1 CFG=par8   # one test
```

Simulation output goes to `sim_out/`.
