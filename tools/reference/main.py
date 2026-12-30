"""Command line for the emulated FPGA backend.

    python -m tools.reference.main run tools/reference/example_request.json --result result.json --frames run.npy
"""
import argparse
import json
import sys

from tools.reference.fpga_backend import Backend, save_frames

def args_parser():
    parser = argparse.ArgumentParser(prog="fpga-emulator", description="FPGA backend for p-bit Ising emulator.")
    commands = parser.add_subparsers(dest="command", required=True)

    run = commands.add_parser("run", help="run a JSON request")
    run.add_argument("request", help="path to the request JSON")
    run.add_argument("--result", help="write the result JSON here")
    run.add_argument("--frames", help="write the frames as a .npy file for tools/viz")
    return parser

def make_summary(result):
    layout = result["layout"]
    layout_text = "none" if layout is None else f"{layout[0]}x{layout[1]}"
    metadata = result["metadata"]
    best = " ".join(str(value) for value in result["best_state"])
    return "\n".join([
        f"p-bits: {result['num_pbits']} (layout {layout_text})",
        f"steps: {metadata['steps']}, temperature: {metadata['temperature']}, "
        f"seed: {metadata['seed']}, update: {metadata['update']}",
        f"best energy: {result['best_energy']}",
        f"best state: {best}",
        f"mean energy: {result['statistics']['mean_energy']:.4f}",
    ])

def write_json(result, path):
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(result, handle, indent=2)
        handle.write("\n")

def run_file(args):
    with open(args.request, encoding="utf-8") as handle:
        request = json.load(handle)

    backend = Backend()
    result = backend.run_request(request)

    if args.frames:
        save_frames(result, args.frames)
    if args.result:
        write_json(result, args.result)
        print(make_summary(result))
    else:
        print(json.dumps(result, indent=2))
    return 0

def main(argv=None):
    args = args_parser().parse_args(argv)
    try:
        return run_file(args)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
