"""Build deterministic, cycle-indexed pin vectors and datapath coverage.

Parameters: command line selects test T01–T15, seed, PAR and output path.
Operation: the header identifies the test, PAR and seed. Each following record
holds repeat, packed host pins and packed expected response. Coverage is
credited by the regression only after the complete vector file passes.
Cases: test functions follow the numbered verification plan.
"""

import argparse
from collections import Counter
from dataclasses import replace
import json
from pathlib import Path
from random import Random

from golden import (
    CONFIG_WIDTHS, Config, D, HostCycle, Op, PortModel, address, busy_cycles,
    exp2, invalid_reasons, pack_config, pack_row,
)

ZERO = (0,) * D
CONTROL = HostCycle()
FINAL_SITES = {"gemm", "attn_final", "add", "ln_affine", "gelu"}


# Pack protocol fields in the same order as the testbench packed structures.
def pack_fields(*fields):
    word = 0
    for value, width in fields:
        word = (word << width) | (value & ((1 << width) - 1))
    return word


# Encode lane zero explicitly for score and weight-observability witnesses.
def lane(value):
    return (value,) + ZERO[1:]


# Cycle through a short pattern without changing the physical word width.
def pattern(*values):
    return tuple(values[i % len(values)] for i in range(D))


# Own a fresh port model so every test has independent memory and timing.
class Vectors:
    # Track pin vectors, observed-through-results credit and accepted op pairs.
    def __init__(self, par, seed):
        self.par = par
        self.model = PortModel(par)
        self.rng = Random(seed)
        self.records = []
        self.coverage = Counter()
        self.previous_op = None
        self.current_op = None
        self.input_class = None

    # Classify only arithmetic that ran against the accepted configuration.
    def trace(self, event, *value):
        if event == "row":
            _, source = value
            self.input_class = (
                "zero" if not any(source) else
                "boundary" if any(x in (-128, 127) for x in source) else "ordinary"
            )
            self.hit(f"input_class/{self.current_op}/{self.input_class}")
        elif event == "rne":
            site, kind, operand, _, _ = value
            sign = "neg" if operand < 0 else "nonneg"
            self.hit(f"rne/{site}/{sign}/{kind}")
            if site in FINAL_SITES:
                self.hit(f"output_cross/{self.current_op}/{self.input_class}/{kind}")
        elif event == "sat":
            site, result, operand = value
            if result != operand:
                kind = "sat_neg" if operand < 0 else "sat_pos"
                self.hit(f"sat/{site}/{kind}")
                if site in FINAL_SITES:
                    self.hit(f"output_cross/{self.current_op}/{self.input_class}/{kind}")
        elif event == "gelu":
            x, a, p, sign, _ = value
            self.hit(f"gelu_input/{x}")
            self.hit(f"gelu_poly/{'negative' if p < 0 else 'zero' if p == 0 else 'positive'}")
            self.hit(f"gelu_sign/{sign}")
            self.hit(f"gelu_magnitude/{a}")
        elif event == "tile":
            _, base, _, _, rescale, _, _ = value
            if base:
                self.hit(f"rescale/{'one' if rescale == 32768 else 'zero' if not rescale else 'fraction'}")
        elif event == "ln_norm":
            _, _, var, root, _ = value
            kind = "zero" if not root else "exact" if root * root == var * 256 else "floor"
            self.hit(f"sqrt/{kind}")

    # Keep the bin hierarchy stable in the JSON manifest.
    def hit(self, name):
        self.coverage[name] += 1

    # Serialize one sampled edge and collapse repeated identical pin states.
    def edge(self, host=CONTROL, *, random_gap=False, credit_datapath=True):
        pre_busy = self.model.remaining > 0
        if not host.rst_n:
            self.previous_op = None
        if host.start and host.rst_n and not pre_busy:
            cfg = host.cfg
            reasons = invalid_reasons(cfg)
            if not reasons:
                op = Op(cfg.op).name.lower()
                self.current_op = op
                self.hit(f"operation/{op}")
                self.hit(f"size/{op}/{cfg.s}")
                if cfg.op == Op.GEMM:
                    self.hit(f"gemm_chunks/{cfg.kb}")
                if cfg.op == Op.ATTN:
                    self.hit(f"attn_size/{cfg.causal}/{cfg.s}")
                if self.previous_op is not None:
                    self.hit(f"transition/{self.previous_op}/{op}")
                self.previous_op = op
            else:
                for reason in reasons:
                    self.hit(f"invalid/{reason}")
            if self.model.done:
                self.hit(f"done_overlap/{int(self.model.err)}/{int(bool(reasons))}")
        response = self.model.step(host, self.trace if credit_datapath else None)
        ta, td = host.tensor_write or (0, ZERO)
        wa, wd = host.weight_write or (0, ZERO)
        pa, (gamma, bias) = host.parameter_write or (0, (0, 0))
        pins = pack_fields(
            (int(host.rst_n), 1), (int(host.start), 1),
            (pack_config(host.cfg), sum(CONFIG_WIDTHS)),
            (host.tensor_write is not None, 1), (ta, 10), (pack_row(td) if host.tensor_write else 0, 512),
            (host.weight_write is not None, 1), (wa, 10), (pack_row(wd) if host.weight_write else 0, 512),
            (host.parameter_write is not None, 1), (pa, 10), (gamma, 16), (bias, 32),
            (host.tensor_read is not None, 1), (host.tensor_read or 0, 10),
            (host.status_read is not None, 1), (host.status_read or 0, 6),
        )
        m, l = response.status or (0, 0)
        expected = pack_fields(
            (response.busy, 1), (response.done, 1), (response.err, 1),
            (response.tensor is not None, 1), (pack_row(response.tensor) if response.tensor is not None else 0, 512),
            (response.status is not None, 1), (m, 16), (l, 22),
        )
        if random_gap:
            if host != CONTROL or response.busy or response.done or response.tensor or response.status:
                raise ValueError("random gaps require an inert sample")
            self.records.append([-1, pins, expected])
        elif self.records and self.records[-1][0] > 0 and self.records[-1][1:] == [pins, expected]:
            self.records[-1][0] += 1
        else:
            self.records.append([1, pins, expected])
        return response

    # Insert stable cycles without packing all-zero data once per clock.
    def idle(self, cycles):
        if not cycles:
            return
        if self.model.remaining >= cycles and self.model.tensor_response is None \
                and self.model.status_response is None:
            self.edge()
            rest = cycles - 1
            if rest:
                self.model.remaining -= rest
                self.records[-1][0] += rest
                if not self.model.remaining:
                    self.model.result.commit(self.model.memory)
                    self.model.done = True
            return
        for _ in range(cycles):
            self.edge()

    # Hold reset across two clocks and leave release to the next vector.
    def reset(self, *, start=False):
        for _ in range(2):
            self.edge(HostCycle(rst_n=False, start=start))

    # Load rows in address order through the tensor write pins.
    def tensor(self, slot, rows):
        for index, row in enumerate(rows):
            self.edge(HostCycle(tensor_write=(address(slot, index), row)))

    # Load all input columns and paired affine coefficients.
    def coefficients(self, slot, columns=None, params=None):
        columns = columns if columns is not None else [ZERO] * D
        params = params if params is not None else [(1, 0)] * D
        for index, (col, pair) in enumerate(zip(columns, params, strict=True)):
            addr = address(slot, index)
            self.edge(HostCycle(weight_write=(addr, col), parameter_write=(addr, pair)))

    # Update affine coefficients independently of weight memory.
    def parameters(self, slot, params):
        for index, pair in enumerate(params):
            self.edge(HostCycle(parameter_write=(address(slot, index), pair)))

    # Launch and advance through the final busy edge, leaving completion pending.
    def launch(self, cfg, **pins):
        self.edge(HostCycle(start=True, cfg=cfg, **pins))
        self.idle(self.model.remaining)

    # Request both read streams in parallel, scoring each qualified response.
    def read(self, tensor=(), status=(), *, drain=True):
        from itertools import zip_longest

        for tensor_addr, status_addr in zip_longest(tensor, status):
            self.edge(HostCycle(tensor_read=tensor_addr, status_read=status_addr))
        if drain:
            self.edge()

    # Read all destination rows and ATTN status, starting on the done cycle.
    def result(self, cfg):
        self.read((address(cfg.dst, row) for row in range(cfg.s)),
                  range(cfg.s) if cfg.op == Op.ATTN else ())

    # Run a normal operation and score every produced row.
    def operation(self, cfg):
        self.launch(cfg)
        self.result(cfg)

    # Stamp records with the DUT-independent reference and expected bins.
    def write(self, path, test, seed):
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="ascii", newline="\n") as stream:
            stream.write(f"{test} {self.par} {seed}\n")
            for repeat, pins, expected in self.records:
                stream.write(f"{repeat} {pins:x} {expected:x}\n")
        path.with_suffix(".json").write_text(
            json.dumps(dict(sorted(self.coverage.items())), indent=2) + "\n", encoding="utf-8"
        )


# T01 verifies address layout, byte patterns and both synchronous read ports.
def memory_pins(v):
    words = [ZERO, (-1,) * D, pattern(-86, 85)]
    words.extend(tuple(1 << bit if i == col and bit < 7 else -128 if i == col else 0
                       for i in range(D)) for col in range(D) for bit in range(8))
    for slot in range(16):
        v.tensor(slot, [words[(slot * D + row) % len(words)] for row in range(D)])
    v.operation(Config(op=Op.ATTN, s=2, dst=15))
    v.read(range(1024), list(range(2)) * 512)
    v.read(status=[1, 0])
    for addr in (0, 63, 64, 1023):
        v.edge(HostCycle(tensor_write=(addr, pattern(127, -128)),
                         tensor_read=addr, status_read=0))
        v.edge(HostCycle(tensor_read=addr, status_read=1))
    v.edge()
    v.hit("case/T01/memory_pins")
    v.hit("case/T01/pipelined_reads")


# T02 exercises one to four chunks, signed limits and every active-source alias.
def gemm(v):
    v.tensor(0, [(1,) * D])
    v.coefficients(0, [(1,) * D] + [ZERO] * 63, [(0, 36)] + [(0, 0)] * 63)
    v.operation(Config(op=Op.GEMM, shift=1))
    v.hit("case/appendix_a/A.6")
    v.hit("case/T02/column_signature")
    for slot in range(12, 16):
        v.coefficients(slot, [lane(n - 32) if n % 2 else pattern(-128, 127) for n in range(D)])
    ties = (1, 3, -1, -3, 5, 7, -5, -7, 253, 255, -255, -257)
    v.parameters(15, [(0, ties[n % len(ties)]) for n in range(D)])
    v.tensor(15, [ZERO])
    v.operation(Config(op=Op.GEMM, src_a=15, wsel=15, psel=15, shift=1, dst=15))
    for kb in range(1, 5):
        for chunk in range(kb):
            for slot in range(16 - kb, 16):
                v.tensor(slot, [pattern(-128, 127, slot, -row) for row in range(D)])
            v.operation(Config(op=Op.GEMM, s=64 if chunk == 0 else 1,
                               src_a=16-kb, wsel=16-kb, kb=kb, dst=16-kb+chunk,
                               mult=65535, shift=24))
    v.coefficients(0, [pattern(127, -128), pattern(-128, 127)] * 32,
                   [(-32768, -(1 << 31)), (32767, (1 << 31) - 1)] * 32)
    v.tensor(0, [pattern(-128, 127)])
    for shift in (0, 31, 63):
        v.operation(Config(op=Op.GEMM, mult=65535, shift=shift))
    values = (-1024, 1024, -6, -2, -1, 0, 1, 2, 3, 6)
    v.coefficients(0, params=[(0, values[i % len(values)]) for i in range(D)])
    v.tensor(0, [ZERO, lane(-128), lane(5)])
    v.operation(Config(op=Op.GEMM, s=3, shift=2))
    v.hit("case/T02/chunk_alias")
    v.hit("case/T02/gemm_pressure")


# T03 observes maxima, masks, programmable score scale and tile rescaling.
def attention(v):
    v.tensor(0, [lane(1)] * 16)
    v.tensor(1, [lane(3)] * 8 + [lane(5)] * 8)
    v.tensor(2, [lane(10)] * 8 + [lane(30)] * 8)
    for causal in (0, 1):
        v.operation(Config(op=Op.ATTN, s=16, mult=32, causal=causal))
        v.hit(f"case/appendix_a/A.{1 + causal}")
    v.tensor(1, [ZERO, lane(1)])
    v.tensor(2, [lane(100), ZERO])
    v.operation(Config(op=Op.ATTN, s=2, mult=16))
    v.hit("case/appendix_a/A.3")
    for size in sorted({1, 2, v.par-1, v.par, v.par+1, 2*v.par-1, 2*v.par, 2*v.par+1, 63, 64}):
        for causal in (0, 1):
            v.tensor(0, [pattern(1, -1)] * size)
            v.tensor(1, [lane(-128 if row < v.par else 127) for row in range(size)])
            v.tensor(2, [pattern(-128, 127, row) for row in range(size)])
            v.operation(Config(op=Op.ATTN, s=size, causal=causal, dst=0, mult=65535))
    for mult, shift in ((1, 1), (3, 1), (7, 2), (65535, 63), (0, 0)):
        v.tensor(0, [lane(1)] * 4)
        v.tensor(1, [lane(x) for x in (-3, -1, 1, 3)])
        v.tensor(2, [pattern(-9, 0, 7, 2)] * 4)
        v.operation(Config(op=Op.ATTN, s=4, mult=mult, shift=shift))
    # Unequal tiles and diverse products expose rounding in the running sums.
    for gap in (1, 5, 16, 31, 32, 128, 256, 480, 512, 544):
        size = v.par + 1
        v.tensor(0, [pattern(1)] * size)
        v.tensor(1, [lane(-(i % 5)) for i in range(v.par)] + [score_word(gap)])
        v.tensor(2, [pattern(-128, 127, i, -i) for i in range(size)])
        v.operation(Config(op=Op.ATTN, s=size))
    # An odd E(2) or E(5) scaled by E(32)=16384 creates a half tie.
    for gap in (2, 5):
        size = v.par + 1
        v.tensor(0, [(1,) * D] * size)
        below_cutoff = tuple(-x for x in score_word(544))
        v.tensor(1, [ZERO, lane(-gap)] + [below_cutoff] * (v.par - 2) + [lane(32)])
        v.tensor(2, [ZERO, pattern(-3, -1, 1, 3)] + [ZERO] * (v.par - 1))
        v.operation(Config(op=Op.ATTN, s=size))
    # Equal scores make the final output the integer reciprocal-weighted mean.
    v.tensor(0, [ZERO, lane(-128), lane(7), lane(7)])
    v.tensor(1, [ZERO] * 4)
    v.tensor(2, [pattern(-3, -1, 0, 1, 3), ZERO, ZERO, ZERO])
    for size in (3, 4):
        v.operation(Config(op=Op.ATTN, s=size, causal=1))
        v.operation(Config(op=Op.ATTN, s=size))
    # Exercise both slot endpoints in all active source selectors.
    v.tensor(15, [lane(3), lane(-4)])
    for a, b, c in ((15, 0, 0), (0, 15, 15), (15, 15, 0), (0, 0, 15)):
        v.operation(Config(op=Op.ATTN, s=2, src_a=a, src_b=b, src_c=c, dst=14))
    # With six equal weights, a value sum of 3 distinguishes floor(rc) from ceil(rc).
    v.tensor(0, [ZERO] * 6)
    v.tensor(1, [ZERO] * 6)
    v.tensor(2, [pattern(3, 9, -3, -9)] + [ZERO] * 5)
    v.operation(Config(op=Op.ATTN, s=6))
    v.hit("case/T03/q_alias")
    v.hit("case/T03/minimum_score")
    v.hit("case/T03/score_max")


# Construct a signed dot product with an all-one query and no score saturation.
def score_word(value):
    parts = [0] * D
    for index in range(D):
        parts[index] = min(value, 127)
        value -= parts[index]
    if value:
        raise ValueError("score_word requires 0 <= score <= 8128")
    return tuple(parts)


# T04 recovers E(u) through status even when output INT8 masks a small error.
def exp_sweep(v):
    v.tensor(0, [(1,) * D] * 2)
    v.tensor(1, [ZERO])
    v.tensor(2, [pattern(-128, 127, 0), pattern(127, -128, 1)])
    cfg = Config(op=Op.ATTN, s=2)
    for u in range(576):
        v.edge(HostCycle(tensor_write=(65, score_word(u))))
        v.operation(cfg)
        assert v.model.memory.status[0] == (u, 32768 + exp2(u))
        v.hit(f"exp_u/{u}")
        v.hit(f"exp_lut_shift/{u // 32}/{u % 32}")
    v.tensor(1, [lane(-128), lane(127)])
    v.operation(replace(cfg, mult=65535))
    assert v.model.memory.status[0] == (32767, 32768)
    v.hit("exp_u/65535")


# T05 separates signed rounding witness patterns from saturation and aliasing.
def add(v):
    v.tensor(0, [pattern(5, -3, 100, 127)])
    v.tensor(1, [pattern(2, -2, 100, 127)])
    v.operation(Config(shift=1))
    v.hit("case/appendix_a/A.7")
    for size in (1, 4, 64):
        for dst, a, b in ((3, 0, 1), (0, 0, 1), (1, 0, 1), (0, 0, 0)):
            for ma, mb, shift in ((1, 1, 1), (1, 0, 2), (65535, 65535, 0),
                                  (65535, 0, 63), (0, 0, 0)):
                v.tensor(0, [pattern(-128, 127, -7, -5, -3, -1, 1, 3, 5, 7, row)
                             for row in range(size)])
                v.tensor(1, [pattern(127, -128, 0, 1, -1, 0, 0, 0)] * size)
                v.operation(Config(s=size, dst=dst, src_a=a, src_b=b,
                                   mult=ma, mult_b=mb, shift=shift))
    v.tensor(0, [ZERO, lane(-128), lane(7)])
    v.tensor(1, [pattern(-128, 127, -6, -2, -1, 0, 1, 2, 3, 6)] * 3)
    v.operation(Config(s=3, mult=0, shift=2))
    v.operation(Config(s=3, mult=0, mult_b=2))
    v.tensor(15, [lane(-32), lane(24), lane(-7)])
    v.operation(Config(s=3, src_a=15, src_b=0, dst=14))
    v.operation(Config(s=3, src_a=0, src_b=15, dst=15))
    v.hit("case/T05/row_identity")


# T06 scores constant rows, exact/floor roots, affine boundaries and aliases.
def layer_norm(v):
    v.tensor(0, [(10,) * 32 + (-10,) * 32])
    v.coefficients(0, params=[(64, 0)] * D)
    v.operation(Config(op=Op.LN, shift=10))
    v.hit("case/appendix_a/A.4")
    rows = [ZERO, (-128,) * D, (127,) * D, (19,) * D,
            (127,) * 32 + (-128,) * 32, lane(127), pattern(-3, 5, 6)]
    rows.extend(tuple(((lane_index * 31 + (row+1) * (lane_index**2 + 17)) % 256) - 128
                      for lane_index in range(D)) for row in range(64-len(rows)))
    for params, shift in (
        ([(64, 0)] * D, 10),
        ([(0, n - 32) for n in range(D)], 2),
        ([(32767, 2147483647), (-32768, -2147483648)] * 32, 0),
        ([(1, 0), (-1, 1), (17, 3), (-17, -3)] * 16, 8),
    ):
        v.tensor(0, rows)
        v.coefficients(15, params=params)
        v.operation(Config(op=Op.LN, s=64, psel=15, shift=shift, dst=0))
    # These legal rows make c*rc land exactly halfway at the z scale.
    tie_even = (
        -90, 77, -74, 23, -121, -116, 39, 82, 26, -78, 46, -89, 5, -106, 67, 119,
        -42, -92, 15, 40, 42, -25, 38, 86, -11, -85, 58, -46, -76, -27, -23, 122,
        75, 25, 39, -88, -74, -38, 37, 101, -74, 21, -107, -35, 93, 18, -108, 43,
        -5, -48, 95, 14, -55, -64, -23, 90, 37, -35, 22, 29, -104, -22, 72, -99,
    )
    tie_odd = (
        -2, -2, 1, -13, -14, -6, 6, -8, -10, 2, 4, -2, -5, 6, -4, 6,
        -8, -7, -7, 8, 1, 8, 8, -12, 15, -4, -5, -8, -5, 4, -16, -14,
        8, 5, 4, 4, -12, 13, -1, -2, 1, 8, 13, 12, -8, -14, -1, -14,
        -12, -7, -8, -12, -12, 2, 14, 14, 5, 7, 11, 5, 9, 12, -15, -10,
    )
    for row, n, magnitude in ((tie_even, 31, 1942), (tie_odd, 24, 1856)):
        for sign in (1, -1):
            v.tensor(0, [tuple(sign * x for x in row)])
            params = [(0, 0)] * D
            # Remove the expected z so one incorrect LSB survives INT8 output.
            params[n] = (1, -sign * magnitude)
            v.coefficients(15, params=params)
            v.operation(Config(op=Op.LN, psel=15))
    values = (-1024, 1024, -6, -2, -1, 0, 1, 2, 3, 6)
    v.tensor(0, [ZERO, lane(-128), (-33, -26, -85) + ZERO[3:]])
    v.coefficients(15, params=[(0, values[i % len(values)]) for i in range(D)])
    v.operation(Config(op=Op.LN, psel=15, s=3, shift=2))
    v.hit("case/T06/divider_probe")


# T07 drives every signed input under all selected polynomial boundary families.
def gelu(v):
    rows = [tuple(range(base, base + D)) for base in range(-128, 128, D)]
    v.tensor(0, [pattern(32, -32, 0)])
    v.operation(Config(op=Op.GELU, mult=37, shift=19))
    v.hit("case/appendix_a/A.5")
    for b, k, mult, shift in (
        (80, 7092, 37, 19), (0, 0, 0, 0), (0, 1, 1, 1),
        (1, 1, 1, 2), (127, 1, 3, 15), (128, 0, 1, 13), (128, 0, 1, 0),
        (1023, 0, 65535, 0), (1023, 1048575, 65535, 63), (1023, 1048575, 1, 22),
    ):
        v.tensor(15, rows)
        v.operation(Config(op=Op.GELU, s=4, src_a=15, dst=15, gelu_b=b,
                           gelu_k=k, mult=mult, shift=shift))
    v.tensor(0, [ZERO, pattern(1, 2, 3, 5, 7, -1, -3, -7)])
    for b, k, shift in ((0, 1, 2), (0, 1, 3), (7, 49, 0), (128, 0, 0)):
        v.operation(Config(op=Op.GELU, s=2, gelu_b=b, gelu_k=k, shift=shift))


# T08 leaves unused tensor rows unwritten during the entire test.
def unwritten(v):
    size = v.par + 1
    for slot in range(3):
        v.tensor(slot, [lane(1 + slot)] * size)
    v.coefficients(0)
    for op in Op:
        for causal in ((0, 1) if op == Op.ATTN else (0,)):
            v.operation(Config(op=op, s=size, causal=causal))
    v.hit("case/T08/unwritten")


# T09 covers the exact ADD trace and accepted starts on an earlier done cycle.
def protocol(v):
    v.tensor(0, [lane(x) for x in range(4)])
    v.tensor(1, [lane(2)] * 4)
    normal = Config(s=4, dst=4)
    v.operation(normal)
    v.idle(1)
    v.hit("case/T09/normal_example")
    v.edge(HostCycle(start=True, cfg=normal))
    for tick in range(12):
        v.edge(HostCycle(start=True, cfg=Config(op=5 + tick % 3, s=127-tick),
                         tensor_read=tick, status_read=tick))
    v.launch(replace(normal, dst=3), tensor_read=address(4, 0))
    v.edge(HostCycle(start=True, cfg=Config(s=0), tensor_read=address(3, 1)))
    v.edge(HostCycle(start=True, cfg=Config(op=7)))
    v.launch(normal)
    v.result(normal)
    v.hit("case/T09/config_capture")
    # Every operation must ignore fields belonging exclusively to other opcodes.
    v.tensor(2, [lane(3)] * 4)
    v.coefficients(0)
    unused = {
        Op.GEMM: ("causal", "src_b", "src_c", "mult_b", "gelu_b", "gelu_k"),
        Op.ATTN: ("wsel", "kb", "psel", "mult_b", "gelu_b", "gelu_k"),
        Op.ADD: ("causal", "src_c", "wsel", "kb", "psel", "gelu_b", "gelu_k"),
        Op.LN: ("causal", "src_b", "src_c", "wsel", "kb", "mult", "mult_b", "gelu_b", "gelu_k"),
        Op.GELU: ("causal", "src_b", "src_c", "wsel", "kb", "psel", "mult_b"),
    }
    poison = dict(causal=1, src_b=15, src_c=15, wsel=15, kb=7, psel=15,
                  mult=65535, mult_b=65535, gelu_b=1023, gelu_k=1048575)
    for op, fields in unused.items():
        baseline = Config(op=op, s=4, shift=3)
        v.operation(baseline)
        for field in fields:
            v.operation(replace(baseline, **{field: poison[field]}))
        v.operation(replace(baseline, **{field: poison[field] for field in fields}))
    v.hit("case/T09/unused_fields")


# T10 independently fingerprints each write port before, during and after busy.
def write_arbitration(v):
    v.tensor(0, [lane(1)])
    v.tensor(1, [lane(2)])
    v.coefficients(0)
    gemm_cfg = Config(op=Op.GEMM)
    v.edge(HostCycle(start=True, cfg=gemm_cfg, tensor_read=0,
                     tensor_write=(0, lane(3)), weight_write=(0, lane(4)),
                     parameter_write=(0, (64, 5))))
    while v.model.remaining:
        v.edge(HostCycle(start=True, cfg=Config(s=0),
                         tensor_write=(0, lane(-11)), weight_write=(0, lane(-12)),
                         parameter_write=(0, (-13, -14))))
    v.edge(HostCycle(start=True, cfg=replace(gemm_cfg, dst=4),
                     tensor_read=192, tensor_write=(0, lane(5)),
                     weight_write=(0, lane(6)), parameter_write=(0, (192, 7))))
    v.idle(v.model.remaining)
    v.read([256, 0, 192])
    v.operation(Config(op=Op.LN, shift=15))
    v.edge(HostCycle(tensor_read=0, tensor_write=(0, lane(9))))
    v.edge(HostCycle(tensor_read=64, tensor_write=(0, lane(10))))
    v.read([0, 64])
    v.hit("case/T10/all_write_ports")

    # Seed status and isolate the weight and affine probes in different sets.
    v.tensor(2, [lane(11)])
    v.tensor(5, [pattern(1, -1)])
    v.coefficients(2)
    v.parameters(1, [(0, 0)] * D)
    v.operation(Config(op=Op.ATTN, dst=6))
    rejected = Config(op=Op.ATTN, dst=1)
    for context, value in (("idle", 2), ("valid_done", 3), ("invalid_done", 4)):
        if context == "valid_done":
            v.launch(Config(dst=4))
        elif context == "invalid_done":
            v.edge(HostCycle(start=True, cfg=rejected))
        before = v.edge(HostCycle(
            start=True, cfg=rejected, tensor_read=128, status_read=0,
            tensor_write=(128, lane(11 + value)), weight_write=(128, lane(value)),
            parameter_write=(64, (3 * value, 1024 * value)),
        ))
        assert not before.busy
        assert (before.done, before.err) == (context != "idle", context == "invalid_done")
        v.read([128, 64, 384], [0])
        v.operation(Config(op=Op.GEMM, wsel=2, dst=7))
        v.operation(Config(op=Op.LN, src_a=5, psel=1, shift=10, dst=7))
        for port in ("tensor", "weight", "parameter"):
            v.hit(f"invalid_start_write/{context}/{port}")


# T11 isolates each invalid predicate and checks retention around error trains.
def invalid(v):
    v.tensor(0, [lane(2), lane(8)])
    v.tensor(1, [lane(3), lane(5)])
    v.tensor(2, [lane(9), lane(1)])
    v.coefficients(0, [lane(n % 7) for n in range(D)], [(64, n) for n in range(D)])
    v.operation(Config(op=Op.ATTN, s=2))
    for cfg in (
        *(Config(op=op) for op in (5, 6, 7)),
        *(Config(s=size) for size in (0, 65, 127)),
        *(Config(op=Op.GEMM, kb=kb) for kb in (0, 5, 6, 7)),
        Config(op=Op.GEMM, kb=4, src_a=13), Config(op=Op.GEMM, kb=4, wsel=13),
        Config(op=Op.ATTN, dst=1), Config(op=Op.ATTN, dst=2),
        Config(op=Op.ATTN, dst=1, src_c=1),
        Config(op=7, s=127),
    ):
        v.edge(HostCycle(start=True, cfg=cfg, tensor_read=192, status_read=0))
        v.hit(f"invalid_case/{cfg.op}/{cfg.s}/{cfg.kb}/{cfg.src_a}/{cfg.wsel}/{cfg.dst}/{cfg.src_c}")
    v.read([0, 1, 64, 65, 128, 129, 192, 193], [0, 1])
    v.operation(Config(op=Op.GEMM, s=2, dst=4))
    v.operation(Config(op=Op.LN, s=2, shift=10, dst=4))
    # Exercise an isolated three-row error trace after returning to idle.
    v.edge(HostCycle(start=True, cfg=Config(s=0)))
    v.idle(2)
    v.operation(Config())
    v.hit("case/T11/invalid_example")


# Load only the memory needed for the reset and recovery programs.
def reset_sources(v):
    for slot in range(4):
        v.tensor(slot, [pattern(1, -2, slot, 7)] * 2)
        v.coefficients(slot, [lane(n % 7) for n in range(D)], [(64, n) for n in range(D)])


# T12 aborts inside each informative phase and observes first-edge recovery.
def reset_recovery(v):
    reset_sources(v)
    v.operation(Config(op=Op.ATTN, s=2))
    v.edge(HostCycle(tensor_read=192, status_read=0))
    v.edge(HostCycle(rst_n=False, start=True, tensor_read=192, status_read=0))
    v.launch(Config(op=Op.GEMM, s=2, dst=4))
    v.result(Config(op=Op.GEMM, s=2, dst=4))
    v.operation(Config(op=Op.LN, s=2, dst=4))
    v.read([192, 193], [0, 1])
    v.hit("case/T12/read_masks")
    v.hit("case/T12/idle_reset")
    for op in Op:
        cfg = Config(op=op, s=2, kb=4 if op == Op.GEMM else 1)
        v.edge(HostCycle(start=True, cfg=cfg), credit_datapath=False)
        length = v.model.remaining
        offsets = {0, length - 1, length // 2 - 1, length // 2, v.rng.randrange(length)}
        last_chunk = 3 * (1 + D // v.par)
        offsets.update({
            Op.GEMM: (1, last_chunk, last_chunk + 1, length // 2 - 2),
            Op.ATTN: (1, 2, 3, 4, 5, 22, 41, 42, 43),
            Op.ADD: (1, 2), Op.LN: (1, 2, 10, 21, 22, 44, 58, 59, 60, 61),
            Op.GELU: (1, 2, 3),
        }[op])
        for index, offset in enumerate(sorted(offsets)):
            if index:
                v.edge(HostCycle(start=True, cfg=cfg), credit_datapath=False)
            v.idle(offset)
            v.reset(start=True)
            v.hit(f"reset_offset/{op.name.lower()}/{offset}")
            recovery = Config(op=Op.GELU, gelu_b=0, gelu_k=1)
            v.launch(recovery, tensor_write=(0, lane(5)))
            v.result(recovery)
            v.idle(length + 2)
            reset_sources(v)
            v.operation(Config(op=Op.ATTN, s=2))
    # An idle reset leaves inputs usable at the very first released edge.
    v.reset(start=True)
    v.operation(Config(s=2))
    v.hit("case/T12/reloaded")


# T13 reads every known tensor and status entry after each short operation.
def state_integrity(v):
    for slot in range(16):
        v.tensor(slot, [pattern(slot, -row, (slot + row) % 128) for row in range(D)])
    v.coefficients(0)
    v.operation(Config(op=Op.ATTN, s=64))
    for op in Op:
        cfg = Config(op=op, s=2, dst=15, shift=6)
        v.launch(cfg)
        v.read(range(1024), range(64))
    v.hit("case/T13/all_addresses")
    v.launch(Config(op=7))
    v.read(range(1024), range(64))
    v.hit("case/T13/invalid_preserved")


# T14 varies launch order, edge gaps and source patterns over many operations.
def soak(v):
    for slot in range(3):
        v.tensor(slot, [pattern(-128, 127, 0, 1, -7, slot)] * D)
    v.coefficients(0, [lane(n % 17 - 8) for n in range(D)], [(64, n - 32) for n in range(D)])
    pairs = [(a, b) for a in Op for b in Op]
    v.rng.shuffle(pairs)
    sequence = [op for pair in pairs for op in pair]
    sequence.extend(v.rng.choices(list(Op), k=50))
    for index, op in enumerate(sequence):
        v.edge(random_gap=True)
        if index % 9 == 0:
            v.edge(HostCycle(start=True, cfg=Config(op=7)))
        v.edge(HostCycle(tensor_write=(0, pattern(*v.rng.choices(
            [-128, -127, -1, 0, 1, 126, 127], weights=[4, 1, 2, 5, 2, 1, 4], k=8)))))
        cfg = Config(op=op, s=v.rng.choice([1, 1, 2, v.par, v.par+1, 64]),
                     dst=0 if index % 7 == 0 else 3, causal=v.rng.randrange(2),
                     mult=v.rng.choice([0, 1, 1, 3, 65535]),
                     shift=v.rng.choice([0, 1, 3, 10, 15, 19, 63]))
        v.edge(HostCycle(start=True, cfg=cfg))
        v.edge(HostCycle(start=True, cfg=Config(s=0), tensor_write=(0, ZERO),
                         weight_write=(0, ZERO), parameter_write=(0, (0, 0))))
        v.idle(v.model.remaining)
        v.result(cfg)
        v.read([0, 64, 128], range(cfg.s) if op == Op.ATTN else ())


# T15 keeps all intermediate tensors on the DUT and scores each stage.
def block(v):
    v.tensor(0, [pattern(row - 32, 3, -7, 12, -12) for row in range(D)])
    for slot in range(12):
        columns = []
        for n in range(D):
            col = [0] * D
            col[(n + slot) % D] = 1 + slot % 3
            col[(n + slot + 3) % D] = -1
            columns.append(tuple(col))
        v.coefficients(slot, columns, [(64, n % 3 - 1) for n in range(D)])
    stages = [
        Config(op=Op.LN, src_a=0, dst=1, shift=10),
        *(Config(op=Op.GEMM, src_a=1, dst=2+i, wsel=i, shift=1) for i in range(3)),
        Config(op=Op.ATTN, src_a=2, src_b=3, src_c=4, dst=5, shift=5),
        Config(op=Op.GEMM, src_a=5, dst=6, wsel=3, shift=1),
        Config(src_a=0, src_b=6, dst=7, shift=1),
        Config(op=Op.LN, src_a=7, dst=8, shift=10),
        *(Config(op=Op.GEMM, src_a=8, dst=9+i, wsel=4+i, shift=1) for i in range(4)),
        *(Config(op=Op.GELU, src_a=9+i, dst=9+i, mult=37, shift=19) for i in range(4)),
        Config(op=Op.GEMM, src_a=9, dst=13, wsel=8, kb=4, shift=3),
        Config(src_a=7, src_b=13, dst=14, shift=1),
    ]
    total = 0
    for index, cfg in enumerate(stages, 1):
        cfg = replace(cfg, s=64)
        total += busy_cycles(cfg, v.par)
        v.operation(cfg)
        v.hit(f"block_step/{index}")
    assert total == {8: 22016, 16: 17920}[v.par]


TESTS = dict(zip(
    (f"T{i:02d}" for i in range(1, 16)),
    (memory_pins, gemm, attention, exp_sweep, add, layer_norm, gelu, unwritten,
     protocol, write_arbitration, invalid, reset_recovery, state_integrity, soak, block),
    strict=True,
))
RANDOM_TESTS = {"T12", "T14"}


# Provide an importable generator for regression and an individual test CLI.
def generate(test, seed, par, path):
    vectors = Vectors(par, seed)
    vectors.reset()
    TESTS[test](vectors)
    vectors.idle(2)
    vectors.write(path, test, seed)
    return vectors


# Generate exactly one selected test to support reproducible reruns.
def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("test", choices=TESTS)
    parser.add_argument("seed", type=int)
    parser.add_argument("par", type=int, choices=(8, 16))
    parser.add_argument("path", type=Path)
    args = parser.parse_args()
    generate(args.test, args.seed, args.par, args.path)


if __name__ == "__main__":
    main()
