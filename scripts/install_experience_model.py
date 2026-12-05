"""Install the pinned multilingual E5 CPU model. Run once from service03."""

from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import urlopen
import shutil

REVISION = "614241f622f53c4eeff9890bdc4f31cfecc418b3"
DIRECTORY = Path(__file__).resolve().parents[1] / ".private" / "e5" / REVISION


def main():
    DIRECTORY.mkdir(parents=True, exist_ok=True)
    for name in ("tokenizer.json", "model_qint8_avx512_vnni.onnx"):
        target = DIRECTORY / name
        if target.is_file():
            continue
        with NamedTemporaryFile(dir=DIRECTORY, delete=False) as tmp:
            partial = Path(tmp.name)
        try:
            with (
                urlopen(
                    f"https://huggingface.co/intfloat/multilingual-e5-small/resolve/{REVISION}/onnx/{name}",
                    timeout=90,
                ) as source,
                partial.open("wb") as dest,
            ):
                shutil.copyfileobj(source, dest)
            partial.replace(target)
        finally:
            partial.unlink(missing_ok=True)
        print(name, target.stat().st_size)


if __name__ == "__main__":
    main()
