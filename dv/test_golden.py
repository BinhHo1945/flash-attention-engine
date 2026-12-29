"""Check the independent XFMR-SPEC model with pytest.

Parameters: PAR fixtures select each supported tile width. No RTL is loaded.
Operation: use Appendix A, rational arithmetic and independently selected rows.
Cases: Appendix A.1–A.7, fixed-width packing, integer properties, exp2 sweep,
configuration boundaries, port edge timing, read ordering and reset recovery.
"""

from dataclasses import replace
from fractions import Fraction
from itertools import product
from math import ceil, erf, sqrt
from random import Random
from warnings import warn

import pytest

from golden import (
    Config, HostCycle, Memory, Op, PortModel, Response, address, busy_cycles,
    exp2, gelu_lane, invalid_reasons, pack_config, pack_row, rne, run_operation,
    unpack_row,
)

ZERO = (0,) * 64


# Place an Appendix A scalar into lane zero.
def lane0(x):
    return (x,) + ZERO[1:]


# Populate all addressed ATTN rows and permit rows above S to remain unknown.
def attention_memory(q, k, v):
    return Memory(tensor={
        address(slot, row): lane0(value)
        for slot, values in enumerate((q, k, v))
        for row, value in enumerate(values)
    })


# Verify the full piecewise result and the published PAR=8 tile intermediates.
@pytest.mark.parametrize("par,causal", tuple(product((8, 16), (0, 1))))
def test_appendix_attention(par, causal):
    mem = attention_memory([1] * 16, [3] * 8 + [5] * 8, [10] * 8 + [30] * 8)
    cfg = Config(op=Op.ATTN, s=16, mult=32, causal=causal)
    events = []

    # Collect tile and reciprocal values for direct checks of the appendix.
    def record(*event):
        if event[0] in ("tile", "attn_recip"):
            events.append(event)

    result = run_operation(cfg, mem, par, record)
    row_outputs = [word[0] for word in result.tensor.values()]
    if causal:
        assert row_outputs == [10] * 8 + [17, 20, 22, 23, 24, 25, 26, 26]
        assert result.status[8] == (160, 98304)
        assert busy_cycles(cfg, par) == (736 if par == 8 else 704)
    else:
        assert row_outputs == [26] * 16
        assert set(result.status.values()) == {(160, 327680)}
        assert busy_cycles(cfg, par) == (768 if par == 8 else 704)
        assert ("attn_recip", 0, 327680, 209715) in events
        if par == 8:
            tile0, tile1 = events[:2]
            assert tile0[3:7] == ((96,) * 8, 96, 0, 262144)
            assert tile0[7] == lane0(2621440)
            assert tile1[3:7] == ((160,) * 8, 160, 8192, 327680)
            assert tile1[7] == lane0(8519680)
    assert all(word[1:] == ZERO[1:] for word in result.tensor.values())


# Compare Appendix A.3 output and observable status for a fractional argument.
@pytest.mark.parametrize("par", (8, 16))
def test_appendix_fraction(par):
    cfg = Config(op=Op.ATTN, s=2, mult=16)
    mem = attention_memory([1, 1], [0, 1], [100, 0])
    events = []

    # Keep only tile and reciprocal traces used by the hand-derived example.
    def record(*event):
        if event[0] in ("tile", "attn_recip"):
            events.append(event)

    result = run_operation(cfg, mem, par, record)
    assert result.tensor == {192: lane0(41), 193: lane0(41)}
    assert result.status == {0: (16, 55938), 1: (16, 55938)}
    assert events[0][3:5] == ((0, 16), 16)
    assert events[0][7] == lane0(2317000)
    assert events[1] == ("attn_recip", 0, 55938, 1228493)
    assert exp2(16) == 23170
    assert busy_cycles(cfg, par) + 1 == 89


# Confirm all published LN intermediates, including signed normalized values.
def test_appendix_ln():
    cfg = Config(op=Op.LN, shift=10)
    x = (10,) * 32 + (-10,) * 32
    mem = Memory(tensor={0: x}, parameter={n: (64, 0) for n in range(64)})
    events = []

    # Keep direct norm values and the normalization-specific rounding outputs.
    def record(*event):
        if event[0] == "ln_norm" or event[:2] == ("rne", "ln_z"):
            events.append(event)

    result = run_operation(cfg, mem, 8, record)
    assert events[0] == (
        "ln_norm", 0, (640,) * 32 + (-640,) * 32, 26214400, 81920, 838860
    )
    assert [event[-1] for event in events[1:]] == [1024] * 32 + [-1024] * 32
    assert result.tensor[192] == (64,) * 32 + (-64,) * 32
    assert busy_cycles(cfg, 8) == 62
    mem.tensor[0] = (127,) * 64
    mem.parameter[0] = (-32768, -2624)
    assert run_operation(cfg, mem, 8).tensor[192] == lane0(-3)


# Verify the polynomial intermediate and each published output.
@pytest.mark.parametrize("x,y,expected", [(32, 380160, 27), (-32, -73728, -5), (0, 0, 0)])
def test_appendix_gelu(x, y, expected):
    cfg = Config(op=Op.GELU, mult=37, shift=19)
    events = []

    # Collect the unscaled polynomial, which is not a DUT port.
    def record(*event):
        if event[0] == "gelu":
            events.append(event)

    assert gelu_lane(cfg, x, record) == expected
    assert events[0][-1] == y
    assert busy_cycles(cfg, 8) == 4


# Detect row/column transposition using the asymmetric Appendix A.6 matrix.
@pytest.mark.parametrize("par,latency", [(8, 11), (16, 7)])
def test_appendix_gemm(par, latency):
    mem = Memory(tensor={0: (1,) * 64},
                 weight={n: ((1,) * 64 if n == 0 else ZERO) for n in range(64)},
                 parameter={n: (0, 36 if n == 0 else 0) for n in range(64)})
    cfg = Config(op=Op.GEMM, shift=1, dst=0)
    assert run_operation(cfg, mem, par).tensor == {0: lane0(50)}
    assert busy_cycles(cfg, par) == latency
    assert mem.tensor[0] == (1,) * 64


# Check the published ADD results and exact signed tie behavior.
def test_appendix_add():
    mem = Memory(tensor={0: (5, -3, 100, 127) + ZERO[4:],
                         64: (2, -2, 100, 127) + ZERO[4:]})
    cfg = Config(shift=1)
    assert run_operation(cfg, mem, 8).tensor[192] == (4, -2, 100, 127) + ZERO[4:]
    assert busy_cycles(cfg, 8) == 3


# Compare integer RNE against an independent rational implementation.
def test_rne_properties():
    rng = Random(708)
    for shift in range(64):
        den = 1 << shift
        directed = [q * den + den // 2 + offset
                    for q in range(-4, 5) for offset in (-1, 0, 1)]
        for value in directed + [rng.randrange(-(1 << 95), 1 << 95) for _ in range(64)]:
            assert rne(value, shift) == round(Fraction(value, den))
            assert rne(-value, shift) == -rne(value, shift)


# Independently derive the LUT and verify all nonzero shifts and the zero region.
def test_exp2_properties():
    reference = [round(32768 * 2 ** (-fraction / 32)) for fraction in range(32)]
    for u in range(576):
        shift, fraction = divmod(u, 32)
        expected = round(Fraction(reference[fraction], 1 << shift)) if shift < 17 else 0
        assert exp2(u) == expected
        assert exp2(u) >= exp2(u + 1)
    assert exp2(65535) == 0


# Confirm packing order with distinct INT8 values, including both extremes.
def test_word_packing():
    row = (-128, 127, -1, 1) + ZERO[4:]
    assert pack_row(row) == 0x01FF7F80
    assert unpack_row(pack_row(row)) == row
    assert pack_row((-1,) * 64) == (1 << 512) - 1


# Check every independent invalid predicate plus exact legal slot-span limits.
@pytest.mark.parametrize("cfg,expected", [
    (Config(op=op), ("opcode",)) for op in (5, 6, 7)
] + [
    (Config(s=0), ("s_zero",)),
    (Config(s=65), ("s_large",)),
    (Config(s=127), ("s_large",)),
    (Config(op=Op.GEMM, kb=0), ("kb_zero",)),
    (Config(op=Op.GEMM, kb=5), ("kb_large",)),
    (Config(op=Op.GEMM, kb=4, src_a=13), ("src_span",)),
    (Config(op=Op.GEMM, kb=4, wsel=13), ("weight_span",)),
    (Config(op=Op.GEMM, kb=4, src_a=12, wsel=12, s=64), ()),
    (Config(op=Op.ATTN, dst=1), ("dst_k",)),
    (Config(op=Op.ATTN, dst=2), ("dst_v",)),
    (Config(op=Op.ATTN, dst=1, src_c=1), ("dst_k", "dst_v")),
    (Config(op=Op.ATTN, dst=0), ()),
    (Config(op=Op.LN, wsel=15, kb=7), ()),
])
def test_config(cfg, expected):
    assert invalid_reasons(cfg) == expected


# Detect accidental truncation before encoding a request.
def test_config_width():
    with pytest.raises(ValueError, match="cfg_shift"):
        pack_config(Config(shift=64))


# The done cycle belongs to the previous request and can launch the next one.
def test_edge_timing_and_done_overlap():
    model = PortModel(8)
    cfg = Config(s=4)
    for row in range(4):
        model.step(HostCycle(tensor_write=(row, lane0(row))))
        model.step(HostCycle(tensor_write=(64 + row, lane0(2))))
    assert model.step(HostCycle(start=True, cfg=cfg)) == Response()
    for _ in range(12):
        assert model.step(HostCycle(start=True, cfg=Config(s=0),
                                    tensor_write=(0, lane0(99)))) == Response(busy=True)
    bad = HostCycle(start=True, cfg=Config(s=0), tensor_read=192)
    assert model.step(bad) == Response(done=True)
    assert model.step(bad) == Response(done=True, err=True, tensor=lane0(2))
    assert model.step(HostCycle(start=True, cfg=cfg)) == Response(
        done=True, err=True, tensor=lane0(2)
    )
    for _ in range(12):
        assert model.step(HostCycle()) == Response(busy=True)
    assert model.step(HostCycle()) == Response(done=True)
    assert model.step(HostCycle()) == Response()
    assert model.memory.tensor[0] == ZERO


# A launch-cycle write supplies the operation; same-edge read still sees old data.
def test_read_write_and_reset():
    model = PortModel(16)
    model.step(HostCycle(tensor_write=(0, lane0(1))))
    model.step(HostCycle(tensor_write=(64, lane0(2))))
    cfg = Config()
    assert model.step(HostCycle(start=True, cfg=cfg, tensor_read=0,
                                tensor_write=(0, lane0(9)))) == Response()
    assert model.step(HostCycle()) == Response(busy=True, tensor=lane0(1))
    for _ in range(2):
        assert model.step(HostCycle()) == Response(busy=True)
    assert model.step(HostCycle(tensor_read=192)) == Response(done=True)
    assert model.step(HostCycle(rst_n=False, start=True)) == Response()
    assert model.memory.tensor[192] == lane0(11)
    assert model.step(HostCycle(start=True, cfg=cfg)) == Response()
    assert model.step(HostCycle(rst_n=False)) == Response()
    assert not model.memory.tensor
    for _ in range(10):
        assert model.step(HostCycle()) == Response()


# A rejected start never suppresses idle writes or changes unrelated state.
@pytest.mark.parametrize("par", (8, 16))
@pytest.mark.parametrize("context", ("idle", "valid_done", "invalid_done"))
def test_invalid_start_accepts_idle_writes(par, context):
    model = PortModel(par)
    model.memory = attention_memory([1], [2], [3])
    model.memory.weight = {0: lane0(4), 1: lane0(5)}
    model.memory.parameter = {0: (64, 5), 1: (12, -3)}
    model.memory.status = {0: (2, 32768)}
    invalid = Config(op=Op.ATTN, dst=1)
    if context == "valid_done":
        model.step(HostCycle(start=True, cfg=Config()))
        for _ in range(3):
            assert model.step(HostCycle()) == Response(busy=True)
    elif context == "invalid_done":
        assert model.step(HostCycle(start=True, cfg=invalid)) == Response()

    old_tensor = dict(model.memory.tensor)
    response = model.step(HostCycle(
        start=True, cfg=invalid, tensor_write=(0, lane0(9)),
        weight_write=(0, lane0(7)), parameter_write=(0, (128, -7)),
        tensor_read=0, status_read=0,
    ))
    assert response == Response(done=context != "idle", err=context == "invalid_done")
    assert model.step(HostCycle(tensor_read=0)) == Response(
        done=True, err=True, tensor=lane0(1), status=(2, 32768)
    )
    assert model.step(HostCycle()) == Response(tensor=lane0(9))
    assert model.memory.tensor == {**old_tensor, 0: lane0(9)}
    assert model.memory.weight == {0: lane0(7), 1: lane0(5)}
    assert model.memory.parameter == {0: (128, -7), 1: (12, -3)}
    assert model.memory.status == {0: (2, 32768)}


# Keep floating-point diagnostics outside the bit-exact acceptance criteria.
def report_sanity(condition, operation):
    if not condition:
        warn(f"Floating-point sanity deviation in {operation}", RuntimeWarning, stacklevel=2)


# Quantized ADD agrees with a floating-point NumPy calculation on ordinary data.
def test_numpy_add_sanity():
    np = pytest.importorskip("numpy")
    rng = Random(619)
    for _ in range(10):
        a, b = (tuple(rng.randrange(-128, 128) for _ in range(64)) for _ in range(2))
        cfg = Config(mult=3, mult_b=5, shift=3)
        mem = Memory(tensor={0: a, 64: b})
        floating = 3 * np.array(a, dtype=float) / 8 + 5 * np.array(b, dtype=float) / 8
        expected = np.clip(np.rint(floating), -128, 127).astype(int)
        report_sanity(tuple(expected) == run_operation(cfg, mem, 8).tensor[192], "NumPy ADD")


# Compare ordinary shapes with floating-point references outside the integer acceptance model.
def test_numpy_operation_sanity():
    np = pytest.importorskip("numpy")
    rng = Random(920)
    x = tuple(rng.randrange(-5, 6) for _ in range(64))
    columns = [tuple(rng.randrange(-2, 3) for _ in range(64)) for _ in range(64)]
    biases = [n % 9 - 4 for n in range(64)]
    mem = Memory(tensor={0: x}, weight=dict(enumerate(columns)),
                 parameter={n: (1, bias) for n, bias in enumerate(biases)})
    cfg = Config(op=Op.GEMM, shift=3)
    float_gemm = (np.asarray(columns, dtype=float) @ np.asarray(x, dtype=float) + biases) / 8
    report_sanity(tuple(np.rint(float_gemm).astype(int)) == run_operation(cfg, mem, 16).tensor[192], "NumPy GEMM")

    mem = attention_memory([1, 1], [0, 1], [100, 0])
    cfg = Config(op=Op.ATTN, s=2, mult=16)
    weights = np.exp2(np.array([0.0, 0.5]))
    float_attention = round(float(weights @ np.array([100.0, 0.0]) / weights.sum()))
    report_sanity(run_operation(cfg, mem, 8).tensor[192][0] == float_attention, "NumPy ATTN")

    row = np.array([10.0] * 32 + [-10.0] * 32)
    mem = Memory(tensor={0: tuple(row.astype(int).tolist())},
                 parameter={n: (64, 0) for n in range(64)})
    cfg = Config(op=Op.LN, shift=10)
    float_norm = (row - row.mean()) * 64 / row.std()
    report_sanity(run_operation(cfg, mem, 8).tensor[192] == tuple(np.rint(float_norm).astype(int)), "NumPy LN")

    cfg = Config(op=Op.GELU, mult=37, shift=19)
    input_scale = 1.769 * sqrt(2.0) / cfg.gelu_b
    for x in (-32, 0, 32):
        float_gelu = x * (1.0 + erf(x * input_scale / sqrt(2.0))) / 2.0
        report_sanity(abs(gelu_lane(cfg, x) - float_gelu) < 1.0, "floating-point GELU")


# Cross-check Appendix A.3 using a library softmax in natural-log scale.
def test_torch_attention_sanity():
    torch = pytest.importorskip("torch")
    from math import log

    q = torch.tensor([[1.0], [1.0]], dtype=torch.float64)
    k = torch.tensor([[0.0], [1.0]], dtype=torch.float64)
    v = torch.tensor([[100.0], [0.0]], dtype=torch.float64)
    expected = torch.softmax((q @ k.T) * log(2) / 2, dim=1) @ v
    mem = attention_memory([1, 1], [0, 1], [100, 0])
    cfg = Config(op=Op.ATTN, s=2, mult=16)
    result = run_operation(cfg, mem, 8).tensor
    report_sanity([result[192][0], result[193][0]] == expected.round().flatten().tolist(), "PyTorch ATTN")


# Verify the ceiling behavior over every legal S and both masks.
@pytest.mark.parametrize("par,causal", tuple(product((8, 16), (0, 1))))
def test_attention_latency_domain(par, causal):
    for s in range(1, 65):
        cfg = Config(op=Op.ATTN, s=s, causal=causal)
        expected = sum(40 + 4 * ceil((i + 1 if causal else s) / par) for i in range(s))
        assert busy_cycles(cfg, par) == expected
