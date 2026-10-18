"""Which approved paragraph is shown next to which manuscript paragraph.

Pairing only affects how differences are described (it never decides PASS),
but a wrong pairing would tell the user the wrong text changed.
"""

import random
import unittest

from publishing_checker.compare import _align_block
from publishing_checker.findings import Paragraph

from .helpers import CHAPTERS, BookTestCase, book_lines

REFRAIN = "Keep the lamp lit through the long night and the sea will bring the boats home again."
REFRAIN_2 = "Keep the lamp lit through the long night and the sea will bring the ships home again."
REFRAIN_EDITED = "Keep this lamp burning through the long night so the sea will bring the boats home again."
REFRAIN_2_EDITED = "Keep the lamp lit through the long night and the sea will bring the ships home once again."


def paragraphs(texts, prefix):
    return [Paragraph(t, f"{prefix}{i}") for i, t in enumerate(texts)]


class NearIdenticalParagraphs(BookTestCase):
    def test_each_edited_variant_pairs_with_its_own_counterpart(self):
        # Regression: the greedy v1.1 pairing gave approved paragraph 1 the lightly
        # edited copy of paragraph 2 (more similar to it than its own heavier edit),
        # reporting "1 added, 1 changed (wrong pair), 1 missing" instead of 2 changes.
        chapters = [(CHAPTERS[0][0], [REFRAIN, REFRAIN_2])] + CHAPTERS[1:]
        manifest = self.make_book(chapters)
        lines = book_lines(chapters)
        lines[1:3] = [REFRAIN_EDITED, REFRAIN_2_EDITED]
        result = self.check_txt(lines, manifest)
        self.assertEqual(self.kinds(result, "DIFFERENCE"), ["Changed passage", "Changed passage"])
        first, second = [f for f in result.findings if f.kind == "Changed passage"]
        self.assertIn("paragraph 1 ", first.source + " ")
        self.assertIn("paragraph 2 ", first.manuscript + " ")   # manuscript para 1 is the heading
        self.assertIn("paragraph 2 ", second.source + " ")
        self.assertIn("paragraph 3 ", second.manuscript + " ")
        self.assertEqual(second.details, ['Added "once"'])

    def test_repeated_refrain_family(self):
        rnd = random.Random(11)
        words = [f"w{i}" for i in range(2000)]
        base = REFRAIN.split()
        wrong = unpaired = 0
        for _ in range(40):
            exp = []
            for _ in range(12):
                w = list(base)
                for _ in range(rnd.randint(1, 3)):
                    w[rnd.randrange(len(w))] = rnd.choice(words)
                exp.append(" ".join(w))
            act = []
            for t in exp:
                w = t.split()
                w[rnd.randrange(len(w))] = rnd.choice(words)
                act.append(" ".join(w))
            events = _align_block(paragraphs(exp, "e"), paragraphs(act, "a"))
            pairs = {e[1].location[1:]: e[2].location[1:] for e in events if e[0] == "changed"}
            wrong += sum(1 for i, k in pairs.items() if i != k)
            unpaired += 12 - len(pairs)
        self.assertEqual((wrong, unpaired), (0, 0))


class InsertionsAndDeletions(unittest.TestCase):
    def test_v11_benchmark_inputs(self):
        # The v1.1 benchmark edited all 40 paragraphs, then deleted the edited copy
        # of paragraph 5 and inserted one new paragraph: 39 changed, 1 missing,
        # 1 added is the correct result, each pair matching by identity.
        rnd = random.Random(2)
        vocab = [f"w{i}" for i in range(3000)]
        exp = [" ".join(rnd.choice(vocab) for _ in range(150)) + "." for _ in range(40)]
        edited = [t.replace(t.split()[3], "changed", 1) for t in exp]
        act = list(edited)
        del act[5]
        inserted = " ".join(rnd.choice(vocab) for _ in range(150)) + "."
        act.insert(20, inserted)
        events = _align_block(paragraphs(exp, "e"), paragraphs(act, "a"))
        changed = [e for e in events if e[0] == "changed"]
        self.assertEqual(len(changed), 39)
        self.assertTrue(all(edited[int(e[1].location[1:])] == e[2].text for e in changed))
        self.assertEqual([e[1].location for e in events if e[0] == "missing"], ["e5"])
        self.assertEqual([e[1].text for e in events if e[0] == "added"], [inserted])
        # With edits only, every paragraph pairs with its own edit.
        events = _align_block(paragraphs(exp, "e"), paragraphs(edited, "a"))
        self.assertEqual([(e[0], e[1].location[1:], e[2].location[1:]) for e in events],
                         [("changed", str(i), str(i)) for i in range(40)])

    def test_clustered_insertion_wider_than_band(self):
        # Regression: the greedy v1.1 look-ahead (12 paragraphs) lost every pair
        # after a cluster of more than 12 inserted paragraphs.
        rnd = random.Random(3)
        vocab = [f"w{i}" for i in range(3000)]
        exp = [" ".join(rnd.choice(vocab) for _ in range(60)) for _ in range(20)]
        act = [t + " edited" for t in exp]
        new = [" ".join(rnd.choice(vocab) for _ in range(60)) for _ in range(30)]
        act[5:5] = new
        events = _align_block(paragraphs(exp, "e"), paragraphs(act, "a"))
        self.assertEqual(sum(1 for e in events if e[0] == "changed"), 20)
        self.assertEqual([e[1].text for e in events if e[0] == "added"], new)

    def test_very_unequal_sizes_stay_fast_and_ordered(self):
        rnd = random.Random(4)
        vocab = [f"w{i}" for i in range(3000)]
        exp = [" ".join(rnd.choice(vocab) for _ in range(40)) for _ in range(30)]
        act = [" ".join(rnd.choice(vocab) for _ in range(40)) for _ in range(3000)]
        act[1500] = exp[10] + " edited"
        events = _align_block(paragraphs(exp, "e"), paragraphs(act, "a"))
        kinds = [e[0] for e in events]
        self.assertEqual(kinds.count("missing") + kinds.count("changed"), 30)
        self.assertEqual(kinds.count("added") + kinds.count("changed"), 3000)

    def test_narrow_band_for_extreme_size_differences_is_connected(self):
        # Blocks too large for the full band use a band along the scaled diagonal;
        # it must stay connected so every paragraph is still accounted for.
        from publishing_checker.compare import PAIR_MAX_CELLS, _band
        rnd = random.Random(9)
        vocab = [f"w{i}" for i in range(5000)]
        for n, m in ((400, 3000), (3000, 400)):
            band = _band(n, m)
            self.assertLessEqual(sum(hi - lo + 1 for lo, hi in band), PAIR_MAX_CELLS + n * m // max(n, 1))
            self.assertTrue(all(band[i][1] >= band[i + 1][0] for i in range(n)))
            exp = [" ".join(rnd.choice(vocab) for _ in range(40)) for _ in range(n)]
            act = [" ".join(rnd.choice(vocab) for _ in range(40)) for _ in range(m)]
            planted = {i: i * m // n for i in range(0, n, n // 10)}
            for i, k in planted.items():
                act[k] = exp[i] + " edited"
            events = _align_block(paragraphs(exp, "e"), paragraphs(act, "a"))
            pairs = {e[1].location[1:]: e[2].location[1:] for e in events if e[0] == "changed"}
            self.assertEqual({int(i): int(k) for i, k in pairs.items()}, planted)
            kinds = [e[0] for e in events]
            self.assertEqual(kinds.count("missing") + kinds.count("changed"), n)
            self.assertEqual(kinds.count("added") + kinds.count("changed"), m)


if __name__ == "__main__":
    unittest.main()
