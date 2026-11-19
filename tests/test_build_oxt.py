"""The stage 1 package is a zip LibreOffice can recognize, and nothing more."""

from __future__ import annotations

import importlib.util
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load_build_module():
    path = ROOT / "scripts" / "build_oxt.py"
    spec = importlib.util.spec_from_file_location("build_oxt", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class BuildOxtTest(unittest.TestCase):
    def test_placeholder_oxt_contains_the_extension_skeleton(self):
        build_oxt = _load_build_module()
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "LibrePyCalc.oxt"
            build_oxt.build(output)
            self.assertTrue(zipfile.is_zipfile(output))
            with zipfile.ZipFile(output) as archive:
                names = set(archive.namelist())
                self.assertIn("description.xml", names)
                self.assertIn("META-INF/manifest.xml", names)
                self.assertIn("pkg-description/pkg-description.en", names)
                self.assertIn("registration/license.txt", names)
                self.assertIn("pythonpath/librepycalc/__init__.py", names)
                self.assertIn("pythonpath/librepycalc/core/protocol.py", names)
                self.assertIn("pythonpath/librepycalc/calc/export_filters.py", names)
                manifest = archive.read("META-INF/manifest.xml").decode("utf-8")
                description = archive.read("description.xml").decode("utf-8")

        self.assertNotIn("uno-component", manifest)
        self.assertNotIn(".rdb", manifest)
        self.assertIn("org.librepycalc.extension", description)
        self.assertIn("LibreOffice-minimal-version", description)

    def test_packages_import(self):
        import librepycalc
        import librepycalc.agent
        import librepycalc.calc
        import librepycalc.core
        import librepycalc.draw
        import librepycalc.impress
        import librepycalc.writer

        self.assertEqual(librepycalc.__version__, "0.1.0")
