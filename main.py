"""Точка входа: настройки, запуск polling."""

from __future__ import annotations

import asyncio
import logging
import os
import sys
import traceback
from pathlib import Path

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramAPIError, TelegramUnauthorizedError
from aiogram.types import BotCommand, BotCommandScopeAllGroupChats
from dotenv import load_dotenv

import handlers
from storage import KeepStore, StorageError

def _dir_writable(path: Path) -> bool:
    try:
        probe = path / f".pinhelper_write_{os.getpid()}.tmp"
        probe.write_bytes(b"")
        probe.unlink()
        return True
    except OSError:
        return False


def _resolve_base_dir() -> Path:
    """Где хранить .env и data/: рядом с exe (portable) или в %LOCALAPPDATA%\\pinhelper.

    Если программа установлена в Program Files, обычный пользователь не может
    писать рядом с exe, поэтому настройки и список хранятся в профиле пользователя.
    """
    if not getattr(sys, "frozen", False):
        return Path(__file__).resolve().parent
    exe_dir = Path(sys.executable).resolve().parent
    in_program_files = False
    for pf in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
        if pf:
            try:
                exe_dir.relative_to(Path(pf).resolve())
                in_program_files = True
            except ValueError:
                pass
    if in_program_files or not _dir_writable(exe_dir):
        local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        data_dir = Path(local) / "pinhelper"
        data_dir.mkdir(parents=True, exist_ok=True)
        return data_dir
    return exe_dir


# В собранной программе (.exe) .env и data/ лежат рядом с exe (portable),
# а при установке в Program Files — в %LOCALAPPDATA%\pinhelper.
BASE_DIR = _resolve_base_dir()
logger = logging.getLogger("bot")

COMMANDS = [
    BotCommand(command="start", description="Запуск и инструкция"),
    BotCommand(command="help", description="Справка по командам"),
    BotCommand(command="keep", description="Закрепить нужное (в группе — ответом, в канале — ссылкой)"),
    BotCommand(command="unkeep", description="Убрать из нужных (в группе — ответом, в канале — ссылкой)"),
    BotCommand(command="list", description="Показать список нужных сообщений"),
    BotCommand(command="sync", description="Открепить всё лишнее, оставить только нужные"),
]


def _save_token(env_path: Path, token: str) -> None:
    lines = []
    if env_path.exists():
        lines = [
            line
            for line in env_path.read_text(encoding="utf-8").splitlines()
            if not line.strip().startswith("BOT_TOKEN=")
        ]
    lines.insert(0, f"BOT_TOKEN={token}")
    env_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def load_settings() -> tuple[str, Path, str]:
    env_path = BASE_DIR / ".env"
    load_dotenv(env_path)
    token = os.getenv("BOT_TOKEN", "").strip()
    if ":" not in token and sys.stdin is not None and sys.stdin.isatty():
        print("Токен бота не найден.")
        try:
            token = input("Вставьте токен от @BotFather и нажмите Enter: ").strip()
        except (EOFError, KeyboardInterrupt):
            token = ""
        if ":" in token:
            try:
                _save_token(env_path, token)
                print(f"Токен сохранён в {env_path} — в следующий раз вводить его не нужно.")
            except OSError as exc:
                print(f"Не удалось сохранить токен в .env: {exc}")
    if ":" not in token:
        raise SystemExit(
            "Не задан или не похож на настоящий BOT_TOKEN.\n"
            f"Скопируйте {BASE_DIR / '.env.example'} в .env и вставьте токен от @BotFather."
        )
    data_path = Path(os.getenv("DATA_PATH", "").strip() or "data/kept.json")
    if not data_path.is_absolute():
        data_path = BASE_DIR / data_path
    log_level = os.getenv("LOG_LEVEL", "").strip().upper() or "INFO"
    return token, data_path, log_level


def _acquire_single_instance_lock(data_path: Path):
    """Не даёт запустить второй экземпляр: два бота с одним токеном мешают друг другу."""
    if sys.platform != "win32":
        return None
    import msvcrt

    lock_path = data_path.parent / "bot.lock"
    try:
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        handle = open(lock_path, "a+b")
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        return handle
    except OSError:
        raise SystemExit("Бот уже запущен — откройте только одно его окно.")


def _set_console_title() -> None:
    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.kernel32.SetConsoleTitleW("pinhelper")
        except Exception:
            pass


def _wait_before_close() -> None:
    """В собранной программе не даём окну консоли закрыться мгновенно при ошибке."""
    if not getattr(sys, "frozen", False) or "--run-bot" in sys.argv:
        return
    try:
        input("\nНажмите Enter, чтобы закрыть окно...")
    except (EOFError, KeyboardInterrupt, OSError, RuntimeError):
        pass


async def set_commands(bot: Bot) -> None:
    try:
        await bot.set_my_commands(COMMANDS)
        await bot.set_my_commands(COMMANDS, scope=BotCommandScopeAllGroupChats())
    except TelegramAPIError as exc:
        logger.warning("Не удалось обновить меню команд: %s", exc)


async def main() -> None:
    token, data_path, log_level = load_settings()
    log_handlers: list[logging.Handler] = []
    log_file = os.getenv("BOT_LOG_FILE", "").strip()
    if log_file:
        try:
            Path(log_file).parent.mkdir(parents=True, exist_ok=True)
            log_handlers.append(logging.FileHandler(log_file, encoding="utf-8"))
        except OSError:
            pass
    if sys.stderr is not None:
        log_handlers.append(logging.StreamHandler())
    logging.basicConfig(
        level=getattr(logging, log_level, logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=log_handlers or None,
    )
    _set_console_title()
    try:
        store = KeepStore(data_path)
    except StorageError as exc:
        logger.critical("%s", exc)
        raise SystemExit(1)

    lock = _acquire_single_instance_lock(data_path)
    bot = Bot(token=token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher()
    dp["store"] = store
    dp.include_router(handlers.router)

    try:
        me = await bot.me()
        await set_commands(bot)
        logger.info("Бот @%s запущен. Список нужных: %s", me.username, data_path)
        await dp.start_polling(bot)
    except TelegramUnauthorizedError:
        logger.critical("Telegram не принял BOT_TOKEN. Проверьте токен в .env (его выдаёт @BotFather).")
        raise SystemExit(1)
    finally:
        await bot.session.close()
        if lock is not None:
            lock.close()


def run() -> None:
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("Бот остановлен.")
    except SystemExit as exc:
        if exc.code not in (None, 0):
            _wait_before_close()
        raise
    except Exception:
        traceback.print_exc()
        _wait_before_close()
        raise SystemExit(1)


if __name__ == "__main__":
    run()
