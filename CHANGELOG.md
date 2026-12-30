# Changelog

## [0.1.9] - 2026-12-29

### Changed
- [docs] State the regression and coverage figures in the README.

### Removed
- [dv] Remove the local log paths from the regression summary.

## [0.1.8] - 2026-12-29

### Changed
- [dv] Record a single uninterrupted `make -C dv ci` run: 102 of 102 runs pass.

### Removed
- [docs] Remove the local file path from the verification plan.

## [0.1.7] - 2026-12-29

### Added
- [docs] Track the frozen XFMR-SPEC 1.1.

### Changed
- [docs] Extend the README with verification status, repository layout and run commands.

## [0.1.6] - 2026-12-28

### Added
- [rtl] Add `xfmr_block_top` with GEMM, ATTN, ADD, LN and GELU for `PAR` = 8 and 16, the file list and lint and compile targets.
- [docs] Describe the RTL modules and checks in the README.

## [0.1.5] - 2026-12-29

### Added
- Add cycle vectors, the single-DUT SystemVerilog testbench, port assertions, coverage counters and checker fault cases.
- Add reproducible Questa regression, traceability checks and generated verification results.

### Changed
- Align the verification plan with XFMR-SPEC 1.1 and check completed rows by destination address.
- Apply idle host writes on rejected starts and verify all three write ports across idle and completion contexts.
- Qualify the full regression and functional coverage for PAR 8 and PAR 16.

### Fixed
- Resolve production file list paths from isolated simulation directories.
- Normalize Questa assertion labels and retry license checkout failures that occur before simulation.
- Size the global watchdog for the full instrumented regression.

## [0.1.4] - 2026-12-29

### Added
- Cross-check all five operation formulas with floating-point diagnostics and export row-level arithmetic trace context.

## [0.1.3] - 2026-12-29

### Changed
- Record Questa and Python qualification and enumerate phase-relative reset cases.

### Fixed
- Correct the verification plan's Appendix B latency calculation for both parallel configurations.

## [0.1.2] - 2026-12-29

### Added
- Implement the integer reference model and qualify its arithmetic and sampled port state with pytest.

## [0.1.1] - 2026-12-29

### Added
- Define the full verification plan, requirement traceability, cycle sampling and sign-off criteria.

## [0.1.0] - 2026-12-29

### Added
- Ignore local instructions, simulation output, and generated verification artifacts.
