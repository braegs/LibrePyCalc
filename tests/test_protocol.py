"""The agent envelope is stable before any command is implemented."""

from __future__ import annotations

import unittest

from librepycalc.core.protocol import (
    BAD_REQUEST,
    COMMANDS,
    OK,
    UNSUPPORTED,
    request,
    response,
)


class ProtocolTest(unittest.TestCase):
    def test_ok_response_has_no_error_object(self):
        body = response("abc", OK, result={"value": 1})
        self.assertEqual(
            body,
            {
                "id": "abc",
                "ok": True,
                "status": "ok",
                "code": 0,
                "result": {"value": 1},
            },
        )

    def test_error_response_names_the_status(self):
        body = response(None, BAD_REQUEST, message="missing cell")
        self.assertFalse(body["ok"])
        self.assertEqual(body["status"], "bad_request")
        self.assertEqual(body["code"], 1)
        self.assertEqual(body["error"], {"message": "missing cell"})

    def test_unknown_code_is_rejected(self):
        with self.assertRaises(ValueError):
            response("abc", 7)

    def test_request_rejects_unknown_commands(self):
        body = request("calc.export", {"path": "out.xlsx"}, command_id="1")
        self.assertEqual(body["command"], "calc.export")
        self.assertEqual(body["args"], {"path": "out.xlsx"})
        with self.assertRaises(ValueError):
            request("calc.delete_sheet")

    def test_command_list_covers_the_stage_plan(self):
        self.assertIn("calc.insert_python", COMMANDS)
        self.assertIn("membership.share_link", COMMANDS)
        self.assertEqual(UNSUPPORTED, 5)
