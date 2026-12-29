# Changelog

## [0.1.6] - 2026-12-28

### Added
- [rtl] Add `xfmr_block_top` with GEMM, ATTN, ADD, LN and GELU for `PAR` = 8 and 16, the file list and lint and compile targets.
- [docs] Describe the RTL modules and checks in the README.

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
