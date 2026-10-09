"""Command line interface: ``python -m threadstudio.captions``."""
from __future__ import annotations

import argparse
import sys
from typing import Sequence

from .formats import WRITERS, load, save
from .timing import fix_overlaps, scale, shift
from .validate import Rules, validate


def _cmd_convert(args: argparse.Namespace) -> int:
    cues = load(args.input)
    save(cues, args.output, args.to)
    print(f"wrote {len(cues)} cues -> {args.output}")
    return 0


def _cmd_shift(args: argparse.Namespace) -> int:
    cues = load(args.input)
    if args.scale != 1.0:
        cues = scale(cues, args.scale)
    cues = fix_overlaps(shift(cues, args.ms))
    save(cues, args.output or args.input)
    return 0


def _cmd_validate(args: argparse.Namespace) -> int:
    issues = validate(load(args.input), Rules(max_cps=args.max_cps, max_line_width=args.max_width))
    for issue in issues:
        print(f"#{issue.index:<4} {issue.code:<15} {issue.message}")
    print(f"{len(issues)} issue(s)")
    return 1 if issues else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="captions", description="Subtitle toolkit")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("convert", help="convert between srt/vtt/json/ass")
    p.add_argument("input")
    p.add_argument("output")
    p.add_argument("--to", choices=sorted(WRITERS), help="force output format")
    p.set_defaults(func=_cmd_convert)

    p = sub.add_parser("shift", help="shift/scale timings")
    p.add_argument("input")
    p.add_argument("--ms", type=int, default=0, help="offset in milliseconds")
    p.add_argument("--scale", type=float, default=1.0, help="time scale factor")
    p.add_argument("-o", "--output", help="output file (default: in place)")
    p.set_defaults(func=_cmd_shift)

    p = sub.add_parser("validate", help="report reading-speed and layout issues")
    p.add_argument("input")
    p.add_argument("--max-cps", type=float, default=17.0)
    p.add_argument("--max-width", type=int, default=42)
    p.set_defaults(func=_cmd_validate)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
