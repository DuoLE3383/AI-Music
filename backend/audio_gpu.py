"""Optional: run HarmoChrono's models on a DirectX 12 card (AMD, Intel, NVIDIA) through DirectML.

Off unless AUDIO_STUDIO_GPU=1, and it needs requirements-gpu.txt. Audio Studio falls back to the CPU.

The int8 files the app downloads are made for CPUs: on a card they are slower than the CPU. So the
file is rewritten in memory first, with the same weights as floats. The rewritten graph also returns
all of its next states, so they stay on the card instead of being copied there and back every 10 ms.
"""
import os
import tempfile
import threading
from collections import deque
from contextlib import contextmanager
from importlib.util import find_spec
from pathlib import Path

import numpy as np
import onnxruntime as ort

PROVIDER = "DmlExecutionProvider"
# compared with the CPU's output on a real song; the other presets stay on the CPU
TESTED = {"sep_base_48k", "sep_pro_48k", "se_pro_48k"}


def wanted(preset: str | None) -> bool:
    return os.getenv("AUDIO_STUDIO_GPU") == "1" and preset in TESTED


def installed() -> bool:
    return PROVIDER in ort.get_available_providers() and find_spec("onnx") is not None


class Turns:
    """One job at a time on the graphics card, first come first served, whichever queue it is from."""

    def __init__(self):
        self._line = deque()
        self._moved = threading.Condition()

    @contextmanager
    def turn(self, job, cancelled: type[Exception]):
        """Wait for the card, hold it for the block, and give it back however the block ends.

        `job.waiting` is true meanwhile. Raises `cancelled` if the job is cancelled before its turn.
        """
        place = object()
        with self._moved:
            self._line.append(place)
        try:
            with self._moved:
                while self._line[0] is not place:
                    if job.cancelled:
                        raise cancelled
                    job.waiting = True
                    self._moved.wait(0.2)       # also looks at job.cancelled, which wakes nobody
            job.waiting = False
            yield
        finally:
            job.waiting = False
            with self._moved:
                self._line.remove(place)
                self._moved.notify_all()


card = Turns()      # shared by Audio Studio and Song Maker


def float_graph(path):
    """HarmoChrono's int8 streaming graph as a float graph that returns every next state."""
    from onnx import TensorProto, helper, load, numpy_helper

    model = load(str(path))
    graph = model.graph
    constants = {t.name: t for t in graph.initializer}
    constants.update({n.output[0]: n.attribute[0].t for n in graph.node if n.op_type == "Constant"})
    made_by = {o: n for n in graph.node for o in n.output}
    used_by = {}
    for n in graph.node:
        for i in n.input:
            used_by.setdefault(i, []).append(n)

    def value(name):
        return numpy_helper.to_array(constants[name]).astype(np.float32)

    # DynamicQuantizeLinear(x) -> MatMulInteger -> Cast -> Mul(scale of x * scale of W)  =>  MatMul(x, W)
    replaced = {}
    for n in graph.node:
        if n.op_type != "MatMulInteger":
            continue
        cast, = used_by[n.output[0]]
        scaled, = used_by[cast.output[0]]
        scale = made_by[next(i for i in scaled.input if i != cast.output[0])]
        source = made_by[n.input[0]]
        ops = (source.op_type, cast.op_type, scaled.op_type, scale.op_type)
        if ops != ("DynamicQuantizeLinear", "Cast", "Mul", "Mul"):
            raise ValueError(f"Unexpected quantized pattern {ops}")
        weight_scale, = (i for i in scale.input if i in constants)
        zero = value(n.input[3]) if len(n.input) > 3 and n.input[3] else 0
        weight = numpy_helper.from_array((value(n.input[1]) - zero) * value(weight_scale), f"float_{len(replaced)}")
        graph.initializer.append(weight)
        replaced[scaled.output[0]] = helper.make_node("MatMul", [source.input[0], weight.name], [scaled.output[0]])
    nodes = [replaced.get(n.output[0], n) for n in graph.node]

    # The runtime writes conv_*, k_cache_*, v_cache_* and kv_valid_* itself: do that in the graph. The
    # attention caches become "drop the oldest, append the newest", which holds the same set of entries
    # as the runtime's ring buffer.
    outputs = {o.name: o for o in graph.output}
    if "out_conv_0" not in outputs:
        def constant(name, array):
            graph.initializer.append(numpy_helper.from_array(array, name))
            return name

        for i in list(graph.input):
            kind, _, index = i.name.rpartition("_")
            newest = {"conv": "u_cur_", "k_cache": "k_cur_", "v_cache": "v_cur_", "kv_valid": None}.get(kind, "")
            if newest == "":
                continue
            shape = [d.dim_value for d in i.type.tensor_type.shape.dim]
            axis = 2 if kind in ("k_cache", "v_cache") else len(shape) - 1
            one, out = [*shape[:axis], 1, *shape[axis + 1:]], "out_" + i.name
            if newest is None:
                last = constant(out + "_new", np.ones(one, np.float32))
            else:
                last = out + "_new"
                nodes.append(helper.make_node(
                    "Reshape", [newest + index, constant(out + "_shape", np.array(one, np.int64))], [last]))
                del outputs[newest + index]
            bounds = [constant(f"{out}_{k}", np.array([v], np.int64))
                      for k, v in (("from", 1), ("to", shape[axis]), ("axis", axis))]
            nodes += [helper.make_node("Slice", [i.name, *bounds], [out + "_kept"]),
                      helper.make_node("Concat", [out + "_kept", last], [out], axis=axis)]
            outputs[out] = helper.make_tensor_value_info(out, TensorProto.FLOAT, shape)

    needed, kept = set(outputs), []
    for n in reversed(nodes):
        if needed.intersection(n.output):
            kept.append(n)
            needed.update(n.input)
    weights = [t for t in graph.initializer if t.name in needed]
    for target, items in ((graph.node, kept[::-1]), (graph.initializer, weights), (graph.output, list(outputs.values()))):
        del target[:]
        target.extend(items)
    return model


class _OnCard:
    """Goes before one of HarmoChrono's classes. Everything but the graph itself stays the class's own."""

    def __init__(self, onnx_path, **options):
        from onnx import save

        with tempfile.TemporaryDirectory(prefix="ai-music-gpu-") as folder:
            path = Path(folder) / "model.onnx"
            save(float_graph(onnx_path), str(path))
            super().__init__(path, **{**options, "provider": PROVIDER, "device": None})
        if self.active_provider != PROVIDER:    # onnxruntime only warns when it cannot use the card
            raise RuntimeError("DirectML is not available")

    def reset(self):
        super().reset()
        self._card = None

    def _infer(self):
        if self._card is None:
            zeros = [{k: ort.OrtValue.ortvalue_from_numpy(np.zeros(s, np.float32), "dml", 0)
                      for k, s in self._state_shapes.items()} for _ in range(2)]
            self._card = []
            self._results = [n for n in self.out_names if n not in self._next_state.values()]
            for now, then in (zeros, zeros[::-1]):
                binding = self.sess.io_binding()
                for name in self._results:      # first: get_outputs() keeps the order they are bound in
                    binding.bind_output(name, "cpu")
                for name, state in now.items():
                    binding.bind_ortvalue_input(name, state)
                    binding.bind_ortvalue_output(self._next_state[name], then[name])
                self._card.append(binding)
        binding = self._card[0]
        self._card.reverse()
        for name, array in self._inputs.items():
            binding.bind_cpu_input(name, array)
        self.sess.run_with_iobinding(binding)
        return {name: value.numpy() for name, value in zip(self._results, binding.get_outputs())}


def on_card(cls):
    return type("Gpu" + cls.__name__, (_OnCard, cls), {})
