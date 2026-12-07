
import json
import io
import os
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import bot
import services
import state


class BotChecks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)

        env = patch.dict(os.environ, {
            "DATA_DIR": tmp.name,
            "OWNER_ID": "777",
            "JAMENDO_CLIENT_ID": ""
        })
        env.start()
        self.addCleanup(env.stop)

        state.init()
        bot.sessions.clear()
        self.telegram = MagicMock()

    def message(self, text, uid=1):
        bot.dispatch(
            self.telegram,
            SimpleNamespace(
                chat=SimpleNamespace(type="private"),
                from_user=SimpleNamespace(id=uid, is_bot=False),
                text=text
            )
        )

    def test_consent_and_memory(self):
        self.message("hello")
        self.assertIsNone(state.profile(1))

        self.message("فارسی ✓")
        self.message("/remember پاسخ کوتاه")
        self.assertEqual(state.profile(1), ("fa", "پاسخ کوتاه"))

        self.message("English ✓")
        self.assertEqual(state.profile(1), ("en", "پاسخ کوتاه"))

        self.message("/forget")
        self.assertEqual(state.profile(1)[1], "")

        self.message("/erase")
        self.assertIsNone(state.profile(1))

    def test_all_eight_buttons_both_languages(self):
        for i, choice in enumerate(("فارسی ✓", "English ✓")):
            self.message(choice)

            markup = self.telegram.send_message.call_args.kwargs["reply_markup"]
            labels = [
                b["text"]
                for row in json.loads(markup.to_json())["keyboard"]
                for b in row
            ]

            self.assertEqual(len(set(labels)), 8)

            for mode, label in zip(bot.MODES, labels):
                self.message(label)
                self.assertEqual(bot.sessions[1]["mode"], mode)
                self.assertEqual(
                    self.telegram.send_message.call_args.args[1],
                    bot.MODES[mode][2 + i]
                )

    def test_atomic_quota_and_owner(self):
        with ThreadPoolExecutor(8) as pool:
            total = sum(
                pool.map(
                    lambda _: state.reserve(1, "2026-12-03"),
                    range(65)
                )
            )

        self.assertEqual(total, 50)
        self.assertTrue(state.reserve(1, "2026-12-04"))
        self.assertTrue(
            all(
                state.reserve(777, "2026-12-04")
                for _ in range(55)
            )
        )

        self.assertTrue(state.claim("2026-12-04"))
        self.assertFalse(state.claim("2026-12-04"))

        
    def test_music_unavailable_without_catalog_or_jamendo(self):
        self.message("English ✓")
        self.message("/musicsearch DANABOT AI")

        self.telegram.send_audio.assert_not_called()
        self.assertIn(
            "No authorized audio file found.",
            self.telegram.send_message.call_args.args[1]
        )

    def test_music_sends_found_track(self):
        self.message("English ✓")

        audio = io.BytesIO(b"ID3-test-audio")
        audio.name = "test.mp3"

        with patch.object(
            services,
            "song",
            return_value=(
                "Test Track",
                "Test Artist",
                "Test credit",
                audio
            )
        ):
            self.message("/music Test Track")

        self.telegram.send_audio.assert_called_once()
        args = self.telegram.send_audio.call_args

        self.assertEqual(args.args[0], 1)
        self.assertEqual(args.kwargs["title"], "Test Track")
        self.assertEqual(args.kwargs["performer"], "Test Artist")
        self.assertEqual(args.kwargs["caption"], "Test credit")
        self.assertTrue(audio.closed)

    def test_chat_modes_image_and_web(self):
        self.message("English ✓")

        with patch.object(
            services, "chat", return_value="answer"
        ), patch.object(
            services, "needs_web", return_value=False
        ), patch.object(
            services, "picture", return_value=io.BytesIO(b"photo")
        ), patch.object(
            services, "research", return_value="source-based answer"
        ) as research:

            for command in (
                "ask", "ai", "game", "tasks",
                "idea", "info", "translate"
            ):
                self.message("/" + command + " Hello")
                self.assertEqual(
                    self.telegram.send_message.call_args.args[1],
                    "answer"
                )

            self.message("/draw sunset")
            self.telegram.send_photo.assert_called_once()

            self.message("/web robots")
            self.message("/research robots")

            self.assertEqual(
                research.call_args.args[:3],
                ("robots", "en", True)
            )

            with patch.object(services, "needs_web", return_value=True):
                self.message("/ask latest news")
                self.assertEqual(research.call_count, 3)

    def test_clearall_deletes_recent_messages(self):
        self.message("فارسی ✓")

        now = int(time.time())

        state.track_message(1, 101, now)
        state.track_message(1, 102, now - 3600)
        state.track_message(1, 103, now - 49 * 3600)

        self.message("/clearall")

        deleted_ids = [
            call.args[1]
            for call in self.telegram.delete_message.call_args_list
        ]

        self.assertIn(101, deleted_ids)
        self.assertIn(102, deleted_ids)
        self.assertNotIn(103, deleted_ids)

        self.telegram.send_message.assert_called()
        self.assertEqual(state.recent_messages(1, 0), [])

    def test_clearall_handles_delete_errors(self):
        self.message("English ✓")

        now = int(time.time())
        state.track_message(1, 201, now)
        state.track_message(1, 202, now)

        self.telegram.delete_message.side_effect = [
            None,
            Exception("Telegram delete failed")
        ]

        self.message("/clearall")

        self.telegram.delete_message.assert_any_call(1, 201)
        self.telegram.delete_message.assert_any_call(1, 202)

        confirmation = self.telegram.send_message.call_args.args[1]
        self.assertIn("Deleted 1", confirmation)
        self.assertIn("Could not delete: 1", confirmation)


if __name__ == "__main__":
    unittest.main()
