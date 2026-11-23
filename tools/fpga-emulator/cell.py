from typing import Callable, List

class Cell:
    """Single FPGA cell with callback and latch"""

    def __init__(self, cell_id: tuple, initial_state: int, logic_function: Callable):
        self.id = cell_id
        self.state = initial_state # current latch output
        self.next_state = initial_state # current latch input
        self.neighbors: List["Cell"] = [] # routing
        self.logic_function = logic_function # callback logic n shit
        self.local_memory = {} # cell memory

    def compute(self, global_signals: dict):
        neighbor_states = [n.state for n in self.neighbors]
        self.next_state = self.logic_function(self.state, neighbor_states, self.local_memory, global_signals)

    def latch(self):
        self.state = self.next_state
