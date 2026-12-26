"""Compare approved units (front matter + chapters) with manuscript paragraphs.

Pass/fail is decided only by exact equality of normalized paragraphs.
Similarity scores are used solely to choose which paragraphs to show side by
side in the report, never to accept a difference.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from .work_budget import (bounded, charge, matcher, DetailLimit,
                          MAX_FEATURE_CHARS, MAX_TOKENS)

from .findings import DIFFERENCE, ERROR, NOTE, Finding, Paragraph
from . import notes, typography

EXCERPT = 160
PAIR_THRESHOLD = 0.5      # similarity needed to show two paragraphs side by side as a change
PAIR_EXACT_CELLS = 250_000  # blocks up to this many cells are aligned exactly (about 500 x 500)
PAIR_WINDOW = 12            # band half-width (paragraphs) for larger blocks
PAIR_MAX_CELLS = 300_000    # work limit for the offset band before switching to a narrower band
MAX_CHANGES_LISTED = 6


@dataclass
class Unit:
    number: int              # 0 = front matter, otherwise manifest position
    label: str
    heading: str | None      # None for front matter
    source_name: str
    protected: bool
    body: list[Paragraph]


def excerpt(text: str, limit: int = EXCERPT) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _show(fragment: str) -> str:
    """Quote a changed fragment so that empty/space/invisible changes are visible.

    Short fragments containing punctuation, spaces or non-ASCII characters
    also get their Unicode code points, so look-alikes (dash vs hyphen,
    curly vs straight quote, Cyrillic vs Latin letter) can be told apart.
    """
    fragment = notes.display(fragment)
    if fragment == "":
        return "(nothing)"
    if fragment == " ":
        return "(a space)"
    shown = "".join(ch if ch.isprintable() else f"\\u{ord(ch):04X}" for ch in fragment)
    shown = excerpt(shown, 80)
    quote = "'" if '"' in shown else '"'
    if len(fragment) <= 3 and any(not ch.isalnum() or ord(ch) > 127 for ch in fragment):
        codes = " ".join(f"U+{ord(ch):04X}" for ch in fragment)
        return f"{quote}{shown}{quote} [{codes}]"
    return f"{quote}{shown}{quote}"


_TOKEN = re.compile(r"\w+|\s+|[^\w\s]")


def _changed(e: str, a: str) -> str:
    text = f"Changed {_show(e)} to {_show(a)}"
    p = 0
    while p < min(len(e), len(a)) and e[p] == a[p]:
        p += 1
    s = 0
    while s < min(len(e), len(a)) - p and e[-1 - s] == a[-1 - s]:
        s += 1
    e_mid, a_mid = e[p: len(e) - s], a[p: len(a) - s]
    # Point at easily-missed characters inside a longer fragment: spaces,
    # punctuation, and non-ASCII look-alikes (e.g. Cyrillic "а" vs Latin "a").
    if (p or s) and (e_mid or a_mid) and len(e_mid) <= 3 and len(a_mid) <= 3:
        odd = any(not ch.isalnum() or ord(ch) > 127 for ch in e_mid + a_mid)
        short = len(e) <= 3 and len(a) <= 3   # _show already lists code points
        if odd and not (short and e_mid.strip() and a_mid.strip()):
            text += f" ({_show(e_mid)} became {_show(a_mid)})"
    return text


@bounded
def describe_changes(expected: str, actual: str) -> list[str]:
    """List the changes between two paragraphs, e.g. 'Changed "said" to "whispered"'.

    Words, single punctuation marks and spaces are compared as separate
    tokens, so a punctuation-only change is named precisely.
    """
    if max(len(expected), len(actual)) > MAX_FEATURE_CHARS:
        raise DetailLimit("Paragraph is too large for detailed token comparison.")
    charge(len(expected) + len(actual))
    et, at = list(_TOKEN.finditer(expected)), list(_TOKEN.finditer(actual))
    if max(len(et), len(at)) > MAX_TOKENS:
        raise DetailLimit("Paragraph token limit reached.")
    ek, ak = [m.group() for m in et], [m.group() for m in at]
    # Match the unchanged start and end first (linear); only the middle needs
    # the slower sequence comparison. A typical copy-edit touches a few words.
    p = 0
    while p < min(len(ek), len(ak)) and ek[p] == ak[p]:
        p += 1
    s = 0
    while s < min(len(ek), len(ak)) - p and ek[-1 - s] == ak[-1 - s]:
        s += 1
    changes = []
    for tag, i1, i2, j1, j2 in matcher(ek[p:len(ek) - s], ak[p:len(ak) - s]).get_opcodes():
        if tag == "equal":
            continue
        i1, i2, j1, j2 = i1 + p, i2 + p, j1 + p, j2 + p
        e = expected[et[i1].start(): et[i2 - 1].end()] if i2 > i1 else ""
        a = actual[at[j1].start(): at[j2 - 1].end()] if j2 > j1 else ""
        if not (e.strip() and a.strip()) and any(ch.isalnum() for ch in e + a):
            e, a = e.strip(), a.strip()  # "Added ' 9'" -> "Added '9'"
        if not a:
            line = f"Removed {_show(e)}"
        elif not e:
            line = f"Added {_show(a)}"
        else:
            line = _changed(e, a)
        if not any(ch.isalnum() for ch in e + a):  # punctuation/space only: say where
            before = next((m.group() for m in reversed(et[:i1]) if m.group().strip()), None)
            line += f' after "{before}"' if before else " at the start of the paragraph"
        changes.append(line)
    if len(changes) > MAX_CHANGES_LISTED:
        extra = len(changes) - MAX_CHANGES_LISTED
        changes = changes[:MAX_CHANGES_LISTED] + [f"...and {extra} more change(s) in this paragraph"]
    return changes


def pinpoint(expected: str, actual: str, changes: list[str] | None = None) -> tuple[str, str, str]:
    """Return (expected excerpt, actual excerpt, change summary) around the change.

    The excerpts mark the changed region with [[ ]]; a long changed region is
    shortened in the middle so the report stays readable.
    """
    p = 0
    limit = min(len(expected), len(actual))
    while p < limit and expected[p] == actual[p]:
        p += 1
    s = 0
    while s < limit - p and expected[-1 - s] == actual[-1 - s]:
        s += 1
    # Widen to whole words when the change starts or ends inside a word, so
    # "said" -> "whispered" is shown instead of "sai" -> "whispere".
    def mids():
        return expected[p: len(expected) - s], actual[p: len(actual) - s]
    e_mid, a_mid = mids()
    if p and expected[p - 1].isalnum() and any(m[:1].isalnum() for m in (e_mid, a_mid)):
        while p and expected[p - 1].isalnum():
            p -= 1
    e_mid, a_mid = mids()
    if s and expected[len(expected) - s].isalnum() and any(m[-1:].isalnum() for m in (e_mid, a_mid)):
        while s and expected[len(expected) - s].isalnum():
            s -= 1
    ctx = 40

    def window(text: str, mid_end: int) -> str:
        start = max(0, p - ctx)
        end = min(len(text), mid_end + ctx)
        mid = text[p:mid_end]
        if len(mid) > 100:
            mid = mid[:45] + " \u2026 " + mid[-45:]
        return (("\u2026" if start else "") + text[start:p] + "[[" + mid + "]]"
                + text[mid_end:end] + ("\u2026" if end < len(text) else ""))

    return (window(expected, len(expected) - s), window(actual, len(actual) - s),
            "; ".join(describe_changes(expected, actual) if changes is None else changes))


def _features(text: str) -> frozenset:
    """Words, punctuation marks and adjacent pairs of them (case-folded)."""
    if len(text) > MAX_FEATURE_CHARS:
        raise DetailLimit("Paragraph is too large for similarity analysis.")
    charge(len(text))
    tokens = [m.group().casefold() for m in _TOKEN.finditer(text) if not m.group().isspace()]
    if len(tokens) > MAX_TOKENS:
        raise DetailLimit("Paragraph token limit reached.")
    return frozenset(tokens) | frozenset(zip(tokens, tokens[1:]))


def _similarity(a: str, b: str) -> float:
    """Similarity 0..1 (Dice overlap of word/word-pair sets).

    Used only to choose which paragraphs to show side by side; it never
    decides whether text matches.
    """
    fa, fb = _features(a), _features(b)
    if not fa or not fb:
        return 0.0
    return 2 * len(fa & fb) / (len(fa) + len(fb))


def alignment_is_exact(n: int, m: int) -> bool:
    """True when a block of n approved and m manuscript paragraphs is aligned
    over the full table (exact optimum of the objective in _align_block)."""
    return (n + 1) * (m + 1) <= PAIR_EXACT_CELLS


def _band(n: int, m: int) -> list[tuple[int, int]]:
    """For each row i (approved paragraphs used), the range of k (manuscript
    paragraphs used) the alignment may visit. The band always contains the
    start (0, 0) and the end (n, m) and is connected, so a path exists.

    Small blocks use the full table. Larger blocks use a band around the
    diagonal offset by the size difference (half-width PAIR_WINDOW); if that
    still exceeds PAIR_MAX_CELLS, a band along the scaled diagonal."""
    if alignment_is_exact(n, m):
        return [(0, m)] * (n + 1)
    d = m - n
    rows = [(max(0, i + min(0, d) - PAIR_WINDOW), min(m, i + max(0, d) + PAIR_WINDOW)) for i in range(n + 1)]
    if sum(hi - lo + 1 for lo, hi in rows) > PAIR_MAX_CELLS:
        # Very unequal sizes: follow the scaled diagonal instead, then widen
        # rows where needed so consecutive rows stay connected.
        rows = [(max(0, i * m // n - PAIR_WINDOW), min(m, -(-i * m // n) + PAIR_WINDOW)) for i in range(n + 1)]
        rows = [(lo, max(hi, rows[i + 1][0]) if i < n else hi) for i, (lo, hi) in enumerate(rows)]
    return rows


@bounded
def _align_block(exp: list[Paragraph], act: list[Paragraph]):
    """Pair up the paragraphs of a replaced block for display.

    Objective: among order-preserving pairings in which every pair is at
    least PAIR_THRESHOLD similar, choose one with the maximum total
    similarity (ties: pair before missing before added). Every paragraph
    appears exactly once, as "changed", "missing" or "added".

    Exactness: blocks with (n+1)*(m+1) <= PAIR_EXACT_CELLS are solved over
    the full table, so the result is an exact optimum of that objective.
    Larger blocks are searched only inside a band (see _band): the result
    is optimal among pairings inside the band, but pairs further from the
    diagonal than the band allows can be missed (shown as missing + added).

    Cost: one similarity per visited cell, i.e. O(n*m) for exact blocks
    (bounded by PAIR_EXACT_CELLS) and O(sum of band widths) otherwise
    (bounded by PAIR_MAX_CELLS, or about n*(2*PAIR_WINDOW+1) + m for the
    narrow band); each similarity costs time proportional to paragraph length.

    Pairing only affects how differences are described; it never decides
    whether text matches.
    """
    n, m = len(exp), len(act)
    if n == m == 1:
        return [("changed", exp[0], act[0])]
    if not n or not m:
        return [("missing", e) for e in exp] + [("added", a) for a in act]
    fe = [_features(p.text) for p in exp]
    fa = [_features(p.text) for p in act]
    band = _band(n, m)
    neg = float("-inf")
    score: list[dict[int, float]] = [{} for _ in range(n + 1)]
    move: list[dict[int, str]] = [{} for _ in range(n + 1)]
    for i in range(n + 1):
        lo, hi = band[i]
        prev = score[i - 1] if i else None
        row, how = score[i], move[i]
        charge(hi - lo + 1)
        for k in range(lo, hi + 1):
            if i == 0 and k == 0:
                row[k], how[k] = 0.0, ""
                continue
            best, step = neg, ""
            if i and k:
                diag = prev.get(k - 1, neg)
                if diag > neg and fe[i - 1] and fa[k - 1]:
                    charge(len(fe[i - 1]) + len(fa[k - 1]))
                    w = 2 * len(fe[i - 1] & fa[k - 1]) / (len(fe[i - 1]) + len(fa[k - 1]))
                    if w >= PAIR_THRESHOLD:
                        best, step = diag + w, "pair"
            if i and prev.get(k, neg) > best:
                best, step = prev[k], "missing"
            if k and row.get(k - 1, neg) > best:
                best, step = row[k - 1], "added"
            if step:
                row[k], how[k] = best, step
    if m not in move[n]:  # cannot happen with a connected band; never fail the report over display
        return [("missing", e) for e in exp] + [("added", a) for a in act]
    events = []
    i, k = n, m
    while i or k:
        step = move[i][k]
        if step == "pair":
            events.append(("changed", exp[i - 1], act[k - 1]))
            i, k = i - 1, k - 1
        elif step == "missing":
            events.append(("missing", exp[i - 1]))
            i -= 1
        else:
            events.append(("added", act[k - 1]))
            k -= 1
    events.reverse()
    return events


class Comparer:
    def __init__(self, units: list[Unit], actual: list[Paragraph], manuscript_name: str,
                 search_from: int = 0):
        self.units = units
        self.search_from = search_from  # headings before this index belong to the front matter
        self.front = units[0]
        self.chapters = units[1:]
        self.actual = actual
        self.name = manuscript_name
        self.findings: list[Finding] = []
        self.near_miss: dict[int, Paragraph] = {}   # chapter number -> similar-looking paragraph
        self.exp_counts = Counter(p.text for p in self._expected_sequence())
        self.act_counts = Counter(p.text for p in actual)
        self.approved_at: dict[str, str] = {}
        for u in units:
            for p in u.body:
                self.approved_at.setdefault(p.text, f"{u.source_name}, {p.location} ({u.label})")

    def _expected_sequence(self) -> list[Paragraph]:
        seq = list(self.front.body)
        for u in self.chapters:
            seq.append(Paragraph(u.heading, "heading"))
            seq.extend(u.body)
        return seq

    def add(self, severity: str, kind: str, message: str, unit: Unit | None = None, **kw) -> None:
        self.findings.append(Finding(severity, kind, message,
                                     chapter=unit.label if unit else "",
                                     protected=bool(unit and unit.protected),
                                     chapter_numbers=[unit.number] if unit else [], **kw))

    # ------------------------------------------------------------------ run
    @bounded
    def run(self) -> list[Finding]:
        try:
            return self._run()
        except DetailLimit as exc:
            # Discard partial diagnostics. The independent, linear exact check
            # still decides whether any text differs; never accept approximate matches.
            return whole_text_check(self.units, self.actual, self.name) + [
                Finding(NOTE, "Comparison detail limit", str(exc) +
                        " Exact whole-text comparison was used; detailed chapter diagnostics were omitted.")]

    def _run(self) -> list[Finding]:
        by_heading = {u.heading: u for u in self.chapters}
        boundaries = [i for i in range(self.search_from, len(self.actual)) if self.actual[i].text in by_heading]
        preamble_end = boundaries[0] if boundaries else len(self.actual)
        sections: dict[int, list[tuple[int, int, int]]] = {u.number: [] for u in self.chapters}
        for n, start in enumerate(boundaries):
            end = boundaries[n + 1] if n + 1 < len(boundaries) else len(self.actual)
            sections[by_heading[self.actual[start].text].number].append((start, start + 1, end))

        self._near_miss_headings(by_heading)
        self._diff(self.front, self.actual[:preamble_end],
                   anchor_end="the first chapter heading" if boundaries else "the end of the manuscript")

        primaries: list[tuple[int, Unit]] = []
        for u in self.chapters:
            occ = sections[u.number]
            if not occ:
                self._missing_chapter(u)
                continue
            exp_texts = [p.text for p in u.body]
            def rank(section):
                texts = [p.text for p in self.actual[section[1]:section[2]]]
                charge(sum(len(t) for t in texts) + sum(len(t) for t in exp_texts))
                return (1.0 if texts == exp_texts else matcher(exp_texts, texts).ratio(), -section[0])
            best = occ[0] if len(occ) == 1 else max(occ, key=rank)
            for extra in occ:
                if extra is not best:
                    self._extra_section(u, extra, len(occ))
            primaries.append((best[0], u))
            self._diff(u, self.actual[best[1]:best[2]], heading_para=self.actual[best[0]])
        self._check_order(sorted(primaries, key=lambda x: x[0]))
        return self.findings

    # -------------------------------------------------------------- helpers
    def _near_miss_headings(self, by_heading: dict[str, Unit]) -> None:
        def key(t: str) -> str:
            return "".join(ch for ch in t.casefold() if ch.isalnum())
        keys = {key(h): u for h, u in by_heading.items()}
        plain = {notes.plain(h): u for h, u in by_heading.items()}
        for p in self.actual:
            if p.text in self.exp_counts:  # both notes below require this; skips the costly keys on a clean book
                continue
            u = plain.get(notes.plain(p.text)) if notes.plain(p.text) != p.text else None
            if u is not None and p.text != u.heading:
                self.near_miss.setdefault(u.number, p)
                self.add(NOTE, "Heading with a note",
                         f"Manuscript {p.location} is the heading of {u.label}, but its footnote or endnote "
                         "references differ from the approved heading, so it was not accepted as that "
                         "chapter's heading.",
                         u, manuscript=f"{self.name}, {p.location}", expected=u.heading, actual=p.text,
                         details=["A note on a chapter heading is compared only when each chapter file "
                                  "starts with its heading (\"Each chapter file starts with its heading\" "
                                  "in the manifest editor) and the approved file has the same note. Turn "
                                  "that on, or remove the note from the heading."])
                continue
            u = keys.get(key(p.text))
            if u is not None and p.text != u.heading:
                self.near_miss.setdefault(u.number, p)
                self.add(NOTE, "Possible altered heading",
                         f"Manuscript {p.location} looks like the heading of {u.label} but is not "
                         "identical, so it was not accepted as that chapter's heading.",
                         u, manuscript=f"{self.name}, {p.location}", expected=u.heading, actual=p.text,
                         details=describe_changes(u.heading, p.text) + [
                             "If the manuscript heading is the correct one, copy it exactly into the "
                             "manifest (watch curly vs straight quotes and dashes); otherwise correct "
                             "the heading in the manuscript."])

    def _missing_chapter(self, u: Unit) -> None:
        present = sum(1 for p in u.body if self.act_counts[p.text] > 0)
        total = len(u.body)
        if present == 0:
            detail = f"None of its {total} approved paragraph(s) appear anywhere in the manuscript."
        elif present == total:
            detail = (f"All {total} of its approved paragraphs appear elsewhere in the manuscript; "
                      "the heading may be missing or altered (see other findings).")
        else:
            detail = f"{present} of its {total} approved paragraph(s) appear elsewhere in the manuscript."
        similar = self.near_miss.get(u.number)
        if similar is not None:
            detail += (f" A similar heading was found at manuscript {similar.location}"
                       " (see the note about it).")
        self.add(DIFFERENCE, "Missing chapter",
                 f"The exact heading of {u.label} was not found in the manuscript. {detail}",
                 u, source=u.source_name, expected=u.heading)

    def _extra_section(self, u: Unit, sec: tuple[int, int, int], count: int) -> None:
        head, start, end = sec
        body = self.actual[start:end]
        loc = f"{self.name}, {self.actual[head].location}"
        if [p.text for p in body] == [p.text for p in u.body]:
            self.add(DIFFERENCE, "Duplicated chapter",
                     f"{u.label} appears {count} times. An exact extra copy (heading plus "
                     f"{len(body)} paragraph(s)) starts at manuscript {self.actual[head].location}.",
                     u, source=u.source_name, manuscript=loc, actual=u.heading)
            return
        own = {p.text for p in u.body}
        mine = sum(1 for p in body if p.text in own)
        other = sum(1 for p in body if p.text not in own and p.text in self.exp_counts)
        new = len(body) - mine - other
        self.add(DIFFERENCE, "Repeated chapter heading",
                 f"The heading of {u.label} appears {count} times. The extra occurrence at manuscript "
                 f"{self.actual[head].location} is followed by {len(body)} paragraph(s): {mine} from this "
                 f"chapter's approved text, {other} from other approved text, {new} not in any approved source.",
                 u, source=u.source_name, manuscript=loc,
                 actual=excerpt(body[0].text) if body else u.heading)

    def _check_order(self, found: list[tuple[int, Unit]]) -> None:
        nums = [u.number for _, u in found]
        # Longest increasing subsequence: chapters outside it are out of place.
        tails: list[int] = []
        prev = [-1] * len(nums)
        idx_at: list[int] = []
        for i, n in enumerate(nums):
            lo, hi = 0, len(tails)
            while lo < hi:
                mid = (lo + hi) // 2
                if tails[mid] < n:
                    lo = mid + 1
                else:
                    hi = mid
            if lo == len(tails):
                tails.append(n)
                idx_at.append(i)
            else:
                tails[lo] = n
                idx_at[lo] = i
            prev[i] = idx_at[lo - 1] if lo else -1
        keep: set[int] = set()
        k = idx_at[-1] if idx_at else -1
        while k != -1:
            keep.add(k)
            k = prev[k]
        moved = [found[i][1] for i in range(len(found)) if i not in keep]
        if not moved:
            return
        details = ["Expected order: " + " | ".join(u.heading for _, u in sorted(found, key=lambda x: x[1].number)),
                   "Found order:    " + " | ".join(u.heading for _, u in found)]
        for u in moved:
            pos = next(i for i, (_, x) in enumerate(found) if x is u)
            details.append(f"Out of place: {u.label} (found at manuscript {self.actual[found[pos][0]].location})")
        self.findings.append(Finding(DIFFERENCE, "Wrong chapter order",
                                     f"{len(moved)} chapter(s) are not in the manifest order.",
                                     protected=any(u.protected for u in moved), details=details,
                                     chapter_numbers=[u.number for u in moved]))

    def _classify_added(self, text: str) -> tuple[str, str]:
        approved = self.exp_counts[text]
        if approved == 0:
            return "Added passage", "Not found in any approved source."
        where = self.approved_at.get(text, "a chapter heading")
        if self.act_counts[text] > approved:
            return ("Duplicated passage",
                    f"Appears {self.act_counts[text]} times in the manuscript but {approved} time(s) in the "
                    f"approved sources. Approved copy: {where}.")
        return "Misplaced passage", f"This is approved text from {where}, found in the wrong place."

    def _classify_missing(self, text: str) -> tuple[str, str]:
        if self.act_counts[text] >= self.exp_counts[text]:
            return "Missing passage", "This text does appear elsewhere in the manuscript (moved?)."
        if self.act_counts[text]:
            return "Missing passage", "Some, but not all, approved copies of this text are present."
        return "Missing passage", "Not found anywhere in the manuscript."

    def _diff(self, u: Unit, act: list[Paragraph], heading_para: Paragraph | None = None,
              anchor_end: str = "") -> None:
        exp = u.body
        if [p.text for p in exp] == [p.text for p in act]:
            return
        # Trim equal ends before bounded diagnostic matching.
        p, tail = 0, 0
        while p < min(len(exp), len(act)) and exp[p].text == act[p].text:
            p += 1
        while tail < min(len(exp), len(act)) - p and exp[-1-tail].text == act[-1-tail].text:
            tail += 1
        whole = act   # places are named from the whole chapter, not from the trimmed middle
        exp, act = exp[p:len(exp)-tail], act[p:len(act)-tail]
        sm = matcher([p.text for p in exp], [p.text for p in act])
        events: list[tuple] = []
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag == "equal":
                continue

            def anchor(k):
                return (f"expected just before {whole[k].location}" if k < len(whole)
                        else (f"expected just before {anchor_end}" if anchor_end
                              else "expected at the end of the chapter"))
            if tag == "delete":
                events.extend(("missing", e, anchor(p + j1)) for e in exp[i1:i2])
            elif tag == "insert":
                events.extend(("added", a) for a in act[j1:j2])
            else:
                e_block, a_block = exp[i1:i2], act[j1:j2]
                if " ".join(p.text for p in e_block) == " ".join(p.text for p in a_block):
                    events.append(("breaks", e_block, a_block))
                    continue
                k = p + j1
                for ev in _align_block(e_block, a_block):
                    if ev[0] == "missing":
                        ev += (anchor(k),)
                    else:
                        k += 1
                    events.append(ev)
        self._emit(u, events)

    def _emit(self, u: Unit, events: list[tuple]) -> None:
        i = 0
        while i < len(events):
            ev = events[i]
            if ev[0] == "changed":
                _, e, a = ev
                changes = describe_changes(e.text, a.text)
                ex, ac, _ = pinpoint(e.text, a.text, changes)
                style = typography.style_only(e.text, a.text)
                message = "Approved paragraph differs in the manuscript."
                if style:
                    message += " " + typography.STYLE_ONLY
                    if typography.straight_for_curly(e.text, a.text):
                        message += " " + typography.QUOTE_MISMATCH
                self.add(DIFFERENCE, "Changed passage", message, u,
                         source=f"{u.source_name}, {e.location}", manuscript=f"{self.name}, {a.location}",
                         expected=ex, actual=ac, details=changes, style_only=style)
                i += 1
                continue
            if ev[0] == "breaks":
                _, e_block, a_block = ev
                self.add(DIFFERENCE, "Paragraph break difference",
                         f"Same words, but {len(e_block)} approved paragraph(s) became {len(a_block)} "
                         "paragraph(s) in the manuscript.", u,
                         source=f"{u.source_name}, {_span(e_block)}", manuscript=f"{self.name}, {_span(a_block)}",
                         expected=excerpt(e_block[0].text), actual=excerpt(a_block[0].text))
                i += 1
                continue
            # Group consecutive missing/added paragraphs of the same kind.
            classify = self._classify_missing if ev[0] == "missing" else self._classify_added
            kind, why = classify(ev[1].text)
            group = [ev]
            j = i + 1
            while j < len(events) and events[j][0] == ev[0] and events[j][2:] == ev[2:] and classify(events[j][1].text)[0] == kind:
                group.append(events[j])
                j += 1
            paras = [g[1] for g in group]
            more = f" (+{len(paras) - 1} more paragraph(s))" if len(paras) > 1 else ""
            details = [why] if len(paras) == 1 else [f"First paragraph: {why}"]
            if u.number == 0 and ev[0] == "added" and not u.body:
                message = (f"{len(paras)} paragraph(s) appear before the first chapter heading, "
                           "and the manifest lists no front matter.")
            elif ev[0] == "missing":
                message = f"{len(paras)} approved paragraph(s) are missing from the manuscript."
            else:
                message = f"{len(paras)} paragraph(s) in the manuscript are not part of the approved text at this point."
            if ev[0] == "missing":
                self.add(DIFFERENCE, kind, message, u, source=f"{u.source_name}, {_span(paras)}",
                         manuscript=f"{self.name}, {group[0][2]}", expected=excerpt(paras[0].text) + more,
                         details=details)
            else:
                self.add(DIFFERENCE, kind, message, u, manuscript=f"{self.name}, {_span(paras)}",
                         actual=excerpt(paras[0].text) + more, details=details)
            i = j


def _span(paras: list[Paragraph]) -> str:
    return paras[0].location if len(paras) == 1 else f"{paras[0].location} to {paras[-1].location}"


def whole_text_check(units: list[Unit], actual: list[Paragraph], name: str) -> list[Finding]:
    """Exact comparison of the full ordered text without chapter analysis."""
    expected = list(units[0].body)
    for u in units[1:]:
        expected.append(Paragraph(u.heading, f"heading of {u.label}"))
        expected.extend(u.body)
    if [p.text for p in expected] == [p.text for p in actual]:
        return [Finding(NOTE, "Whole-text comparison",
                        "The complete manuscript text is identical to the approved text in order, "
                        "with detailed chapter analysis unavailable.")]
    k = 0
    while k < min(len(expected), len(actual)) and expected[k].text == actual[k].text:
        k += 1
    exp_p = expected[k] if k < len(expected) else None
    act_p = actual[k] if k < len(actual) else None
    return [Finding(DIFFERENCE, "Whole-text difference",
                    "The manuscript text differs from the approved text. Detailed chapter analysis "
                    "is unavailable; the first difference is shown.",
                    manuscript=f"{name}, {act_p.location}" if act_p else f"{name}, end of file",
                    expected=excerpt(exp_p.text) if exp_p else "(end of approved text)",
                    actual=excerpt(act_p.text) if act_p else "(end of manuscript)")]


def consistency_guard(units: list[Unit], actual: list[Paragraph], findings: list[Finding]) -> Finding | None:
    """Independent safety net: PASS requires the full text to be identical."""
    expected = [p.text for p in units[0].body]
    for u in units[1:]:
        expected.append(u.heading)
        expected.extend(p.text for p in u.body)
    identical = expected == [p.text for p in actual]
    has_diff = any(f.severity == DIFFERENCE for f in findings)
    if identical == has_diff:
        return Finding(ERROR, "Internal consistency check",
                       "The detailed comparison and the whole-text comparison disagree. "
                       "Please treat this result as unreliable and report the problem.")
    return None
