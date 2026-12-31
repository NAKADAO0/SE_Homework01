"""Named, workspace-specific snapshots of explicitly pinned requirements."""

from hashlib import sha256
import os
from pathlib import Path
import re

from code_analyzer.core.notes import MAX_FILE_BYTES, ReviewNotes


class NoteStore:
    def __init__(self, workspace: Path):
        identity = os.path.normcase(str(workspace.resolve())).encode("utf-8")
        self.scope = sha256(b"workspace\0" + identity).hexdigest()
        self.directory = Path.home().resolve() / ".codemate" / "notes" / self.scope

    def _path(self, name: str) -> Path:
        if not re.fullmatch(r"[\w-]{1,32}", name):
            raise ValueError("名称请使用 1 至 32 个汉字、字母、数字、下划线或连字符。")
        path = self.directory / f"notes-{name}.json"
        if path.is_symlink() or path.resolve() != path:
            raise ValueError("不能通过链接访问要求文件。")
        return path

    def save(self, name: str, notes: ReviewNotes) -> None:
        path = self._path(name)
        raw = notes.export(self.scope)
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        try:
            descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            raise ValueError("此名称已有要求文件，请使用新名称。") from None
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(raw)
        except OSError:
            path.unlink(missing_ok=True)
            raise

    def load(self, name: str, *, secret: str = "") -> ReviewNotes:
        path = self._path(name)
        if not path.is_file() or path.stat().st_nlink != 1:
            raise ValueError("当前工作区没有可读取的同名要求文件。")
        with path.open("rb") as stream:
            return ReviewNotes.decode(stream.read(MAX_FILE_BYTES + 1), self.scope, secret=secret)

    def delete(self, name: str) -> None:
        self.load(name)
        self._path(name).unlink()
