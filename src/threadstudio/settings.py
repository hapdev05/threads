"""Manage desktop settings with python -m threadstudio.settings."""
from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path

from .core.settings_store import SettingsStore

logger = logging.getLogger(__name__)


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="threadstudio.settings")
    root.add_argument("--config", type=Path, help="override user_data/settings.json")
    commands = root.add_subparsers(dest="command", required=True)
    commands.add_parser("check", help="check values and configured media paths")
    commands.add_parser("backup", help="replace the private .bak snapshot")
    commands.add_parser("list-profiles", help="list portable preference profiles")
    for name in ("restore", "reset", "import", "load-profile"):
        action = commands.add_parser(name, help="replace active settings (requires --yes)")
        if name == "import":
            action.add_argument("file", type=Path)
        if name == "load-profile":
            action.add_argument("name")
        action.add_argument("--yes", action="store_true", required=True, help="confirm settings change")
    commands.add_parser("export", help="export portable preferences").add_argument("file", type=Path)
    commands.add_parser("save-profile", help="store a new profile").add_argument("name")
    return root


def _run(args: argparse.Namespace) -> int:
    store = SettingsStore(args.config)
    cmd = args.command
    if cmd == "check":
        issues = store.check_paths()
        for field in issues:
            logger.warning("Check path for %s", field)
        if issues:
            return 1
    elif cmd == "backup":
        print(store.backup())
    elif cmd == "restore":
        store.restore()
    elif cmd == "reset":
        store.reset()
    elif cmd == "export":
        store.export(args.file)
    elif cmd == "import":
        store.import_file(args.file)
    elif cmd == "save-profile":
        store.save_profile(args.name)
    elif cmd == "load-profile":
        store.load_profile(args.name)
    elif cmd == "list-profiles":
        for name in store.list_profiles():
            print(name)
        return 0
    print(f"{cmd} OK")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        return _run(args)
    except FileNotFoundError:
        logger.error("%s failed. Required file not found.", args.command)
        return 2
    except FileExistsError:
        logger.error("%s failed. Choose a new destination or profile name.", args.command)
        return 2
    except (UnicodeError, json.JSONDecodeError, RecursionError):
        logger.error("%s failed. Check the UTF-8 JSON format.", args.command)
        return 2
    except OSError as exc:
        logger.error("%s failed (%s). Check file permissions and storage.", args.command, type(exc).__name__)
        return 2
    except ValueError as exc:
        logger.error("%s failed. %s", args.command, exc)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
