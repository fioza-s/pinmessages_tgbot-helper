"""Проверки логики: хранилище, разбор ссылок, группы и каналы.

Запуск: .venv\\Scripts\\python.exe -m unittest -v test_bot
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from aiogram.enums import ChatMemberStatus, ChatType
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import ChatMemberAdministrator, MessageOriginChannel

import handlers
import main
from links import ChatLink, parse_chat_link
from storage import KeepStore, StorageError

CHAT_ID = -1001234567890
CHANNEL_ID = -1001111111111
PUBLIC_CHANNEL_ID = -1005555555555
ADMIN_ID = 1
OTHER_USER_ID = 2
BOT_ID = 999


def command(args=None):
    return SimpleNamespace(args=args)


class StubMessage(SimpleNamespace):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.sent: list[str] = []

    async def reply(self, text, **kwargs):
        self.sent.append(text)

    async def answer(self, text, **kwargs):
        self.sent.append(text)


class FakeBot:
    def __init__(
        self,
        *,
        can_pin=True,
        can_edit_messages=True,
        admins=(ADMIN_ID,),
        missing=(),
        pin_error=None,
        store=None,
        chats=(),
    ):
        self.id = BOT_ID
        self.can_pin = can_pin
        self.can_edit_messages = can_edit_messages
        self.admins = set(admins)
        self.missing = set(missing)
        self.pin_error = pin_error
        self.store = store
        self.calls: list[tuple] = []
        self.chats = {chat.id: chat for chat in chats}
        self.username_index = {
            chat.username.lower(): chat for chat in chats if getattr(chat, "username", None)
        }

    async def me(self):
        return SimpleNamespace(id=self.id)

    async def get_chat_member(self, chat_id, user_id):
        if user_id == self.id:
            return ChatMemberAdministrator.model_construct(
                status=ChatMemberStatus.ADMINISTRATOR,
                can_pin_messages=self.can_pin,
                can_edit_messages=self.can_edit_messages,
            )
        status = ChatMemberStatus.ADMINISTRATOR if user_id in self.admins else ChatMemberStatus.MEMBER
        return SimpleNamespace(status=status)

    async def get_chat(self, chat_id):
        if isinstance(chat_id, str) and chat_id.startswith("@"):
            chat = self.username_index.get(chat_id[1:].lower())
        else:
            chat = self.chats.get(chat_id)
        if chat is None:
            raise TelegramBadRequest(method=object(), message="Bad Request: chat not found")
        return chat

    async def pin_chat_message(self, chat_id, message_id, disable_notification=False):
        if message_id in self.missing:
            raise TelegramBadRequest(method=object(), message="Bad Request: message to pin not found")
        if self.pin_error is not None:
            raise TelegramBadRequest(method=object(), message=self.pin_error)
        self.calls.append(("pin", chat_id, message_id, disable_notification))

    async def unpin_chat_message(self, chat_id, message_id):
        self.calls.append(("unpin", chat_id, message_id))

    async def unpin_all_chat_messages(self, chat_id):
        self.calls.append(("unpin_all", chat_id))

    async def send_message(self, chat_id, text):
        self.calls.append(("send", chat_id, text))


def make_chat(chat_type=ChatType.SUPERGROUP, username=None, chat_id=CHAT_ID):
    return SimpleNamespace(id=chat_id, type=chat_type, username=username)


def make_channel(chat_id=CHANNEL_ID, username=None, title="Мой канал"):
    return SimpleNamespace(id=chat_id, type=ChatType.CHANNEL, title=title, username=username)


def make_message(text="/keep", reply=None, user_id=ADMIN_ID, chat=None):
    return StubMessage(
        message_id=500,
        chat=chat or make_chat(),
        from_user=SimpleNamespace(id=user_id),
        sender_chat=None,
        reply_to_message=reply,
        text=text,
    )


def make_pm(reply=None, user_id=ADMIN_ID):
    """Сообщение в личке с ботом."""
    return StubMessage(
        message_id=900,
        chat=SimpleNamespace(id=user_id, type=ChatType.PRIVATE, username=None),
        from_user=SimpleNamespace(id=user_id),
        sender_chat=None,
        reply_to_message=reply,
        text="/keep",
    )


def make_forwarded(chat, message_id):
    """Пересланный в личку пост канала."""
    return SimpleNamespace(forward_origin=MessageOriginChannel.model_construct(chat=chat, message_id=message_id))


def make_post(message_id=42, from_user_id=ADMIN_ID):
    return SimpleNamespace(message_id=message_id, from_user=SimpleNamespace(id=from_user_id))


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "data" / "kept.json"

    def test_add_remove_and_persist(self):
        store = KeepStore(self.path)
        self.assertEqual(store.kept_ids(CHAT_ID), [])
        self.assertTrue(store.add_kept(CHAT_ID, 10))
        self.assertFalse(store.add_kept(CHAT_ID, 10))
        self.assertTrue(store.add_kept(CHAT_ID, 11))
        self.assertEqual(store.kept_ids(CHAT_ID), [10, 11])

        reloaded = KeepStore(self.path)
        self.assertEqual(reloaded.kept_ids(CHAT_ID), [10, 11])
        self.assertTrue(reloaded.is_kept(CHAT_ID, 11))
        self.assertTrue(reloaded.remove_kept(CHAT_ID, 10))
        self.assertFalse(reloaded.remove_kept(CHAT_ID, 10))
        self.assertEqual(KeepStore(self.path).kept_ids(CHAT_ID), [11])

        other_chat = -1009999999999
        reloaded.add_kept(other_chat, 5)
        self.assertEqual(reloaded.kept_ids(other_chat), [5])
        self.assertEqual(reloaded.kept_ids(CHAT_ID), [11])

        reloaded.remove_kept(CHAT_ID, 11)
        reloaded.remove_kept(other_chat, 5)
        self.assertIn('"chats": {}', self.path.read_text(encoding="utf-8"))

    def test_corrupted_file_is_not_silently_ignored(self):
        self.path.parent.mkdir(parents=True)
        for broken in ("{не json", "[]", '{"chats": []}', '{"chats": {"-100": ["x"]}}', '{"chats": {"-100": [1.5]}}'):
            self.path.write_text(broken, encoding="utf-8")
            with self.assertRaises(StorageError, msg=broken):
                KeepStore(self.path)

    def test_failed_write_keeps_previous_state(self):
        store = KeepStore(self.path)
        store.add_kept(CHAT_ID, 10)
        self.path.unlink()
        self.path.mkdir()  # теперь по пути файла каталог — запись не удастся
        with self.assertRaises(StorageError):
            store.add_kept(CHAT_ID, 11)
        self.assertEqual(store.kept_ids(CHAT_ID), [10])
        self.assertEqual(list(self.path.parent.glob("*.tmp")), [])


class LinkTests(unittest.TestCase):
    def test_message_link(self):
        self.assertEqual(handlers._message_link(-1001234567890, None, 42), "https://t.me/c/1234567890/42")
        self.assertEqual(handlers._message_link(-1001234567890, "mychat", 42), "https://t.me/mychat/42")
        self.assertIsNone(handlers._message_link(-123456, None, 42))

    def test_parse_public_and_private_links(self):
        self.assertEqual(parse_chat_link("https://t.me/mychan/42"), ChatLink(username="mychan", message_id=42))
        self.assertEqual(parse_chat_link("t.me/mychan/42"), ChatLink(username="mychan", message_id=42))
        self.assertEqual(parse_chat_link("https://t.me/mychan/42?single"), ChatLink(username="mychan", message_id=42))
        self.assertEqual(parse_chat_link("https://t.me/mychan"), ChatLink(username="mychan"))
        self.assertEqual(parse_chat_link("@mychan"), ChatLink(username="mychan"))
        self.assertEqual(parse_chat_link("https://t.me/c/1234567890/77"), ChatLink(chat_id=-1001234567890, message_id=77))
        self.assertEqual(parse_chat_link("t.me/c/1234567890/77/"), ChatLink(chat_id=-1001234567890, message_id=77))
        self.assertEqual(parse_chat_link("-1001234567890"), ChatLink(chat_id=-1001234567890))

    def test_parse_rejects_non_links(self):
        for bad in (
            None,
            "",
            "привет",
            "https://example.com/mychan/42",
            "https://t.me/+invitehash",
            "https://t.me/mychan/abc",
            "https://t.me/mychan/0",
            "https://t.me/c/abc/42",
            "https://t.me/c/1234567890/42/43",
            "@x",
        ):
            with self.subTest(bad=bad):
                self.assertIsNone(parse_chat_link(bad))


class HandlerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = KeepStore(Path(self.tmp.name) / "kept.json")

    async def test_keep_pins_and_adds_to_favorites(self):
        bot = FakeBot(store=self.store)
        message = make_message(reply=make_post(42))
        await handlers.cmd_keep(message, command(), bot, self.store)
        self.assertEqual(self.store.kept_ids(CHAT_ID), [42])
        self.assertEqual(bot.calls, [("pin", CHAT_ID, 42, True)])
        self.assertIn("закреплено", message.sent[-1])
        self.assertIn("избранное", message.sent[-1])

        again = make_message(reply=make_post(42))
        await handlers.cmd_keep(again, command(), bot, self.store)
        self.assertEqual(bot.calls[-1], ("pin", CHAT_ID, 42, True))
        self.assertIn("уже в избранном", again.sent[-1])

    async def test_keep_accepts_already_pinned_message(self):
        bot = FakeBot(store=self.store, pin_error="Bad Request: message is already pinned")
        message = make_message(reply=make_post(42))
        await handlers.cmd_keep(message, command(), bot, self.store)
        self.assertEqual(self.store.kept_ids(CHAT_ID), [42])
        self.assertIn("закреплено", message.sent[-1])

    async def test_keep_rolls_back_when_pin_fails(self):
        bot = FakeBot(store=self.store, pin_error="Bad Request: not enough rights to pin a message")
        message = make_message(reply=make_post(42))
        await handlers.cmd_keep(message, command(), bot, self.store)
        self.assertEqual(self.store.kept_ids(CHAT_ID), [])
        self.assertEqual(bot.calls, [])
        self.assertIn("Не удалось закрепить", message.sent[-1])

    async def test_basic_group_admin_can_keep_without_pin_flag(self):
        # В обычной группе права can_pin_messages у администратора нет, но закреплять он может.
        bot = FakeBot(can_pin=False, store=self.store)
        message = make_message(reply=make_post(42), chat=make_chat(ChatType.GROUP))
        await handlers.cmd_keep(message, command(), bot, self.store)
        self.assertEqual(self.store.kept_ids(CHAT_ID), [42])
        self.assertEqual(bot.calls, [("pin", CHAT_ID, 42, True)])

    async def test_keep_permissions_and_hints(self):
        message = make_message(reply=make_post(42), user_id=OTHER_USER_ID)
        await handlers.cmd_keep(message, command(), FakeBot(store=self.store), self.store)
        self.assertIn("только администраторам", message.sent[-1])
        self.assertEqual(self.store.kept_ids(CHAT_ID), [])

        no_reply = make_message(reply=None)
        await handlers.cmd_keep(no_reply, command(), FakeBot(store=self.store), self.store)
        self.assertIn("ответьте", no_reply.sent[-1].lower())

        about_bot = make_message(reply=make_post(7, from_user_id=BOT_ID))
        await handlers.cmd_keep(about_bot, command(), FakeBot(store=self.store), self.store)
        self.assertEqual(self.store.kept_ids(CHAT_ID), [])

        no_rights_bot = FakeBot(can_pin=False, store=self.store)
        no_rights = make_message(reply=make_post(42))
        await handlers.cmd_keep(no_rights, command(), no_rights_bot, self.store)
        self.assertIn("администратором", no_rights.sent[-1])
        self.assertEqual(self.store.kept_ids(CHAT_ID), [])
        self.assertEqual(no_rights_bot.calls, [])

    async def test_unkeep_removes_and_unpins(self):
        self.store.add_kept(CHAT_ID, 42)
        bot = FakeBot(store=self.store)
        message = make_message(reply=make_post(42))
        await handlers.cmd_unkeep(message, command(), bot, self.store)
        self.assertEqual(self.store.kept_ids(CHAT_ID), [])
        self.assertEqual(bot.calls, [("unpin", CHAT_ID, 42)])

        stranger = make_message(reply=make_post(43))
        await handlers.cmd_unkeep(stranger, command(), bot, self.store)
        self.assertIn("Открепил", stranger.sent[-1])
        self.assertEqual(bot.calls[-1], ("unpin", CHAT_ID, 43))

    async def test_sync_unpins_all_and_repins_favorites(self):
        for message_id in (42, 43, 44):
            self.store.add_kept(CHAT_ID, message_id)
        bot = FakeBot(store=self.store, missing=(43,))
        message = make_message(text="/sync")
        await handlers.cmd_sync(message, command(), bot, self.store)
        self.assertEqual(
            bot.calls,
            [("unpin_all", CHAT_ID), ("pin", CHAT_ID, 42, True), ("pin", CHAT_ID, 44, True)],
        )
        self.assertEqual(self.store.kept_ids(CHAT_ID), [42, 44])
        self.assertIn("Оставлено закреплёнными: <b>2</b> из 3", message.sent[-1])
        self.assertIn("Не найдены", message.sent[-1])
        self.assertIn("43", message.sent[-1])

    async def test_sync_with_empty_list_and_denials(self):
        bot = FakeBot(store=self.store)
        message = make_message(text="/sync")
        await handlers.cmd_sync(message, command(), bot, self.store)
        self.assertEqual(bot.calls, [("unpin_all", CHAT_ID)])
        self.assertIn("Список избранного был пуст", message.sent[-1])

        denied_bot = FakeBot(can_pin=False, store=self.store)
        denied = make_message(text="/sync", user_id=OTHER_USER_ID)
        await handlers.cmd_sync(denied, command(), denied_bot, self.store)
        self.assertIn("только администраторам", denied.sent[-1])
        self.assertEqual(denied_bot.calls, [])

    async def test_list_shows_links(self):
        self.store.add_kept(CHAT_ID, 42)
        message = make_message(text="/list")
        await handlers.cmd_list(message, command(), FakeBot(store=self.store), self.store)
        self.assertIn("https://t.me/c/1234567890/42", message.sent[-1])

        public_chat_id = -1005555555555
        self.store.add_kept(public_chat_id, 7)
        public = make_message(text="/list", chat=make_chat(chat_id=public_chat_id, username="mychat"))
        await handlers.cmd_list(public, command(), FakeBot(store=self.store), self.store)
        self.assertIn("https://t.me/mychat/7", public.sent[-1])

        empty = make_message(text="/list", chat=make_chat(chat_id=-1007777777777))
        await handlers.cmd_list(empty, command(), FakeBot(store=self.store), self.store)
        self.assertIn("пуст", empty.sent[-1])


class ChannelTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = KeepStore(Path(self.tmp.name) / "kept.json")
        self.private_channel = make_channel(CHANNEL_ID)
        self.public_channel = make_channel(PUBLIC_CHANNEL_ID, username="mychan", title="Мой канал")
        self.bot = FakeBot(store=self.store, chats=[self.private_channel, self.public_channel])

    async def test_keep_by_public_post_link(self):
        message = make_pm()
        await handlers.cmd_keep(message, command("https://t.me/mychan/42"), self.bot, self.store)
        self.assertEqual(self.store.kept_ids(PUBLIC_CHANNEL_ID), [42])
        self.assertEqual(self.bot.calls, [("pin", PUBLIC_CHANNEL_ID, 42, True)])
        self.assertIn("закреплено", message.sent[-1])
        self.assertIn("избранное", message.sent[-1])

    async def test_keep_by_private_link_and_forwarded_post(self):
        via_link = make_pm()
        await handlers.cmd_keep(via_link, command("t.me/c/1111111111/77"), self.bot, self.store)
        self.assertEqual(self.store.kept_ids(CHANNEL_ID), [77])

        forwarded = make_pm(reply=make_forwarded(self.private_channel, 78))
        await handlers.cmd_keep(forwarded, command(), self.bot, self.store)
        self.assertEqual(self.store.kept_ids(CHANNEL_ID), [77, 78])
        self.assertEqual(
            self.bot.calls,
            [("pin", CHANNEL_ID, 77, True), ("pin", CHANNEL_ID, 78, True)],
        )
        self.assertIn("закреплено", forwarded.sent[-1])
        self.assertIn("избранное", forwarded.sent[-1])

    async def test_keep_requires_post_link_not_just_channel(self):
        message = make_pm()
        await handlers.cmd_keep(message, command("@mychan"), self.bot, self.store)
        self.assertEqual(self.store.kept_ids(PUBLIC_CHANNEL_ID), [])
        self.assertEqual(self.bot.calls, [])
        self.assertIn("Нужна ссылка на конкретный пост", message.sent[-1])

        no_args = make_pm()
        await handlers.cmd_keep(no_args, command(), self.bot, self.store)
        self.assertEqual(self.bot.calls, [])
        self.assertIn("/keep https://t.me/", no_args.sent[-1])

    async def test_channel_permissions(self):
        # Не администратор канала.
        stranger = make_pm(user_id=OTHER_USER_ID)
        await handlers.cmd_keep(stranger, command("https://t.me/mychan/42"), self.bot, self.store)
        self.assertEqual(self.store.kept_ids(PUBLIC_CHANNEL_ID), [])
        self.assertIn("только его администраторы", stranger.sent[-1])

        # У бота нет права «Редактировать сообщения» — в канале оно нужно для закрепления.
        weak_bot = FakeBot(store=self.store, chats=[self.public_channel], can_edit_messages=False)
        message = make_pm()
        await handlers.cmd_keep(message, command("https://t.me/mychan/42"), weak_bot, self.store)
        self.assertEqual(self.store.kept_ids(PUBLIC_CHANNEL_ID), [])
        self.assertEqual(weak_bot.calls, [])
        self.assertIn("Редактировать сообщения", message.sent[-1])

    async def test_unknown_channel_and_non_channel_link(self):
        message = make_pm()
        await handlers.cmd_keep(message, command("https://t.me/nosuchchan/1"), self.bot, self.store)
        self.assertIn("Не нашёл канал", message.sent[-1])

        group = make_chat(ChatType.SUPERGROUP, username="mygroup", chat_id=-1009999999999)
        bot = FakeBot(store=self.store, chats=[group])
        not_channel = make_pm()
        await handlers.cmd_keep(not_channel, command("https://t.me/mygroup/1"), bot, self.store)
        self.assertIn("Это не канал", not_channel.sent[-1])
        self.assertEqual(bot.calls, [])

    async def test_unkeep_in_channel(self):
        self.store.add_kept(PUBLIC_CHANNEL_ID, 42)
        message = make_pm()
        await handlers.cmd_unkeep(message, command("https://t.me/mychan/42"), self.bot, self.store)
        self.assertEqual(self.store.kept_ids(PUBLIC_CHANNEL_ID), [])
        self.assertEqual(self.bot.calls, [("unpin", PUBLIC_CHANNEL_ID, 42)])

    async def test_list_and_sync_in_channel(self):
        self.store.add_kept(PUBLIC_CHANNEL_ID, 42)
        self.store.add_kept(PUBLIC_CHANNEL_ID, 43)

        list_msg = make_pm()
        await handlers.cmd_list(list_msg, command("https://t.me/mychan"), self.bot, self.store)
        self.assertIn("Мой канал", list_msg.sent[-1])
        self.assertIn("https://t.me/mychan/42", list_msg.sent[-1])

        sync_msg = make_pm()
        await handlers.cmd_sync(sync_msg, command("@mychan"), self.bot, self.store)
        self.assertEqual(
            self.bot.calls,
            [
                ("unpin_all", PUBLIC_CHANNEL_ID),
                ("pin", PUBLIC_CHANNEL_ID, 42, True),
                ("pin", PUBLIC_CHANNEL_ID, 43, True),
            ],
        )
        self.assertEqual(self.store.kept_ids(PUBLIC_CHANNEL_ID), [42, 43])
        self.assertIn("Канал «Мой канал»", sync_msg.sent[-1])
        self.assertIn("Оставлено закреплёнными: <b>2</b> из 2", sync_msg.sent[-1])

    async def test_channel_welcome_is_sent_to_admin_in_pm(self):
        event = SimpleNamespace(
            chat=self.public_channel,
            from_user=SimpleNamespace(id=ADMIN_ID, is_bot=False),
            old_chat_member=SimpleNamespace(status=ChatMemberStatus.LEFT),
            new_chat_member=SimpleNamespace(status=ChatMemberStatus.ADMINISTRATOR),
        )
        bot = FakeBot(store=self.store, chats=[self.public_channel])
        await handlers.on_my_chat_member(event, bot)
        self.assertEqual(len(bot.calls), 1)
        method, target, text = bot.calls[0]
        self.assertEqual((method, target), ("send", ADMIN_ID))
        self.assertIn("Мой канал", text)
        self.assertIn("/keep", text)

        weak_bot = FakeBot(store=self.store, chats=[self.public_channel], can_edit_messages=False)
        await handlers.on_my_chat_member(event, weak_bot)
        self.assertIn("Редактировать сообщения", weak_bot.calls[0][2])


class SettingsTests(unittest.TestCase):
    def test_save_token_keeps_other_settings(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = Path(tmp) / ".env"
            env.write_text("LOG_LEVEL=DEBUG\nBOT_TOKEN=old\nDATA_PATH=x.json\n", encoding="utf-8")
            main._save_token(env, "123:abc")
            lines = env.read_text(encoding="utf-8").splitlines()
            self.assertEqual(lines[0], "BOT_TOKEN=123:abc")
            self.assertEqual(lines.count("BOT_TOKEN=123:abc"), 1)
            self.assertIn("LOG_LEVEL=DEBUG", lines)
            self.assertIn("DATA_PATH=x.json", lines)
            self.assertNotIn("BOT_TOKEN=old", lines)

            fresh = Path(tmp) / "fresh.env"
            main._save_token(fresh, "456:def")
            self.assertEqual(fresh.read_text(encoding="utf-8"), "BOT_TOKEN=456:def\n")

    def test_frozen_in_program_files_stores_data_in_localappdata(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            pf = tmp_path / "PF"
            exe = pf / "pinhelper" / "pinhelper.exe"
            exe.parent.mkdir(parents=True)
            exe.write_bytes(b"")
            portable = tmp_path / "portable" / "pinhelper.exe"
            portable.parent.mkdir(parents=True)
            portable.write_bytes(b"")
            local = tmp_path / "local"
            env = {"ProgramFiles": str(pf), "ProgramFiles(x86)": str(pf), "LOCALAPPDATA": str(local)}
            saved_env = {k: os.environ.get(k) for k in env}
            old_frozen = getattr(sys, "frozen", None)
            old_exe = sys.executable
            try:
                os.environ.update(env)
                sys.frozen = True

                sys.executable = str(exe)
                base = main._resolve_base_dir()
                self.assertEqual(base, local / "pinhelper")
                self.assertTrue(base.is_dir())

                sys.executable = str(portable)
                self.assertEqual(main._resolve_base_dir(), portable.parent)
            finally:
                sys.executable = old_exe
                if old_frozen is None:
                    del sys.frozen
                else:
                    sys.frozen = old_frozen
                for key, value in saved_env.items():
                    if value is None:
                        os.environ.pop(key, None)
                    else:
                        os.environ[key] = value


class ThemeTests(unittest.TestCase):
    def test_theme_is_saved_and_invalid_value_falls_back(self):
        import gui

        old_path = gui.THEME_PATH
        with tempfile.TemporaryDirectory() as tmp:
            gui.THEME_PATH = Path(tmp) / "data" / "ui.json"
            try:
                self.assertEqual(gui.read_theme(), "dark")
                gui.save_theme("light")
                self.assertEqual(gui.read_theme(), "light")
                gui.save_theme("newyear")
                self.assertEqual(gui.read_theme(), "newyear")
                gui.THEME_PATH.write_text("{broken", encoding="utf-8")
                self.assertEqual(gui.read_theme(), "dark")
                gui.THEME_PATH.write_text('{"theme": "unknown"}', encoding="utf-8")
                self.assertEqual(gui.read_theme(), "dark")
            finally:
                gui.THEME_PATH = old_path


class ShortcutPlacementTests(unittest.TestCase):
    def test_shortcut_goes_to_free_cell_below_last_icon(self):
        import gui

        # Две колонки по три ряда: первая заполнена, во второй один значок.
        others = [(16, 2), (16, 95), (16, 188), (92, 2)]
        self.assertEqual(gui._pick_free_cell(others, 76, 93, 16, 2, 16 + 76 * 2 + 10, 2 + 93 * 3 + 10), (92, 95))
        # Пустое место в середине колонки не занимается, пока есть место ниже.
        others = [(16, 2), (16, 188), (92, 2)]
        self.assertEqual(gui._pick_free_cell(others, 76, 93, 16, 2, 1920, 1032), (16, 281))
        # Сетка заполнена целиком.
        others = [(16 + c * 76, 2 + r * 93) for c in range(2) for r in range(2)]
        self.assertIsNone(gui._pick_free_cell(others, 76, 93, 16, 2, 16 + 76 * 2 + 10, 2 + 93 * 2 + 10))
        self.assertIsNone(gui._pick_free_cell([], 76, 93, 16, 2, 1920, 1032))


if __name__ == "__main__":
    unittest.main()
