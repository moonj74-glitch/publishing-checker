"""Paragraph alignment checked against independent reference implementations.

Objective (see compare._align_block): among order-preserving pairings whose
pairs are all at least PAIR_THRESHOLD similar, maximise total similarity.
Blocks up to PAIR_EXACT_CELLS are solved exactly; larger blocks use a band.
"""

import itertools
import random
import unittest

from publishing_checker.compare import (PAIR_THRESHOLD, _align_block, _similarity,
                                        alignment_is_exact)
from publishing_checker.findings import Paragraph

VOCAB = [f"w{i}" for i in range(4000)]


def paras(texts, prefix):
    return [Paragraph(t, f"{prefix}{i}") for i, t in enumerate(texts)]


def score(events):
    return sum(_similarity(e[1].text, e[2].text) for e in events if e[0] == "changed")


def exhaustive_optimum(exp, act):
    """Try every order-preserving pairing (no dynamic programming)."""
    best = 0.0
    for r in range(min(len(exp), len(act)) + 1):
        for ei in itertools.combinations(range(len(exp)), r):
            for ai in itertools.combinations(range(len(act)), r):
                weights = [_similarity(exp[i], act[k]) for i, k in zip(ei, ai)]
                if all(w >= PAIR_THRESHOLD for w in weights):
                    best = max(best, sum(weights))
    return best


def unbanded_optimum(exp, act):
    """Straightforward full-table dynamic programme, written independently."""
    n, m = len(exp), len(act)
    table = [[0.0] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        for k in range(1, m + 1):
            best = max(table[i - 1][k], table[i][k - 1])
            w = _similarity(exp[i - 1], act[k - 1])
            if w >= PAIR_THRESHOLD:
                best = max(best, table[i - 1][k - 1] + w)
            table[i][k] = best
    return table[n][m]


def assert_accounted(case, exp, act, events):
    """Every paragraph exactly once, in order, as changed/missing/added."""
    seen_e = [e[1].location for e in events if e[0] in ("changed", "missing")]
    seen_a = [(e[2] if e[0] == "changed" else e[1]).location for e in events if e[0] in ("changed", "added")]
    case.assertEqual(seen_e, [p.location for p in exp])
    case.assertEqual(seen_a, [p.location for p in act])


def family(rnd, n, base_len=20):
    """n near-identical paragraphs (a refrain and its variants)."""
    base = [rnd.choice(VOCAB) for _ in range(base_len)]
    out = []
    for _ in range(n):
        w = list(base)
        for _ in range(rnd.randint(1, 5)):
            w[rnd.randrange(len(w))] = rnd.choice(VOCAB)
        out.append(" ".join(w))
    return out


def edit(rnd, text, k=1):
    w = text.split()
    for _ in range(k):
        w[rnd.randrange(len(w))] = rnd.choice(VOCAB)
    return " ".join(w)


class ExhaustiveReference(unittest.TestCase):
    def test_tiny_blocks_match_exhaustive_search(self):
        rnd = random.Random(5)
        for trial in range(250):
            n, m = rnd.randint(1, 6), rnd.randint(1, 6)
            pool = family(rnd, 8)                      # near-duplicates make choices hard
            exp = rnd.sample(pool, n)
            act = [edit(rnd, rnd.choice(pool), rnd.randint(0, 4)) for _ in range(m)]
            if n == m == 1:
                continue                               # 1:1 blocks are always shown as a change
            events = _align_block(paras(exp, "e"), paras(act, "a"))
            assert_accounted(self, paras(exp, "e"), paras(act, "a"), events)
            self.assertAlmostEqual(score(events), exhaustive_optimum(exp, act), places=9,
                                   msg=f"trial {trial}: {n}x{m}")


class UnbandedReference(unittest.TestCase):
    def check(self, exp, act):
        self.assertTrue(alignment_is_exact(len(exp), len(act)))
        events = _align_block(paras(exp, "e"), paras(act, "a"))
        assert_accounted(self, paras(exp, "e"), paras(act, "a"), events)
        self.assertAlmostEqual(score(events), unbanded_optimum(exp, act), places=9)
        return events

    def test_near_duplicate_families(self):
        rnd = random.Random(6)
        for _ in range(20):
            exp = family(rnd, 15)
            act = [edit(rnd, t, rnd.randint(1, 3)) for t in exp]
            head = act[:5]
            rnd.shuffle(head)                          # reorder some edited variants
            act[:5] = head
            self.check(exp, act)

    def test_long_shifted_run_beyond_the_old_band(self):
        # Regression: v1.2.0 searched only a 12-paragraph band and found none of
        # these 20 edited pairs (shifted 30 positions); the optimum pairs all 20.
        rnd = random.Random(1)
        para = lambda: " ".join(rnd.choice(VOCAB) for _ in range(40))  # noqa: E731
        deleted = [para() for _ in range(30)]
        kept = [para() for _ in range(20)]
        added = [para() for _ in range(30)]
        events = self.check(deleted + kept, [k + " edited" for k in kept] + added)
        self.assertEqual(sum(1 for e in events if e[0] == "changed"), 20)

    def test_unequal_block_sizes(self):
        rnd = random.Random(7)
        for n, m in ((3, 120), (120, 3), (1, 300), (40, 90)):
            exp = [" ".join(rnd.choice(VOCAB) for _ in range(30)) for _ in range(n)]
            act = [" ".join(rnd.choice(VOCAB) for _ in range(30)) for _ in range(m)]
            for i in range(0, min(n, m)):
                act[(i * m) // max(n, 1)] = edit(rnd, exp[i])
            self.check(exp, act)


class LargeBlocks(unittest.TestCase):
    def test_banded_blocks_account_for_every_paragraph(self):
        rnd = random.Random(8)
        for n, m in ((600, 650), (900, 300), (300, 2000)):
            self.assertFalse(alignment_is_exact(n, m))
            exp = [" ".join(rnd.choice(VOCAB) for _ in range(12)) for _ in range(n)]
            act = [edit(rnd, t) if rnd.random() < .7 else " ".join(rnd.choice(VOCAB) for _ in range(12))
                   for t in (exp * 4)[:m]]
            events = _align_block(paras(exp, "e"), paras(act, "a"))
            assert_accounted(self, paras(exp, "e"), paras(act, "a"), events)

    def test_band_limit_is_a_documented_heuristic(self):
        # Above PAIR_EXACT_CELLS only pairs near the diagonal are searched; a run
        # shifted far beyond the band is shown as missing + added (still reported).
        rnd = random.Random(9)
        para = lambda: " ".join(rnd.choice(VOCAB) for _ in range(12))  # noqa: E731
        deleted = [para() for _ in range(400)]
        kept = [para() for _ in range(200)]
        added = [para() for _ in range(400)]
        exp, act = deleted + kept, [k + " edited" for k in kept] + added
        self.assertFalse(alignment_is_exact(len(exp), len(act)))
        events = _align_block(paras(exp, "e"), paras(act, "a"))
        assert_accounted(self, paras(exp, "e"), paras(act, "a"), events)
        self.assertLess(sum(1 for e in events if e[0] == "changed"), 200)


if __name__ == "__main__":
    unittest.main()
