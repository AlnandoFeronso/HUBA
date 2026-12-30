import random
import unittest

from tools.hw import arithmetic as arith
from tools.hw import contract as con
from tools.hw import frames
from tools.hw.emulator import Emulator


class UartMaster:
    def __init__(self, dev: Emulator):
        self.dev = dev
        self.seq = 0

    def next_seq(self) -> int:
        s = self.seq
        self.seq = (self.seq + 1) & 0xFF
        return s

    def write(self, addr, words, inc=False, seq=None):
        if isinstance(words, int):
            words = [words]
        if seq is None:
            seq = self.next_seq()
        cmd = con.CMD_WRITE | (con.CMD_INC if inc else 0)
        frame = frames.encode_request(seq, cmd, addr, words=words)
        self.dev.feed(frame)
        raw = self.dev.read_tx(65536)
        resp = frames.decode_response(raw)
        if resp.resp != con.Resp.OK:
            raise AssertionError(f"write 0x{int(addr):02X} failed: {resp}")
        return raw

    def read(self, addr, length=1, inc=False, seq=None):
        if seq is None:
            seq = self.next_seq()
        cmd = con.CMD_INC if inc else 0
        frame = frames.encode_request(seq, cmd, addr, length=length)
        self.dev.feed(frame)
        resp = frames.decode_response(self.dev.read_tx(65536))
        if resp.resp != con.Resp.OK:
            raise AssertionError(f"read 0x{int(addr):02X} failed: {resp}")
        return resp.words

    def write_mem(self, region, bank, index, words):
        if isinstance(words, int):
            words = [words]
        self.write(con.Reg.W_ADDR, con.mem_addr(region, bank, index))
        # LEN <= 255 words per frame.
        for off in range(0, len(words), con.MAX_LEN):
            self.write(con.Reg.W_DATA, words[off:off + con.MAX_LEN], inc=False)

    def read_state(self) -> list[int]:
        out = []
        # Read STATE memory words in chunks through W_ADDR/W_DATA.
        words_total = con.state_words(self.dev.caps.max_n)
        for start in range(0, words_total, 64):
            cnt = min(64, words_total - start)
            self.write(con.Reg.W_ADDR, con.mem_addr(con.Region.STATE, 0, start))
            out.extend(self.read(con.Reg.W_DATA, length=cnt, inc=False))
        return out

    def read_seeds(self) -> list[int]:
        self.write(con.Reg.SEED_IDX, 0)
        out = []
        k = self.dev.caps.k
        for start in range(0, k, 32):
            cnt = min(32, k - start)
            # Non-incrementing reads on SEED still auto-increment SEED_IDX.
            out.extend(self.read(con.Reg.SEED, length=cnt, inc=False))
        return out


def ising_energy(s: list[int], h: list[int], adj: list[list[tuple[int, int]]]) -> int:
    e = 0
    for i in range(len(h)):
        e -= h[i] * s[i]
        for j, w in adj[i]:
            if i < j:
                e -= w * s[i] * s[j]
    return e


def build_banks(
    n: int,
    colors: list[int],
    h: list[int],
    adj: list[list[tuple[int, int]]],
    k: int,
    max_colors: int = 32,
):
    """Device image of docs/03 section 3: colours ascending, indices ascending, t-th p-bit to t mod K."""
    order = sorted(range(n), key=lambda i: (colors[i], i))
    unit_indices = [[] for _ in range(k)]
    for t, i in enumerate(order):
        unit_indices[t % k].append(i)

    rows_w = [[] for _ in range(k)]
    offs_w = [[] for _ in range(k)]
    edges_w = [[] for _ in range(k)]
    crow_w = [[] for _ in range(k)]
    ref_rows = [[] for _ in range(k)]  # per bank: list of (i, h_i, [(j, J), ...])

    for u in range(k):
        idxs = unit_indices[u]
        offs_u = [0]
        for i in idxs:
            rows_w[u].append(((h[i] & 0xFFFF) << 16) | (i & 0x3FF))
            for j, w in adj[i]:
                edges_w[u].append(((w & 0xFF) << 16) | (j & 0x3FF))
            offs_u.append(len(edges_w[u]))
            ref_rows[u].append((i, h[i], adj[i]))
        offs_w[u] = offs_u
        crow_w[u] = [sum(1 for i in idxs if colors[i] < c) for c in range(max_colors + 1)]

    return rows_w, offs_w, edges_w, crow_w, ref_rows


def ref_run(
    *,
    s: list[int],
    e_cur: int,
    best_e: int,
    best_state: list[int],
    best_sweep: int,
    seeds: list[int],
    ref_rows: list[list[tuple[int, int, list]]],
    crow: list[list[int]],
    lut: list[int],
    num_colors: int,
    sweeps: int,
    lut_shift: int,
    sweep_total: int,
    flip_count: int,
    stop_after: int | None = None,
):
    """Literal transcription of the normative pseudocode in docs/03 section 5."""
    sweeps_done = 0
    stopped = False
    for step in range(sweeps):
        if stop_after is not None and step >= stop_after:
            stopped = True
            break
        for c in range(num_colors):  # colours ascending
            for u in range(len(ref_rows)):  # units
                for r in range(crow[u][c], crow[u][c + 1]):
                    i, h_i, neighbours = ref_rows[u][r]
                    field = h_i + sum(w * s[j] for j, w in neighbours)
                    t = lut[min(max(field >> lut_shift, -256), 255) + 256]
                    x = arith.xorshift32(seeds[u])
                    seeds[u] = x
                    m = 1 if (x >> 17) < t else -1
                    if m != s[i]:
                        e_cur = (e_cur + 2 * s[i] * field) & con.M32
                        s[i] = m
                        flip_count = (flip_count + 1) & con.M32
            if arith.to_signed(e_cur, 32) < arith.to_signed(best_e, 32):
                best_e = e_cur
                best_state = arith.pack_spins(s)
                best_sweep = sweep_total
        sweeps_done += 1
        sweep_total = (sweep_total + 1) & con.M32
    return {
        "s": s,
        "e_cur": e_cur,
        "best_e": best_e,
        "best_state": best_state,
        "best_sweep": best_sweep,
        "seeds": seeds,
        "sweep_total": sweep_total,
        "flip_count": flip_count,
        "sweeps_done": sweeps_done,
        "stopped": stopped,
    }


def program_image(m: UartMaster, rows_w, offs_w, edges_w, crow_w, lut_words, state_words_list):
    m.write_mem(con.Region.LUT, 0, 0, lut_words)
    for u in range(len(rows_w)):
        if rows_w[u]:
            m.write_mem(con.Region.ROWS, u, 0, rows_w[u])
        if offs_w[u]:
            m.write_mem(con.Region.OFFS, u, 0, offs_w[u])
        if edges_w[u]:
            m.write_mem(con.Region.EDGES, u, 0, edges_w[u])
        m.write_mem(con.Region.CROW, u, 0, crow_w[u])
    m.write_mem(con.Region.STATE, 0, 0, state_words_list)


class TestGoldenAndGate(unittest.TestCase):
    def test_full_and_gate_golden_vector_over_uart(self):
        dev = Emulator()
        m = UartMaster(dev)

        # docs/03 section 10: h = (1, 1, -2), J01 = -1, J02 = J12 = 2, colours (0, 1, 2).
        h = [1, 1, -2]
        adj = [
            [(1, -1), (2, 2)],
            [(0, -1), (2, 2)],
            [(0, 2), (1, 2)],
        ]
        rows_w, offs_w, edges_w, crow_w, ref_rows = build_banks(
            3, [0, 1, 2], h, adj, dev.caps.k
        )
        lut = arith.make_lut(0.5, 0)
        lut_words = arith.pack_lut(lut)
        # start (-1, -1, +1) -> packed bits: bit 2 set -> 0b100 = 4.
        state_words_list = [0b100] + [0] * (con.state_words(dev.caps.max_n) - 1)

        program_image(m, rows_w, offs_w, edges_w, crow_w, lut_words, state_words_list)
        m.write(con.Reg.E_CUR, 9)
        m.write(con.Reg.CTRL, int(con.Ctrl.CLEAR_BEST))

        self.assertEqual(m.read(con.Reg.BEST_E), [9])
        self.assertEqual(m.read(con.Reg.BEST_SWEEP), [con.BEST_SWEEP_NONE])
        self.assertEqual(m.read(con.Reg.BEST_STATE, length=1)[0], 0b100)

        m.write(con.Reg.N, 3)
        m.write(con.Reg.NUM_COLORS, 3)
        m.write(con.Reg.LUT_SHIFT, 0)
        m.write(con.Reg.SWEEPS, 3)

        # Read back LUT and seeds from the device to cross-check all 9 rows of Table 10
        # independently of the engine run.
        m.write(con.Reg.W_ADDR, con.mem_addr(con.Region.LUT, 0, 0))
        dev_lut = arith.unpack_lut(m.read(con.Reg.W_DATA, length=255, inc=False) + m.read(con.Reg.W_DATA))
        self.assertEqual(dev_lut, lut)

        # Verify Table 10 row by row from the input data and reset PRNG states.
        table10 = [
            (0, 0, 4, 32179, 10374, 1, 1),
            (0, 1, 2, 28862, 20748, 1, -3),
            (0, 2, 2, 28862, 31665, -1, 1),
            (1, 0, -2, 3906, 28695, -1, -3),
            (1, 1, 0, 16384, 24614, -1, -3),
            (1, 2, -6, 81, 5986, -1, -3),
            (2, 0, 0, 16384, 15836, 1, -3),
            (2, 1, -2, 3906, 29433, -1, -3),
            (2, 2, -2, 3906, 20278, -1, -3),
        ]
        s_trace = [-1, -1, 1]
        e_trace = 9
        x_trace = [con.reset_seed(u) for u in range(3)]
        row_idx = 0
        for sweep in range(3):
            for c in range(3):
                for u in range(3):
                    for r in range(crow_w[u][c], crow_w[u][c + 1]):
                        i, h_i, neighbours = ref_rows[u][r]
                        field = h_i + sum(w * s_trace[j] for j, w in neighbours)
                        t = lut[min(max(field, -256), 255) + 256]
                        x_trace[u] = arith.xorshift32(x_trace[u])
                        r_val = x_trace[u] >> 17
                        m_val = 1 if r_val < t else -1
                        if m_val != s_trace[i]:
                            e_trace += 2 * s_trace[i] * field
                            s_trace[i] = m_val
                        self.assertEqual(
                            (sweep, i, field, t, r_val, m_val, e_trace),
                            table10[row_idx],
                            f"Table 10 mismatch at row {row_idx}",
                        )
                        row_idx += 1
        self.assertEqual(row_idx, len(table10))

        # Run the engine synchronously via CTRL.START.
        m.write(con.Reg.CTRL, int(con.Ctrl.START))

        self.assertEqual(arith.to_signed(m.read(con.Reg.BEST_E)[0], 32), -3)
        best_state = m.read(con.Reg.BEST_STATE, length=32, inc=True)
        self.assertEqual(best_state[0], 0x7)
        self.assertEqual(best_state[1:], [0] * 31)
        self.assertEqual(m.read(con.Reg.BEST_SWEEP), [0])
        self.assertEqual(m.read(con.Reg.FLIP_COUNT), [6])
        self.assertEqual(m.read(con.Reg.SWEEPS_DONE), [3])
        self.assertEqual(m.read(con.Reg.SWEEP_TOTAL), [3])

        # Live state ended at (+1, -1, -1) (Table 10 last column flips).
        state_words_live = m.read_state()
        self.assertEqual(state_words_live[0] & 0b111, 0b001)

        # Seeds of units 0..2 as in docs/03, units 3..7 untouched.
        seeds = m.read_seeds()
        self.assertEqual(seeds[:3], [0x7BB98F3A, 0xE5F2B31E, 0x9E6DAE5B])
        for u in range(3, dev.caps.k):
            self.assertEqual(seeds[u], con.reset_seed(u))

        # STATUS after a completed run: DONE set, BUSY clear, STOPPED clear, ERR clear.
        self.assertEqual(m.read(con.Reg.STATUS), [int(con.Status.DONE)])
        self.assertEqual(m.read(con.Reg.CTRL), [0])


class TestEngineRandomizedAgainstReference(unittest.TestCase):
    def test_random_problems_match_reference_pseudocode(self):
        rng = random.Random(20261230)
        for case in range(16):
            with self.subTest(case=case):
                k = rng.choice([1, 2, 3, 8])
                max_colors = rng.choice([2, 4, 8, 16])
                caps = con.Caps(
                    max_n=256,
                    k=k,
                    max_colors=max_colors,
                    max_deg=64,
                    bank_rows=128,
                    bank_edges=1024,
                    lut_depth=512,
                )
                n = rng.randint(1, 70)
                num_colors = rng.randint(1, min(max_colors, 10))
                colors = [rng.randrange(num_colors) for _ in range(n)]
                h = [rng.randint(-60, 60) for _ in range(n)]
                adj = [[] for _ in range(n)]
                for i in range(n):
                    for j in range(i + 1, n):
                        if colors[i] == colors[j]:
                            continue
                        if rng.random() < 0.2:
                            w = rng.choice([-7, -4, -2, -1, 1, 3, 5, 9])
                            adj[i].append((j, w))
                            adj[j].append((i, w))
                for i in range(n):
                    adj[i].sort()

                lut_shift = rng.randint(0, 5)
                beta = rng.choice([0.0, 0.2, 0.5, 1.5, 3.0])
                lut = arith.make_lut(beta, lut_shift)
                lut_words = arith.pack_lut(lut)

                # Initial packed STATE: random bits in the valid STATE region (including i >= N).
                n_state_words = con.state_words(caps.max_n)
                full_init_words = [rng.getrandbits(32) for _ in range(n_state_words)] + [0] * (
                    con.BEST_STATE_WORDS - n_state_words
                )
                s_init = arith.unpack_spins(full_init_words, con.BEST_STATE_WORDS * 32)

                e_init = ising_energy(s_init[:n], h, adj)
                sweeps = rng.randint(0, 5)

                dev = Emulator(caps=caps)
                m = UartMaster(dev)
                rows_w, offs_w, edges_w, crow_w, ref_rows = build_banks(
                    n, colors, h, adj, k, max_colors=max_colors
                )
                program_image(
                    m, rows_w, offs_w, edges_w, crow_w, lut_words, full_init_words[:n_state_words]
                )

                m.write(con.Reg.E_CUR, e_init)
                # Sometimes pre-set SWEEP_TOTAL / FLIP_COUNT / seeds to non-reset values.
                pre_sweep_total = rng.choice([0, 0, 7, 100])
                pre_flip_count = rng.choice([0, 0, 13])
                m.write(con.Reg.SWEEP_TOTAL, pre_sweep_total)
                m.write(con.Reg.FLIP_COUNT, pre_flip_count)
                if rng.random() < 0.5:
                    custom_seeds = [rng.getrandbits(32) or 1 for _ in range(k)]
                    m.write(con.Reg.SEED_IDX, 0)
                    # write SEED non-incrementing (SEED_IDX advances automatically)
                    m.write(con.Reg.SEED, custom_seeds, inc=False)
                else:
                    custom_seeds = [con.reset_seed(u) for u in range(k)]

                m.write(con.Reg.CTRL, int(con.Ctrl.CLEAR_BEST))
                ref_best_e = m.read(con.Reg.BEST_E)[0]
                ref_best_state = m.read(con.Reg.BEST_STATE, length=32, inc=True)
                ref_best_sweep = con.BEST_SWEEP_NONE

                m.write(con.Reg.N, n)
                m.write(con.Reg.NUM_COLORS, num_colors)
                m.write(con.Reg.LUT_SHIFT, lut_shift)
                m.write(con.Reg.SWEEPS, sweeps)
                m.write(con.Reg.CTRL, int(con.Ctrl.START))

                expected = ref_run(
                    s=s_init[:],
                    e_cur=e_init,
                    best_e=ref_best_e,
                    best_state=list(ref_best_state),
                    best_sweep=ref_best_sweep,
                    seeds=custom_seeds[:],
                    ref_rows=ref_rows,
                    crow=crow_w,
                    lut=lut,
                    num_colors=num_colors,
                    sweeps=sweeps,
                    lut_shift=lut_shift,
                    sweep_total=pre_sweep_total,
                    flip_count=pre_flip_count,
                )

                self.assertEqual(arith.to_signed(m.read(con.Reg.BEST_E)[0], 32), arith.to_signed(expected["best_e"], 32))
                self.assertEqual(arith.to_signed(m.read(con.Reg.E_CUR)[0], 32), arith.to_signed(expected["e_cur"], 32))
                self.assertEqual(m.read(con.Reg.BEST_STATE, length=32, inc=True), expected["best_state"])
                self.assertEqual(m.read(con.Reg.BEST_SWEEP), [expected["best_sweep"] & con.M32])
                self.assertEqual(m.read(con.Reg.FLIP_COUNT), [expected["flip_count"]])
                self.assertEqual(m.read(con.Reg.SWEEPS_DONE), [sweeps])
                self.assertEqual(m.read(con.Reg.SWEEP_TOTAL), [expected["sweep_total"]])
                self.assertEqual(
                    m.read_state(),
                    [w & con.M32 for w in arith.pack_spins(expected["s"])[:n_state_words]],
                )
                self.assertEqual(m.read_seeds(), expected["seeds"])
                self.assertEqual(m.read(con.Reg.STATUS), [int(con.Status.DONE)])

                # Physical consistency: E_CUR tracks the Ising energy of the live spins.
                s_live = arith.unpack_spins(m.read_state(), caps.max_n)
                self.assertEqual(
                    arith.to_signed(m.read(con.Reg.E_CUR)[0], 32),
                    ising_energy(s_live[:n], h, adj),
                )

                # Second START continues from current state without resetting totals.
                sweeps2 = 3
                m.write(con.Reg.SWEEP_TOTAL, 0)  # also verify host-written SWEEP_TOTAL is respected
                m.write(con.Reg.SWEEPS, sweeps2)
                m.write(con.Reg.CTRL, int(con.Ctrl.START))
                seeds_after_1 = expected["seeds"]
                expected2 = ref_run(
                    s=expected["s"][:],
                    e_cur=expected["e_cur"],
                    best_e=arith.to_signed(m.read(con.Reg.BEST_E)[0], 32),
                    best_state=m.read(con.Reg.BEST_STATE, length=32, inc=True),
                    best_sweep=m.read(con.Reg.BEST_SWEEP)[0],
                    seeds=seeds_after_1[:],
                    ref_rows=ref_rows,
                    crow=crow_w,
                    lut=lut,
                    num_colors=num_colors,
                    sweeps=sweeps2,
                    lut_shift=lut_shift,
                    sweep_total=0,
                    flip_count=expected["flip_count"],
                )
                self.assertEqual(m.read(con.Reg.BEST_STATE, length=32, inc=True), expected2["best_state"])
                self.assertEqual(arith.to_signed(m.read(con.Reg.E_CUR)[0], 32), arith.to_signed(expected2["e_cur"], 32))
                self.assertEqual(m.read(con.Reg.SWEEPS_DONE), [sweeps2])
                self.assertEqual(m.read(con.Reg.SWEEP_TOTAL), [sweeps2])
                self.assertEqual(m.read(con.Reg.FLIP_COUNT), [expected2["flip_count"]])
                self.assertEqual(m.read_seeds(), expected2["seeds"])


class TestEngineEdgeCases(unittest.TestCase):
    def test_bad_config_sets_err_1_and_does_not_run(self):
        for n_val, c_val in (
            (0, 1),
            (con.Caps().max_n + 1, 1),
            (3, 0),
            (3, con.Caps().max_colors + 1),
        ):
            with self.subTest(n=n_val, colors=c_val):
                dev = Emulator()
                m = UartMaster(dev)
                m.write_mem(con.Region.STATE, 0, 0, [0x55555555])
                m.write(con.Reg.E_CUR, 100)
                m.write(con.Reg.SWEEPS, 5)
                m.write(con.Reg.N, n_val)
                m.write(con.Reg.NUM_COLORS, c_val)

                raw = m.write(con.Reg.CTRL, int(con.Ctrl.START))  # UART says OK
                self.assertEqual(raw, bytes.fromhex("5A") + raw[1:])
                self.assertEqual(frames.decode_response(raw).resp, con.Resp.OK)

                status = m.read(con.Reg.STATUS)[0]
                self.assertEqual(status & int(con.Status.ERR), int(con.Status.ERR))
                self.assertEqual(status & int(con.Status.BUSY), 0)
                self.assertEqual(status & int(con.Status.DONE), 0)
                self.assertEqual(
                    (status >> con.STATUS_ERR_SHIFT) & 0xFF, int(con.ErrCode.BAD_CONFIG)
                )
                self.assertEqual(m.read(con.Reg.SWEEPS_DONE), [0])
                self.assertEqual(m.read(con.Reg.E_CUR), [100])
                self.assertEqual(m.read(con.Reg.FLIP_COUNT), [0])
                # STATE untouched
                self.assertEqual(m.read_state()[0], 0x55555555)

                # CLEAR_ERR clears STATUS; valid START then sets DONE.
                m.write(con.Reg.CTRL, int(con.Ctrl.CLEAR_ERR))
                self.assertEqual(m.read(con.Reg.STATUS), [0])
                m.write(con.Reg.N, 1)
                m.write(con.Reg.NUM_COLORS, 1)
                m.write(con.Reg.SWEEPS, 1)
                m.write(con.Reg.CTRL, int(con.Ctrl.START))
                self.assertEqual(m.read(con.Reg.STATUS), [int(con.Status.DONE)])

    def test_invalid_start_clears_previous_done_flag(self):
        dev = Emulator()
        m = UartMaster(dev)
        m.write(con.Reg.N, 1)
        m.write(con.Reg.NUM_COLORS, 1)
        m.write(con.Reg.SWEEPS, 1)
        m.write(con.Reg.CTRL, int(con.Ctrl.START))
        self.assertEqual(m.read(con.Reg.STATUS), [int(con.Status.DONE)])

        m.write(con.Reg.N, 0)
        m.write(con.Reg.CTRL, int(con.Ctrl.START))
        self.assertEqual(m.read(con.Reg.STATUS)[0] & int(con.Status.DONE), 0)

    def test_config_limits_exact_max_values_accepted(self):
        caps = con.Caps()
        dev = Emulator(caps=caps)
        m = UartMaster(dev)
        m.write(con.Reg.N, caps.max_n)
        m.write(con.Reg.NUM_COLORS, caps.max_colors)
        m.write(con.Reg.SWEEPS, 2)
        m.write(con.Reg.CTRL, int(con.Ctrl.START))  # banks all empty -> fast
        self.assertEqual(m.read(con.Reg.STATUS), [int(con.Status.DONE)])
        self.assertEqual(m.read(con.Reg.SWEEPS_DONE), [2])
        self.assertEqual(m.read(con.Reg.SWEEP_TOTAL), [2])

    def test_threshold_zero_and_one_and_generator_steps(self):
        # Single p-bit i=0, no neighbours, h = 5 -> I = 5.
        # LUT all 0 -> m = -1 always (r >= 0 == T never true).
        dev = Emulator()
        m = UartMaster(dev)
        lut_words = [0] * (dev.caps.lut_depth // 2)
        m.write_mem(con.Region.LUT, 0, 0, lut_words)
        # bank 0 has one row for colour 0
        m.write_mem(con.Region.ROWS, 0, 0, [(5 & 0xFFFF) << 16 | 0])
        m.write_mem(con.Region.OFFS, 0, 0, [0, 0])
        m.write_mem(con.Region.CROW, 0, 0, [0, 1])

        # start s0 = +1
        m.write_mem(con.Region.STATE, 0, 0, [1])
        m.write(con.Reg.E_CUR, 0)
        m.write(con.Reg.N, 1)
        m.write(con.Reg.NUM_COLORS, 1)
        m.write(con.Reg.SWEEPS, 4)
        m.write(con.Reg.CTRL, int(con.Ctrl.START))

        # Sweep 0 flips +1 -> -1: E += 2*(+1)*5 = +10. Sweeps 1..3 keep m=-1 (no flip).
        self.assertEqual(arith.to_signed(m.read(con.Reg.E_CUR)[0], 32), 10)
        self.assertEqual(m.read(con.Reg.FLIP_COUNT), [1])
        self.assertEqual(m.read_state()[0] & 1, 0)  # spin is -1
        # PRNG stepped on every update (4 sweeps x 1 unit x 1 p-bit = 4 steps), even without flips.
        x = con.reset_seed(0)
        for _ in range(4):
            x = arith.xorshift32(x)
        self.assertEqual(m.read_seeds()[0], x)

        # Now LUT all 32768 (T_ONE) -> m = +1 always; start s0 = -1 (current), flips back to +1 once.
        m.write_mem(con.Region.LUT, 0, 0, [0x80008000] * (dev.caps.lut_depth // 2))
        m.write(con.Reg.E_CUR, 0)
        m.write(con.Reg.FLIP_COUNT, 0)
        m.write(con.Reg.SWEEPS, 3)
        m.write(con.Reg.CTRL, int(con.Ctrl.START))
        # E_CUR = -10 (flip from s=-1 to m=+1 with I=5: 2*(-1)*5 = -10)
        self.assertEqual(arith.to_signed(m.read(con.Reg.E_CUR)[0], 32), -10)
        self.assertEqual(m.read(con.Reg.FLIP_COUNT), [1])
        self.assertEqual(m.read_state()[0] & 1, 1)

    def test_lut_shift_floor_for_negative_fields_and_clamping(self):
        # LUT: entries a < 256 -> T=0 (m=-1), entries a >= 256 -> T=32768 (m=+1).
        # For I = -1 and LUT_SHIFT = 1: floor shift gives -1 >> 1 = -1 -> a = 255 (m = -1),
        # whereas truncation towards zero would give 0 -> a = 256 (m = +1).
        dev = Emulator()
        m = UartMaster(dev)
        lut_entries = [0] * 256 + [32768] * 256
        m.write_mem(con.Region.LUT, 0, 0, arith.pack_lut(lut_entries))

        # Build one unit with a neighbour j=1 so field is exact:
        # unit 0 holds p-bit 0 (h=0, neighbour j=1 with J=1); unit 1 holds p-bit 1 pinned at -1.
        # Instead simpler: h = -1 directly on p-bit 0, no edges -> I = -1.
        m.write_mem(con.Region.ROWS, 0, 0, [((-1) & 0xFFFF) << 16 | 0])
        m.write_mem(con.Region.OFFS, 0, 0, [0, 0])
        m.write_mem(con.Region.CROW, 0, 0, [0, 1])
        m.write_mem(con.Region.STATE, 0, 0, [0])  # s0 = -1

        m.write(con.Reg.N, 1)
        m.write(con.Reg.NUM_COLORS, 1)
        m.write(con.Reg.LUT_SHIFT, 1)
        m.write(con.Reg.SWEEPS, 1)
        m.write(con.Reg.CTRL, int(con.Ctrl.START))
        # Floor shift keeps m = -1: no flip from initial -1.
        self.assertEqual(m.read_state()[0] & 1, 0)
        self.assertEqual(m.read(con.Reg.FLIP_COUNT), [0])

        # With I = +1 and LUT_SHIFT = 1 -> I >> 1 = 0 -> a = 256 -> m = +1 -> flip.
        m.write_mem(con.Region.ROWS, 0, 0, [(1 & 0xFFFF) << 16 | 0])
        m.write(con.Reg.LUT_SHIFT, 1)
        m.write(con.Reg.CTRL, int(con.Ctrl.START))
        self.assertEqual(m.read_state()[0] & 1, 1)
        self.assertEqual(m.read(con.Reg.FLIP_COUNT), [1])

        # Extreme negative field clamps to address 0 (still T = 0 -> m = -1).
        m.write_mem(con.Region.ROWS, 0, 0, [((-30000) & 0xFFFF) << 16 | 0])
        m.write(con.Reg.LUT_SHIFT, 0)
        m.write(con.Reg.CTRL, int(con.Ctrl.START))
        self.assertEqual(m.read_state()[0] & 1, 0)

    def test_bits_of_state_at_or_above_n_are_never_modified_by_engine(self):
        dev = Emulator()
        m = UartMaster(dev)
        lut_words = [0x40004000] * (dev.caps.lut_depth // 2)  # random-ish thresholds
        m.write_mem(con.Region.LUT, 0, 0, lut_words)
        # p-bits i = 0 and i = 5 in colour 0 (both in bank 0), N = 6.
        m.write_mem(con.Region.ROWS, 0, 0, [0, (5 & 0x3FF) | (1 << 16)])
        m.write_mem(con.Region.OFFS, 0, 0, [0, 0, 0])
        m.write_mem(con.Region.CROW, 0, 0, [0, 2])
        initial_state = [0xA5A5A5A5, 0xFFFFFFFF] + [0xDEADBEEF] * 30
        m.write_mem(con.Region.STATE, 0, 0, initial_state)
        m.write(con.Reg.N, 6)
        m.write(con.Reg.NUM_COLORS, 1)
        m.write(con.Reg.SWEEPS, 3)
        m.write(con.Reg.CTRL, int(con.Ctrl.START))

        after = m.read_state()
        mask_keep = ~((1 << 0) | (1 << 5)) & 0xFFFFFFFF
        self.assertEqual(after[0] & mask_keep, initial_state[0] & mask_keep)
        self.assertEqual(after[1:], initial_state[1:])

    def test_empty_colour_in_bank_does_not_step_generator(self):
        dev = Emulator()
        m = UartMaster(dev)
        m.write_mem(con.Region.LUT, 0, 0, [0x7FFF] * (dev.caps.lut_depth // 2))  # always m=+1
        # Colour 0 has one row only in bank 1; bank 0 has NO rows in colour 0,
        # only a row in colour 1. NUM_COLORS = 2, SWEEPS = 2.
        # bank 0: row for colour 1 -> CROW = [0, 0, 1]
        m.write_mem(con.Region.ROWS, 0, 0, [(1 << 16) | 2])
        m.write_mem(con.Region.OFFS, 0, 0, [0, 0])
        m.write_mem(con.Region.CROW, 0, 0, [0, 0, 1])
        # bank 1: row for colour 0 -> CROW = [0, 1, 1]
        m.write_mem(con.Region.ROWS, 1, 0, [(1 << 16) | 3])
        m.write_mem(con.Region.OFFS, 1, 0, [0, 0])
        m.write_mem(con.Region.CROW, 1, 0, [0, 1, 1])
        # banks 2..7: completely empty CROW = [0, 0, 0]

        m.write(con.Reg.N, 4)
        m.write(con.Reg.NUM_COLORS, 2)
        m.write(con.Reg.SWEEPS, 2)
        m.write(con.Reg.CTRL, int(con.Ctrl.START))

        seeds = m.read_seeds()
        x0 = con.reset_seed(0)
        x0 = arith.xorshift32(x0)  # only 2 updates total (colour 1, two sweeps)
        x0 = arith.xorshift32(x0)
        x1 = arith.xorshift32(con.reset_seed(1))  # 2 updates -> apply twice
        x1 = arith.xorshift32(x1)
        self.assertEqual(seeds[0], x0)
        self.assertEqual(seeds[1], x1)
        for u in range(2, dev.caps.k):
            self.assertEqual(seeds[u], con.reset_seed(u))

    def test_clear_best_from_live_state(self):
        dev = Emulator()
        m = UartMaster(dev)
        m.write_mem(con.Region.STATE, 0, 0, [0xF00DF00D, 0x12345678])
        m.write(con.Reg.E_CUR, -77)
        m.write(con.Reg.CTRL, int(con.Ctrl.CLEAR_BEST))
        self.assertEqual(arith.to_signed(m.read(con.Reg.BEST_E)[0], 32), -77)
        self.assertEqual(m.read(con.Reg.BEST_SWEEP), [0xFFFFFFFF])
        best = m.read(con.Reg.BEST_STATE, length=32, inc=True)
        self.assertEqual(best[:2], [0xF00DF00D, 0x12345678])
        self.assertEqual(best[2:], [0] * 30)

    def test_stop_ends_run_between_sweeps_and_sets_stopped(self):
        # Direct engine test of the stop_requested branch between sweeps.
        dev = Emulator()
        dev.reg_write(con.Reg.N, 4)
        dev.reg_write(con.Reg.NUM_COLORS, 1)
        dev.reg_write(con.Reg.SWEEPS, 5)

        # Stop requested before first sweep boundary -> 0 sweeps done, DONE + STOPPED set.
        dev._stop_requested = True
        dev._run()
        self.assertFalse(dev._busy)
        status = dev.reg_read(con.Reg.STATUS)
        self.assertTrue(status & int(con.Status.DONE))
        self.assertTrue(status & int(con.Status.STOPPED))
        self.assertFalse(status & int(con.Status.BUSY))
        self.assertEqual(dev.reg_read(con.Reg.SWEEPS_DONE), 0)
        self.assertEqual(dev.reg_read(con.Reg.SWEEP_TOTAL), 0)

        # Stop arriving during sweep 0 -> finishes sweep 0 (SWEEPS_DONE = 1, SWEEP_TOTAL = 1) then breaks.
        dev2 = Emulator()
        dev2.reg_write(con.Reg.N, 4)
        dev2.reg_write(con.Reg.NUM_COLORS, 1)
        dev2.reg_write(con.Reg.SWEEPS, 5)
        # Give bank 0 one p-bit row so the update loop executes.
        dev2.reg_write(con.Reg.W_ADDR, con.mem_addr(con.Region.ROWS, 0, 0))
        dev2.reg_write(con.Reg.W_DATA, 1 << 16)
        dev2.reg_write(con.Reg.W_ADDR, con.mem_addr(con.Region.OFFS, 0, 0))
        dev2.reg_write(con.Reg.W_DATA, 0)  # OFFS[0] = 0, W_ADDR advances to OFFS[1]
        dev2.reg_write(con.Reg.W_DATA, 0)  # OFFS[1] = 0
        dev2.reg_write(con.Reg.W_ADDR, con.mem_addr(con.Region.CROW, 0, 0))
        dev2.reg_write(con.Reg.W_DATA, 0)
        dev2.reg_write(con.Reg.W_ADDR, con.mem_addr(con.Region.CROW, 0, 1))
        dev2.reg_write(con.Reg.W_DATA, 1)
        orig = dev2._lut_entry

        def hook(addr):
            dev2._stop_requested = True
            return orig(addr)

        dev2._lut_entry = hook
        dev2._run()
        status2 = dev2.reg_read(con.Reg.STATUS)
        self.assertTrue(status2 & int(con.Status.DONE))
        self.assertTrue(status2 & int(con.Status.STOPPED))
        self.assertEqual(dev2.reg_read(con.Reg.SWEEPS_DONE), 1)
        self.assertEqual(dev2.reg_read(con.Reg.SWEEP_TOTAL), 1)

        # A subsequent normal START clears STOPPED and DONE before running.
        dev2._lut_entry = orig
        dev2.reg_write(con.Reg.SWEEPS, 2)
        dev2.reg_write(con.Reg.CTRL, int(con.Ctrl.START))
        self.assertEqual(dev2.reg_read(con.Reg.STATUS), int(con.Status.DONE))
        self.assertEqual(dev2.reg_read(con.Reg.SWEEPS_DONE), 2)
        self.assertEqual(dev2.reg_read(con.Reg.SWEEP_TOTAL), 3)


if __name__ == "__main__":
    unittest.main()
