"""Fetch only fixed model weights. No campaign inputs leave the machine."""

import hashlib, os, shutil, urllib.request
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

HOME = Path(
    os.environ.get("AV_MODELS", Path(__file__).resolve().parents[1] / ".models")
)
REV = "6b7c523703ae26e39be4b03774966f8571c7f523"
FILES = {
    "onnx/text_model_quantized.onnx": "73baab855d406190da9faa498cfedf65f15cf309f4cc7385b7b032e6d08e5c3a",
    "onnx/vision_model_quantized.onnx": "583fd1110a514667812fee7d684952aaf82a99b959760c8d7dca7e0ab9839299",
    "tokenizer.json": "f7f3b7af117d467b58374797691a6438d3e6b9e9cef800dfd5dced7f697a90cd",
}
SEMANTIC = {
    "semantic/model_quantized.onnx": "afdb6f1a0e45b715d0bb9b11772f032c399babd23bfc31fed1c170afc848bdb1",
    "semantic/tokenizer.json": "da0e79933b9ed51798a3ae27893d3c5fa4a201126cef75586296df9b4d2c62a0",
}


def fetch(item):
    name, sha = item
    path = HOME / Path(name).name
    url = f"https://huggingface.co/Xenova/clip-vit-base-patch32/resolve/{REV}/{name}"
    if name in SEMANTIC:
        path = HOME / name
        path.parent.mkdir(exist_ok=True)
        source = name.replace("semantic/", "onnx/" if name.endswith(".onnx") else "")
        url = (
            "https://huggingface.co/Xenova/all-MiniLM-L6-v2/resolve/751bff37182d3f1213fa05d7196b954e230abad9/"
            + source
        )
    if path.exists() and hashlib.sha256(path.read_bytes()).hexdigest() == sha:
        return
    tmp = path.with_suffix(".partial")
    with urllib.request.urlopen(url, timeout=180) as response, tmp.open("wb") as stream:
        shutil.copyfileobj(response, stream)
    if hashlib.sha256(tmp.read_bytes()).hexdigest() != sha:
        raise ValueError(name)
    tmp.replace(path)


if __name__ == "__main__":
    HOME.mkdir(exist_ok=True, parents=True)
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(fetch, (FILES | SEMANTIC).items()))
    print("MiniLM and CLIP weights and tokenizer verified")
