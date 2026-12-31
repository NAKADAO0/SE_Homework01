"""Portable review requirements, separate from the private conversation transcript."""

from hashlib import sha256
import json

from .recall import MAX_NOTE_CHARS, requirement

MAX_FILE_BYTES = 16 * 1024
MAX_NOTES = 6
_SCHEMA = "codemate.review-notes/1"


def document_scope(filename: str, data: bytes) -> str:
    return sha256(b"document\0" + filename.encode("utf-8") + b"\0" + data).hexdigest()


class ReviewNotes:
    def __init__(self) -> None:
        self._items: list[str] = []

    @property
    def items(self) -> tuple[str, ...]:
        return tuple(self._items)

    def add(self, text: str, *, secret: str = "") -> None:
        value = requirement(text, secret) if isinstance(text, str) else ""
        if not value:
            raise ValueError(f"请填写不超过 {MAX_NOTE_CHARS} 字的单行要求。请勿填写源码、密钥或密码。")
        if value in self._items:
            raise ValueError("已固定相同的要求。")
        if len(self._items) >= MAX_NOTES:
            raise ValueError(f"最多固定 {MAX_NOTES} 条要求，请先移除一条。")
        self._items.append(value)

    def forget(self, number: int) -> None:
        if not 1 <= number <= len(self._items):
            raise ValueError("没有这个编号的固定要求。")
        self._items.pop(number - 1)

    def clear(self) -> None:
        self._items.clear()

    def replace(self, other: "ReviewNotes") -> None:
        self._items[:] = other.items

    def export(self, scope: str) -> bytes:
        if not self._items:
            raise ValueError("请先固定至少一条要求。")
        data = {"schema": _SCHEMA, "scope": scope, "notes": self._items}
        return json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")

    @classmethod
    def decode(cls, raw: bytes, scope: str, *, secret: str = "") -> "ReviewNotes":
        if len(raw) > MAX_FILE_BYTES:
            raise ValueError("要求文件不能超过 16 KiB。")
        try:
            data = json.loads(raw.decode("utf-8-sig"))
        except (ValueError, RecursionError):
            raise ValueError("无法读取要求文件，请检查 UTF-8 和 JSON 格式。") from None
        if (not isinstance(data, dict) or set(data) != {"schema", "scope", "notes"}
                or data["schema"] != _SCHEMA or not isinstance(data["notes"], list) or not data["notes"]):
            raise ValueError("要求文件格式不受支持。")
        if data["scope"] != scope:
            raise ValueError("这份要求不属于当前文件或工作区。")
        result = cls()
        for text in data["notes"]:
            result.add(text, secret=secret)
        return result
