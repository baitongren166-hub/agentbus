"""只处理 build/ui-stage。URL 和源图不变，浏览器按 Content-Type 解码。"""
import io
import json
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from PIL import Image, features

# 原尺寸合成后，色差明显的像素占比最高的五张图。小图、头像、标志一律保留。
KEEP = {
    "art/v2/acts-gemini.png", "art/v2/poses-deepseek.png",
    "art/v2/lounge-doubao.png", "art/v2/acts-qwen.png",
    "art/v2/char-deepseek.png", "art/app-icon.png",
}


def encode(item):
    name, src = item
    if ("sm" in Path(name).parts or name in KEEP or name.startswith(("avatars/", "brands/", "app-icon"))):
        return None
    with Image.open(src) as im:
        if im.n_frames != 1 or im.mode not in ("RGB", "RGBA") or im.info:
            return None
        stream = io.BytesIO()
        im.save(stream, format="WEBP", method=4, quality=98, alpha_quality=100, exact=True)
        if stream.tell() >= src.stat().st_size:
            return None
        with Image.open(stream) as check:
            check.load()
            if check.size != im.size or (im.mode == "RGBA" and
                im.getchannel("A").tobytes() != check.convert("RGBA").getchannel("A").tobytes()):
                raise ValueError(f"图片尺寸或透明通道变化 {name}")
    target = src.with_suffix(".webp")
    with target.open("xb") as f:
        f.write(stream.getbuffer())
    src.unlink()
    return name


def pack(stage):
    if stage.resolve() != Path(__file__).resolve().parents[1] / "build" / "ui-stage":
        raise ValueError("只允许处理打包副本")
    if not features.check("webp"):
        raise RuntimeError("打包环境的 Pillow 需要支持 WebP")
    assets = stage / "assets"
    items = [(p.relative_to(assets).as_posix(), p) for p in sorted(assets.rglob("*.png"))]
    with ThreadPoolExecutor(max_workers=3) as pool:
        mapped = [n for n in pool.map(encode, items) if n]
    (stage / "packed-art.json").write_text(json.dumps(mapped, ensure_ascii=False), "utf-8")
    print(f"WebP Q98 {len(mapped)} 张，保留原图 {len(items) - len(mapped)} 张")
