"""Command-line interface. Prints the report; writes a file only on request."""

from __future__ import annotations

import argparse
import sys

from . import __version__
from .presentation import safe_text

USAGE_EXIT = 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m publishing_checker",
        description="Compare approved chapter sources (listed in a JSON manifest) with an assembled "
                    "manuscript. Input files are only read, never changed.",
        epilog="Exit status: 0 = PASS or PASS (LIMITED COVERAGE), 1 = DIFFERENCES found, "
               "2 = ERROR / check incomplete (including a report that could not be saved). The "
               "report's last line is 'RESULT: PASS', 'RESULT: PASS (LIMITED COVERAGE)', "
               "'RESULT: DIFFERENCES' or 'RESULT: ERROR'. PASS means the supported text matches "
               "after the documented normalization; LIMITED COVERAGE means the files also contain "
               "content that was not checked (listed in the report).")
    parser.add_argument("manifest", nargs="?", help="JSON manifest listing the approved chapter sources")
    parser.add_argument("manuscript", nargs="?", help="assembled manuscript (.txt, .docx, .odt or .epub)")
    parser.add_argument("--save-report", metavar="FILE.txt",
                        help="also save the report to this new .txt file (never replaces an existing file "
                             "unless --overwrite-report is given, and never replaces an input file)")
    parser.add_argument("--overwrite-report", action="store_true",
                        help="allow --save-report to replace an existing report file")
    parser.add_argument("--gui", action="store_true", help="open the window (requires Tkinter)")
    parser.add_argument("--version", action="version", version=f"publishing-checker {__version__}")
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:  # never crash on a console that cannot display some characters
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.gui:
        if args.manifest or args.manuscript or args.save_report:
            parser.error("--gui cannot be combined with file arguments")
        from .gui import main as gui_main
        return gui_main()
    if not args.manifest or not args.manuscript:
        parser.error("give both a MANIFEST and a MANUSCRIPT (or use --gui)")
    if args.overwrite_report and not args.save_report:
        parser.error("--overwrite-report needs --save-report")

    from .check import changed_inputs, run_check
    from .report import render
    from .saving import ReportSaveError, save_report

    try:
        result = run_check(args.manifest, args.manuscript)
        text = render(result)
    except Exception as exc:  # exit 2, never 0/1, on an unexpected failure
        print(f"ERROR - CHECK INCOMPLETE - this is NOT a pass. Unexpected problem: {exc!r}", file=sys.stderr)
        return USAGE_EXIT
    sys.stdout.write(text)
    if args.save_report:
        changed = changed_inputs(result)
        if changed:
            print("REPORT NOT SAVED: these input files changed after they were checked: "
                  + ", ".join(safe_text(rec.display) for rec in changed) + ". Run the check again.", file=sys.stderr)
            return USAGE_EXIT
        try:
            written = save_report(text, args.save_report, result.protected_paths(),
                                  overwrite=args.overwrite_report, inputs_known=result.inputs_known,
                                  expected_inputs=tuple((r.path, r.sha256) for r in result.inputs))
        except ReportSaveError as exc:
            print(f"REPORT NOT SAVED: {safe_text(str(exc))}", file=sys.stderr)
            return USAGE_EXIT
        print(f"Report saved to: {safe_text(written)}", file=sys.stderr)
    return result.exit_code
