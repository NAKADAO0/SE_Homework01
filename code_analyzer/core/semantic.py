"""Local-only sentence vectors. The runtime never downloads a model or shares session text."""

from collections import OrderedDict
from functools import lru_cache
from hashlib import sha256
from math import hypot, isfinite
from pathlib import Path
from typing import Callable, Sequence

REVISION = "75c43b069aac4d136ba6bc1122f995fedcfd2781"
ASSETS = {
    "tokenizer.json": (439125, "48cea5d44424912a6fd1ea647bf4fe50b55ab8b1e5879c3275f80e339e8fae26"),
    "onnx/model_int8.onnx": (23903394, "b9837c19ce154ff0726d398ee77abbc03a7faf0476c6f93016c84e531be7ebb5"),
}
Vector = tuple[float, ...]
Encoder = Callable[[list[str]], Sequence[Sequence[float]]]


def model_dir() -> Path:
    return Path.home().resolve() / ".codemate" / "models" / "bge-small-zh-v1.5" / REVISION


def read_verified(path: Path, size: int, checksum: str) -> bytes:
    if path.is_symlink() or not path.is_file() or path.stat().st_size != size:
        raise ValueError("本机语义模型文件缺失或长度不符")
    with path.open("rb") as stream:
        raw = stream.read(size + 1)
    if len(raw) != size or sha256(raw).hexdigest() != checksum:
        raise ValueError("本机语义模型校验失败")
    return raw


@lru_cache(maxsize=1)
def _load(directory: Path) -> Encoder:
    """Only verified model weights and a tokenizer are shared across sessions."""
    import numpy as np
    import onnxruntime as rt
    from tokenizers import Tokenizer

    tokenizer = Tokenizer.from_str(read_verified(
        directory / "tokenizer.json", *ASSETS["tokenizer.json"]).decode("utf-8"))
    tokenizer.enable_padding()
    tokenizer.enable_truncation(256)
    options = rt.SessionOptions()
    options.intra_op_num_threads = 2
    session = rt.InferenceSession(
        read_verified(directory / "model_int8.onnx", *ASSETS["onnx/model_int8.onnx"]),
        sess_options=options, providers=["CPUExecutionProvider"],
    )

    def encode(texts: list[str]):
        batch = tokenizer.encode_batch(texts)
        inputs = {key: np.asarray([getattr(row, field) for row in batch], dtype=np.int64)
                  for key, field in (("input_ids", "ids"), ("attention_mask", "attention_mask"),
                                     ("token_type_ids", "type_ids"))}
        return session.run(["last_hidden_state"], inputs)[0][:, 0, :]

    return encode


def _normalized(raw: Sequence[float]) -> Vector:
    values = tuple(map(float, raw))
    norm = hypot(*values)
    if not norm or not isfinite(norm):
        raise ValueError("无效向量")
    return tuple(value / norm for value in values)


class SemanticIndex:
    """A bounded, in-memory cache owned by one conversation. No user text is persisted."""

    def __init__(self, encoder: Encoder | None = None):
        self._encoder = encoder
        self._cache: OrderedDict[bytes, Vector] = OrderedDict()
        self.status = "idle"

    def clear(self) -> None:
        self._cache.clear()
        self.status = "idle"

    @property
    def size(self) -> int:
        return len(self._cache)

    def _vectors(self, texts: list[str], encoder: Encoder) -> list[Vector]:
        keys = [sha256(text.encode("utf-8")).digest() for text in texts]
        pending = {}
        for key, text in zip(keys, texts, strict=True):
            if key in self._cache:
                self._cache.move_to_end(key)
            else:
                pending[key] = text
        names = list(pending)
        for start in range(0, len(names), 12):
            group = names[start:start + 12]
            vectors = encoder([pending[key] for key in group])
            for key, value in zip(group, vectors, strict=True):
                self._cache[key] = _normalized(value)
        while len(self._cache) > 256:
            self._cache.popitem(last=False)
        return [self._cache[key] for key in keys]

    def scores(self, query: str, candidates: list[str]) -> list[float]:
        if not query or not candidates:
            return []
        directory = model_dir()
        if self._encoder is None and not directory.is_dir():
            self.status = "local"
            return []
        try:
            # Search the newest 128 distinct requirements. Text lookup still covers all turns.
            first, *rows = self._vectors([query, *candidates[:128]], self._encoder or _load(directory))
            result = [sum(a*b for a, b in zip(first, row, strict=True)) for row in rows]
            self.status = "vector"
            return result
        except Exception:
            # A missing optional dependency or a rejected model must never break ordinary chat.
            self._cache.clear()
            self.status = "unavailable"
            return []
