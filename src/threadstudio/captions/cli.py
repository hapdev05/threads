"""Command line interface: ``python -m threadstudio.captions``."""
from __future__ import annotations

import argparse
import json
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Sequence

from .align import cues_from_segments, segments_from_manifest
from .analytics import analyze
from .batch import convert_dir
from .ffmpeg import build_burn_command
from .formats import WRITERS, detect_format, load, save
from .presets import PRESETS, canvas_for, get_preset
from .report import to_csv, to_json, to_text
from .timing import fix_overlaps, scale, shift
from .validate import Rules, validate


def _cmd_convert(args: argparse.Namespace) -> int:
    cues = load(args.input)
    fmt = args.to or detect_format(filename=args.output)
    options: dict = {}
    if args.preset or args.karaoke:
        if fmt != "ass":
            print("--preset/--karaoke only apply to .ass output", file=sys.stderr)
            return 2
        preset = args.preset or "tiktok"
        width, height = canvas_for(preset)
        options = {
            "style": get_preset(preset),
            "width": width,
            "height": height,
            "karaoke": args.karaoke,
        }
    save(cues, args.output, fmt, **options)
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


def _cmd_analyze(args: argparse.Namespace) -> int:
    source = Path(args.input)
    try:
        output = Path(args.output) if args.output else None
        if output and output.exists() and source.samefile(output):
            print("analyze: output would overwrite the input", file=sys.stderr)
            return 2
        stats = analyze(load(source))
        render = {"text": to_text, "json": to_json, "csv": to_csv}[args.format]
        result = render(stats)
        if output:
            output.write_text(result, encoding="utf-8", newline="")
        else:
            sys.stdout.write(result)
    except (OSError, ValueError, TypeError, LookupError, AttributeError, OverflowError) as exc:
        print(f"analyze: {exc}", file=sys.stderr)
        return 2
    return 0


def _cmd_align(args: argparse.Namespace) -> int:
    manifest = Path(args.manifest)
    items = json.loads(manifest.read_text(encoding="utf-8"))
    segments = segments_from_manifest(items, manifest.parent)
    cues = cues_from_segments(segments, default_pause_ms=args.pause)
    save(cues, args.output)
    print(f"wrote {len(cues)} cues -> {args.output}")
    return 0


def _cmd_batch(args: argparse.Namespace) -> int:
    results = convert_dir(args.src, args.dst, args.to, workers=args.workers)
    failed = [r for r in results if not r.ok]
    for r in failed:
        print(f"FAIL {r.source}: {r.error}", file=sys.stderr)
    print(f"converted {len(results) - len(failed)}/{len(results)} file(s)")
    return 1 if failed else 0


def _cmd_burn(args: argparse.Namespace) -> int:
    cmd = build_burn_command(
        args.video, args.subtitles, args.output, crf=args.crf, encoder=args.encoder
    )
    if args.dry_run:
        print(shlex.join(cmd))
        return 0
    return subprocess.call(cmd)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="captions", description="Subtitle toolkit")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("convert", help="convert between srt/vtt/json/ass")
    p.add_argument("input")
    p.add_argument("output")
    p.add_argument("--to", choices=sorted(WRITERS), help="force output format")
    p.add_argument("--preset", choices=sorted(PRESETS), help="ASS style preset")
    p.add_argument("--karaoke", action="store_true", help="word-by-word highlight (ASS)")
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

    p = sub.add_parser("analyze", help="summarize a subtitle track and its quality")
    p.add_argument("input", help="SRT, VTT or JSON subtitle file")
    p.add_argument("--format", choices=("text", "json", "csv"), default="text")
    p.add_argument("-o", "--output", help="report path (default: stdout)")
    p.set_defaults(func=_cmd_analyze)

    p = sub.add_parser("align", help="build captions from a TTS clip manifest")
    p.add_argument("manifest", help="JSON list of {text, audio|duration_ms}")
    p.add_argument("output")
    p.add_argument("--pause", type=int, default=250, help="default gap between clips (ms)")
    p.set_defaults(func=_cmd_align)

    p = sub.add_parser("batch", help="convert a whole folder")
    p.add_argument("src")
    p.add_argument("dst")
    p.add_argument("--to", choices=sorted(WRITERS), default="srt")
    p.add_argument("--workers", type=int, default=4)
    p.set_defaults(func=_cmd_batch)

    p = sub.add_parser("burn", help="hard-sub captions into a video with ffmpeg")
    p.add_argument("video")
    p.add_argument("subtitles")
    p.add_argument("output")
    p.add_argument("--crf", type=int, default=20)
    p.add_argument("--encoder", help="e.g. h264_nvenc")
    p.add_argument("--dry-run", action="store_true", help="print the command only")
    p.set_defaults(func=_cmd_burn)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
