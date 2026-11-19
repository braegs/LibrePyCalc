"""Headless soffice tests start in stage 2.

The runner is here so later stages add cases beside this skip instead of
inventing a second harness. Stage 1 does not launch LibreOffice.
"""

from __future__ import annotations

import shutil
import unittest


class SofficeSkeletonTest(unittest.TestCase):
    def test_headless_install_is_deferred(self):
        if shutil.which("soffice") or shutil.which("libreoffice"):
            self.skipTest(
                "soffice is installed; stage 1 does not install the placeholder "
                "or evaluate a formula. Stage 2 uses a throwaway UserInstallation."
            )
        self.skipTest(
            "soffice is not on PATH. Install LibreOffice before running stage 2 "
            "headless tests."
        )
