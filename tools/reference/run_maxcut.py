# Minimal maxcut pipeline

import json

from tools.reference.fpga_backend import Backend, save_frames
from tools.maxcut.maxcut import maxcut_to_ising

edges = [(0, 1), (1, 2), (0, 2)]
J, s0 = maxcut_to_ising(3, edges, initial_state={0, 1})

backend = Backend()
backend.load_weights(J)

result = backend.run(initial_state=s0, temperature=0.1, steps=30, seed=42)
save_frames(result, "maxcut.npy")
print(json.dumps(result, indent=4, sort_keys=True))