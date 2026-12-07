"""P-bit Ising machine simulator: stochastic updates for a coupling matrix.

The machine minimizes

    E(s) = -1/2 * s^T J s - h^T s

with spins s_i in {-1, +1}. Each p-bit samples

    P(s_i = +1) = sigmoid(2 * (J_i . s + h_i) / T)

so a sweep is one step of Gibbs sampling over the p-bit network.
"""
import math

import numpy as np

UPDATE_MODES = ("async", "sync")

def sigmoid(x):
    """Sigmoid function that does not overflow for large |x|.
    Accepts a scalar or an array; a scalar gives a float back; an array gives an array back.
    """
    if np.ndim(x) == 0:
        x = float(x)
        if x >= 0.0:
            return 1.0 / (1.0 + math.exp(-x))
        z = math.exp(x)
        return z / (1.0 + z)

    arr = np.asarray(x, dtype=np.float64)
    out = np.empty(arr.shape, dtype=np.float64)
    positive = arr >= 0.0
    out[positive] = 1.0 / (1.0 + np.exp(-arr[positive]))
    z = np.exp(arr[~positive])
    out[~positive] = z / (1.0 + z)
    return out

def local_fields(weights, biases, spins):
    # Return J @ s + h.
    return np.asarray(weights, dtype=np.float64) @ spins + biases

def energy(weights, biases, spins):
    # Return E(s) = -1/2 s^T J s - h^T s.
    weights = np.asarray(weights, dtype=np.float64)
    biases = np.asarray(biases, dtype=np.float64)
    spins = np.asarray(spins, dtype=np.float64)
    return float(-0.5 * spins @ weights @ spins - biases @ spins)


class PBitSimulator:
    def __init__(self, weights, biases = None):
        self.weights = np.array(weights, dtype=np.float64, copy=True)
        if self.weights.ndim != 2 or self.weights.shape[0] != self.weights.shape[1]:
            raise ValueError("weights must be a square matrix")
        n = self.weights.shape[0]
        if biases is None:
            self.biases = np.zeros(n, dtype=np.float64)
        else:
            self.biases = np.array(biases, dtype=np.float64, copy=True)
            if self.biases.shape != (n,):
                raise ValueError(f"biases must have one value per p-bit ({n})")

    def run(self, initial_state, temperature = 1.0, steps = 1, update = "async", seed = None):
        # Heart of emulator; calculates new frame each step.
        spins = np.asarray(initial_state)
        if spins.shape != (self.weights.shape[0],):
            raise ValueError(f"initial_state needs one value per p-bit ({self.weights.shape[0]})")
        if not np.all(np.isin(spins, (-1, 1))):
            raise ValueError("initial_state values must be +1 or -1")
        if isinstance(steps, bool) or not isinstance(steps, (int, np.integer)) or steps < 1:
            raise ValueError("steps must be an integer >= 1")
        if temperature <= 0 or not np.isfinite(temperature):
            raise ValueError("temperature must be a finite number > 0")
        if update not in UPDATE_MODES:
            raise ValueError(f"update must be one of {UPDATE_MODES}, got {update!r}")

        temperature = float(temperature)
        rng = np.random.default_rng(seed)
        spins = spins.astype(np.int8, copy=True)
        field = local_fields(self.weights, self.biases, spins)

        frames = np.empty((steps + 1, spins.size), dtype=np.int8)
        energies = np.empty(steps + 1, dtype=np.float64)
        frames[0] = spins
        energies[0] = energy(self.weights, self.biases, spins)

        for step in range(1, steps + 1):
            if update == "async":
                spins, field = self.async_sweep(spins, field, rng, temperature)
            else:
                spins, field = self.sync_sweep(spins, rng, temperature)
            frames[step] = spins
            energies[step] = energy(self.weights, self.biases, spins)

        return self.summary(frames, energies)

    def async_sweep(self, spins, field, rng, temperature):
        # Update every p-bit once in a random order (Gibbs sampling I guess).
        for i in rng.permutation(spins.size):
            probability = sigmoid(2.0 * field[i] / temperature)
            new_spin = 1 if rng.random() < probability else -1
            change = new_spin - spins[i]
            if change:
                spins[i] = new_spin
                # Only the field of the other p-bits changes; J_ii is zero.
                field += self.weights[:, i] * change
        return spins, field

    def sync_sweep(self, spins, rng, temperature):
        # Update all p-bits at once from the same state.
        # Warning: connected p-bits must not update together, so this mode does NOT
        # sample the Boltzmann distribution. Use "async" for any comparison.
        field = local_fields(self.weights, self.biases, spins)
        probabilities = sigmoid(2.0 * field / temperature)
        spins = np.where(rng.random(spins.size) < probabilities, 1, -1).astype(np.int8)
        return spins, local_fields(self.weights, self.biases, spins)

    def summary(self, frames, energies):
        if len(frames) > 1:
            flip_rate = float(np.mean(frames[1:] != frames[:-1]))
        else:
            flip_rate = 0.0

        best = int(np.argmin(energies))
        return {
            "frames": frames,
            "energies": energies,
            "final_state": frames[-1].copy(),
            "best_state": frames[best].copy(),
            "best_energy": float(energies[best]),
            "statistics": {
                "mean_spin": frames.mean(axis=0),
                "mean_energy": float(energies.mean()),
                "flip_rate": flip_rate,
            },
        }
