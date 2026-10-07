"""JSON import/export used by the web editor."""
from __future__ import annotations

import json
from typing import Any, Iterable

from .cue import Cue

SCHEMA_VERSION = 1


def cues_to_data(cues: Iterable[Cue]) -> dict[str, Any]:
    items = []
    for cue in cues:
        item: dict[str, Any] = {"start": cue.start, "end": cue.end, "text": cue.text}
        if cue.meta:
            item["meta"] = cue.meta
        items.append(item)
    return {"version": SCHEMA_VERSION, "cues": items}


def cues_to_json(cues: Iterable[Cue], indent: int | None = 2) -> str:
    return json.dumps(cues_to_data(cues), ensure_ascii=False, indent=indent)


def cues_from_json(data: str | dict | list) -> list[Cue]:
    """Accept a JSON string, a ``{"cues": [...]}`` object or a bare list."""
    obj = json.loads(data) if isinstance(data, str) else data
    if isinstance(obj, dict):
        version = obj.get("version", SCHEMA_VERSION)
        if version > SCHEMA_VERSION:
            raise ValueError(f"unsupported captions schema version {version}")
        obj = obj.get("cues", [])
    return [
        Cue(int(item["start"]), int(item["end"]), str(item["text"]), n, dict(item.get("meta", {})))
        for n, item in enumerate(obj, start=1)
    ]
