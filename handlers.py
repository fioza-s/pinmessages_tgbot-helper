"""Обработчики команд: избранное из закреплённых сообщений и открепление лишнего.

Бот сам ничего не закрепляет: сообщения закрепляет пользователь в Telegram,
а бот запоминает закреплённое в избранном и помогает убирать лишние закрепления.

Группы и супергруппы: команды отправляются прямо в чате, нужное сообщение
отмечается ответом на него. Каналы: команды отправляются боту в личку и
указывают на канал ссылкой или пересланным из канала постом.
"""

from __future__ import annotations

import logging
from html import escape

from aiogram import Bot, F, Router
from aiogram.enums import ChatMemberStatus, ChatType
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import (
    Chat,
    ChatMemberAdministrator,
    ChatMemberOwner,
    ChatMemberUpdated,
    Message,
    MessageOriginChannel,
)

from links import parse_chat_link
from storage import KeepStore, StorageError

logger = logging.getLogger(__name__)
router = Router(name="keep")

MAX_LISTED = 30

PRIVATE_START = (
    "Привет!😎\n"
    "— Я запоминаю закреплённые сообщения в избранном и помогаю убирать лишние закрепления. "
    "Сам ничего не закрепляю — закрепляете вы.\n\n"
    "<b>Группы и супергруппы</b>\n"
    "1. Добавьте меня в группу и выдайте админку с правом «Закреплять сообщения».\n"
    "2. Закрепите нужное сообщение сами — я автоматически добавлю его в избранное.\n"
    "3. <code>/unkeep</code> (ответом на сообщение) уберёт его из избранного и открепит, "
    "<code>/sync</code> снимет все закрепления (избранное останется).\n\n"
    "<b>Каналы</b>\n"
    "1. Добавьте меня в канал и выдайте админку с правом «Редактировать сообщения».\n"
    "2. Закрепите пост в канале сами — я запомню его в избранном.\n"
    "3. Команды в личке: <code>/sync https://t.me/имя_канала</code> снимет все закрепления, "
    "<code>/unkeep https://t.me/имя_канала/123</code> уберёт пост из избранного и открепит.\n"
    "   <b>Для приватного канала</b> перешлите пост мне в личку и ответьте на него командой.\n\n"
    "Подробнее: /help"
)

PRIVATE_HELP = (
    "📌 <b>Что я умею</b>\n\n"
    "Запоминаю закреплённые вами сообщения в избранном и помогаю убирать лишние закрепления. "
    "Сам не закрепляю — закрепляйте вручную в Telegram. Работаю в группах, супергруппах и каналах.\n\n"
    "<b>👥 Группы и супергруппы</b>\n"
    "Закрепите сообщение в чате — я добавлю его в избранное.\n"
    "<code>/keep</code> • Добавить сообщение в избранное (ответом).\n"
    "<code>/unkeep</code> • Убрать из избранного и открепить (ответом).\n"
    "<code>/list</code> • Показать список избранного.\n"
    "<code>/sync</code> • Снять все закрепления (избранное сохранится).\n\n"
    "<b>📢 Каналы</b>\n"
    "Команды доступны в личке администраторам канала.\n\n"
    "<code>/keep ссылка</code> • Добавить пост в избранное.\n"
    "<code>/unkeep ссылка</code> • Убрать из избранного и открепить.\n"
    "<code>/list ссылка</code> • Показать список избранного.\n"
    "<code>/sync ссылка</code> • Снять все закрепления (избранное сохранится).\n\n"
    "<b>⚙️ Как работает</b>\n"
    "• Вы закрепляете сообщение сами — оно попадает в избранное.\n"
    "• Лишние закрепления убираются через /unkeep и /sync.\n"
    "• Список избранного сохраняется после перезапуска.\n\n"
    "🔑 Для работы нужны права администратора с разрешением закреплять сообщения (чтобы откреплять)."
)

GROUP_HELP = (
    "📌 <b>Что я умею</b>\n\n"
    "Запоминаю закреплённые вами сообщения в избранном и помогаю убирать лишние закрепления. "
    "Сам ничего не закрепляю — закрепляйте вручную. С каналами работаю в личке.\n\n"
    "<b>🛠 Команды для администраторов</b>\n\n"
    "Закрепите сообщение в чате — я добавлю его в избранное.\n"
    "<code>/keep</code> • Добавить сообщение в избранное (ответом).\n"
    "<code>/unkeep</code> • Убрать из избранного и открепить (ответом).\n"
    "<code>/list</code> • Показать список избранного.\n"
    "<code>/sync</code> • Снять все закрепления (избранное сохранится).\n"
    "<code>/help</code> • Показать эту справку.\n\n"
    "<b>⚙️ Как работает</b>\n\n"
    "• Вы закрепляете сообщение сами — оно попадает в избранное.\n"
    "• Лишние закрепления убираются через /unkeep и /sync.\n\n"
    "🔑 Для работы мне нужны права администратора с разрешением «Закреплять сообщения»."
)

NEED_REPLY_KEEP = (
    "Чтобы добавить сообщение в избранное, <b>ответьте</b> на него командой <code>/keep</code>."
)
NEED_REPLY_UNKEEP = (
    "Чтобы убрать сообщение из нужных, <b>ответьте</b> на него командой <code>/unkeep</code>."
)
NOT_ADMIN = "⛔ Эта команда доступна только администраторам чата."
NO_RIGHTS = (
    "⚠️ Я не могу откреплять сообщения: сделайте меня администратором чата "
    "с правом «Закреплять сообщения»."
)


# ----------------------------------------------------------------- проверки
def _is_anonymous_admin(message: Message) -> bool:
    return message.sender_chat is not None and message.sender_chat.id == message.chat.id


async def _is_chat_admin(bot: Bot, chat_id: int, user_id: int | None) -> bool:
    if user_id is None:
        return False
    try:
        member = await bot.get_chat_member(chat_id, user_id)
    except TelegramAPIError:
        return False
    return member.status in {ChatMemberStatus.CREATOR, ChatMemberStatus.ADMINISTRATOR}


async def _bot_can_pin(bot: Bot, chat_id: int, chat_type: str = ChatType.SUPERGROUP) -> bool:
    try:
        me = await bot.me()
        member = await bot.get_chat_member(chat_id, me.id)
    except TelegramAPIError:
        return False
    if isinstance(member, ChatMemberOwner):
        return True
    if isinstance(member, ChatMemberAdministrator):
        if chat_type == ChatType.CHANNEL:
            # В каналах право закреплять посты даёт «Редактировать сообщения».
            return bool(member.can_edit_messages)
        if chat_type == ChatType.GROUP:
            # В обычных группах отдельного права «закреплять» нет — может любой админ.
            return True
        return bool(member.can_pin_messages)
    return False


async def _require_admin(message: Message, bot: Bot) -> bool:
    """Проверка для команд в группе: администратор ли отправитель."""
    user_id = message.from_user.id if message.from_user else None
    if _is_anonymous_admin(message) or await _is_chat_admin(bot, message.chat.id, user_id):
        return True
    await message.reply(NOT_ADMIN)
    return False


async def _require_bot_rights(message: Message, bot: Bot) -> bool:
    if await _bot_can_pin(bot, message.chat.id, message.chat.type):
        return True
    await message.reply(NO_RIGHTS)
    return False


async def _ensure_channel_access(message: Message, bot: Bot, chat: Chat) -> bool:
    """Проверки для команд над каналом из лички: права бота, затем права пользователя."""
    title = escape(chat.title or chat.username or str(chat.id))
    if not await _bot_can_pin(bot, chat.id, ChatType.CHANNEL):
        await message.reply(
            f"⚠️ В канале «{title}» я не могу откреплять посты. Сделайте меня администратором канала "
            "с правом «Редактировать сообщения» — без него откреплять посты нельзя."
        )
        return False
    user_id = message.from_user.id if message.from_user else None
    if not await _is_chat_admin(bot, chat.id, user_id):
        await message.reply(f"⛔ Управлять каналом «{title}» могут только его администраторы.")
        return False
    return True


# ------------------------------------------------------------- мелкие утилиты
def _is_message_missing(exc: TelegramBadRequest) -> bool:
    text = str(exc).lower()
    return any(
        part in text
        for part in ("message to pin not found", "message to unpin not found", "message_id_invalid")
    )


def _is_not_pinned(exc: TelegramBadRequest) -> bool:
    return "not pinned" in str(exc).lower()


def _message_link(chat_id: int, username: str | None, message_id: int) -> str | None:
    """Ссылка на сообщение, если Telegram её поддерживает (супергруппа, канал или публичный чат)."""
    if username:
        return f"https://t.me/{username}/{message_id}"
    text = str(chat_id)
    if text.startswith("-100") and text[4:].isdigit():
        return f"https://t.me/c/{text[4:]}/{message_id}"
    return None


def _forwarded_channel_origin(message: Message) -> tuple[Chat, int] | None:
    """Если сообщение переслано из канала — вернуть (канал, id оригинального поста)."""
    origin = message.forward_origin
    if isinstance(origin, MessageOriginChannel):
        return origin.chat, origin.message_id
    return None


# -------------------------------------------------------------------- /start
@router.message(CommandStart())
async def cmd_start(message: Message, bot: Bot) -> None:
    if message.chat.type == ChatType.PRIVATE:
        await message.answer(PRIVATE_START)
        return
    rights = await _bot_can_pin(bot, message.chat.id, message.chat.type)
    status = (
        "права откреплять сообщения у меня есть ✅"
        if rights
        else "у меня пока нет права откреплять сообщения ⚠️ — сделайте меня администратором "
        "с правом «Закреплять сообщения»"
    )
    await message.reply(
        "👋 <b>Привет! Я бот для избранных закреплений.</b>\n\n"
        "Закрепите нужное сообщение в чате сами — я добавлю его в избранное. "
        "Лишние закрепления можно убрать командой /unkeep или /sync.\n\n"
        f"⚙️ Сейчас: {status}\n\n"
        "<b>📌 Команды</b>\n"
        "<code>/keep</code> • Добавить сообщение в избранное (ответом).\n"
        "<code>/unkeep</code> • Убрать из избранного и открепить.\n"
        "<code>/list</code> • Список избранного.\n"
        "<code>/sync</code> • Снять все закрепления.\n"
        "<code>/help</code> • Команды и инструкция."
    )


@router.message(Command("help"))
async def cmd_help(message: Message) -> None:
    await message.answer(PRIVATE_HELP if message.chat.type == ChatType.PRIVATE else GROUP_HELP)


# ------------------------------------------------------------- /keep и /unkeep
async def _keep_message(message: Message, store: KeepStore, chat_id: int, target_id: int) -> None:
    """Добавляет сообщение в избранное. Ничего не закрепляет — закрепляет пользователь."""
    try:
        added = store.add_kept(chat_id, target_id)
    except StorageError as exc:
        await message.reply(f"⚠️ Не удалось сохранить список избранного: {escape(str(exc))}")
        return

    if added:
        await message.reply(
            "⭐ Добавил сообщение в избранное. Закрепите его вручную в Telegram — я его не трогаю."
        )
    else:
        await message.reply("⭐ Это сообщение уже в избранном.")


async def _unkeep_message(message: Message, bot: Bot, store: KeepStore, chat_id: int, target_id: int) -> None:
    """Убирает сообщение из избранного и открепляет его. Отвечает пользователю в reply."""
    try:
        removed = store.remove_kept(chat_id, target_id)
    except StorageError as exc:
        await message.reply(f"⚠️ Не удалось сохранить список избранного: {escape(str(exc))}")
        return

    try:
        await bot.unpin_chat_message(chat_id=chat_id, message_id=target_id)
    except TelegramBadRequest as exc:
        if _is_message_missing(exc) or _is_not_pinned(exc):
            if removed:
                await message.reply(
                    "🗑 Убрал сообщение из избранного. Откреплять было нечего — оно и так не закреплено."
                )
            else:
                await message.reply("🤷 Этого сообщения нет в избранном, и оно не закреплено.")
            return
        await message.reply(
            f"⚠️ Открепить не получилось: {escape(str(exc))}"
        )
        return
    except TelegramAPIError as exc:
        await message.reply(
            f"⚠️ Открепить не получилось: {escape(str(exc))}"
        )
        return
    if removed:
        await message.reply("🗑 Убрал сообщение из избранного и открепил его.")
    else:
        await message.reply("🗑 Открепил сообщение (в избранном его не было).")


@router.message(Command("keep"))
async def cmd_keep(message: Message, command: CommandObject, bot: Bot, store: KeepStore) -> None:
    if message.chat.type == ChatType.PRIVATE:
        target = await _resolve_pm_target(message, bot, command.args, "keep")
        if target is None:
            return
        chat, message_id = target
        if not await _require_post_id(message, message_id, "keep"):
            return
        if not await _ensure_channel_access(message, bot, chat):
            return
        await _keep_message(message, store, chat.id, message_id)
        return

    if not await _require_admin(message, bot):
        return
    reply = message.reply_to_message
    if reply is None:
        await message.reply(NEED_REPLY_KEEP)
        return
    me = await bot.me()
    if reply.from_user is not None and reply.from_user.id == me.id:
        await message.reply("🙂 Ответьте командой <code>/keep</code> на сам нужный пост, а не на сообщение бота.")
        return
    if not await _require_bot_rights(message, bot):
        return
    await _keep_message(message, store, message.chat.id, reply.message_id)


@router.message(Command("unkeep"))
async def cmd_unkeep(message: Message, command: CommandObject, bot: Bot, store: KeepStore) -> None:
    if message.chat.type == ChatType.PRIVATE:
        target = await _resolve_pm_target(message, bot, command.args, "unkeep")
        if target is None:
            return
        chat, message_id = target
        if not await _require_post_id(message, message_id, "unkeep"):
            return
        if not await _ensure_channel_access(message, bot, chat):
            return
        await _unkeep_message(message, bot, store, chat.id, message_id)
        return

    if not await _require_admin(message, bot):
        return
    reply = message.reply_to_message
    if reply is None:
        await message.reply(NEED_REPLY_UNKEEP)
        return
    await _unkeep_message(message, bot, store, message.chat.id, reply.message_id)


# ---------------------------------------------------------------------- /list
def _build_list_text(
    chat_id: int, username: str | None, kept: list[int], *, channel_title: str | None = None
) -> str:
    if not kept:
        if channel_title:
            return (
                f"📋 В канале «{escape(channel_title)}» список избранного пока пуст.\n\n"
                "Закрепите пост в канале вручную — я запомню его. Или пришлите "
                "<code>/keep ссылка-на-пост</code> (для приватного канала перешлите пост и ответьте "
                "на него <code>/keep</code>)."
            )
        return (
            "📋 Список избранного пока пуст.\n\n"
            "Закрепите нужное сообщение в чате — я запомню его. Или ответьте на него <code>/keep</code>."
        )

    if channel_title:
        lines = [f"📋 <b>Избранное</b> канала «{escape(channel_title)}» ({len(kept)}):"]
    else:
        lines = [f"📋 <b>Избранное</b> ({len(kept)}):"]
    for number, message_id in enumerate(kept[:MAX_LISTED], start=1):
        link = _message_link(chat_id, username, message_id)
        if link:
            lines.append(f'{number}. <a href="{escape(link, quote=True)}">Сообщение #{message_id}</a>')
        else:
            lines.append(f"{number}. Сообщение <code>#{message_id}</code>")
    if len(kept) > MAX_LISTED:
        lines.append(f"…и ещё {len(kept) - MAX_LISTED}.")
    lines.append("")
    if channel_title:
        lines.append("Убрать пост из избранного и открепить: <code>/unkeep ссылка-на-пост</code>.")
    else:
        lines.append("Убрать сообщение из избранного и открепить: ответьте на него <code>/unkeep</code>.")
    return "\n".join(lines)


@router.message(Command("list"))
async def cmd_list(message: Message, command: CommandObject, bot: Bot, store: KeepStore) -> None:
    if message.chat.type == ChatType.PRIVATE:
        target = await _resolve_pm_target(message, bot, command.args, "list")
        if target is None:
            return
        chat, _ = target
        if not await _ensure_channel_access(message, bot, chat):
            return
        title = chat.title or chat.username or str(chat.id)
        await message.reply(
            _build_list_text(chat.id, chat.username, store.kept_ids(chat.id), channel_title=title)
        )
        return

    if not await _require_admin(message, bot):
        return
    await message.reply(_build_list_text(message.chat.id, message.chat.username, store.kept_ids(message.chat.id)))


# ---------------------------------------------------------------------- /sync
async def _perform_sync(bot: Bot, store: KeepStore, chat_id: int) -> str:
    """Снимает все закрепления чата. Список избранного остаётся, бот ничего не закрепляет."""
    kept = store.kept_ids(chat_id)
    try:
        await bot.unpin_all_chat_messages(chat_id)
    except TelegramAPIError as exc:
        return f"⚠️ Не удалось открепить сообщения: {escape(str(exc))}"

    lines = ["🧹 <b>Готово:</b> все закреплённые сообщения сняты."]
    if kept:
        lines.append(
            f"Список избранного сохранён ({len(kept)}). Закрепите нужные сообщения вручную — я их запомню."
        )
    else:
        lines.append("Список избранного пуст.")
    return "\n".join(lines)


@router.message(Command("sync"))
async def cmd_sync(message: Message, command: CommandObject, bot: Bot, store: KeepStore) -> None:
    if message.chat.type == ChatType.PRIVATE:
        target = await _resolve_pm_target(message, bot, command.args, "sync")
        if target is None:
            return
        chat, _ = target
        if not await _ensure_channel_access(message, bot, chat):
            return
        title = escape(chat.title or chat.username or str(chat.id))
        await message.reply(f"🧹 Канал «{title}»\n\n" + await _perform_sync(bot, store, chat.id))
        return

    if not await _require_admin(message, bot):
        return
    if not await _require_bot_rights(message, bot):
        return
    await message.reply(await _perform_sync(bot, store, message.chat.id))


# ------------------------------------------ команды над каналом из лички
def _channel_usage(cmd: str) -> str:
    if cmd in {"keep", "unkeep"}:
        return (
            f"В личке я работаю с каналами. Пришлите ссылку на пост канала, например:\n"
            f"<code>/{cmd} https://t.me/имя_канала/123</code>\n\n"
            "Для приватного канала перешлите пост из него мне в личку и ответьте на пересланное сообщение "
            f"командой <code>/{cmd}</code>."
        )
    return (
        "В личке я работаю с каналами. Укажите канал ссылкой, например:\n"
        f"<code>/{cmd} https://t.me/имя_канала</code> или <code>/{cmd} @имя_канала</code>\n\n"
        "Можно прислать ссылку на любой пост канала или переслать пост из канала и ответить на него этой командой. "
        "Для приватного канала подойдёт ссылка на пост или пересланный пост."
    )


async def _resolve_pm_target(
    message: Message, bot: Bot, args: str | None, cmd: str
) -> tuple[Chat, int | None] | None:
    """Находит канал для команды из лички: по ссылке в аргументе или по пересланному посту.

    При ошибке отвечает пользователю и возвращает None.
    """
    args = (args or "").strip()
    reply = message.reply_to_message
    message_id: int | None = None

    if args:
        link = parse_chat_link(args.split()[0])
        if link is None:
            await message.reply("🤔 Не понял ссылку.\n\n" + _channel_usage(cmd))
            return None
        if link.chat_id is not None:
            try:
                chat = await bot.get_chat(link.chat_id)
            except TelegramAPIError:
                await message.reply(
                    "⚠️ Не нашёл этот канал. Добавьте меня в него администратором и попробуйте снова."
                )
                return None
        else:
            try:
                chat = await bot.get_chat("@" + (link.username or ""))
            except TelegramAPIError:
                await message.reply(
                    f"⚠️ Не нашёл канал @{escape(link.username or '')}. Проверьте ссылку: "
                    "я должен быть администратором этого канала."
                )
                return None
        message_id = link.message_id
    elif reply is not None and (origin := _forwarded_channel_origin(reply)) is not None:
        chat, message_id = origin
    else:
        await message.reply(_channel_usage(cmd))
        return None

    if chat.type != ChatType.CHANNEL:
        await message.reply(
            f"Это не канал. В группах команды работают прямо в чате: ответьте на сообщение командой <code>/{cmd}</code>."
        )
        return None
    return chat, message_id


async def _require_post_id(message: Message, message_id: int | None, cmd: str) -> bool:
    if message_id is not None:
        return True
    await message.reply(
        "Нужна ссылка на конкретный пост канала, например: "
        f"<code>/{cmd} https://t.me/имя_канала/123</code>.\n"
        f"Для приватного канала перешлите пост мне в личку и ответьте на него <code>/{cmd}</code>."
    )
    return False


# -------------------------------------- запоминание закреплённого в избранном
async def _remember_pinned(message: Message, store: KeepStore) -> None:
    """Срабатывает на сервисное сообщение «сообщение закреплено» в чате или канале.

    Закрепляет пользователь сам — бот лишь добавляет закреплённое в избранное
    и не открепляет его.
    """
    pinned = message.pinned_message
    if pinned is None or message.chat.type == ChatType.PRIVATE:
        return
    try:
        added = store.add_kept(message.chat.id, pinned.message_id)
    except StorageError:
        logger.exception("Не удалось запомнить закреплённое %s в чате %s", pinned.message_id, message.chat.id)
        return
    if added:
        logger.info("Запомнил закреплённое сообщение %s в чате %s", pinned.message_id, message.chat.id)


@router.message(F.pinned_message)
async def on_pinned(message: Message, store: KeepStore) -> None:
    await _remember_pinned(message, store)


@router.channel_post(F.pinned_message)
async def on_channel_pinned(message: Message, store: KeepStore) -> None:
    await _remember_pinned(message, store)


# ------------------------------------------ приветствие при добавлении в чат
async def _notify_channel_admin(event: ChatMemberUpdated, bot: Bot, text: str) -> None:
    user = event.from_user
    if user is None or user.is_bot:
        return
    try:
        await bot.send_message(user.id, text)
    except TelegramAPIError as exc:
        logger.info("Не смог написать администратору канала %s: %s", user.id, exc)


@router.my_chat_member()
async def on_my_chat_member(event: ChatMemberUpdated, bot: Bot) -> None:
    if event.chat.type == ChatType.PRIVATE:
        return
    old_status = event.old_chat_member.status
    new_status = event.new_chat_member.status
    if old_status == new_status or new_status in {ChatMemberStatus.LEFT, ChatMemberStatus.KICKED}:
        return

    if event.chat.type == ChatType.CHANNEL:
        title = escape(event.chat.title or event.chat.username or str(event.chat.id))
        if new_status in {ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.CREATOR}:
            if await _bot_can_pin(bot, event.chat.id, ChatType.CHANNEL):
                text = (
                    f"Спасибо, что добавили меня в канал «{title}» администратором! ✅ "
                    "Права откреплять посты у меня есть.\n\n"
                    "Закрепляйте нужные посты в канале сами — я автоматически добавлю их в избранное. "
                    "Управлять избранным можно здесь, в личке:\n"
                    "• <code>/list ссылка-на-канал</code> — показать список избранного;\n"
                    "• <code>/unkeep ссылка-на-пост</code> — убрать пост из избранного и открепить "
                    "(для приватного канала перешлите пост мне и ответьте на него <code>/unkeep</code>);\n"
                    "• <code>/sync ссылка-на-канал</code> — снять все закрепления (избранное сохранится);\n"
                    "• <code>/keep ссылка-на-пост</code> — добавить пост в избранное без закрепления.\n\n"
                    "Подробнее: /help"
                )
            else:
                text = (
                    f"Спасибо, что добавили меня в канал «{title}»! Но права откреплять посты у меня нет — "
                    "включите мне право «Редактировать сообщения» в настройках администраторов канала. "
                    "Без него я не смогу убирать лишние закрепления.\n\n"
                    "Как управлять каналом: /help"
                )
        else:
            text = (
                f"Привет! Я запоминаю закреплённые посты канала «{title}» в избранном и помогаю убирать лишние.\n\n"
                "Чтобы я заработал, сделайте меня администратором канала с правом «Редактировать сообщения». "
                "Потом закрепляйте нужные посты в канале сами — я добавлю их в избранное."
            )
        await _notify_channel_admin(event, bot, text)
        return

    if new_status in {ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.CREATOR}:
        if await _bot_can_pin(bot, event.chat.id, event.chat.type):
            text = (
                "Спасибо, что сделали меня администратором! ✅ Права откреплять сообщения у меня есть.\n\n"
                "Закрепите нужное сообщение в чате сами — я автоматически добавлю его в избранное. "
                "Команда <code>/unkeep</code> (ответом на сообщение) уберёт его из избранного и открепит, "
                "<code>/sync</code> снимет все закрепления.\n"
                "Все команды: /help"
            )
        else:
            text = (
                "Спасибо, что сделали меня администратором! Но права «Закреплять сообщения» у меня нет — "
                "без него я не смогу откреплять сообщения. Включите это право в настройках "
                "администраторов чата, пожалуйста. 🙏"
            )
    elif old_status in {ChatMemberStatus.LEFT, ChatMemberStatus.KICKED}:
        text = (
            "Привет! 👋 Я запоминаю закреплённые вами сообщения в избранном и помогаю убирать лишние закрепления.\n\n"
            "Чтобы я заработал, сделайте меня администратором чата с правом «Закреплять сообщения». "
            "Потом закрепляйте нужные сообщения сами, а <code>/sync</code> снимет лишние закрепления."
        )
    else:
        return

    try:
        await bot.send_message(event.chat.id, text)
    except TelegramAPIError as exc:
        logger.info("Не смог поприветствовать чат %s: %s", event.chat.id, exc)
