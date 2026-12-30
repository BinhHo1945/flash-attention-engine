# Verification regression summary

| Item | Result |
|---|---|
| Specification target | XFMR-SPEC 1.1 |
| Workspace SPEC revision | 1.1 |
| Golden model and vectors | PASS |
| DV syntax and lint | PASS |
| Traceability and source compliance | PASS |
| DUT availability | Questa code coverage enabled. |
| Run results | PASS 102 |

## T16 build qualification

| PAR | Questa compile and elaboration | Verilator -Wall | Source compliance |
|---|---|---|---|
| par8 | PASS | PASS | PASS |
| par16 | PASS | PASS | PASS |

## Tests and checker qualification

| Test | PAR | Seed | Mutation | Result |
|---|---|---|---|---|
| T12 | par8 | 1 | 1 | PASS |
| T09 | par8 | 1 | 2 | PASS |
| T09 | par8 | 1 | 3 | PASS |
| T09 | par8 | 1 | 4 | PASS |
| T09 | par8 | 1 | 5 | PASS |
| T09 | par8 | 1 | 6 | PASS |
| T11 | par8 | 1 | 7 | PASS |
| T09 | par8 | 1 | 8 | PASS |
| T12 | par8 | 1 | 9 | PASS |
| T12 | par8 | 1 | 10 | PASS |
| T01 | par8 | 1 | 11 | PASS |
| T01 | par8 | 1 | 12 | PASS |
| T01 | par8 | 1 | 13 | PASS |
| T12 | par8 | 1 | 14 | PASS |
| T09 | par8 | 1 | 15 | PASS |
| T01 | par8 | 1 | 16 | PASS |
| T01 | par8 | 1 | 17 | PASS |
| T01 | par8 | 1 | 18 | PASS |
| T12 | par16 | 1 | 1 | PASS |
| T09 | par16 | 1 | 2 | PASS |
| T09 | par16 | 1 | 3 | PASS |
| T09 | par16 | 1 | 4 | PASS |
| T09 | par16 | 1 | 5 | PASS |
| T09 | par16 | 1 | 6 | PASS |
| T11 | par16 | 1 | 7 | PASS |
| T09 | par16 | 1 | 8 | PASS |
| T12 | par16 | 1 | 9 | PASS |
| T12 | par16 | 1 | 10 | PASS |
| T01 | par16 | 1 | 11 | PASS |
| T01 | par16 | 1 | 12 | PASS |
| T01 | par16 | 1 | 13 | PASS |
| T12 | par16 | 1 | 14 | PASS |
| T09 | par16 | 1 | 15 | PASS |
| T01 | par16 | 1 | 16 | PASS |
| T01 | par16 | 1 | 17 | PASS |
| T01 | par16 | 1 | 18 | PASS |
| T01 | par8 | 1 | — | PASS |
| T02 | par8 | 1 | — | PASS |
| T03 | par8 | 1 | — | PASS |
| T04 | par8 | 1 | — | PASS |
| T05 | par8 | 1 | — | PASS |
| T06 | par8 | 1 | — | PASS |
| T07 | par8 | 1 | — | PASS |
| T08 | par8 | 1 | — | PASS |
| T09 | par8 | 1 | — | PASS |
| T10 | par8 | 1 | — | PASS |
| T11 | par8 | 1 | — | PASS |
| T12 | par8 | 1 | — | PASS |
| T12 | par8 | 2 | — | PASS |
| T12 | par8 | 3 | — | PASS |
| T12 | par8 | 4 | — | PASS |
| T12 | par8 | 5 | — | PASS |
| T12 | par8 | 6 | — | PASS |
| T12 | par8 | 7 | — | PASS |
| T12 | par8 | 8 | — | PASS |
| T12 | par8 | 9 | — | PASS |
| T12 | par8 | 10 | — | PASS |
| T13 | par8 | 1 | — | PASS |
| T14 | par8 | 1 | — | PASS |
| T14 | par8 | 2 | — | PASS |
| T14 | par8 | 3 | — | PASS |
| T14 | par8 | 4 | — | PASS |
| T14 | par8 | 5 | — | PASS |
| T14 | par8 | 6 | — | PASS |
| T14 | par8 | 7 | — | PASS |
| T14 | par8 | 8 | — | PASS |
| T14 | par8 | 9 | — | PASS |
| T14 | par8 | 10 | — | PASS |
| T15 | par8 | 1 | — | PASS |
| T01 | par16 | 1 | — | PASS |
| T02 | par16 | 1 | — | PASS |
| T03 | par16 | 1 | — | PASS |
| T04 | par16 | 1 | — | PASS |
| T05 | par16 | 1 | — | PASS |
| T06 | par16 | 1 | — | PASS |
| T07 | par16 | 1 | — | PASS |
| T08 | par16 | 1 | — | PASS |
| T09 | par16 | 1 | — | PASS |
| T10 | par16 | 1 | — | PASS |
| T11 | par16 | 1 | — | PASS |
| T12 | par16 | 1 | — | PASS |
| T12 | par16 | 2 | — | PASS |
| T12 | par16 | 3 | — | PASS |
| T12 | par16 | 4 | — | PASS |
| T12 | par16 | 5 | — | PASS |
| T12 | par16 | 6 | — | PASS |
| T12 | par16 | 7 | — | PASS |
| T12 | par16 | 8 | — | PASS |
| T12 | par16 | 9 | — | PASS |
| T12 | par16 | 10 | — | PASS |
| T13 | par16 | 1 | — | PASS |
| T14 | par16 | 1 | — | PASS |
| T14 | par16 | 2 | — | PASS |
| T14 | par16 | 3 | — | PASS |
| T14 | par16 | 4 | — | PASS |
| T14 | par16 | 5 | — | PASS |
| T14 | par16 | 6 | — | PASS |
| T14 | par16 | 7 | — | PASS |
| T14 | par16 | 8 | — | PASS |
| T14 | par16 | 9 | — | PASS |
| T14 | par16 | 10 | — | PASS |
| T15 | par16 | 1 | — | PASS |

## Assertions

| PAR | Assertion | Antecedents | Passes | Failures |
|---|---|---|---|---|
| par8 | A01 | 1071 | 1071 | 0 |
| par8 | A02 | 791879 | 791879 | 0 |
| par8 | A03 | 3230 | 3230 | 0 |
| par8 | A04 | 792950 | 792950 | 0 |
| par8 | A05 | 568211 | 568211 | 0 |
| par8 | A06 | 2809 | 2809 | 0 |
| par8 | A07 | 144 | 144 | 0 |
| par8 | A08 | 788926 | 788926 | 0 |
| par8 | A09 | 1071 | 1071 | 0 |
| par8 | A10 | 524 | 524 | 0 |
| par8 | A11 | 30536 | 30536 | 0 |
| par8 | A12 | 10737 | 10737 | 0 |
| par8 | A13 | 9 | 9 | 0 |
| par8 | A14 | 1071 | 1071 | 0 |
| par16 | A01 | 1065 | 1065 | 0 |
| par16 | A02 | 808834 | 808834 | 0 |
| par16 | A03 | 3221 | 3221 | 0 |
| par16 | A04 | 809899 | 809899 | 0 |
| par16 | A05 | 585109 | 585109 | 0 |
| par16 | A06 | 2803 | 2803 | 0 |
| par16 | A07 | 144 | 144 | 0 |
| par16 | A08 | 805887 | 805887 | 0 |
| par16 | A09 | 1065 | 1065 | 0 |
| par16 | A10 | 521 | 521 | 0 |
| par16 | A11 | 33263 | 33263 | 0 |
| par16 | A12 | 11963 | 11963 | 0 |
| par16 | A13 | 9 | 9 | 0 |
| par16 | A14 | 1065 | 1065 | 0 |

## Functional coverage

| PAR | Group | Covered | Required |
|---|---|---|---|
| par8 | attn_size | 20 | 20 |
| par8 | block_step | 18 | 18 |
| par8 | done_overlap | 4 | 4 |
| par8 | exp_lut_shift | 576 | 576 |
| par8 | exp_u | 577 | 577 |
| par8 | gelu_input | 256 | 256 |
| par8 | gemm_chunks | 4 | 4 |
| par8 | input_class | 15 | 15 |
| par8 | invalid | 9 | 9 |
| par8 | invalid_start_write | 9 | 9 |
| par8 | operation | 5 | 5 |
| par8 | output_cross | 93 | 93 |
| par8 | rescale | 3 | 3 |
| par8 | rne | 90 | 90 |
| par8 | runtime | 14 | 14 |
| par8 | sat | 10 | 10 |
| par8 | sqrt | 3 | 3 |
| par8 | traceability | 79 | 79 |
| par8 | transition | 25 | 25 |
| par8 | **Total** | 1810 | 1810 |
| par16 | attn_size | 20 | 20 |
| par16 | block_step | 18 | 18 |
| par16 | done_overlap | 4 | 4 |
| par16 | exp_lut_shift | 576 | 576 |
| par16 | exp_u | 577 | 577 |
| par16 | gelu_input | 256 | 256 |
| par16 | gemm_chunks | 4 | 4 |
| par16 | input_class | 15 | 15 |
| par16 | invalid | 9 | 9 |
| par16 | invalid_start_write | 9 | 9 |
| par16 | operation | 5 | 5 |
| par16 | output_cross | 93 | 93 |
| par16 | rescale | 3 | 3 |
| par16 | rne | 90 | 90 |
| par16 | runtime | 14 | 14 |
| par16 | sat | 10 | 10 |
| par16 | sqrt | 3 | 3 |
| par16 | traceability | 79 | 79 |
| par16 | transition | 25 | 25 |
| par16 | **Total** | 1810 | 1810 |

### Uncovered bins


## Code coverage

- par8
  - Branches 100.00% (0 uncovered).
  - FSM States 100.00% (0 uncovered).
  - FSM Transitions 100.00% (0 uncovered).
  - Statements 100.00% (0 uncovered).
  - Toggles 98.68% (576 uncovered).
  - Total coverage (filtered view): 99.73%
- par16
  - Branches 100.00% (0 uncovered).
  - FSM States 100.00% (0 uncovered).
  - FSM Transitions 100.00% (0 uncovered).
  - Statements 100.00% (0 uncovered).
  - Toggles 98.33% (774 uncovered).
  - Total coverage (filtered view): 99.66%

## Defects and limitations

- No RTL bug reports recorded.
- Section 7.3 phase offsets guide reset stimulus. Row results are checked by address after completion.
- Weight and parameter retention are observed indirectly through GEMM and LN.
- Synthesis and the RTL-owned tests are outside this verification environment.
