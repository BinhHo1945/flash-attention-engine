# flash-attention-engine

INT8 engine for the operations of one transformer block: matrix multiply, tiled attention with
online softmax, residual add, layer normalization and GELU. The specification is
[docs/SPEC.md](docs/SPEC.md).

## RTL

Top module `xfmr_block_top` (`rtl/xfmr_block_top.sv`), parameter `PAR` = 8 or 16. Sources are
listed in compile order in `rtl/rtl.f`.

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

Run from the repository root (Verilator and Questa on the path):

```
make -C rtl lint      # verilator --lint-only -Wall, PAR = 8 and 16
make -C rtl questa    # compile rtl/rtl.f with vlog -sv
```
