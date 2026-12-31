"""Read the exact immutable input and account for line coverage in a single review."""

from hashlib import sha256
from pathlib import Path

from .tools import tool
from .tools.policy import resolve_workspace_path


class SourceEvidence:
    def __init__(self, path: Path, raw: bytes):
        self.target = path.resolve()
        self.digest = sha256(raw).hexdigest()
        text = raw.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
        if not text.strip() or "\0" in text:
            raise ValueError("源码不能为空或包含空字符")
        self.lines = text.splitlines(keepends=True)
        self.covered = bytearray(len(self.lines))
        self.reads: list[dict[str, int]] = []

    @tool(name="read_file", description="读取本次审查的源码。行号从 1 开始，默认读取全部。")
    def read(self, path: str, start_line: int = 1, end_line: int = -1):
        if not isinstance(path, str) or resolve_workspace_path(path) != self.target:
            raise ValueError("只能读取本次提交的源码")
        if type(start_line) is not int or type(end_line) is not int:
            raise ValueError("行号必须为整数")
        first = max(1, start_line)
        last = len(self.lines) if end_line == -1 else min(end_line, len(self.lines))
        if first > last:
            raise ValueError("读取范围未覆盖源码")
        output = "".join(f"{i}: {self.lines[i-1]}" for i in range(first, last + 1))
        self.reads.append({"start_line": first, "end_line": last})
        self.covered[first-1:last] = b"\1" * (last - first + 1)
        return {"success": True, "output": output, "total_lines": len(self.lines)}

    def summary(self) -> dict:
        return {
            "source_sha256": self.digest, "total_lines": len(self.lines),
            "lines_read": sum(self.covered), "reads": list(self.reads),
            "complete": all(self.covered),
        }
