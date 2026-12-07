import json

from tools.fpga_emulator.fpga_backend import Backend, save_frames
from tools.maxcut.maxcut import maxcut_to_ising


def run_maxcut(backend, num_nodes, edges, initial_state=None):
    weights, spins = maxcut_to_ising(num_nodes, edges, initial_state=initial_state)
    request = {
        "weights": weights.tolist(),
        "initial_state": spins.tolist(),
        "temperature": 0.1,
        "steps": 30,
        "seed": 42,
    }
    return backend.run_json_request(json.dumps(request, allow_nan=False))


if __name__ == "__main__":
    edges = [(0, 1), (1, 2), (0, 2)]
    result = run_maxcut(Backend(), 3, edges, initial_state={0, 1})
    save_frames(result, "maxcut.npy")
    print(json.dumps(result, indent=4, sort_keys=True))
