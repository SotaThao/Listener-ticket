"""telegram_user.py against the real Telethon, without any network: what the library offers and what its session file keeps.

The behaviour of the program is tested in telegram-gate.test.mjs with a Telethon of the tests. Here is only what that one
cannot prove. Skipped where Telethon is not installed.
"""
import asyncio
import datetime
import importlib.util
import inspect
import os
import sys
import tempfile
import unittest
from pathlib import Path

try:
    import telethon
    from telethon import errors
    from telethon.tl import types
except ImportError:
    telethon = None

sys.dont_write_bytecode = True
SPEC = importlib.util.spec_from_file_location("telegram_user", Path(__file__).resolve().parents[1] / "channels" / "telegram_user.py")
program = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(program)

GROUP, OTHER, ME = 1000000001, 1000000002, 700100
marked = lambda channel: program.CHANNEL_BASE - channel


@unittest.skipUnless(telethon, "needs Telethon")
class RealLibraryTests(unittest.TestCase):
    def test_every_error_the_program_names_exists(self):
        names = {*program.LOGIN, *program.LOST, "FloodWaitError", "SlowModeWaitError", "PeerFloodError", "SessionPasswordNeededError", "MessageIdInvalidError"}
        self.assertEqual([name for name in sorted(names) if not hasattr(errors, name)], [])
        for name in ("FloodWaitError", "SlowModeWaitError"):
            self.assertEqual(program.seconds_of(getattr(errors, name)(request=None, capture=7)), 7)
        self.assertEqual(errors.ChatWriteForbiddenError(request=None).code, 403)

    def test_the_session_file_keeps_the_login_and_no_people(self):
        with tempfile.TemporaryDirectory() as folder:
            session = program.make_session(Path(folder) / "phien", lambda chat: chat in (marked(GROUP), ME))
            user = lambda id, name: types.User(id=id, access_hash=id * 3, first_name=name, username="ten_" + name, phone="84900000000")
            chat = lambda id, title: types.Channel(id=id, title=title, photo=types.ChatPhotoEmpty(), date=None, access_hash=id * 3, megagroup=True)
            session.process_entities(types.contacts.ResolvedPeer(None, [user(ME, "Chu"), user(555001, "Rieng")], [chat(GROUP, "Nhom"), chat(OTHER, "La")]))
            session.process_entities(types.contacts.ResolvedPeer(None, [types.InputPeerUser(0, ME)], []))
            state = types.updates.State(5, 0, datetime.datetime.now(datetime.timezone.utc), 1, 0)
            for id in (0, GROUP, OTHER):
                session.set_update_state(id, state)
            session.save()
            rows = session._conn.execute("SELECT id, hash, username, phone, name FROM entities ORDER BY id").fetchall()
            self.assertEqual(rows, [(marked(GROUP), GROUP * 3, None, None, None), (0, ME, None, None, None), (ME, ME * 3, None, None, None)])
            self.assertEqual(sorted(id for id, _ in session.get_update_states()), [0, GROUP])
            self.assertEqual(session.get_input_entity(marked(GROUP)).access_hash, GROUP * 3)
            session.close()
            raw = b"".join(file.read_bytes() for file in Path(folder).iterdir())
            for text in (b"Rieng", b"Nhom", b"84900000000", b"ten_"):
                self.assertNotIn(text, raw)

    def test_the_client_takes_every_option_and_never_waits_by_itself(self):
        async def make():
            with tempfile.TemporaryDirectory() as folder:
                client = program.make_client(Path(folder) / "phien", 1, "a" * 32, catch_up=True, sequential_updates=True,
                                             connection_retries=-1, retry_delay=5, auto_reconnect=True)
                self.assertEqual(client.flood_sleep_threshold, 0)
                client.session.close()
                login = program.make_client(Path(folder) / "moi", 1, "a" * 32, receive_updates=False, connection_retries=2)
                login.session.close()
                if os.name == "posix":
                    self.assertTrue((Path(folder) / "phien.session").exists())
        asyncio.run(make())
        wanted = {"send_message": {"reply_to", "parse_mode", "link_preview"}, "sign_in": {"phone", "code", "password", "phone_code_hash"},
                  "get_messages": set(), "download_media": {"file"}, "run_until_disconnected": set(), "log_out": set(), "get_dialogs": set(), "get_input_entity": set()}
        for name, options in wanted.items():
            self.assertLessEqual(options, set(inspect.signature(getattr(telethon.TelegramClient, name)).parameters), name)

    def test_messages_of_the_library_are_read_as_the_program_expects(self):
        def event(chat, sender, **more):
            message = types.Message(id=9, peer_id=chat, from_id=sender, date=None, message="Chào", **more)
            built = telethon.events.NewMessage.build(types.UpdateNewMessage(message, 1, 1), self_id=ME)
            return built
        got = event(types.PeerChannel(GROUP), types.PeerUser(4201), reply_to=types.MessageReplyHeader(reply_to_msg_id=5))
        self.assertEqual((got.chat_id, got.sender_id, got.message.raw_text, bool(got.out)), (marked(GROUP), 4201, "Chào", False))
        self.assertEqual(program.reply_of(got.message), "5")
        topic = event(types.PeerChannel(GROUP), types.PeerUser(4201), reply_to=types.MessageReplyHeader(reply_to_msg_id=1, forum_topic=True))
        self.assertIsNone(program.reply_of(topic.message))
        self.assertEqual(program.picture_of(got.message)[0], False)
        photo = types.MessageMediaPhoto(photo=types.Photo(id=1, access_hash=2, file_reference=b"", date=None, sizes=[types.PhotoSize("x", 10, 10, 321)], dc_id=2))
        self.assertEqual(program.picture_of(event(types.PeerChat(44), types.PeerUser(4201), media=photo).message), (True, 321))
        preview = types.MessageMediaWebPage(webpage=types.WebPageEmpty(id=1))
        self.assertEqual(program.picture_of(event(types.PeerChat(44), types.PeerUser(4201), media=preview).message)[0], False)


if __name__ == "__main__":
    unittest.main()
