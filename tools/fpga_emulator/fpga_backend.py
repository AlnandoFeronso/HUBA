# Backend for the emulated FPGA.

import json

import numpy as np

if __package__:
    from .pbit_simulator import PBitSimulator, UPDATE_MODES
else:
    from pbit_simulator import PBitSimulator, UPDATE_MODES

MAX_EXACT_INT = 2 ** 53


class ValidationError(ValueError):
    # A request field is missing or invalid; the message says what to fix or something.

    def __init__(self, code, field, message):
        super().__init__(message)
        self.code = code
        self.field = field

def throw_validation_error(code, field, message):
    raise ValidationError(code, field, message)

# validation stuff

def check_plain_numbers(value, field):
    # Reject booleans and integers that float64 cannot hold exactly.
    if isinstance(value, bool):
        throw_validation_error("invalid_number", field, f"{field} must contain numbers, not booleans")
    if isinstance(value, int) and abs(value) > MAX_EXACT_INT:
        throw_validation_error("precision_loss", field, f"{field} contains {value}, which cannot be stored exactly as float64")
    if isinstance(value, (list, tuple)):
        for item in value:
            check_plain_numbers(item, field)

def as_float_array(value, field):
    if isinstance(value, np.ndarray):
        arr = value
    else:
        check_plain_numbers(value, field)
        try:
            arr = np.asarray(value)
        except (TypeError, ValueError) as exc:
            throw_validation_error("invalid_number", field, f"{field} must be a rectangular array of numbers: {exc}")
    if arr.dtype.kind not in "iuf":
        throw_validation_error("invalid_number", field, f"{field} must contain only numbers")
    return arr.astype(np.float64)

def as_int(value, field, minimum = None, maximum=None):
    if isinstance(value, bool) or not isinstance(value, (int, np.integer)):
        throw_validation_error("invalid_integer", field, f"{field} must be an integer, got {value!r}")
    value = int(value)
    if minimum is not None and value < minimum:
        throw_validation_error("out_of_range", field, f"{field} must be >= {minimum}, got {value}")
    if maximum is not None and value > maximum:
        throw_validation_error("out_of_range", field, f"{field} must be <= {maximum}, got {value}")
    return value

def as_float(value, field):
    if isinstance(value, bool) or not isinstance(value, (int, float, np.integer, np.floating)):
        throw_validation_error("invalid_number", field, f"{field} must be a number, got {value!r}")
    value = float(value)
    if not np.isfinite(value):
        throw_validation_error("invalid_number", field, f"{field} must be finite")
    return value

# actual backend

class Backend:
    # Black-box FPGA stand-in: program the weights, then run the machine.

    def __init__(self, max_pbits=1024, max_steps=1000):
        self.max_pbits = as_int(max_pbits, "max_pbits", 1)
        self.max_steps = as_int(max_steps, "max_steps", 1)
        self._weights = None
        self._biases = None

    @property
    def num_pbits(self):
        return 0 if self._weights is None else self._weights.shape[0]

    @property
    def weights(self):
        return None if self._weights is None else self._weights.copy()

    @property
    def biases(self):
        return None if self._biases is None else self._biases.copy()

    def load_weights(self, weights, biases=None):
        # Validate and store J (and optional h); return the number of p-bits.
        matrix = as_float_array(weights, "weights")
        if matrix.ndim != 2 or matrix.shape[0] != matrix.shape[1]:
            throw_validation_error("weights_not_square", "weights", f"weights must be a square matrix, got shape {matrix.shape}")

        n = matrix.shape[0]
        if n == 0:
            throw_validation_error("empty_weights", "weights", "weights must contain at least one p-bit")
        if n > self.max_pbits:
            throw_validation_error("too_many_pbits", "weights", f"weights has {n} p-bits; this backend supports at most {self.max_pbits}")
        if not np.isfinite(matrix).all():
            throw_validation_error("weights_not_finite", "weights", "weights must contain only finite numbers")
        if not np.array_equal(matrix, matrix.T):
            i, j = np.argwhere(matrix != matrix.T)[0]
            throw_validation_error("weights_not_symmetric", "weights", f"weights must be symmetric; J[{i},{j}]={matrix[i, j]!r} "
                  f"but J[{j},{i}]={matrix[j, i]!r}")
        if np.any(np.diag(matrix) != 0):
            i = int(np.flatnonzero(np.diag(matrix) != 0)[0])
            throw_validation_error("weights_diagonal", "weights", f"weights must have a zero diagonal; J[{i},{i}]={matrix[i, i]!r}")

        if biases is None:
            vector = np.zeros(n, dtype=np.float64)
        else:
            vector = as_float_array(biases, "biases")
            if vector.shape != (n,):
                throw_validation_error("biases_shape", "biases", f"biases needs one value per p-bit ({n}), got shape {vector.shape}")
            if not np.isfinite(vector).all():
                throw_validation_error("biases_not_finite", "biases", "biases must contain only finite numbers")

        self._weights = matrix.copy()
        self._biases = vector.copy()
        return n

    def run(self, initial_state=None, temperature=1.0, steps=1, seed=None, update="async", layout=None):
        # Run the machine and return a JSON-ready result dict.
        if self._weights is None:
            throw_validation_error("not_programmed", "weights", "call load_weights() before run()")

        steps = as_int(steps, "steps", 1, self.max_steps)
        temperature = as_float(temperature, "temperature")
        if temperature <= 0:
            throw_validation_error("invalid_temperature", "temperature", "temperature must be > 0")
        if update not in UPDATE_MODES:
            throw_validation_error("invalid_update", "update", f"update must be one of {UPDATE_MODES}, got {update!r}")
        if seed is not None:
            seed = as_int(seed, "seed", 0, 2 ** 64 - 1)
        layout = self.validate_check_layout(layout)
        spins = self.make_initial_state(initial_state, seed)

        # =====================================================================================

        # todo: here should be mock of usb upload
        simulator = PBitSimulator(self._weights, self._biases)
        # todo: here should be mock of receiving logs from fpga and downloading reuslt data for summary
        data = simulator.run(spins, temperature, steps, update, seed)

        # =====================================================================================

        return self.summary(data, temperature, steps, seed, update, layout)

    def run_json_request(self, payload):
        try:
            request = json.loads(payload)
        except json.JSONDecodeError as exc:
            raise ValidationError(
                "invalid_json",
                "request",
                f"invalid JSON request at line {exc.lineno}, column {exc.colno}. {exc.msg}",
            ) from exc
        return self.run_request(request)

    def run_request(self, request):
        # Program the device and run it from one request dict (e.g. parsed JSON).
        if not isinstance(request, dict):
            throw_validation_error("invalid_request", "request", "request must be a JSON object")
        if "weights" not in request:
            throw_validation_error("missing_field", "weights", "request is missing weights")

        self.load_weights(request["weights"], request.get("biases"))
        return self.run(
            initial_state=request.get("initial_state"),
            temperature=request.get("temperature", 1.0),
            steps=request.get("steps", 1),
            seed=request.get("seed"),
            update=request.get("update", "async"),
            layout=request.get("layout"),
        )

    def make_initial_state(self, initial_state, seed):
        n = self.num_pbits
        if initial_state is None:
            return np.random.default_rng(seed).choice([-1, 1], size=n).astype(np.int8)

        spins = as_float_array(initial_state, "initial_state")
        if spins.shape != (n,):
            throw_validation_error("initial_state_shape", "initial_state", f"initial_state needs one value per p-bit ({n}), got shape {spins.shape}")
        values = set(spins.tolist())
        if values <= {-1.0, 1.0}:
            return spins.astype(np.int8)
        if values <= {0.0, 1.0}:
            return np.where(spins > 0, 1, -1).astype(np.int8)
        throw_validation_error("invalid_initial_state", "initial_state", "initial_state values must be all +1/-1 or all 1/0")

    def validate_check_layout(self, layout):
        if layout is None:
            return None
        if not isinstance(layout, (list, tuple)) or len(layout) != 2:
            throw_validation_error("invalid_layout", "layout", "layout must be [rows, cols]")
        rows = as_int(layout[0], "layout[0]", 1)
        cols = as_int(layout[1], "layout[1]", 1)
        if rows * cols != self.num_pbits:
            throw_validation_error("invalid_layout", "layout", f"layout {rows}x{cols} does not match {self.num_pbits} p-bits")
        return rows, cols

    def summary(self, data, temperature, steps, seed, update, layout):
        return {
            "num_pbits": self.num_pbits,
            "layout": None if layout is None else [layout[0], layout[1]],
            "frames": data["frames"].tolist(),
            "energies": [float(value) for value in data["energies"]],
            "final_state": [int(value) for value in data["final_state"]],
            "best_state": [int(value) for value in data["best_state"]],
            "best_energy": float(data["best_energy"]),
            "statistics": {
                "mean_spin": [float(value) for value in data["statistics"]["mean_spin"]],
                "mean_energy": float(data["statistics"]["mean_energy"]),
                "flip_rate": float(data["statistics"]["flip_rate"]),
            },
            "metadata": {
                "temperature": temperature,
                "steps": steps,
                "seed": seed,
                "update": update
            },
        }


def save_frames(result, path):
    # Saves frames as a .npy file that tools/viz can read.
    frames = np.asarray(result["frames"], dtype=np.int8)
    layout = result.get("layout")
    if layout is not None:
        frames = frames.reshape((frames.shape[0], int(layout[0]), int(layout[1])))
    np.save(path, frames)
