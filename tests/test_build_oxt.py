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
    def test_oxt_registers_the_py_addin(self):
        build_oxt = _load_build_module()
        if build_oxt.find_office() is None:
            self.skipTest("LibreOffice SDK not found; cannot compile XPy.idl")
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
                self.assertIn("pythonpath/librepycalc/core/evaluate.py", names)
                self.assertIn("pythonpath/librepycalc/calc/export_filters.py", names)
                self.assertIn("pythonpath/librepycalc/calc/addin.py", names)
                self.assertIn("pythonpath/librepycalc/calc/worker.py", names)
                self.assertIn("XPy.rdb", names)
                self.assertIn("PyAddIn.py", names)
                self.assertIn("libpyaddin.so", names)
                self.assertIn("CalcAddIn.xcu", names)
                manifest = archive.read("META-INF/manifest.xml").decode("utf-8")
                description = archive.read("description.xml").decode("utf-8")
                component = archive.read("PyAddIn.py").decode("utf-8")
                config = archive.read("CalcAddIn.xcu").decode("utf-8")

        self.assertIn("uno-component;type=native", manifest)
        self.assertIn("uno-component;type=Python", manifest)
        self.assertIn("uno-typelibrary", manifest)
        self.assertIn("libpyaddin.so", manifest)
        self.assertIn("XPy.rdb", manifest)
        self.assertIn("CalcAddIn.xcu", manifest)
        self.assertIn("org.librepycalc.extension", description)
        self.assertIn("LibreOffice-minimal-version", description)
        self.assertIn("g_ImplementationHelper", component)
        self.assertIn("org.librepycalc.calc.PyAddIn", config)
        self.assertIn(">PY<", config)
        self.assertIn(">PYTHON<", config)
        self.assertIn(">Code<", config)
        self.assertIn(">Data<", config)

    def test_placeholder_omits_the_addin(self):
        build_oxt = _load_build_module()
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "LibrePyCalc.oxt"
            build_oxt.build(output, placeholder=True)
            with zipfile.ZipFile(output) as archive:
                names = set(archive.namelist())
                manifest = archive.read("META-INF/manifest.xml").decode("utf-8")
        self.assertNotIn("uno-component", manifest)
        self.assertNotIn(".rdb", manifest)
        self.assertNotIn("XPy.rdb", names)
        self.assertNotIn("CalcAddIn.xcu", names)
        self.assertNotIn("PyAddIn.py", names)
        self.assertNotIn("libpyaddin.so", names)
        self.assertIn("pythonpath/librepycalc/core/protocol.py", names)

    def test_release_build_requires_the_sdk(self):
        build_oxt = _load_build_module()
        original = build_oxt.find_office
        build_oxt.find_office = lambda: None
        try:
            with tempfile.TemporaryDirectory() as tmp:
                with self.assertRaises(RuntimeError):
                    build_oxt.build(Path(tmp) / "LibrePyCalc.oxt", release=True)
        finally:
            build_oxt.find_office = original

    def test_packages_import(self):
        import librepycalc
        import librepycalc.agent
        import librepycalc.calc
        import librepycalc.core
        import librepycalc.draw
        import librepycalc.impress
        import librepycalc.writer

        self.assertEqual(librepycalc.__version__, "0.1.0")
