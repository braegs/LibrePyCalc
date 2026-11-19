#!/usr/bin/env python3
"""Build a placeholder LibrePyCalc extension (.oxt).

The package installs in the Extension Manager. It does not register a UNO
component and it does not register ``=PY()``. Stage 2 adds the compiled type
library and the Python add-in to this same layout.
"""

from __future__ import annotations

import argparse
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXTENSION = ROOT / "extension"
SOURCE = ROOT / "src" / "librepycalc"
LICENSE = ROOT / "LICENSE"


def build(output: Path) -> Path:
    if not EXTENSION.is_dir():
        raise FileNotFoundError(EXTENSION)
    if not SOURCE.is_dir():
        raise FileNotFoundError(SOURCE)
    if not LICENSE.is_file():
        raise FileNotFoundError(LICENSE)

    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists():
        output.unlink()

    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(EXTENSION.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(EXTENSION).as_posix())
        archive.write(LICENSE, "registration/license.txt")
        for path in sorted(SOURCE.rglob("*.py")):
            if "__pycache__" in path.parts:
                continue
            relative = path.relative_to(SOURCE.parent).as_posix()
            archive.write(path, "pythonpath/" + relative)
    return output


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "dist" / "LibrePyCalc.oxt",
        help="path of the .oxt file to write",
    )
    args = parser.parse_args(argv)
    path = build(args.output)
    print(path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
