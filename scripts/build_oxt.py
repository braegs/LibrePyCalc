#!/usr/bin/env python3
"""Build the LibrePyCalc extension (.oxt).

When the LibreOffice SDK is present, the type library is compiled with
``unoidl-write`` and the zip registers ``=PY()``. A machine without the SDK
can still build the stage 1 placeholder. ``--release`` refuses that fallback.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXTENSION = ROOT / "extension"
SOURCE = ROOT / "src" / "librepycalc"
LICENSE = ROOT / "LICENSE"
IDL = ROOT / "idl" / "org" / "librepycalc" / "calc" / "XPy.idl"

# Shipped only with the compiled add-in. A configuration entry without the
# component makes Calc look up a missing service.
REGISTERED_ONLY = ("CalcAddIn.xcu", "PyAddIn.py")

MANIFEST_ENTRIES = (
    (
        "application/vnd.sun.star.uno-typelibrary;type=RDB",
        "XPy.rdb",
    ),
    (
        "application/vnd.sun.star.uno-component;type=native",
        "libpyaddin.so",
    ),
    (
        "application/vnd.sun.star.uno-component;type=Python",
        "PyAddIn.py",
    ),
    (
        "application/vnd.sun.star.configuration-data",
        "CalcAddIn.xcu",
    ),
)
NATIVE_SOURCE = ROOT / "native" / "PyAddIn.cxx"


def find_office():
    """Return the LibreOffice prefix that contains ``unoidl-write``, or None."""
    candidates = []
    override = os.environ.get("LIBREOFFICE_PREFIX")
    if override:
        candidates.append(Path(override))
    for name in ("soffice", "libreoffice"):
        found = shutil.which(name)
        if found:
            program = Path(found).resolve().parent
            if program.name == "program":
                candidates.append(program.parent)
    candidates.extend(
        [
            Path("/usr/lib/libreoffice"),
            Path("/usr/lib64/libreoffice"),
            Path("/usr/local/lib/libreoffice"),
        ]
    )
    seen = set()
    for prefix in candidates:
        key = str(prefix)
        if key in seen:
            continue
        seen.add(key)
        tool = prefix / "sdk" / "bin" / "unoidl-write"
        types = prefix / "program" / "types.rdb"
        offapi = prefix / "program" / "types" / "offapi.rdb"
        if tool.is_file() and types.is_file() and offapi.is_file():
            return prefix
    return None


def compile_idl(office: Path, destination: Path) -> None:
    """Compile ``XPy.idl`` against both office registries."""
    tool = office / "sdk" / "bin" / "unoidl-write"
    types = office / "program" / "types.rdb"
    offapi = office / "program" / "types" / "offapi.rdb"
    program = str(office / "program")
    env = os.environ.copy()
    current = env.get("LD_LIBRARY_PATH", "")
    env["LD_LIBRARY_PATH"] = program if not current else program + os.pathsep + current
    result = subprocess.run(
        [str(tool), str(types), str(offapi), str(IDL), str(destination)],
        capture_output=True,
        env=env,
        check=False,
    )
    if result.returncode != 0:
        detail = result.stderr.decode("utf-8", "replace").strip()
        raise RuntimeError("unoidl-write failed: {0}".format(detail or result.returncode))


def compile_native(office: Path, registry: Path, destination: Path) -> None:
    """Compile the formula entry point. It builds matrix anys the Python bridge cannot."""
    tool = office / "sdk" / "bin" / "cppumaker"
    compiler = shutil.which("g++")
    if not tool.is_file() or not compiler:
        raise RuntimeError("g++ and cppumaker are required to build the add-in")
    generated = tempfile.mkdtemp(prefix="librepycalc-cxx-")
    try:
        types = office / "program" / "types.rdb"
        offapi = office / "program" / "types" / "offapi.rdb"
        made = subprocess.run(
            [
                str(tool),
                "-L",
                "-O",
                generated,
                str(types),
                str(offapi),
                str(registry),
            ],
            capture_output=True,
            check=False,
        )
        if made.returncode != 0:
            detail = made.stderr.decode("utf-8", "replace").strip()
            raise RuntimeError("cppumaker failed: {0}".format(detail or made.returncode))
        program = str(office / "program")
        compiled = subprocess.run(
            [
                compiler,
                "-shared",
                "-fPIC",
                "-std=gnu++17",
                "-o",
                str(destination),
                str(NATIVE_SOURCE),
                "-DUNX",
                "-DGCC",
                "-DLINUX",
                "-DCPPU_ENV=gcc3",
                "-I",
                generated,
                "-I",
                str(office / "sdk" / "include"),
                "-L",
                program,
                "-Wl,-rpath," + program,
                program + "/libuno_cppuhelpergcc3.so.3",
                program + "/libuno_cppu.so.3",
                program + "/libuno_salhelpergcc3.so.3",
                program + "/libuno_sal.so.3",
                "-ldl",
                "-pthread",
            ],
            capture_output=True,
            check=False,
        )
        if compiled.returncode != 0:
            detail = compiled.stderr.decode("utf-8", "replace").strip()
            raise RuntimeError("g++ failed: {0}".format(detail or compiled.returncode))
    finally:
        shutil.rmtree(generated, ignore_errors=True)


def augment_manifest(text: str) -> str:
    """Add the type library, the Python component, and ``CalcAddIn.xcu``."""
    lines = []
    for media, path in MANIFEST_ENTRIES:
        lines.append(
            '  <manifest:file-entry manifest:media-type="{0}"\n'
            '                       manifest:full-path="{1}"/>'.format(media, path)
        )
    needle = "</manifest:manifest>"
    if needle not in text:
        raise RuntimeError("manifest has no closing element")
    return text.replace(needle, "\n".join(lines) + "\n" + needle, 1)


def build(output: Path, release: bool = False, placeholder: bool = False) -> Path:
    """Write the extension zip.

    ``placeholder`` keeps the stage 1 package. ``release`` requires the SDK.
    """
    if placeholder and release:
        raise ValueError("a release build cannot be a placeholder")
    if not EXTENSION.is_dir():
        raise FileNotFoundError(EXTENSION)
    if not SOURCE.is_dir():
        raise FileNotFoundError(SOURCE)
    if not LICENSE.is_file():
        raise FileNotFoundError(LICENSE)
    if not IDL.is_file():
        raise FileNotFoundError(IDL)

    office = None if placeholder else find_office()
    if office is None and not placeholder:
        if release:
            raise RuntimeError(
                "LibreOffice SDK not found (unoidl-write, types.rdb, types/offapi.rdb)"
            )
        placeholder = True
        print(
            "LibreOffice SDK not found; building the placeholder extension",
            file=sys.stderr,
        )

    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists():
        output.unlink()

    rdb = None
    library = None
    temporary = None
    if not placeholder:
        temporary = tempfile.TemporaryDirectory(prefix="librepycalc-rdb-")
        rdb = Path(temporary.name) / "XPy.rdb"
        library = Path(temporary.name) / "libpyaddin.so"
        compile_idl(office, rdb)
        compile_native(office, rdb, library)

    try:
        with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(EXTENSION.rglob("*")):
                if not path.is_file():
                    continue
                relative = path.relative_to(EXTENSION).as_posix()
                if placeholder and relative in REGISTERED_ONLY:
                    continue
                if relative == "META-INF/manifest.xml" and not placeholder:
                    archive.writestr(relative, augment_manifest(path.read_text(encoding="utf-8")))
                    continue
                archive.write(path, relative)
            archive.write(LICENSE, "registration/license.txt")
            for path in sorted(SOURCE.rglob("*.py")):
                if "__pycache__" in path.parts:
                    continue
                relative = path.relative_to(SOURCE.parent).as_posix()
                archive.write(path, "pythonpath/" + relative)
            if rdb is not None:
                archive.write(rdb, "XPy.rdb")
            if library is not None:
                archive.write(library, "libpyaddin.so")
    finally:
        if temporary is not None:
            temporary.cleanup()
    return output


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "dist" / "LibrePyCalc.oxt",
        help="path of the .oxt file to write",
    )
    parser.add_argument(
        "--release",
        action="store_true",
        help="fail when the LibreOffice SDK is not installed",
    )
    parser.add_argument(
        "--placeholder",
        action="store_true",
        help="build the stage 1 package without =PY()",
    )
    args = parser.parse_args(argv)
    path = build(args.output, release=args.release, placeholder=args.placeholder)
    print(path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
