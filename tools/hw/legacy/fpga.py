from typing import Callable, Tuple, List
from cell import Cell

class FPGA:
    def __init__(self, width: int, height: int):
        self.width = width
        self.height = height
        self.grid = {}
        self.clock_cycle = 0

    def add_cell(self, x: int, y: int, initial_state: int, logic_function: Callable, local_mem: dict = None):
        cell = Cell((x, y), initial_state, logic_function)
        if local_mem:
            cell.local_memory = local_mem
        self.grid[(x, y)] = cell

    def make_neighbors(self, create_neighbors: Callable[[int, int, int, int], List[Tuple[int, int]]]):
        for (x, y), cell in self.grid.items():
            cell.neighbors = []

            neighbor_coords = create_neighbors(x, y, self.width, self.height)

            for nx, ny in neighbor_coords:
                if (nx, ny) in self.grid and (nx, ny) != (x, y):
                    cell.neighbors.append(self.grid[(nx, ny)])

    def tick(self, global_signals: dict = None):
        global_signals = global_signals or {}

        for cell in self.grid.values():
            cell.compute(global_signals)

        for cell in self.grid.values():
            cell.latch()

        self.clock_cycle += 1