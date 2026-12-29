"""Bit-accurate arithmetic and sampled port state for XFMR-SPEC 1.0.

Parameters: Config contains unsigned section 3.2 fields. HostCycle contains
optional tensor/weight/parameter writes and tensor/status read addresses.
Operation: run_operation computes a transaction from a memory snapshot.
PortModel.step consumes one rising-edge sample and returns the pre-update
control outputs and any defined read responses from the preceding sample.
"""

from dataclasses import dataclass, field, fields
from enum import IntEnum
from math import isqrt
from typing import Callable

D = 64
SLOT_COUNT = 16
EXP2_LUT = (
    32768, 32066, 31379, 30706, 30048, 29405, 28774, 28158,
    27554, 26964, 26386, 25821, 25268, 24726, 24196, 23678,
    23170, 22674, 22188, 21713, 21247, 20792, 20347, 19911,
    19484, 19066, 18658, 18258, 17867, 17484, 17109, 16743,
)
Row = tuple[int, ...]
Status = tuple[int, int]
Trace = Callable[..., None]


# Use opcode names to identify formulas and coverage without private RTL state.
class Op(IntEnum):
    GEMM = 0
    ATTN = 1
    ADD = 2
    LN = 3
    GELU = 4


# Match the port order and widths used when the vector generator packs requests.
@dataclass(frozen=True)
class Config:
    op: int = Op.ADD
    s: int = 1
    causal: int = 0
    src_a: int = 0
    src_b: int = 1
    src_c: int = 2
    dst: int = 3
    wsel: int = 0
    kb: int = 1
    psel: int = 0
    mult: int = 1
    mult_b: int = 1
    shift: int = 0
    gelu_b: int = 80
    gelu_k: int = 7092


CONFIG_WIDTHS = (3, 7, 1, 4, 4, 4, 4, 4, 3, 4, 16, 16, 6, 10, 20)


# Keep never-written and post-abort addresses absent so illegal reads are visible.
@dataclass
class Memory:
    tensor: dict[int, Row] = field(default_factory=dict)
    weight: dict[int, Row] = field(default_factory=dict)
    parameter: dict[int, tuple[int, int]] = field(default_factory=dict)
    status: dict[int, Status] = field(default_factory=dict)


# Keep outputs pending until the operation reaches its final busy edge.
@dataclass
class OperationResult:
    tensor: dict[int, Row] = field(default_factory=dict)
    status: dict[int, Status] = field(default_factory=dict)

    # Publish all results once the operation becomes externally complete.
    def commit(self, memory: Memory) -> None:
        memory.tensor.update(self.tensor)
        memory.status.update(self.status)


# Validate parameter values once at the model boundary.
def check_par(par: int) -> None:
    if par not in (8, 16):
        raise ValueError(f"unsupported PAR={par}")


# Encode a slot and row or column without mixing byte and word addressing.
def address(slot: int, row: int) -> int:
    return slot * D + row


# Encode an INT8 row using lane zero at the least-significant byte.
def pack_row(row: Row) -> int:
    if len(row) != D or any(not -128 <= value <= 127 for value in row):
        raise ValueError("a tensor word must contain 64 signed INT8 lanes")
    return sum((value & 255) << (8 * lane) for lane, value in enumerate(row))


# Unpack bytes with signed interpretation, including 0x80.
def unpack_row(word: int) -> Row:
    return tuple((((word >> (8 * lane)) + 128) & 255) - 128 for lane in range(D))


# Keep unsigned port widths distinct from the operation validity predicates.
def pack_config(cfg: Config) -> int:
    word = 0
    for item, width in zip(fields(cfg), CONFIG_WIDTHS, strict=True):
        value = getattr(cfg, item.name)
        if not 0 <= value < (1 << width):
            raise ValueError(f"cfg_{item.name}={value} exceeds {width} bits")
        word = (word << width) | value
    return word


# Classify each independent configuration error for stimulus and coverage.
def invalid_reasons(cfg: Config) -> tuple[str, ...]:
    pack_config(cfg)
    predicates = [
        ("opcode", cfg.op > Op.GELU),
        ("s_zero", cfg.s == 0),
        ("s_large", cfg.s > D),
    ]
    if cfg.op == Op.GEMM:
        predicates.extend([
            ("kb_zero", cfg.kb == 0),
            ("kb_large", cfg.kb > 4),
            ("src_span", cfg.src_a + cfg.kb > SLOT_COUNT),
            ("weight_span", cfg.wsel + cfg.kb > SLOT_COUNT),
        ])
    if cfg.op == Op.ATTN:
        predicates.extend([
            ("dst_k", cfg.dst == cfg.src_b),
            ("dst_v", cfg.dst == cfg.src_c),
        ])
    return tuple(name for name, invalid in predicates if invalid)


# Match the specification's signed nearest integer with ties to even.
def rne(value: int, shift: int, trace: Trace | None = None, site: str = "") -> int:
    divisor = 1 << shift
    quotient, remainder = divmod(value, divisor)
    round_up = 2 * remainder > divisor or (
        2 * remainder == divisor and quotient % 2 == 1
    )
    result = quotient + int(round_up)
    if trace is not None:
        if not remainder:
            kind = "exact"
        elif 2 * remainder < divisor:
            kind = "below_half"
        elif 2 * remainder > divisor:
            kind = "above_half"
        else:
            kind = "tie_up" if round_up else "tie_down"
        trace("rne", site, kind, value, shift, result)
    return result


# Clamp only at explicit saturation points and retain the input for coverage.
def saturate(value: int, width: int, trace: Trace | None = None, site: str = "") -> int:
    limit = 1 << (width - 1)
    result = max(-limit, min(limit - 1, value))
    if trace is not None:
        trace("sat", site, result, value)
    return result


# Preserve the literal LUT and explicitly distinguish the cutoff region.
def exp2(u: int, trace: Trace | None = None) -> int:
    if u < 0:
        raise ValueError("E(u) requires a nonnegative difference")
    ip, fp = divmod(u, 32)
    result = 0 if ip >= 17 else rne(EXP2_LUT[fp], ip, trace, "exp2")
    if trace is not None:
        trace("exp2", u, ip, fp, result)
    return result


# Derive valid keys for each row and round up to a full tile count.
def valid_keys(cfg: Config, row: int) -> int:
    return row + 1 if cfg.causal else cfg.s


# Derive T_end from the normative timing table.
def busy_cycles(cfg: Config, par: int) -> int:
    check_par(par)
    if invalid_reasons(cfg):
        return 0
    if cfg.op == Op.GEMM:
        return cfg.s * (cfg.kb * (1 + D // par) + 2)
    if cfg.op == Op.ATTN:
        return sum(40 + 4 * ((valid_keys(cfg, row) + par - 1) // par)
                   for row in range(cfg.s))
    return cfg.s * {Op.ADD: 3, Op.LN: 62, Op.GELU: 4}[cfg.op]


# Use a strict lane pairing so truncated stimulus cannot silently change a sum.
def dot(left: Row, right: Row) -> int:
    return sum(a * b for a, b in zip(left, right, strict=True))


# Requantize GEMM after summing all chunks and adding exactly one bias.
def gemm_row(cfg: Config, mem: Memory, row: int, trace: Trace | None) -> Row:
    result = []
    chunks = [mem.tensor[address(cfg.src_a + chunk, row)] for chunk in range(cfg.kb)]
    for n in range(D):
        _, bias = mem.parameter[address(cfg.psel, n)]
        acc = bias + sum(
            dot(data, mem.weight[address(cfg.wsel + chunk, n)])
            for chunk, data in enumerate(chunks)
        )
        rounded = rne(acc * cfg.mult, cfg.shift, trace, "gemm")
        result.append(saturate(rounded, 8, trace, "gemm"))
    return tuple(result)


# Process valid keys in tile order and retain both integer rescaling steps.
def attention_row(
    cfg: Config, mem: Memory, row: int, par: int, trace: Trace | None
) -> tuple[Row, Status]:
    query = mem.tensor[address(cfg.src_a, row)]
    m, l = -32768, 0
    accumulators = [0] * D
    valid = valid_keys(cfg, row)
    for base in range(0, valid, par):
        keys = range(base, min(base + par, valid))
        x = [
            saturate(rne(dot(query, mem.tensor[address(cfg.src_b, key)]) * cfg.mult,
                         cfg.shift, trace, "attn_score"), 16, trace, "attn_score")
            for key in keys
        ]
        m_new = max(m, max(x))
        r = exp2(m_new - m, trace)
        exponents = [exp2(m_new - score, trace) for score in x]
        l = rne(l * r, 15, trace, "attn_l") + sum(exponents)
        values = [mem.tensor[address(cfg.src_c, key)] for key in keys]
        accumulators = [
            rne(acc * r, 15, trace, "attn_acc")
            + sum(e * value[lane] for e, value in zip(exponents, values, strict=True))
            for lane, acc in enumerate(accumulators)
        ]
        m = m_new
        if trace is not None:
            trace("tile", row, base, tuple(x), m, r, l, tuple(accumulators))
    rc = (1 << 36) // l
    if trace is not None:
        trace("attn_recip", row, l, rc)
    result = tuple(saturate(rne(acc * rc, 36, trace, "attn_final"),
                            8, trace, "attn_final") for acc in accumulators)
    return result, (m, l)


# Sum both signed products before the common rounding step.
def add_row(cfg: Config, a: Row, b: Row, trace: Trace | None) -> Row:
    return tuple(
        saturate(rne(x * cfg.mult + y * cfg.mult_b, cfg.shift, trace, "add"),
                 8, trace, "add")
        for x, y in zip(a, b, strict=True)
    )


# Keep the exact integer square root and the two prescribed scales separate.
def layer_norm_row(cfg: Config, mem: Memory, x: Row, trace: Trace | None) -> Row:
    total = sum(x)
    centered = [D * value - total for value in x]
    variance = sum(value * value for value in centered)
    root = isqrt(variance * 256)
    rc = (1 << 36) // root if root else 0
    if trace is not None:
        trace("ln_norm", total, tuple(centered), variance, root, rc)
    result = []
    for n, value in enumerate(centered):
        gamma, bias = mem.parameter[address(cfg.psel, n)]
        z = rne(value * rc, 19, trace, "ln_z")
        scaled = rne(z * gamma + bias, cfg.shift, trace, "ln_affine")
        result.append(saturate(scaled, 8, trace, "ln_affine"))
    return tuple(result)


# Keep magnitude and polynomial signed through the full INT8 input domain.
def gelu_lane(cfg: Config, x: int, trace: Trace | None = None) -> int:
    a = min(abs(x), cfg.gelu_b)
    p = cfg.gelu_k - (cfg.gelu_b - a) ** 2
    sign = (x > 0) - (x < 0)
    y = x * (cfg.gelu_k + sign * p)
    if trace is not None:
        trace("gelu", x, a, p, sign, y)
    return saturate(rne(y * cfg.mult, cfg.shift, trace, "gelu"), 8, trace, "gelu")


# Evaluate a valid start against the source snapshot, preserving aliases.
def run_operation(
    cfg: Config, mem: Memory, par: int, trace: Trace | None = None
) -> OperationResult:
    check_par(par)
    reasons = invalid_reasons(cfg)
    if reasons:
        raise ValueError(f"invalid configuration: {', '.join(reasons)}")
    result = OperationResult()
    for row in range(cfg.s):
        a = mem.tensor[address(cfg.src_a, row)]
        if trace is not None:
            trace("row", row, a)
        if cfg.op == Op.GEMM:
            data = gemm_row(cfg, mem, row, trace)
        elif cfg.op == Op.ATTN:
            data, result.status[row] = attention_row(cfg, mem, row, par, trace)
        elif cfg.op == Op.ADD:
            data = add_row(cfg, a, mem.tensor[address(cfg.src_b, row)], trace)
        elif cfg.op == Op.LN:
            data = layer_norm_row(cfg, mem, a, trace)
        else:
            data = tuple(gelu_lane(cfg, x, trace) for x in a)
        result.tensor[address(cfg.dst, row)] = data
    return result


# Use None to represent a disabled request rather than a sentinel address.
@dataclass(frozen=True)
class HostCycle:
    rst_n: bool = True
    start: bool = False
    cfg: Config = field(default_factory=Config)
    tensor_write: tuple[int, Row] | None = None
    weight_write: tuple[int, Row] | None = None
    parameter_write: tuple[int, tuple[int, int]] | None = None
    tensor_read: int | None = None
    status_read: int | None = None


# An absent response has no specified value to compare at this sample.
@dataclass(frozen=True)
class Response:
    busy: bool = False
    done: bool = False
    err: bool = False
    tensor: Row | None = None
    status: Status | None = None


# Track only state derived from sampled host requests and committed operations.
class PortModel:
    # Initialize unpopulated memories and empty request/response pipelines.
    def __init__(self, par: int):
        check_par(par)
        self.par = par
        self.memory = Memory()
        self.remaining = 0
        self.result = OperationResult()
        self.done = False
        self.err = False
        self.tensor_response: Row | None = None
        self.status_response: Status | None = None

    # Clear control state asynchronously. Only a busy abort loses known memory.
    def reset(self) -> None:
        if self.remaining:
            self.memory = Memory()
        self.remaining = 0
        self.result = OperationResult()
        self.done = self.err = False
        self.tensor_response = self.status_response = None

    # Return the pre-update sample and then advance one rising edge.
    def step(self, host: HostCycle, trace: Trace | None = None) -> Response:
        writes = (
            (host.tensor_write, self.memory.tensor),
            (host.weight_write, self.memory.weight),
            (host.parameter_write, self.memory.parameter),
        )
        if not host.rst_n:
            if any(request is not None for request, _ in writes):
                raise ValueError("RST-006 forbids writes during reset")
            self.reset()
            return Response()

        busy = self.remaining > 0
        invalid = not busy and host.start and bool(invalid_reasons(host.cfg))
        if invalid and any(request is not None for request, _ in writes):
            raise ValueError("TIM-011 / ERR-004 priority is unspecified")
        response = Response(busy, self.done, self.err,
                            self.tensor_response, self.status_response)
        self.done = self.err = False
        self.tensor_response = None
        self.status_response = None

        if busy:
            self.remaining -= 1
            if not self.remaining:
                self.result.commit(self.memory)
                self.done = True
            return response

        if host.tensor_read is not None:
            self.tensor_response = self.memory.tensor.get(host.tensor_read)
        if host.status_read is not None:
            self.status_response = self.memory.status.get(host.status_read)
        for request, target in writes:
            if request is not None:
                addr, data = request
                target[addr] = data

        if invalid:
            self.done = self.err = True
        elif host.start:
            self.remaining = busy_cycles(host.cfg, self.par)
            self.result = run_operation(host.cfg, self.memory, self.par, trace)
        return response
