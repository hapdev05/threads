"""Advanced SubStation Alpha (.ass) export."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from .cue import Cue

STYLE_FORMAT = (
    "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
    "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
    "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding"
)
EVENT_FORMAT = "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"


def hex_to_ass(color: str, alpha: int = 0) -> str:
    """``#RRGGBB`` -> ``&HAABBGGRR`` (ASS stores colours little-endian)."""
    value = color.lstrip("#")
    if len(value) != 6:
        raise ValueError(f"expected #RRGGBB, got {color!r}")
    r, g, b = value[0:2], value[2:4], value[4:6]
    return f"&H{alpha:02X}{b}{g}{r}".upper()


def format_ass_time(ms: int) -> str:
    centis = round(ms / 10)
    hours, rem = divmod(centis, 360_000)
    minutes, rem = divmod(rem, 6000)
    seconds, centis = divmod(rem, 100)
    return f"{hours}:{minutes:02d}:{seconds:02d}.{centis:02d}"


@dataclass
class AssStyle:
    name: str = "Default"
    font: str = "Arial"
    size: int = 64
    primary: str = "#FFFFFF"
    secondary: str = "#FFD400"
    outline_color: str = "#000000"
    outline: float = 3.0
    shadow: float = 0.0
    bold: bool = True
    alignment: int = 2
    margin_h: int = 60
    margin_v: int = 120

    def to_line(self) -> str:
        return (
            f"Style: {self.name},{self.font},{self.size},{hex_to_ass(self.primary)},"
            f"{hex_to_ass(self.secondary)},{hex_to_ass(self.outline_color)},"
            f"{hex_to_ass('#000000', 0x80)},{-1 if self.bold else 0},0,0,0,100,100,0,0,1,"
            f"{self.outline:g},{self.shadow:g},{self.alignment},{self.margin_h},"
            f"{self.margin_h},{self.margin_v},1"
        )


def escape_ass_text(text: str) -> str:
    return text.replace("{", "(").replace("}", ")").replace("\n", "\\N")


def _header(style: AssStyle, width: int, height: int) -> list[str]:
    return [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {width}",
        f"PlayResY: {height}",
        "WrapStyle: 0",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        STYLE_FORMAT,
        style.to_line(),
        "",
        "[Events]",
        EVENT_FORMAT,
    ]


def write_ass(
    cues: Iterable[Cue],
    style: AssStyle | None = None,
    width: int = 1080,
    height: int = 1920,
    *,
    karaoke: bool = False,
) -> str:
    """Render cues as an .ass script (defaults to a 9:16 vertical canvas).

    With ``karaoke=True`` each word is highlighted in ``style.secondary`` as it is
    spoken, using ``meta['words']`` timings when present.
    """
    from .karaoke import to_ass_karaoke, words_for

    style = style or AssStyle()
    lines = _header(style, width, height)
    for cue in cues:
        body = to_ass_karaoke(words_for(cue)) if karaoke else escape_ass_text(cue.text)
        lines.append(
            f"Dialogue: 0,{format_ass_time(cue.start)},{format_ass_time(cue.end)},"
            f"{style.name},,0,0,0,,{body}"
        )
    return "\n".join(lines) + "\n"
