<p align="center"><strong>HUBA</strong> &middot; <em>FPGA-based probabilistic computer</em></p>

---

# How it works

> The idea behind HUBA in plain words, with one example worked out by hand. No physics background needed.

| Field  | Value               |
| ------ | ------------------- |
| Status | Draft               |
| Date   | 2026-12-06          |
| Author | Wiktor Ludwichowski |

## Purpose

Every other document uses the symbols `s`, `J`, `h`, `I`, `β`, `E`, `T` and `r`. This one explains them.

## The p-bit

A p-bit holds a **state** `s`, either +1 or −1, and keeps re-deciding it by tossing a **biased coin**. Its neighbours decide how biased the coin is.

| Symbol | Name | Meaning |
| ------ | ---- | ------- |
| `s_i` | state | Current value of p-bit `i`: +1 or −1 |
| `J_ij` | weight | How p-bits `i` and `j` influence each other. `J > 0`: "be like me". `J < 0`: "be opposite to me". `0`: not connected |
| `h_i` | bias | The p-bit's own preference: `h > 0` pulls to +1, `h < 0` to −1 |

*Table 1. What describes a network of p-bits.*

## The local field `I`

Each neighbour `j` votes `J_ij · s_j`. A friend (`J = +1`) showing +1 votes +1. An enemy (`J = −1`) showing +1 votes −1, because it wants the opposite. The **local field** is the sum of all votes plus the bias:

$$ I_i = h_i + \sum_j J_{ij}\, s_j $$

`I > 0` means "rather +1", `I < 0` "rather −1", `I = 0` "no preference". The larger `|I|`, the stronger the push. `I` is the only input a p-bit needs.

## The coin and `β`

The chance of choosing +1 is

$$ P(+1) = \frac{1 + \tanh(\beta I)}{2} $$

`β` (the inverse temperature, `β = 1/T`) sets how much the p-bit listens to `I`:

| `I` | −2 | −1 | 0 | +1 | +2 |
| --- | -- | -- | - | -- | -- |
| `P(+1)` at `β = 0.2` (hot) | 31% | 40% | 50% | 60% | 69% |
| `P(+1)` at `β = 1` | 1.8% | 12% | 50% | 88% | 98.2% |
| `P(+1)` at `β = 3` (cold) | ≈0% | 0.2% | 50% | 99.8% | ≈100% |

*Table 2. Probability of +1 for a few fields and temperatures.*

Hot p-bits are almost fair coins and explore. Cold p-bits almost always follow `I` and settle.

## The energy `E`

One number scores the whole state:

$$ E = -\sum_{i \lt j} J_{ij}\, s_i s_j - \sum_i h_i\, s_i $$

Each connection adds `−|J_ij|` when it is satisfied (friends agree, enemies differ) and `+|J_ij|` when it is not. **Low energy means few unhappy connections.**

The key fact: p-bits that follow the coin rule above make the network spend most of its time in **low-energy states**. So we encode a problem so that the best answer has the lowest energy, and let the network find it.

When p-bit `i` flips from `s` to `−s`, the energy changes by `ΔE = 2 · s · I_i`. `I` is already known, so the FPGA tracks the energy with one addition per flip.

## Annealing

Without randomness the network gets stuck in a local minimum: a state where every single flip makes things worse, although a better state exists further away. So we **anneal**: start hot (small `β`) to explore, then raise `β` step by step until the network freezes in a deep minimum. The FPGA remembers the best state it has seen.

## Example: Max-Cut on a square

Split the 4 corners of a square into two groups so that as many edges as possible connect different groups.

```text
0 ── 1
│    │
3 ── 2
```

Each corner is a p-bit (+1 = group A, −1 = group B), each edge gets `J = −1` ("be in different groups"), and `h = 0`. Then `cut = (4 − E) / 2`.

| State | Edges cut | `E` |
| ----- | --------- | --- |
| `(+1, +1, +1, +1)` | 0 | +4 |
| `(+1, −1, +1, −1)` | 4 | −4 |

*Table 3. Energy of two states.*

One update of p-bit 0 from the all-+1 state at `β = 1`:

1. Neighbours 1 and 3 are both +1 and both enemies: `I = −1 − 1 = −2`.
2. `P(+1) = 1.8%`, so it almost surely picks −1.
3. It flips from +1 to −1: `ΔE = 2 · (+1) · (−2) = −4`, so `E` drops from 4 to 0 (cut 2).

## How the FPGA does it with integers

The FPGA has no `tanh` and no fractions.

1. **Table.** For each `β` the PC computes `P(+1)` for every `I` from −256 to 255 and sends it as integers `T = P(+1) × 32768`. This 512-entry table is the **LUT** (lookup table).
2. **Random number.** A generator (xorshift32) gives `r` from 0 to 32767.
3. **Decision.** The p-bit becomes +1 if `r < T`, else −1. That happens with chance `T / 32768 = P(+1)`.

In the example, `I = −2` at `β = 1` gives `T = 589`. A larger `I` range is covered by `LUT_SHIFT`: each table entry then serves 2, 4, 8… neighbouring values of `I`.

## Why colours

Two connected p-bits must not decide at the same moment, because each would act on the other's old value. Corners 0 and 1 (enemies, both +1) deciding together would tend to flip together, back and forth, and never settle.

So p-bits are split into **colours**, where no two p-bits of one colour are connected. The square has two: `{0, 2}` and `{1, 3}`. The FPGA updates a whole colour at once, then the next colour. A pass over all colours, which updates every p-bit once, is a **sweep**.

## References

- [1] K. Y. Camsari et al., *Stochastic p-bits for invertible logic*, Physical Review X, 2017
- [2] N. A. Aadit et al., *Massively parallel probabilistic computing with sparse Ising machines*, Nature Electronics, 2022

---

<p align="center"><sub><strong>HUBA</strong> &middot; Licensed under the Apache License 2.0 &middot; see the <code>LICENSE</code> file in the repository root</sub></p>
