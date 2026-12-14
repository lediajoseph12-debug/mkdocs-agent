"""Download bge-small-en-v1.5 (ONNX) into models/bge. Run once."""
import urllib.request
from pathlib import Path

BASE = "https://huggingface.co/Xenova/bge-small-en-v1.5/resolve/ea104dacec62c0de699686887e3f920caeb4f3e3"
out = Path(__file__).parent / "models" / "bge"
out.mkdir(parents=True, exist_ok=True)
for remote in ("tokenizer.json", "onnx/model.onnx"):
    print("downloading", remote)
    urllib.request.urlretrieve(f"{BASE}/{remote}", out / Path(remote).name)
