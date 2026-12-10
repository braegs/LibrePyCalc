"""LibreOffice user settings for the Calc worker.

The file is ``$UserInstallation/user/librepycalc/settings.json``. Reading a
missing file returns an empty mapping. Nothing in this module creates the
file except ``write_settings``, which is the helper a person runs. It does
not install packages and it does not run pip.

``python_path`` is the virtualenv interpreter (the ``python`` file), not the
``bin`` directory. An empty, missing, or non-executable value is ignored and
the caller keeps LibreOffice's Python.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, Mapping, Optional, Sequence

PYTHON_PATH = "python_path"


class SettingsError(ValueError):
    """``settings.json`` exists but is not a JSON object."""


def settings_file(user_installation: Any) -> Path:
    """Path of the settings file inside a LibreOffice user profile.

    ``user_installation`` is the profile root (the parent of ``user/``), which
    is what ``--user-installation`` names. LibreOffice's ``$(user)`` variable
    is that ``user`` directory itself; :func:`installation_from_office_user`
    turns it back into the profile root.
    """
    if not isinstance(user_installation, (str, Path)):
        raise SettingsError("user installation must be a path")
    text = str(user_installation).strip()
    if not text:
        raise SettingsError("user installation must be a path")
    return Path(text) / "user" / "librepycalc" / "settings.json"


def installation_from_office_user(user_directory: Any) -> str:
    """Profile root for LibreOffice's ``$(user)`` path.

    ``$(user)`` is ``$UserInstallation/user``, not the installation root.
    The settings file is ``$(user)/librepycalc/settings.json``.
    """
    if not isinstance(user_directory, str):
        raise SettingsError("user directory must be a path")
    text = user_directory.strip().rstrip("/")
    if not text:
        raise SettingsError("user directory must be a path")
    return str(Path(text).parent)


def load_settings(path: Path) -> Dict[str, Any]:
    """Read settings. A missing file is ``{}`` and is not created."""
    if not path.is_file():
        return {}
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise SettingsError("could not read settings.json: {0}".format(exc)) from exc
    try:
        data = json.loads(raw)
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise SettingsError("settings.json is not valid JSON: {0}".format(exc)) from exc
    if not isinstance(data, dict):
        raise SettingsError("settings.json must contain a JSON object")
    return data


def write_settings(user_installation: Any, python_path: str) -> Path:
    """Create or update ``python_path``. Other keys are left in place.

    This is the only supported way to create the file. It does not run pip.
    """
    if not isinstance(python_path, str):
        raise SettingsError("python_path must be a string")
    path = settings_file(user_installation)
    current: Dict[str, Any] = {}
    if path.is_file():
        try:
            current = load_settings(path)
        except SettingsError:
            current = {}
    current[PYTHON_PATH] = python_path
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        json.dumps(current, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary, path)
    return path


def interpreter_is_valid(path: Any) -> bool:
    """True when ``path`` is an executable file, not a directory."""
    if not isinstance(path, str):
        return False
    text = path.strip()
    if not text:
        return False
    candidate = Path(text)
    return candidate.is_file() and os.access(str(candidate), os.X_OK)


def select_interpreter(settings: Mapping[str, Any], fallback: str) -> str:
    """Use ``python_path`` when it is an executable file, otherwise ``fallback``."""
    chosen = settings.get(PYTHON_PATH) if isinstance(settings, Mapping) else None
    if interpreter_is_valid(chosen):
        return str(chosen).strip()
    return fallback


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Write ``python_path`` for a LibreOffice profile. Does not run pip."""
    parser = argparse.ArgumentParser(
        prog="python -m librepycalc.calc.settings",
        description=(
            "Write python_path into "
            "$UserInstallation/user/librepycalc/settings.json. "
            "Does not install packages and does not run pip."
        ),
    )
    parser.add_argument(
        "--user-installation",
        required=True,
        help="LibreOffice UserInstallation directory (the parent of user/)",
    )
    parser.add_argument(
        "--python-path",
        required=True,
        help="virtualenv interpreter (the python file, not the bin directory)",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)
    destination = write_settings(args.user_installation, args.python_path)
    if not interpreter_is_valid(args.python_path):
        print(
            "warning: python_path is not an executable file; "
            "LibrePyCalc will keep using its default interpreter",
            file=sys.stderr,
        )
    print(destination)
    return 0


if __name__ == "__main__":
    sys.exit(main())
