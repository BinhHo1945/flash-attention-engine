"""Declare independent per-PAR functional goals and traceability checks.

Parameters: plan/spec paths point to the frozen requirement source and plan.
Operation: validate the requirement/test/assertion references and merge scored
coverage against explicit bins. Keep planned families as sign-off gates.
"""

from collections import defaultdict
from itertools import product
import re

from golden import Op
from vectors import TESTS


# Keep per-site rounding goals independent of the generated vector manifest.
def required_bins(par):
    ops = [op.name.lower() for op in Op]
    yield from (f"operation/{op}" for op in ops)
    yield from (f"transition/{a}/{b}" for a, b in product(ops, repeat=2))
    yield from (f"gelu_input/{x}" for x in range(-128, 128))
    yield from (f"exp_u/{u}" for u in (*range(576), 65535))
    yield from (f"exp_lut_shift/{ip}/{fp}" for ip, fp in product(range(18), range(32)))
    yield from (f"block_step/{i}" for i in range(1, 19))
    yield from (f"invalid/{p}" for p in (
        "opcode", "s_zero", "s_large", "kb_zero", "kb_large",
        "src_span", "weight_span", "dst_k", "dst_v",
    ))
    yield from (f"done_overlap/{old}/{new}" for old, new in product(range(2), repeat=2))
    yield from (f"invalid_start_write/{context}/{port}" for context, port in product(
        ("idle", "valid_done", "invalid_done"), ("tensor", "weight", "parameter")
    ))
    yield from (f"sqrt/{kind}" for kind in ("zero", "exact", "floor"))
    yield from (f"rescale/{kind}" for kind in ("one", "zero", "fraction"))
    yield from (f"gemm_chunks/{kb}" for kb in range(1, 5))
    yield from (f"attn_size/{causal}/{s}" for causal in (0, 1)
                for s in sorted({1, 2, par-1, par, par+1, 2*par-1, 2*par, 2*par+1, 63, 64}))
    for site in ("gemm", "attn_score", "attn_l", "attn_acc", "attn_final", "exp2",
                 "add", "ln_z", "ln_affine", "gelu"):
        signs = ("nonneg",) if site in ("attn_l", "exp2") else ("neg", "nonneg")
        yield from (f"rne/{site}/{sign}/{kind}" for sign, kind in product(
            signs, ("exact", "below_half", "above_half", "tie_down", "tie_up")
        ))
    for site in ("gemm", "attn_score", "add", "ln_affine", "gelu"):
        yield from (f"sat/{site}/{kind}" for kind in ("sat_neg", "sat_pos"))
    yield from (f"input_class/{op}/{kind}" for op, kind in product(
        ops, ("zero", "boundary", "ordinary")
    ))
    rounding = ("exact", "below_half", "above_half", "tie_down", "tie_up")
    for op, kind in product(ops, ("zero", "boundary", "ordinary")):
        if op == "gelu" and kind == "zero":
            outputs = ("exact",)
        elif op == "attn":
            outputs = rounding
        else:
            outputs = (*rounding, "sat_neg", "sat_pos")
        yield from (f"output_cross/{op}/{kind}/{result}" for result in outputs)


# These families use a tested case or a maintained observation counter.
FAMILY_EVIDENCE = {
    "tensor_layout": "case/T01/memory_pins",
    "weight_layout": "case/T02/column_signature",
    "param_pair": "case/T10/all_write_ports",
    "status_writer": "case/T13/all_addresses",
    "row_identity": "case/T05/row_identity",
    "tensor_preserve": "case/T13/all_addresses",
    "alias_non_attn": "case/T02/chunk_alias",
    "alias_q": "case/T03/q_alias",
    "unused_fields": "case/T09/unused_fields",
    "gemm_acc": "case/T02/gemm_pressure",
    "gemm_requant": "rne/gemm/",
    "attn_init": "case/T03/minimum_score",
    "attn_mask": "attn_size/",
    "attn_tile": "attn_size/",
    "attn_update": "rescale/",
    "attn_normalize": "rne/attn_final/",
    "status_result": "runtime/status_read",
    "status_preserve": "case/T13/all_addresses",
    "add_numeric": "rne/add/",
    "ln_variance": "sqrt/",
    "ln_sqrt": "sqrt/floor",
    "ln_reciprocal": "sqrt/zero",
    "ln_z": "rne/ln_z/",
    "ln_affine": "rne/ln_affine/",
    "gelu_abs": "gelu_magnitude/",
    "gelu_poly": "gelu_poly/",
    "gelu_sign": "gelu_sign/",
    "gelu_requant": "rne/gelu/",
    "int8_bits": "case/T01/memory_pins",
    "numeric_edges": "rne/",
    "exp_u": "exp_u/",
    "exp_lut_shift": "exp_lut_shift/",
    "unwritten_tail": "case/T08/unwritten",
    "lat_gemm": "runtime/latency/gemm/",
    "lat_attn": "runtime/latency/attn/",
    "lat_add": "runtime/latency/add/",
    "lat_ln": "runtime/latency/ln/",
    "lat_gelu": "runtime/latency/gelu/",
    "valid_timing": "runtime/latency/",
    "completion_credit": "runtime/completion",
    "cfg_capture": "case/T09/config_capture",
    "ignored_start": "runtime/ignored_start",
    "ignored_write": "runtime/busy_write",
    "accepted_write": "case/T10/all_write_ports",
    "invalid_start_write": "invalid_start_write/",
    "read_response": "runtime/tensor_read",
    "read_mask": "runtime/read_mask",
    "read_write_collision": "runtime/read_collision",
    "invalid_common": "invalid/opcode",
    "invalid_gemm": "invalid/kb_large",
    "invalid_attn": "invalid/dst_k",
    "invalid_preserve": "case/T13/invalid_preserved",
    "reset_flags": "runtime/reset",
    "abort": "reset_offset/",
    "reload": "case/T12/reloaded",
    "idle_preserve": "case/T12/idle_reset",
    "reset_relaunch": "runtime/first_edge_start",
    "reset_host": "runtime/antecedent/A14",
    "reset_read_mask": "case/T12/read_masks",
    "exp_status": "exp_u/",
    "score_status": "case/T03/score_max",
    "rescale_probe": "rescale/",
    "gelu_input": "gelu_input/",
    "quotient_probe": "case/T06/divider_probe",
    "done_cycle": "runtime/latency/",
    "build_latch": "build/verilator_lint",
    "build_tool_par": "build/questa_compile_and_load",
    "dv_compliance": "build/source_compliance",
    "memory_reset_contract": "case/T12/idle_reset",
    "port_contract": "build/questa_compile_and_load",
    "edge_mapping": "case/T09/normal_example",
    "normal_row": "case/T09/normal_example",
    "invalid_row": "case/T11/invalid_example",
    "done_overlap": "done_overlap/",
    "read_row": "case/T01/pipelined_reads",
    "abort_row": "reset_offset/",
    "reset_offset": "reset_offset/",
    "example": "case/appendix_a/",
    "block_step": "block_step/",
}


# Cross-check each traceability row against executable test and assertion IDs.
def verify_traceability(spec, plan, sva, tb):
    requirement_ids = set(re.findall(r"^\| ([A-Z]+-\d{3}) \|", spec, re.M))
    table = plan.split("## 3. Traceability matrix", 1)[1].split("## 4.", 1)[0]
    assertions = set(re.findall(r"^\s*(A\d\d):\s*assert property", sva, re.M))
    declared = set(re.findall(r"^\| (T\d\d) \|", plan, re.M))
    errors = []
    mapped = set()
    for line in table.splitlines():
        if not line.startswith("| ") or line.startswith("| Requirement"):
            continue
        req, _, tests, checks, group = [item.strip() for item in line.split("|")[1:-1]]
        if re.fullmatch(r"[A-Z]+-\d{3}", req):
            if req in mapped:
                errors.append(f"Duplicate traceability row {req}")
            mapped.add(req)
        if not set(tests.split(",")) <= set(TESTS) | {"T16"}:
            errors.append(f"{req} selects an unknown test: {tests}")
        if checks != "—" and not set(checks.split(",")) <= assertions:
            errors.append(f"{req} selects an unknown assertion: {checks}")
        if group not in FAMILY_EVIDENCE:
            errors.append(f"{req} has no coverage family: {group}")
    if declared != set(TESTS) | {"T16"}:
        errors.append("Test catalog differs from plan §4")
    for req in sorted(requirement_ids ^ mapped):
        errors.append(f"Traceability/spec list differs at {req}")
    code = re.sub(r"//[^\n]*|/\*.*?\*/|\"(?:\\.|[^\"\\])*\"", "", tb + "\n" + sva, flags=re.S)
    excluded = re.findall(r"\b(?:randomize|rand|randc|constraint|randcase|randsequence|"
                          r"covergroup|coverpoint|program|uvm_pkg)\b", code)
    if excluded:
        errors.append(f"Excluded SystemVerilog constructs: {excluded}")
    return errors


# Expand anti-vacuity, quantified groups and plan-family criteria per PAR.
def summarize(counts, par):
    required = set(required_bins(par))
    required.update(f"runtime/antecedent/A{id:02d}" for id in range(1, 15))
    grouped = defaultdict(lambda: [0, 0])
    holes = []
    for name in sorted(required):
        group = name.split("/", 1)[0]
        grouped[group][1] += 1
        if counts.get(name, 0):
            grouped[group][0] += 1
        else:
            holes.append(name)
    for family, evidence in sorted(FAMILY_EVIDENCE.items()):
        grouped["traceability"][1] += 1
        if (any(value and name.startswith(evidence) for name, value in counts.items())
                if evidence.endswith("/") else counts.get(evidence, 0)):
            grouped["traceability"][0] += 1
        else:
            holes.append(f"traceability/{family}")
    return dict(grouped), holes
