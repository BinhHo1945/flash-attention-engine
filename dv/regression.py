"""Run and report the XFMR-SPEC verification suite.

Parameters: action selects a Make target; test, seed and cfg identify one run.
Operation: compile only through rtl/rtl.f, run in sim_out, persist each result,
gate coverage credit on successful scoring, and generate dv/results/summary.md.
Tools can be selected with VLIB, VMAP, VLOG, VSIM, VCOVER and VERILATOR.
"""

import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

from coverage_plan import required_bins, summarize, verify_traceability
from vectors import RANDOM_TESTS, TESTS, generate

ROOT = Path(__file__).resolve().parents[1]
DV = ROOT / "dv"
OUT = ROOT / "sim_out" / "dv"
FILE_LIST = ROOT / "rtl" / "rtl.f"
CONFIGS = ("par8", "par16")
SOURCES = (DV / "xfmr_block_sva.sv", DV / "tb_top.sv")
COVERAGE_METRICS = "sbft"
CHECKER_CASES = {
    1: "T12", 2: "T09", 3: "T09", 4: "T09", 5: "T09", 6: "T09", 7: "T11",
    8: "T09", 9: "T12", 10: "T12", 11: "T01", 12: "T01", 13: "T01", 14: "T12",
    15: "T09", 16: "T01", 17: "T01", 18: "T01",
}


# Store run identity in path-safe labels and keep faults out of regression credit.
@dataclass(frozen=True)
class Case:
    test: str
    seed: int
    cfg: str
    mutation: int = 0

    # Derive PAR from the same configuration token passed to the testbench.
    @property
    def par(self):
        return int(self.cfg[3:])

    # Use one stable key per reproducible run.
    @property
    def key(self):
        fault = f"_mutation{self.mutation:02d}" if self.mutation else ""
        return f"{self.test}_{self.seed}_{self.cfg}{fault}"

    # Reuse ordinary vectors for each checker mutation of the same test.
    @property
    def vector(self):
        return OUT / "vectors" / f"{self.test}_{self.seed}_{self.cfg}.vec"


# Persist structured data only after a complete write.
def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(path)


# Run each child with a timeout and a separate persistent log.
def command(args, cwd, log, timeout):
    cwd.mkdir(parents=True, exist_ok=True)
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("w", encoding="utf-8", newline="\n") as stream:
        if timeout <= 0:
            stream.write("TIMEOUT: process budget expired before launch\n")
            return 124
        try:
            result = subprocess.run(
                [str(arg) for arg in args], cwd=cwd, stdout=stream,
                stderr=subprocess.STDOUT, timeout=timeout, check=False,
            )
            return result.returncode
        except subprocess.TimeoutExpired:
            stream.write("\nTIMEOUT: process watchdog expired\n")
            return 124
        except OSError as error:
            stream.write(f"\n[FAIL] {error}\n")
            return 127


# Keep executable selections separate from arguments and shell syntax.
def tool(name):
    return os.environ.get(name.upper(), name)


# Enumerate all tests for both configurations with fixed seed order.
def matrix(seeds):
    return [Case(test, seed, cfg) for cfg in CONFIGS for test in TESTS
            for seed in range(1, (seeds if test in RANDOM_TESTS else 1) + 1)]


# Validate DV source rules even when the production DUT is absent.
def traceability():
    problems = verify_traceability(
        (ROOT / "docs" / "SPEC.md").read_text(encoding="utf-8-sig"),
        (ROOT / "docs" / "VERIFICATION_PLAN.md").read_text(encoding="utf-8"),
        SOURCES[0].read_text(encoding="utf-8"), SOURCES[1].read_text(encoding="utf-8"),
    )
    for problem in problems:
        print(f"[FAIL] {problem}")
    if not problems:
        print("[PASS] traceability and DV source compliance")
    return not problems


# Lint DV sources without introducing a substitute DUT.
def lint_dv():
    cwd = OUT / "dv_lint"
    if not (cwd / "work").is_dir():
        rc = command([tool("vlib"), "work"], cwd, cwd / "vlib.log", 60)
        if rc:
            return False
    log = cwd / "vlog.log"
    rc = command([tool("vlog"), "-sv", "-lint", *SOURCES], cwd, log, 120)
    passed = not rc and "Warnings: 0" in log.read_text(encoding="utf-8", errors="replace")
    print(f"[{'PASS' if passed else 'FAIL'}] Questa DV lint ({log})")
    return passed


# Resolve the production manifest's repository-relative paths for isolated builds.
def simulator_file_list():
    target = OUT / "rtl_absolute.f"
    entries = []
    for line in FILE_LIST.read_text(encoding="utf-8-sig").splitlines():
        source = line.strip()
        if source and not source.startswith("//"):
            entries.append(f'"{(ROOT / source).as_posix()}"')
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("\n".join(entries) + "\n", encoding="utf-8")
    return target.as_posix()


# Keep Verilator source diagnostics in sim_out and return only a status.
def verilator(cfg, coverage=False):
    path = OUT / "verilator" / cfg
    flags = ["--cc", "--build", "--coverage"] if coverage else ["--lint-only", "-Wall"]
    exe = tool("verilator")
    args = [exe, *flags, "--top-module", "xfmr_block_top",
            f"-GPAR={int(cfg[3:])}", "-f", simulator_file_list()]
    if coverage:
        args += ["-CFLAGS", "-O1"]
    # The MSYS2 distribution ships a Perl launcher on Windows.
    if os.name == "nt" and not exe.lower().endswith(".exe"):
        args = [os.environ.get("MSYS_BASH", "C:/msys64/usr/bin/bash.exe"),
                "-c", 'export PATH=/ucrt64/bin:$PATH; exec "$@"', "verilator", *args]
    return command(args, path, path / ("coverage.log" if coverage else "lint.log"), 180) == 0


# Compile the production file list in a private Questa library.
def setup_questa():
    cwd = OUT / "questa"
    if not FILE_LIST.is_file():
        return False, False, f"Production file list is absent: {FILE_LIST}"
    if not (cwd / "work").is_dir():
        rc = command([tool("vlib"), "work"], cwd, cwd / "vlib.log", 60)
        if rc:
            return False, False, f"Questa library creation failed ({rc})."
    file_list = simulator_file_list()
    coverage = command(
        [tool("vlog"), "-sv", f"+cover={COVERAGE_METRICS}", "-f", file_list],
        cwd, cwd / "rtl_coverage.log", 180,
    ) == 0
    if not coverage:
        rc = command([tool("vlog"), "-sv", "-f", file_list], cwd, cwd / "rtl.log", 180)
        if rc:
            return False, False, f"RTL compilation failed ({rc})."
    rc = command([tool("vlog"), "-sv", "-lint", *SOURCES], cwd, cwd / "dv.log", 120)
    if rc:
        return False, False, f"DV compilation failed ({rc})."
    if coverage:
        macro = cwd / "coverage_probe.do"
        macro.write_text("onerror {quit -code 2 -f}\nrun 1 ns\nquit -code 0 -f\n", encoding="ascii")
        rc = command([tool("vsim"), "-c", "-coverage", "work.xfmr_block_sva",
                      "-do", macro], cwd, cwd / "coverage_probe.log", 60)
        coverage = rc == 0
    if coverage:
        return True, True, "Questa code coverage enabled."
    alternatives = [cfg for cfg in CONFIGS if verilator(cfg, coverage=True)]
    if alternatives:
        return True, False, f"Verilator coverage compilation passed for {', '.join(alternatives)}. No runtime metrics."
    return True, False, "No code coverage. Questa instrumentation/runtime and Verilator fallback are unavailable."


# Qualify both static PAR values by loading the normal DUT and bench hierarchy.
def load_config(cfg):
    cwd = OUT / "questa"
    macro = cwd / "elaborate.do"
    macro.write_text("onerror {quit -code 2 -f}\nquit -code 0 -f\n", encoding="ascii")
    return command([tool("vsim"), "-c", f"-gPAR={int(cfg[3:])}", "work.tb_top", "-do", macro],
                   cwd, cwd / f"elaborate_{cfg}.log", 90) == 0


# Regenerate vectors before DUT execution or checker qualification.
def generate_cases(cases):
    unique = {case.vector: case for case in cases}
    for case in unique.values():
        generate(case.test, case.seed, case.par, case.vector)
    print(f"[PASS] generated {len(unique)} deterministic test vectors")
    return tuple(unique.values())


# Test the golden model before using its vectors as scoreboard expectations.
def golden(cases):
    cwd = OUT / "golden"
    rc = command([sys.executable, "-m", "pytest", DV / "test_golden.py", "-q",
                  "-o", f"cache_dir={cwd / 'pytest_cache'}"], cwd, cwd / "pytest.log", 120)
    print((cwd / "pytest.log").read_text(encoding="utf-8", errors="replace").strip())
    if rc:
        return False
    generated = generate_cases(cases)
    ok = True
    for cfg in CONFIGS:
        counts = Counter()
        for case in generated:
            if case.cfg == cfg:
                counts.update(json.loads(case.vector.with_suffix(".json").read_text(encoding="utf-8")))
        required = set(required_bins(int(cfg[3:])))
        missing = sorted(required - counts.keys())
        if missing:
            print(f"[FAIL] {cfg} vector construction lacks planned bins: {', '.join(missing)}")
            ok = False
        else:
            print(f"[PASS] {cfg} vector construction supplies {len(required)} declared numerical and scenario bins")
    return ok


# Set up one simulation with a private transcript, log and waveform location.
def simulate(case, coverage, timeout, *, wave=False, verbose=False):
    deadline = time.monotonic() + timeout
    cwd = OUT / ("qualification" if case.mutation else "runs") / case.key
    if wave:
        cwd = cwd / "wave"
    cwd.mkdir(parents=True, exist_ok=True)
    ini = cwd / "modelsim.ini"
    if not ini.is_file():
        rc = command([tool("vmap"), "-c"], cwd, cwd / "vmap_init.log",
                     min(30, deadline - time.monotonic()))
        if rc:
            return rc, cwd / "vmap_init.log"
    rc = command([tool("vmap"), "work", OUT / "questa" / "work"], cwd, cwd / "vmap.log",
                 min(30, deadline - time.monotonic()))
    if rc:
        return rc, cwd / "vmap.log"

    # A normal bench stop is a batch exit. The text marker determines pass/fail.
    macro = cwd / "run.do"
    action = "coverage save -instance /tb_top/dut coverage.ucdb; " if coverage else ""
    macro.write_text(
        f"onerror {{quit -code 2 -f}}\nonbreak {{{action}quit -code 0 -f}}\n"
        "run -all\nquit -code 2 -f\n", encoding="ascii",
    )
    args = [tool("vsim"), "-c", "-t", "1ps", f"-gPAR={case.par}", "work.tb_top",
            f"+TEST={case.test}", f"+SEED={case.seed}", f"+CFG={case.cfg}",
            f"+VECTOR={case.vector.as_posix()}",
            "-do", macro]
    if coverage:
        args.insert(2, "-coverage")
    if case.mutation:
        args.append(f"+MUTATE={case.mutation}")
    if wave:
        args.append("+WAVE")
    if verbose:
        args.append("+VERBOSE")
    log = cwd / "run.log"
    if coverage:
        (cwd / "coverage.ucdb").unlink(missing_ok=True)
    return command(args, cwd, log, deadline - time.monotonic()), log


# Accept only an explicit result marker with a clean simulator exit.
def classify(rc, output):
    if rc == 124 or re.search(r"(?m)^\s*(?:#\s*)?TIMEOUT:", output):
        return "TIMEOUT"
    if (rc or "TEST FINISHED WITH" in output or "[FAIL]" in output
            or "** Error" in output or "** Fatal" in output):
        return "FAIL"
    return "PASS" if re.search(r"(?m)^\s*(?:#\s*)?ALL TESTS PASSED\s*$", output) else "FAIL"


# Normalize Questa's space-padded decimal assertion labels.
def parse_assertions(output):
    return {
        f"{source}/A{int(number):02d}": list(map(int, (attempts, passes, failures)))
        for source, number, attempts, passes, failures in re.findall(
            r"\[INFO\] SVA (\d+) A[ \t]*(\d+) (\d+) (\d+) (\d+)", output
        )
    }


# Parse checks and accumulate datapath evidence only for an unmutated pass.
def run_case(case, coverage, timeout, verbose, wave, deadline):
    rc, log = simulate(case, coverage and not case.mutation,
                       min(timeout, deadline - time.monotonic()), wave=wave, verbose=verbose)
    output = log.read_text(encoding="utf-8", errors="replace")
    status = classify(rc, output)
    license_retry = None
    if (status == "FAIL" and "License checkout has been disallowed" in output
            and "only one session is allowed" in output and "[INFO] TEST" not in output
            and deadline > time.monotonic()):
        # Retry a denied checkout once. A simulation that started keeps its original verdict.
        license_retry = log.with_name("license_checkout.log")
        shutil.copyfile(log, license_retry)
        rc, log = simulate(case, coverage and not case.mutation,
                           min(timeout, deadline - time.monotonic()), wave=wave, verbose=verbose)
        output = log.read_text(encoding="utf-8", errors="replace")
        status = classify(rc, output)
    assertions = parse_assertions(output)
    result = dict(test=case.test, cfg=case.cfg, seed=case.seed, mutation=case.mutation,
                  status=status, log=str(log.relative_to(ROOT)), assertions=assertions)
    if license_retry is not None:
        result["license_retry"] = str(license_retry.relative_to(ROOT))
    if status == "PASS" and not case.mutation:
        counts = Counter(json.loads(case.vector.with_suffix(".json").read_text(encoding="utf-8")))
        for name, count in re.findall(r"\[INFO\] BIN (\S+) (\d+)", output):
            counts[name] += int(count)
        for source_id, data in assertions.items():
            if source_id.startswith("0/"):
                counts[f"runtime/antecedent/{source_id.split('/')[1]}"] += data[0]
        result["coverage"] = counts
    elif status != "PASS" and not wave:
        _, wave_log = simulate(case, False, min(timeout, deadline - time.monotonic()),
                               wave=True, verbose=True)
        result["wave_log"] = str(wave_log.relative_to(ROOT))
    print(f"[{'PASS' if status == 'PASS' else 'FAIL'}] {case.key} {status}")
    return result


# Merge only native coverage databases and save a compact tool summary.
def code_report(results):
    reports = {}
    for cfg in CONFIGS:
        databases = []
        for result in results:
            if result["cfg"] == cfg and result["status"] == "PASS" and not result["mutation"]:
                database = ROOT / Path(result["log"]).parent / "coverage.ucdb"
                if database.is_file():
                    databases.append(database)
        if not databases:
            continue
        cwd = OUT / "code_coverage" / cfg
        merged = cwd / "merged.ucdb"
        rc = command([tool("vcover"), "merge", merged, *databases],
                     cwd, cwd / "merge.log", 120)
        if rc:
            reports[cfg] = f"UCDB merge failed ({rc})."
            continue
        log = cwd / "summary.log"
        rc = command([tool("vcover"), "report", "-summary", "-code", COVERAGE_METRICS, merged],
                     cwd, log, 120)
        lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
        reports[cfg] = [line.strip() for line in lines if "%" in line] if not rc else [
            f"UCDB summary failed ({rc})."
        ]
    return reports


# Keep the regression matrix present even when setup blocks all DUT runs.
def execute(cases, available, coverage, reason, args):
    results = []
    deadline = time.monotonic() + args.global_timeout
    for case in cases:
        remaining = deadline - time.monotonic()
        if not available or remaining <= 0:
            results.append(dict(test=case.test, cfg=case.cfg, seed=case.seed, mutation=case.mutation,
                                status="BLOCKED" if not available else "TIMEOUT",
                                reason=reason if not available else "Global watchdog expired."))
        else:
            results.append(run_case(case, coverage, args.timeout, args.verbose, args.wave, deadline))
    return results


# Combine passed tests, runtime assertions and build evidence by configuration.
def merge(state):
    counts = defaultdict(Counter)
    assertion_totals = defaultdict(lambda: defaultdict(lambda: [0, 0, 0]))
    for cfg, evidence in state.get("build", {}).items():
        counts[cfg].update({f"build/{key}": 1 for key, passed in evidence.items() if passed})
    for result in state.get("results", []):
        if result["mutation"]:
            continue
        cfg = result["cfg"]
        counts[cfg].update(result.get("coverage", {}))
        for key, data in result.get("assertions", {}).items():
            if key.startswith("0/"):
                tally = assertion_totals[cfg][key.split("/")[1]]
                for i in range(3):
                    tally[i] += data[i]
    merged = {}
    for cfg in CONFIGS:
        groups, holes = summarize(counts[cfg], int(cfg[3:]))
        merged[cfg] = dict(groups=groups, holes=holes, assertions=assertion_totals[cfg])
    write_json(OUT / "coverage.json", merged)
    return merged


# Retain a local bug index without copying RTL findings into version control.
def bug_index():
    bugs = []
    for path in sorted((ROOT / "bug_reports").glob("BUG-*.md")):
        text = path.read_text(encoding="utf-8", errors="replace")
        found = re.search(r"(?im)^\s*(?:[-*]\s*)?(?:\*\*)?status(?:\*\*)?\s*:\s*(\w+)", text)
        status = found.group(1) if found else "Open"
        bugs.append((path.stem, status))
    return bugs


# Read the revision from the frozen specification for the report.
def workspace_spec_version():
    spec = (ROOT / "docs" / "SPEC.md").read_text(encoding="utf-8-sig")
    header = re.search(r"^\| Version \| ([0-9.]+) \|$", spec, re.M)
    return header.group(1) if header else "Unidentified"


# Generate the reviewable sign-off evidence with explicit blockers and uncovered bins.
def report(state):
    merged = merge(state)
    results = state.get("results", [])
    counts = Counter(result["status"] for result in results)
    lines = ["# Verification regression summary", "",
             "| Item | Result |", "|---|---|",
             "| Specification target | XFMR-SPEC 1.1 |",
             f"| Workspace SPEC revision | {workspace_spec_version()} |",
             f"| Golden model and vectors | {state.get('golden', 'Not run')} |",
             f"| DV syntax and lint | {state.get('lint', 'Not run')} |",
             f"| Traceability and source compliance | {state.get('trace', 'Not run')} |",
             f"| DUT availability | {state.get('message', 'Not checked')} |",
             f"| Run results | {', '.join(f'{key} {count}' for key, count in sorted(counts.items())) or 'No runs'} |",
             "", "## T16 build qualification", "",
             "| PAR | Questa compile and elaboration | Verilator -Wall | Source compliance |",
             "|---|---|---|---|"]
    for cfg in CONFIGS:
        evidence = state.get("build", {}).get(cfg, {})
        outcome = ["PASS" if evidence.get(key) else "Unverified" for key in
                   ("questa_compile_and_load", "verilator_lint", "source_compliance")]
        lines.append(f"| {cfg} | {' | '.join(outcome)} |")
    lines += [
             "", "## Tests and checker qualification", "",
             "| Test | PAR | Seed | Mutation | Result | Evidence |",
             "|---|---|---|---|---|---|"]
    for result in results:
        evidence = result.get("log") or result.get("reason", "")
        if result.get("license_retry"):
            evidence += f" (initial license checkout: {result['license_retry']})"
        if result.get("infrastructure_retry"):
            evidence += f" (initial watchdog: {result['infrastructure_retry']})"
        if result.get("wave_log"):
            evidence += f"; {result['wave_log']}"
        lines.append(f"| {result['test']} | {result['cfg']} | {result['seed']} | "
                     f"{result['mutation'] or '—'} | {result['status']} | {evidence} |")
    if not results:
        lines.append("| — | — | — | — | Not run | — |")
    lines += ["", "## Assertions", "",
              "| PAR | Assertion | Antecedents | Passes | Failures |",
              "|---|---|---|---|---|"]
    for cfg, evidence in merged.items():
        for i in range(1, 15):
            name = f"A{i:02d}"
            attempts, passes, failures = evidence["assertions"].get(name, (0, 0, 0))
            lines.append(f"| {cfg} | {name} | {attempts} | {passes} | {failures} |")
    lines += ["", "## Functional coverage", "", "| PAR | Group | Covered | Required |",
              "|---|---|---|---|"]
    for cfg, evidence in merged.items():
        for group, (hit, required) in sorted(evidence["groups"].items()):
            lines.append(f"| {cfg} | {group} | {hit} | {required} |")
        lines.append(f"| {cfg} | **Total** | {sum(p[0] for p in evidence['groups'].values())} | "
                     f"{sum(p[1] for p in evidence['groups'].values())} |")
    lines += ["", "### Uncovered bins", ""]
    for cfg, evidence in merged.items():
        if evidence["holes"]:
            lines.append(f"- {cfg} ({len(evidence['holes'])}). " + (
                "No successful DUT run produced coverage." if not any(
                    r["status"] == "PASS" and r["cfg"] == cfg and not r["mutation"] for r in results
                ) else "Required observation missing in passed runs."
            ))
            # Coalesce large exhaustive domains instead of producing thousands of rows.
            groups = defaultdict(list)
            for hole in evidence["holes"]:
                group, suffix = hole.split("/", 1)
                groups[group].append(suffix)
            for group, members in sorted(groups.items()):
                if group in {"exp_lut_shift", "exp_u", "gelu_input"} and len(members) > 64:
                    if len(members) == evidence["groups"][group][1]:
                        lines.append(f"  - {group}: all {len(members)} bins.")
                    else:
                        lines.append(f"  - {group}: {', '.join(members)}.")
                else:
                    lines.append(f"  - {group}: {', '.join(members)}.")
    lines += ["", "## Code coverage", ""]
    for cfg in CONFIGS:
        evidence = state.get("code", {}).get(cfg)
        if not isinstance(evidence, list) or not evidence:
            lines.append(f"- {cfg}. {evidence or 'No RTL summary available.'}")
            continue
        lines.append(f"- {cfg}")
        for metric in evidence:
            fields = re.fullmatch(r"(.+?)\s+\d+\s+\d+\s+(\d+)\s+\d+\s+([\d.]+%)", metric)
            if fields:
                name, misses, percent = fields.groups()
                lines.append(f"  - {name} {percent} ({misses} uncovered).")
            else:
                lines.append(f"  - {metric}")
    lines += ["", "## Defects and limitations", ""]
    bugs = bug_index()
    if bugs:
        lines.extend(f"- {bug} ({status})." for bug, status in bugs)
    else:
        lines.append("- No RTL bug reports recorded.")
    lines.extend([
        "- Section 7.3 phase offsets guide reset stimulus. Row results are checked by address after completion.",
        "- Weight and parameter retention are observed indirectly through GEMM and LN.",
        "- Synthesis and the RTL-owned tests are outside this verification environment.",
    ])
    output = DV / "results" / "summary.md"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"[INFO] report {output}")
    return all(not evidence["holes"] for evidence in merged.values())


# Refuse to accidentally clean outside the project-owned output prefix.
def clean():
    if OUT.resolve() != (ROOT / "sim_out" / "dv"):
        raise ValueError("simulation output resolved outside the expected directory")
    if OUT.exists():
        shutil.rmtree(OUT)


# Orchestrate targets and keep independent verification running after a setup failure.
def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("compile", "run", "regress", "golden", "cov",
                                           "report", "selfcheck", "lint", "ci", "clean", "trace"))
    parser.add_argument("--test", choices=(*TESTS, "T16"), default="T01")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--cfg", choices=CONFIGS, default="par8")
    parser.add_argument("--seeds", type=int, default=10)
    parser.add_argument("--timeout", type=int, default=120)
    parser.add_argument("--global-timeout", type=int, default=3600)
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument("--wave", action="store_true")
    args = parser.parse_args()
    if args.seeds < 1 or args.timeout < 1 or args.global_timeout < 1:
        parser.error("seed count and watchdog values must be positive")
    action = args.action
    build_test = action == "run" and args.test == "T16"
    if build_test:
        action = "lint"
    state_path = OUT / "state.json"
    if action == "clean":
        clean()
        return 0
    if action == "trace":
        return int(not traceability())
    if action in ("cov", "report"):
        state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.is_file() else {}
        if action == "cov":
            merge(state)
        else:
            report(state)
        return 0

    cases = matrix(args.seeds)
    mutations = [Case(test, 1, cfg, mutation) for cfg in CONFIGS
                 for mutation, test in CHECKER_CASES.items()]
    if action == "run":
        cases = [Case(args.test, args.seed, args.cfg)]
    if action == "selfcheck":
        cases = mutations
    if action == "golden":
        return int(not golden(cases))

    state = {"results": [], "build": {}}
    if action == "ci":
        model_ok = golden(cases + mutations)
        state["golden"] = "PASS" if model_ok else "FAIL"
    elif action in ("run", "regress", "selfcheck"):
        generate_cases(cases)
    if action in ("ci", "lint"):
        lint_ok = lint_dv()
        state["lint"] = "PASS" if lint_ok else "FAIL"
    else:
        lint_ok = True
    if action == "ci" or build_test:
        trace_ok = traceability()
        state["trace"] = "PASS" if trace_ok else "FAIL"
    else:
        trace_ok = True

    available, coverage, reason = setup_questa()
    state["message"] = reason
    print(f"[{'INFO' if available else 'FAIL'}] {reason}")
    for cfg in CONFIGS:
        state["build"][cfg] = dict(
            source_compliance=(action == "ci" or build_test) and trace_ok,
            questa_compile_and_load=available and load_config(cfg),
            verilator_lint=action in ("lint", "ci") and FILE_LIST.is_file() and verilator(cfg),
        )
    setup_ok = available and all(value["questa_compile_and_load"] for value in state["build"].values())
    if not setup_ok and available:
        reason = "Questa could not elaborate one or both requested PAR configurations."
        state["message"] = reason
    if action in ("ci", "run", "regress", "selfcheck"):
        if action == "ci":
            cases = mutations + cases
        can_run = setup_ok and state.get("golden") != "FAIL"
        state["results"] = execute(cases, can_run, coverage,
                                   reason if setup_ok is False else "Golden qualification failed.", args)
        state["code"] = code_report(state["results"]) if coverage and can_run else {}
        write_json(state_path, state)
        closed = report(state)
        success = all(result["status"] == "PASS" for result in state["results"])
        if action == "ci":
            success = success and closed and trace_ok and lint_ok and all(
                evidence["verilator_lint"] for evidence in state["build"].values()
            )
        return int(not success)
    if action == "lint":
        build = state["build"]
        if build_test:
            evidence = build[args.cfg]
            passed = lint_ok and trace_ok and all(evidence.values())
            print(f"[{'PASS' if passed else 'FAIL'}] T16 {args.cfg}")
            return int(not passed)
        return int(not (lint_ok and all(value["verilator_lint"] for value in build.values())))
    return int(not setup_ok)


if __name__ == "__main__":
    raise SystemExit(main())
