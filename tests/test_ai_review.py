"""The optional AI review (publishing_checker/ai_review.py), with the API mocked.

No test sends anything over the network or needs an API key. The last class
uses the real Anthropic SDK with a fake HTTP transport when the SDK is
installed, so the request the SDK would send is checked; it is skipped
otherwise (the checker itself needs only the standard library)."""

from __future__ import annotations

import contextlib
import io
import json
import os
import pathlib
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from publishing_checker import ai_review as ai
from publishing_checker import creditcore as cc

BOOK = [
    "Chapter 1: The Harbor",
    "Mara Quill was born in 1931 in the town of Saltmarsh.",
    "Her brother Jonah kept the lighthouse for forty years.",
    "Chapter 2: The Letter",
    "In 1929, when Mara was twelve, the letter arrived.",
    "Jonah kept the light for thirty years, the town said.",
]


def write_book(folder: str, paragraphs=BOOK, name="book.txt") -> str:
    path = os.path.join(folder, name)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n\n".join(paragraphs) + "\n")
    return path


def usage(inp=100, out=200, written=0, read=0):
    return SimpleNamespace(input_tokens=inp, output_tokens=out,
                           cache_creation_input_tokens=written, cache_read_input_tokens=read)


def answer(findings, summary="ok", stop="end_turn", model=ai.DEFAULT_MODEL, u=None):
    text = json.dumps({"findings": findings, "summary": summary})
    return SimpleNamespace(model=model, stop_reason=stop, stop_details=None,
                           usage=u or usage(), content=[SimpleNamespace(type="text", text=text)])


class FakeClient:
    """Stands in for anthropic.Anthropic(): records requests, returns queued answers."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.requests = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **params):
        self.requests.append(params)
        item = self.answers.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


FINDING = {"paragraph": 5, "quote": "In 1929, when Mara was twelve", "severity": "high",
           "issue": "Mara was born in 1931 (paragraph 2), so she cannot be twelve in 1929.",
           "suggestion": "Check her birth year or the date of the letter."}


class OwnUsageLog(unittest.TestCase):
    """Every test gets its own empty usage log: the real one on this computer is never touched."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = pathlib.Path(self.tmp.name) / "credit-tools"
        patch = mock.patch.dict(os.environ, {"CLAUDE_CREDIT_TOOLS_HOME": str(self.home)})
        patch.start()
        self.addCleanup(patch.stop)

    def log_rows(self):
        path = self.home / "usage.jsonl"
        return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


class AIReviewTests(OwnUsageLog):
    def setUp(self):
        super().setUp()
        self.path = write_book(self.tmp.name)
        self.book = ai.read_book(self.path)

    def test_reads_book_with_checker_readers(self):
        self.assertEqual(len(self.book.paragraphs), 6)
        self.assertIn("[P5] In 1929", self.book.numbered_text())
        self.assertEqual(len(self.book.sha256), 64)

    def test_findings_parsed_sorted_and_quotes_verified(self):
        invented = dict(FINDING, paragraph=3, severity="low", quote="a sentence that is not in the book")
        client = FakeClient(answer([invented, FINDING]))
        review = ai.run_review(self.book, None, ["consistency"], client=client)
        out = review.outcomes[0]
        self.assertEqual(out.status, "done")
        self.assertEqual([f.severity for f in out.findings], ["high", "low"])
        self.assertTrue(out.findings[0].quote_found)
        self.assertFalse(out.findings[1].quote_found)
        text = ai.render(review)
        self.assertIn("NOT FOUND in the manuscript", text)
        self.assertIn("[C1] HIGH - paragraph 5", text)
        self.assertTrue(text.rstrip().endswith("advisory only"))
        self.assertEqual(review.exit_code, ai.EXIT_DONE)

    def test_request_shape_caches_manuscript_and_asks_for_json(self):
        client = FakeClient(answer([]), answer([]))
        ai.run_review(self.book, "Rule 1: no forced endings.", ["consistency", "voice"], client=client)
        first, second = client.requests
        self.assertEqual(first["model"], "claude-opus-5-5")
        self.assertEqual(first["fallbacks"], [{"model": "claude-opus-5", "max_tokens": ai.MAX_OUTPUT_TOKENS}])
        self.assertEqual(first["betas"], [cc.FALLBACK_BETA])
        self.assertEqual(first["output_config"]["format"]["type"], "json_schema")
        self.assertEqual(first["output_config"]["effort"], "medium")
        self.assertNotIn("thinking", first)            # adaptive thinking is the default
        self.assertNotIn("temperature", first)
        shared1 = first["messages"][0]["content"][0]
        shared2 = second["messages"][0]["content"][0]
        self.assertEqual(shared1, shared2)               # identical prefix -> cache reads
        self.assertEqual(shared1["cache_control"], {"type": "ephemeral"})
        self.assertIn("<style_guide>", shared1["text"])
        self.assertIn("Voice and style guide", second["messages"][0]["content"][1]["text"])
        self.assertEqual(first["system"], second["system"])

    def test_haiku_has_no_fallbacks(self):
        client = FakeClient(answer([], model="claude-haiku-5-5"))
        ai.run_review(self.book, None, ["notes"], model="claude-haiku-5-5", client=client)
        self.assertNotIn("fallbacks", client.requests[0])
        self.assertNotIn("betas", client.requests[0])

    def test_cap_stops_requests_before_they_are_sent(self):
        one = ai.request_maximum(ai.DEFAULT_MODEL, ai.shared_tokens(self.book, None) + 400)
        expensive = answer([], u=usage(inp=0, out=int(one * 1_000_000 / 20) + 10))
        client = FakeClient(expensive, answer([]))
        review = ai.run_review(self.book, None, ["consistency", "claims", "notes"],
                               cap=one * 1.5, client=client)
        self.assertEqual(len(client.requests), 1)
        self.assertEqual([o.status for o in review.outcomes], ["done", "skipped (cap)", "skipped (cap)"])
        self.assertLessEqual(review.spent, one * 1.5)
        self.assertEqual(review.exit_code, ai.EXIT_PARTIAL)

    def _error(self, name, status=None, cause=None):
        exc = type(name, (Exception,), {})("trouble")
        if status is not None:
            exc.status_code = status
        if cause is not None:
            exc.__cause__ = type(cause, (Exception,), {})("no route")
        return exc

    def test_a_request_that_broke_off_counts_against_the_cap(self):
        """Before: a timed-out or broken-off request counted $0, so every check was still sent
        even though the API may have charged for each one."""
        one = ai.request_maximum(ai.DEFAULT_MODEL, ai.shared_tokens(self.book, None) + 400)
        client = FakeClient(self._error("APITimeoutError"), self._error("APIConnectionError"),
                            answer([]), answer([]))
        review = ai.run_review(self.book, None, ["consistency", "claims", "voice", "notes"],
                               cap=one * 2.5, client=client)
        self.assertEqual(len(client.requests), 2)
        self.assertEqual([o.status for o in review.outcomes],
                         ["failed", "failed", "skipped (cap)", "skipped (cap)"])
        self.assertAlmostEqual(review.spent, one * 2)
        self.assertIn("counted against the cap", review.outcomes[0].message)

    def test_a_server_error_counts_against_the_cap(self):
        one = ai.request_maximum(ai.DEFAULT_MODEL, ai.shared_tokens(self.book, None) + 400)
        client = FakeClient(self._error("InternalServerError", status=500))
        review = ai.run_review(self.book, None, ["consistency"], cap=one * 2, client=client)
        self.assertAlmostEqual(review.spent, one)

    def test_a_request_that_was_turned_away_costs_nothing(self):
        turned_away = [self._error("RateLimitError", status=429), self._error("OverloadedError", status=529),
                       self._error("ServiceUnavailableError", status=503), self._error("BadRequestError", status=400),
                       self._error("APIConnectionError", cause="ConnectError"), self._error("AuthenticationError")]
        client = FakeClient(*turned_away)
        checks = ["consistency", "claims", "voice", "notes", "consistency", "claims"]
        review = ai.run_review(self.book, None, checks, client=client)
        self.assertEqual(len(client.requests), 6)
        self.assertEqual(review.spent, 0)
        self.assertTrue(all("counted against the cap" not in o.message for o in review.outcomes))

    def test_the_client_does_not_retry_by_itself(self):
        seen = []

        class Spy:
            def __init__(self, **kw):
                seen.append(kw)
        fake = SimpleNamespace(Anthropic=Spy)
        with mock.patch.dict(sys.modules, {"anthropic": fake}), \
                mock.patch.dict(os.environ, {ai.KEY_VARIABLE: "bg-key-not-real"}):
            ai.make_client()
        self.assertEqual([kw.get("max_retries") for kw in seen], [0])

    def test_no_other_key_is_ever_used(self):
        """Before: without BACKGROUND_ANTHROPIC_API_KEY the SDK was left to find any other key."""
        seen = []
        fake = SimpleNamespace(Anthropic=lambda **kw: seen.append(kw))
        with mock.patch.dict(sys.modules, {"anthropic": fake}), \
                mock.patch.dict(os.environ, {ai.KEY_VARIABLE: "", "ANTHROPIC_API_KEY": "another-key"}):
            with self.assertRaisesRegex(ai.ReviewError, "BACKGROUND_ANTHROPIC_API_KEY is not set"):
                ai.run_review(self.book, None, ["consistency"])
        self.assertEqual(seen, [])
        self.assertEqual(self.log_rows(), [])

    def test_the_month_is_shared_and_stops_a_review(self):
        """Before: this program's spending was in no log, and no month could stop it."""
        client = FakeClient(answer([], u=usage(inp=1_000_000, out=0)))
        first = ai.run_review(self.book, None, ["consistency"], client=client, month_cap=4.10)
        self.assertEqual(first.exit_code, ai.EXIT_DONE)
        row, = self.log_rows()
        self.assertEqual((row["program"], row["cost_usd"]), ("publishing-checker", 4.0))
        self.assertIn("$4.00 of the monthly cap of $4.10", ai.render(first))
        again = FakeClient()
        second = ai.run_review(self.book, None, ["consistency"], client=again, month_cap=4.10)
        self.assertEqual(again.requests, [])
        self.assertEqual(second.outcomes[0].status, "skipped (cap)")
        self.assertIn("monthly cap", second.outcomes[0].message)
        self.assertEqual(second.exit_code, ai.EXIT_ERROR)

    def test_another_programs_spending_counts(self):
        cc.UsageLog(self.home / "usage.jsonl").append({"program": "shotlist-maker", "item": "a song", "cost_usd": 149.9})
        client = FakeClient()
        review = ai.run_review(self.book, None, ["consistency"], client=client)
        self.assertEqual((client.requests, review.outcomes[0].status), ([], "skipped (cap)"))

    def test_a_damaged_usage_log_sends_nothing(self):
        self.home.mkdir()
        (self.home / "usage.jsonl").write_text('{"time": "2026-12', encoding="utf-8")
        client = FakeClient()
        review = ai.run_review(self.book, None, ["consistency"], client=client)
        self.assertEqual((client.requests, review.outcomes[0].status), ([], "failed"))
        self.assertIn("can't be read", review.outcomes[0].message)

    def test_a_request_that_broke_off_stays_counted_in_the_month(self):
        one = ai.request_maximum(ai.DEFAULT_MODEL, ai.shared_tokens(self.book, None) + 400)
        ai.run_review(self.book, None, ["consistency"], client=FakeClient(self._error("APITimeoutError")))
        self.assertAlmostEqual(ai.usage_log().reserved_spend(), one, places=5)
        ai.run_review(self.book, None, ["claims"], client=FakeClient(self._error("RateLimitError", status=429)))
        self.assertAlmostEqual(ai.usage_log().reserved_spend(), one, places=5)   # turned away: nothing added

    def test_a_declined_first_try_is_counted_too(self):
        """The API charges for the model that declined as well as for the one that answered."""
        both = usage(inp=0, out=0)
        both.iterations = [SimpleNamespace(model="claude-opus-5-5", input_tokens=1_000_000, output_tokens=0),
                           SimpleNamespace(model="claude-opus-5", input_tokens=1_000_000, output_tokens=0)]
        review = ai.run_review(self.book, None, ["claims"], cap=20,
                               client=FakeClient(answer([], model="claude-opus-5", u=both)))
        self.assertAlmostEqual(review.spent, 9.00)
        self.assertGreater(ai.request_maximum("claude-opus-5-5", 1000), ai.request_maximum("claude-sonnet-5-5", 1000))

    def test_an_answer_from_a_model_without_a_price_stops_the_run(self):
        client = FakeClient(answer([], model="claude-something-new"))
        review = ai.run_review(self.book, None, ["consistency", "claims"], client=client)
        self.assertEqual(len(client.requests), 1)
        self.assertEqual([o.status for o in review.outcomes], ["done", "skipped (cap)"])

    def test_cap_below_one_request_refuses_without_client(self):
        with self.assertRaises(ai.ReviewError):
            ai.run_review(self.book, None, ["consistency"], cap=0.01, client=None)

    def test_refusal_max_tokens_and_api_errors_are_reported(self):
        refused = SimpleNamespace(model=ai.DEFAULT_MODEL, stop_reason="refusal",
                                  stop_details=SimpleNamespace(category="cyber"), usage=usage(), content=[])
        cut = SimpleNamespace(model=ai.DEFAULT_MODEL, stop_reason="max_tokens", stop_details=None,
                              usage=usage(), content=[SimpleNamespace(type="text", text='{"findings": [')])

        class AuthenticationError(Exception):
            pass

        client = FakeClient(refused, cut, AuthenticationError("bad key"))
        review = ai.run_review(self.book, None, ["consistency", "claims", "notes"], client=client)
        self.assertEqual([o.status for o in review.outcomes], ["refused", "incomplete", "failed"])
        self.assertIn("cyber", review.outcomes[0].message)
        self.assertIn("output limit", review.outcomes[1].message)
        self.assertIn("BACKGROUND_ANTHROPIC_API_KEY", review.outcomes[2].message)
        self.assertEqual(review.exit_code, ai.EXIT_ERROR)

    def test_fallback_model_answer_is_priced_and_named(self):
        client = FakeClient(answer([FINDING], model="claude-opus-4-8", u=usage(inp=1_000_000, out=0)))
        review = ai.run_review(self.book, None, ["claims"], client=client)
        self.assertAlmostEqual(review.spent, 5.00)
        self.assertIn("answered by claude-opus-4-8", ai.render(review))

    def test_cost_counts_cache(self):
        cost = cc.cost_from_usage("claude-opus-5-5", usage(inp=0, out=0, written=1_000_000, read=1_000_000))
        self.assertAlmostEqual(cost, 5.00 + 0.20)

    def test_haiku_long_prompt_card_counts_cached_tokens(self):
        # 250,000-token prompt, nearly all of it read from or written to the cache.
        read = cc.cost_from_usage("claude-haiku-5-5", usage(inp=300, out=1000, read=250_000))
        self.assertAlmostEqual(read, (300 * 0.50 + 250_000 * 0.05 + 1000 * 2.50) / 1e6)
        short = cc.cost_from_usage("claude-haiku-5-5", usage(inp=300, out=1000, read=50_000))
        self.assertAlmostEqual(short, (300 * 0.10 + 50_000 * 0.01 + 1000 * 0.50) / 1e6)

    def test_haiku_cap_holds_for_cached_long_manuscript(self):
        path = write_book(self.tmp.name, [f"Paragraph {i} says something about the harbor light."
                                          for i in range(12000)], name="long.txt")
        book = ai.read_book(path)
        tokens = ai.shared_tokens(book, None)
        self.assertGreater(tokens, 100_000)
        one = ai.request_maximum("claude-haiku-5-5", tokens + 400)
        worst = usage(inp=200, out=ai.MAX_OUTPUT_TOKENS, written=tokens)
        client = FakeClient(*[answer([], model="claude-haiku-5-5", u=worst) for _ in range(3)])
        cap = round(2.2 * one, 2)
        review = ai.run_review(book, None, ["consistency", "claims", "notes"],
                               model="claude-haiku-5-5", cap=cap, client=client)
        self.assertEqual(len(client.requests), 2)
        self.assertLessEqual(review.spent, cap)
        self.assertEqual(review.outcomes[-1].status, "skipped (cap)")

    def test_markup_in_model_text_is_escaped(self):
        bad = dict(FINDING, issue="line one‮evil\x1b[31m")
        review = ai.run_review(self.book, None, ["consistency"], client=FakeClient(answer([bad])))
        text = ai.render(review)
        self.assertNotIn("‮", text)
        self.assertNotIn("\x1b", text)

    def test_too_long_manuscript_is_refused(self):
        with mock.patch.object(ai, "MAX_INPUT_TOKENS", 10):
            with self.assertRaises(ai.ReviewError):
                ai.run_review(self.book, None, ["consistency"], client=FakeClient())


class CommandLineTests(OwnUsageLog):
    def setUp(self):
        super().setUp()
        self.path = write_book(self.tmp.name)

    def run_main(self, argv, client=None, stdin_tty=False):
        out, err = io.StringIO(), io.StringIO()
        fake_stdin = mock.Mock()
        fake_stdin.isatty.return_value = stdin_tty
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch.object(sys, "stdin", fake_stdin):
            code = ai.main(argv, client=client)
        return code, out.getvalue(), err.getvalue()

    def test_dry_run_needs_no_sdk_no_key_and_sends_nothing(self):
        with mock.patch.dict(sys.modules, {"anthropic": None}), \
                mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "", ai.KEY_VARIABLE: ""}):
            code, out, err = self.run_main([self.path, "--dry-run"])
        self.assertEqual(code, 0)
        self.assertIn("nothing was sent", out)
        self.assertIn("voice check was left out", err)

    def test_without_yes_and_without_a_console_nothing_is_spent(self):
        client = FakeClient()
        code, out, err = self.run_main([self.path], client=client)
        self.assertEqual(code, ai.EXIT_ERROR)
        self.assertEqual(client.requests, [])
        self.assertIn("--yes", err)

    def test_question_answered_no(self):
        client = FakeClient()
        with mock.patch("builtins.input", return_value="n"):
            code, out, err = self.run_main([self.path], client=client, stdin_tty=True)
        self.assertEqual(code, 0)
        self.assertEqual(client.requests, [])
        self.assertIn("Nothing was spent", out)

    def test_background_run_with_yes_and_saved_review(self):
        client = FakeClient(answer([FINDING]), answer([]), answer([]))
        target = os.path.join(self.tmp.name, "out", "review.txt")
        os.makedirs(os.path.dirname(target))
        if os.name != "nt":
            os.chmod(os.path.dirname(target), 0o700)
        code, out, err = self.run_main([self.path, "--yes", "--save-report", target], client=client)
        self.assertEqual(code, 0, err)
        self.assertEqual(len(client.requests), 3)
        self.assertIn("Review saved to", err)
        self.assertIn("In 1929, when Mara was twelve", pathlib.Path(target).read_text(encoding="utf-8"))

    def test_review_never_saved_over_the_manuscript(self):
        client = FakeClient(answer([]), answer([]), answer([]))
        txt = os.path.join(self.tmp.name, "book.txt")
        code, out, err = self.run_main([txt, "--yes", "--save-report", txt, "--overwrite-report"],
                                       client=client)
        self.assertEqual(code, ai.EXIT_ERROR)
        self.assertIn("NOT SAVED", err)
        self.assertEqual(pathlib.Path(txt).read_text(encoding="utf-8").split("\n\n")[0], BOOK[0])

    def test_bad_arguments(self):
        for argv in ([self.path, "--checks", "spelling"], [self.path, "--max-dollars", "0"],
                     [self.path, "--max-dollars", "500"]):
            code, out, err = self.run_main(argv + ["--dry-run"])
            self.assertEqual(code, ai.EXIT_ERROR, argv)

    def test_unreadable_manuscript(self):
        code, out, err = self.run_main([os.path.join(self.tmp.name, "missing.docx"), "--dry-run"])
        self.assertEqual(code, ai.EXIT_ERROR)
        self.assertIn("could not be read", err)


class LauncherTests(unittest.TestCase):
    """Static checks of AI Review.bat (it runs on Windows)."""

    def test_launcher(self):
        path = pathlib.Path(ai.__file__).parent.parent / "AI Review.bat"
        raw = path.read_bytes()
        self.assertIn(b"\r\n", raw)
        text = raw.decode("ascii")
        self.assertIn('if not exist "publishing_checker\\ai_review.py"', text)
        self.assertNotIn("--yes", text)          # the launcher always asks before spending
        depth = 0
        for line in text.splitlines():
            stripped = line.strip()
            if depth and stripped.lower().startswith("echo"):
                self.assertNotIn(")", stripped)
                self.assertNotIn("(", stripped)
            elif not stripped.lower().startswith(("rem", "echo", "set /p")):
                depth += stripped.count("(") - stripped.count(")")
        self.assertEqual(depth, 0)


class OrdinaryCheckUnchangedTests(unittest.TestCase):
    def test_checker_modules_never_import_the_ai_review(self):
        package = pathlib.Path(ai.__file__).parent
        for source in package.glob("*.py"):
            if source.name in ("ai_review.py", "creditcore.py"):
                continue
            text = source.read_text(encoding="utf-8")
            self.assertNotIn("ai_review", text, source.name)
            self.assertNotIn("creditcore", text, source.name)


try:
    import anthropic  # noqa: F401
except ImportError:   # the SDK is optional
    anthropic = None
httpx = None
if anthropic is not None:   # newer SDKs ship httpx2, older ones httpx
    for _name in ("httpx2", "httpx"):
        try:
            httpx = __import__(_name)
            break
        except ImportError:
            pass


@unittest.skipIf(anthropic is None, "the Anthropic SDK is not installed (optional)")
class KeyTests(unittest.TestCase):
    def test_background_key_is_used(self):
        with mock.patch.dict(os.environ, {ai.KEY_VARIABLE: "bg-key-not-real", "ANTHROPIC_API_KEY": "other"}):
            self.assertEqual(ai.make_client().api_key, "bg-key-not-real")


@unittest.skipIf(anthropic is None or httpx is None, "the Anthropic SDK is not installed (optional)")
class RealSDKRequestTests(OwnUsageLog):
    """The real SDK builds and sends the request to a fake transport (no network)."""

    def test_sdk_request_and_response(self):
        seen = {}

        def handler(request):
            seen["url"] = str(request.url)
            seen["headers"] = dict(request.headers)
            seen["body"] = json.loads(request.content)
            body = {"id": "msg_test", "type": "message", "role": "assistant",
                    "model": "claude-opus-5-5", "stop_reason": "end_turn", "stop_sequence": None,
                    "content": [{"type": "text", "text": json.dumps({"findings": [FINDING],
                                                                     "summary": "One date problem."})}],
                    "usage": {"input_tokens": 50, "output_tokens": 80,
                              "cache_creation_input_tokens": 1000, "cache_read_input_tokens": 0}}
            return httpx.Response(200, json=body)

        http = httpx.Client(transport=httpx.MockTransport(handler))
        self.addCleanup(http.close)
        client = anthropic.Anthropic(api_key="test-key-not-real", http_client=http, max_retries=0)
        with tempfile.TemporaryDirectory() as tmp:
            book = ai.read_book(write_book(tmp))
        review = ai.run_review(book, None, ["consistency"], client=client)
        self.assertEqual(review.outcomes[0].status, "done", review.outcomes[0].message)
        self.assertTrue(review.outcomes[0].findings[0].quote_found)
        self.assertTrue(seen["url"].endswith("/v1/messages?beta=true") or "/v1/messages" in seen["url"])
        self.assertIn(cc.FALLBACK_BETA, seen["headers"].get("anthropic-beta", ""))
        self.assertEqual(seen["body"]["fallbacks"], [{"model": "claude-opus-5", "max_tokens": ai.MAX_OUTPUT_TOKENS}])
        self.assertEqual(seen["body"]["output_config"]["effort"], "medium")
        self.assertGreater(review.spent, 0)


if __name__ == "__main__":
    unittest.main()
