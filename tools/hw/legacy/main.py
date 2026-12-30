import random
import time

from fpga import FPGA

def game_of_life_callback(state, neighbors, mem, signals):
    alive_neighbors = sum(neighbors)
    if state == 1:
        return 1 if alive_neighbors in (2, 3) else 0
    else:
        return 1 if alive_neighbors == 3 else 0

def moore(x: int, y: int, width: int, height: int):
    coords = []
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            if dx == 0 and dy == 0:
                continue
            coords.append(((x + dx) % width, (y + dy) % height))
    return coords

fpga = FPGA(10, 10)

for x in range(10):
    for y in range(10):
        mem = {
                "x": x,
                "y": y
        }
        fpga.add_cell(x, y, initial_state=random.choice([-1, 1]), logic_function=game_of_life_callback, local_mem=mem)

fpga.make_neighbors(moore)

for step in range(100):
    print(step)
    fpga.tick()

    print("\033[H", end="")
    for x in range(fpga.height):
        for y in range(fpga.width):
            print('█' if fpga.grid[(x, y)].state else ' ', end="")
        print()

    time.sleep(0.5)