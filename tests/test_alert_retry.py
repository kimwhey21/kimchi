"""운영 알림은 연결이 끊겨도 다시 보낸다(2026-12-15) — 실제로 보내지 않는다(requests.post를 가로챈다)."""
import os
import unittest
from unittest import mock

import requests

from src import alert


class AlertRetryTest(unittest.TestCase):
    def setUp(self):
        self.env = mock.patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "t", "TELEGRAM_ADMIN_CHAT_ID": "1"})
        self.env.start()
        self.guard = mock.patch("src.live_guard.blocked", return_value=False)
        self.guard.start()
        self.sleep = mock.patch.object(alert.time, "sleep")
        self.sleep.start()

    def tearDown(self):
        mock.patch.stopall()

    @staticmethod
    def reply(status, ok):
        r = mock.Mock(status_code=status, text="{}")
        r.json.return_value = {"ok": ok}
        return r

    def test_connection_reset_is_retried(self):
        with mock.patch.object(alert.requests, "post", side_effect=[requests.ConnectionError("reset"), self.reply(200, True)]) as post, \
                mock.patch("builtins.print"):
            self.assertTrue(alert.send("x", "fail"))
        self.assertEqual(post.call_count, 2)

    def test_rate_limit_and_server_errors_are_retried_then_give_up(self):
        with mock.patch.object(alert.requests, "post", side_effect=[self.reply(429, False), self.reply(502, False), self.reply(500, False)]) as post, \
                mock.patch("builtins.print"):
            self.assertFalse(alert.send("x", "fail"))
        self.assertEqual(post.call_count, 1 + len(alert.RETRY_DELAYS))

    def test_a_refusal_is_not_retried(self):
        with mock.patch.object(alert.requests, "post", return_value=self.reply(400, False)) as post, mock.patch("builtins.print"):
            self.assertFalse(alert.send("x", "fail"))
        self.assertEqual(post.call_count, 1)


if __name__ == "__main__":
    unittest.main()
