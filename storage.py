from __future__ import annotations

import copy
import json
import os
import tempfile
from pathlib import Path


class StorageError(RuntimeError):
    """Файл со списком нужных сообщений не удалось прочитать или записать."""


class KeepStore:
    """Список нужных сообщений по чатам в JSON-файле: ``{"chats": {"-100123": [10, 11]}}``.

    Без блокировок: бот работает в одном процессе и одном событийном цикле.
    Состояние в памяти меняется только после успешной записи файла.
    """

    def __init__(self, path: Path):
        self.path = Path(path)
        self._chats: dict[str, list[int]] = {}
        if self.path.exists():
            self._load()

    def _load(self) -> None:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            # Не начинаем с пустого списка молча: иначе бот откреплял бы «нужные»
            # сообщения, пока ошибку не заметят.
            raise StorageError(
                f"Не удалось прочитать {self.path}: {exc}. "
                "Исправьте файл вручную или удалите его, чтобы начать с пустого списка."
            ) from exc
        chats = raw.get("chats") if isinstance(raw, dict) else None
        if not isinstance(chats, dict):
            raise StorageError(
                f'Файл {self.path} повреждён: ожидается объект вида {{"chats": {{...}}}}.'
            )
        result: dict[str, list[int]] = {}
        for chat_key, kept in chats.items():
            if not isinstance(kept, list) or not all(
                isinstance(item, int) and not isinstance(item, bool) for item in kept
            ):
                raise StorageError(
                    f"Файл {self.path} повреждён: для чата {chat_key} ожидается список номеров сообщений."
                )
            result[str(chat_key)] = list(dict.fromkeys(kept))
        self._chats = result

    def _commit(self, chats: dict[str, list[int]]) -> None:
        payload = json.dumps({"chats": chats}, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        tmp_name: str | None = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp_name = tempfile.mkstemp(dir=self.path.parent, prefix=self.path.name, suffix=".tmp")
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(payload)
            os.replace(tmp_name, self.path)
            tmp_name = None
        except OSError as exc:
            raise StorageError(f"Не удалось сохранить {self.path}: {exc}") from exc
        finally:
            if tmp_name is not None:
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass
        self._chats = chats

    def kept_ids(self, chat_id: int) -> list[int]:
        return list(self._chats.get(str(chat_id), []))

    def is_kept(self, chat_id: int, message_id: int) -> bool:
        return message_id in self._chats.get(str(chat_id), [])

    def add_kept(self, chat_id: int, message_id: int) -> bool:
        """Добавляет сообщение в список нужных. True — если его там ещё не было."""
        if self.is_kept(chat_id, message_id):
            return False
        chats = copy.deepcopy(self._chats)
        chats.setdefault(str(chat_id), []).append(message_id)
        self._commit(chats)
        return True

    def remove_kept(self, chat_id: int, message_id: int) -> bool:
        """Убирает сообщение из списка нужных. True — если оно там было."""
        chat_key = str(chat_id)
        if message_id not in self._chats.get(chat_key, []):
            return False
        chats = copy.deepcopy(self._chats)
        chats[chat_key].remove(message_id)
        if not chats[chat_key]:
            del chats[chat_key]
        self._commit(chats)
        return True
