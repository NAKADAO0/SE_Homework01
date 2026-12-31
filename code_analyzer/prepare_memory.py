"""Explicit download and verification of optional, local ONNX sentence embeddings."""

from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import urlopen

from .core.semantic import ASSETS, REVISION, SemanticIndex, model_dir, read_verified


def install() -> Path:
    directory = model_dir()
    directory.mkdir(exist_ok=True, parents=True)
    if directory.resolve() != directory:
        raise ValueError("请使用本机普通模型目录")
    base = f"https://huggingface.co/Xenova/bge-small-zh-v1.5/resolve/{REVISION}/"
    for name, (size, checksum) in ASSETS.items():
        target = directory / Path(name).name
        if target.is_symlink():
            raise ValueError("模型文件不能使用链接")
        if target.exists():
            try:
                read_verified(target, size, checksum)
                continue
            except ValueError:
                pass
        with urlopen(base + name, timeout=60) as response:
            data = response.read(size + 1)
        if len(data) != size or sha256(data).hexdigest() != checksum:
            raise ValueError("下载内容未通过校验，未替换已有文件。")
        with NamedTemporaryFile(dir=directory, delete=False) as f:
            temp = Path(f.name)
            f.write(data)
        try:
            read_verified(temp, size, checksum)
            temp.replace(target)
        finally:
            temp.unlink(missing_ok=True)
    return directory


if __name__ == "__main__":
    install()
    index = SemanticIndex()
    if not index.scores("检查排序", ["按数字升序排列"]):
        raise SystemExit("文件已校验，但无法启动本机模型。请按 README 安装 onnxruntime 和 tokenizers。")
    print("本机语义检索可用。")
