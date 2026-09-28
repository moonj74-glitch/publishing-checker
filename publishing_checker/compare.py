"""Compare approved units (front matter + chapters) with manuscript paragraphs.

Pass/fail is decided only by exact equality of normalized paragraphs.
Similarity scores are used solely to choose which paragraphs to show side by
side in the report, never to accept a difference.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from difflib import SequenceMatcher

from .findings import DIFFERENCE, ERROR, NOTE, Finding, Paragraph

EXCERPT = 160
PAIR_THRESHOLD = 0.5
PAIR_BLOCK_LIMIT = 40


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
    """Quote a changed fragment so that empty/space/invisible changes are visible."""
    if fragment == "":
        return "(nothing)"
    if fragment == " ":
        return "(a space)"
    shown = "".join(ch if ch.isprintable() else f"\\u{ord(ch):04X}" for ch in fragment)
    shown = excerpt(shown, 80)
    if len(fragment) <= 3:
        codes = " ".join(f"U+{ord(ch):04X}" for ch in fragment)
        return f'"{shown}" [{codes}]'
    return f'"{shown}"'


def pinpoint(expected: str, actual: str) -> tuple[str, str, str]:
    """Return (expected excerpt, actual excerpt, change summary) around the change."""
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
    e_mid, a_mid = mids()
    ctx = 40

    def window(text: str, mid_end: int) -> str:
        start = max(0, p - ctx)
        end = min(len(text), mid_end + ctx)
        return (("…" if start else "") + text[start:p] + "[[" + text[p:mid_end] + "]]"
                + text[mid_end:end] + ("…" if end < len(text) else ""))

    return (window(expected, len(expected) - s), window(actual, len(actual) - s),
            f"Changed {_show(e_mid)} to {_show(a_mid)}")


def _align_block(exp: list[Paragraph], act: list[Paragraph]):
    """Pair up paragraphs of a replaced block for display (monotonic, greedy)."""
    if len(exp) == len(act) == 1:
        return [("changed", exp[0], act[0])]
    if len(exp) > PAIR_BLOCK_LIMIT or len(act) > PAIR_BLOCK_LIMIT:
        return [("missing", e) for e in exp] + [("added", a) for a in act]
    events = []
    j = 0
    for e in exp:
        best, best_ratio = None, PAIR_THRESHOLD
        for k in range(j, len(act)):
            ratio = SequenceMatcher(None, e.text, act[k].text, autojunk=False).ratio()
            if ratio > best_ratio:
                best, best_ratio = k, ratio
        if best is None:
            events.append(("missing", e))
            continue
        events.extend(("added", a) for a in act[j:best])
        events.append(("changed", e, act[best]))
        j = best + 1
    events.extend(("added", a) for a in act[j:])
    return events


class Comparer:
    def __init__(self, units: list[Unit], actual: list[Paragraph], manuscript_name: str):
        self.units = units
        self.front = units[0]
        self.chapters = units[1:]
        self.actual = actual
        self.name = manuscript_name
        self.findings: list[Finding] = []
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
                                     protected=bool(unit and unit.protected), **kw))

    # ------------------------------------------------------------------ run
    def run(self) -> list[Finding]:
        by_heading = {u.heading: u for u in self.chapters}
        boundaries = [i for i, p in enumerate(self.actual) if p.text in by_heading]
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
            best = max(occ, key=lambda s: (SequenceMatcher(
                None, exp_texts, [p.text for p in self.actual[s[1]:s[2]]], autojunk=False).ratio(), -s[0]))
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
        for p in self.actual:
            u = keys.get(key(p.text))
            if u is not None and p.text != u.heading and p.text not in self.exp_counts:
                self.add(NOTE, "Possible altered heading",
                         f"Manuscript {p.location} looks like the heading of {u.label} but is not "
                         "identical, so it was not accepted as that chapter's heading.",
                         u, manuscript=f"{self.name}, {p.location}", expected=u.heading, actual=p.text)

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
                                     protected=any(u.protected for u in moved), details=details))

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
        sm = SequenceMatcher(None, [p.text for p in exp], [p.text for p in act], autojunk=False)
        events: list[tuple] = []
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag == "equal":
                continue
            anchor = (f"expected just before {act[j1].location}" if j1 < len(act)
                      else (f"expected just before {anchor_end}" if anchor_end
                            else "expected at the end of the chapter"))
            if tag == "delete":
                events.extend(("missing", e, anchor) for e in exp[i1:i2])
            elif tag == "insert":
                events.extend(("added", a) for a in act[j1:j2])
            else:
                e_block, a_block = exp[i1:i2], act[j1:j2]
                if " ".join(p.text for p in e_block) == " ".join(p.text for p in a_block):
                    events.append(("breaks", e_block, a_block))
                    continue
                for ev in _align_block(e_block, a_block):
                    events.append(ev + (anchor,) if ev[0] == "missing" else ev)
        self._emit(u, events)

    def _emit(self, u: Unit, events: list[tuple]) -> None:
        i = 0
        while i < len(events):
            ev = events[i]
            if ev[0] == "changed":
                _, e, a = ev
                ex, ac, summary = pinpoint(e.text, a.text)
                self.add(DIFFERENCE, "Changed passage", "Approved paragraph differs in the manuscript.", u,
                         source=f"{u.source_name}, {e.location}", manuscript=f"{self.name}, {a.location}",
                         expected=ex, actual=ac, details=[summary])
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
            while j < len(events) and events[j][0] == ev[0] and classify(events[j][1].text)[0] == kind:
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
                        "but the chapter analysis could not be completed (see errors).")]
    k = 0
    while k < min(len(expected), len(actual)) and expected[k].text == actual[k].text:
        k += 1
    exp_p = expected[k] if k < len(expected) else None
    act_p = actual[k] if k < len(actual) else None
    return [Finding(DIFFERENCE, "Whole-text difference",
                    "The manuscript text differs from the approved text. Detailed chapter analysis "
                    "is unavailable (see errors); the first difference is shown.",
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
