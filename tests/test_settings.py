"""settings.json loading and interpreter selection."""

from __future__ import annotations

import io
import os
import stat
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from librepycalc.calc import client
from librepycalc.calc.settings import (
    SettingsError,
    installation_from_office_user,
    interpreter_is_valid,
    load_settings,
    main,
    select_interpreter,
    settings_file,
    write_settings,
)


class SettingsTest(unittest.TestCase):
    def tearDown(self):
        client.reset_worker()
        os.environ.pop("LIBREPYCALC_USER_INSTALLATION", None)

    def test_office_user_variable_is_the_user_directory(self):
        # LibreOffice $(user) is <UserInstallation>/user, not the profile root.
        root = Path("/tmp/librepycalc-profile")
        office_user = root / "user"
        self.assertEqual(
            settings_file(installation_from_office_user(str(office_user))),
            office_user / "librepycalc" / "settings.json",
        )

    def test_missing_file_is_empty_and_is_not_created(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = settings_file(tmp)
            self.assertFalse(path.exists())
            self.assertEqual(load_settings(path), {})
            self.assertFalse(path.exists())
            self.assertFalse(path.parent.exists())

    def test_helper_writes_python_path_and_keeps_other_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = settings_file(tmp)
            path.parent.mkdir(parents=True)
            path.write_text('{"xmoney": "https://example.test"}\n', encoding="utf-8")
            written = write_settings(tmp, sys.executable)
            self.assertEqual(written, path)
            loaded = load_settings(path)
            self.assertEqual(loaded["python_path"], sys.executable)
            self.assertEqual(loaded["xmoney"], "https://example.test")
            self.assertIn('\n  "python_path":', path.read_text(encoding="utf-8"))

    def test_invalid_json_raises_and_a_non_object_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = settings_file(tmp)
            path.parent.mkdir(parents=True)
            path.write_text("{", encoding="utf-8")
            with self.assertRaises(SettingsError):
                load_settings(path)
            path.write_text("[]", encoding="utf-8")
            with self.assertRaises(SettingsError):
                load_settings(path)

    def test_cli_creates_the_file_and_does_not_import_subprocess(self):
        source = Path(write_settings.__code__.co_filename).read_text(encoding="utf-8")
        self.assertNotIn("subprocess", source)
        self.assertNotIn("pip install", source.split("description=")[0])
        with tempfile.TemporaryDirectory() as tmp:
            printed = io.StringIO()
            with redirect_stdout(printed):
                code = main(["--user-installation", tmp, "--python-path", sys.executable])
            self.assertEqual(code, 0)
            self.assertIn("settings.json", printed.getvalue())
            self.assertEqual(load_settings(settings_file(tmp))["python_path"], sys.executable)

    def test_select_interpreter_rejects_missing_directory_and_non_executable(self):
        fallback = sys.executable
        self.assertEqual(select_interpreter({}, fallback), fallback)
        self.assertEqual(select_interpreter({"python_path": ""}, fallback), fallback)
        self.assertEqual(select_interpreter({"python_path": None}, fallback), fallback)
        with tempfile.TemporaryDirectory() as tmp:
            self.assertFalse(interpreter_is_valid(tmp))
            self.assertEqual(select_interpreter({"python_path": tmp}, fallback), fallback)
            script = Path(tmp) / "not-python"
            script.write_text("echo no\n", encoding="utf-8")
            script.chmod(stat.S_IRUSR | stat.S_IWUSR)
            self.assertFalse(interpreter_is_valid(str(script)))
            self.assertEqual(
                select_interpreter({"python_path": str(script)}, fallback),
                fallback,
            )
        self.assertTrue(interpreter_is_valid(sys.executable))
        self.assertEqual(
            select_interpreter({"python_path": "  {0}  ".format(sys.executable)}, fallback),
            sys.executable,
        )

    def test_worker_uses_python_path_from_the_profile(self):
        with tempfile.TemporaryDirectory() as tmp:
            python = _mark_wrapper(tmp, "from-settings")
            write_settings(tmp, python)
            client.reset_worker()
            result = client.evaluate(
                "import os; os.environ.get('LIBREPYCALC_INTERPRETER_MARK', '')",
                user_installation=tmp,
            )
            self.assertTrue(result["ok"], result)
            self.assertEqual(result["value"], "from-settings")

    def test_invalid_python_path_falls_back_and_explicit_python_wins(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_settings(tmp, tmp)
            client.reset_worker()
            result = client.evaluate(
                "import sys; sys.executable",
                user_installation=tmp,
            )
            self.assertTrue(result["ok"], result)
            self.assertTrue(os.path.samefile(result["value"], client.find_python()))
            marked = _mark_wrapper(tmp, "explicit")
            chosen = client.evaluate(
                "import os; os.environ.get('LIBREPYCALC_INTERPRETER_MARK', '')",
                python=marked,
                user_installation=tmp,
            )
            self.assertEqual(chosen["value"], "explicit")

    def test_broken_settings_fall_back_and_env_profile_is_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = settings_file(tmp)
            path.parent.mkdir(parents=True)
            path.write_text("{", encoding="utf-8")
            client.reset_worker()
            broken = client.evaluate("1 + 1", user_installation=tmp)
            self.assertEqual(broken["value"], 2)
            write_settings(tmp, _mark_wrapper(tmp, "from-env"))
            os.environ["LIBREPYCALC_USER_INSTALLATION"] = tmp
            client.reset_worker()
            result = client.evaluate(
                "import os; os.environ.get('LIBREPYCALC_INTERPRETER_MARK', '')"
            )
            self.assertEqual(result["value"], "from-env")

    def test_profile_can_point_at_a_virtualenv(self):
        venv = Path.home() / ".venvs" / "librepycalc" / "bin" / "python"
        if not venv.is_file():
            self.skipTest("scientific virtualenv is not installed")
        with tempfile.TemporaryDirectory() as tmp:
            write_settings(tmp, str(venv))
            client.reset_worker()
            result = client.evaluate("import pandas\npandas.__name__", user_installation=tmp)
            self.assertEqual(result["value"], "pandas", result)
            which = client.evaluate("import sys\nsys.executable", user_installation=tmp)
            self.assertTrue(os.path.samefile(which["value"], str(venv)))


def _mark_wrapper(directory, mark):
    path = Path(directory) / "python-{0}".format(mark)
    quoted_mark = mark.replace("'", "'\\''")
    executable = sys.executable.replace("'", "'\\''")
    path.write_text(
        "#!/bin/sh\nexport LIBREPYCALC_INTERPRETER_MARK='{0}'\nexec '{1}' \"$@\"\n".format(
            quoted_mark,
            executable,
        ),
        encoding="utf-8",
    )
    path.chmod(0o755)
    return str(path)
