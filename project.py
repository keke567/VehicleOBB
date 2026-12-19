"""Local image input, class presets and per-image survey progress."""
import hashlib
import json
from pathlib import Path
import re
import sys

from PIL import Image, ImageOps
from PyQt5.QtCore import QStandardPaths
from PyQt5.QtGui import QImage

from labels import DEFAULTS, Box, Labels, atomic_write

ROOT = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
SAMPLE = ROOT / "示例" / "images" / "停车场.png"
FORMATS = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".webp"}


def images(source):
    if source.is_file() and source.suffix.lower() in FORMATS:
        return [source]
    if not source.is_dir():
        raise ValueError(f"请选择支持的影像或目录。\n{source}")
    files = [p for p in source.iterdir() if p.is_file() and p.suffix.lower() in FORMATS]
    if not files:
        raise ValueError("此目录没有影像。请直接选择包含影像的那一级文件夹。")
    if len({f.stem.casefold() for f in files}) != len(files):
        raise ValueError("存在同名、扩展名不同的图片，输出会重名。请先改名，或单张打开并使用不同的标签目录。")
    return sorted(files, key=lambda f: [int(x) if x.isdigit() else x
                                        for x in re.split(r"(\d+)", f.name.lower())])


def other_label_count(paths, out, current):
    """Read other saved documents only on project/image changes, never per click."""
    total = 0
    for path in paths:
        label = out / (path.stem+".txt")
        if path != current and label.is_file():
            try:
                with Image.open(path) as im:
                    total += len(Labels(label, *im.size).boxes)
            except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
                return None
    return total


def read_image(path):
    with Image.open(path) as im:
        if im.width * im.height > 64000000:
            raise ValueError("影像过大，请先切为 6400 万像素以下的较小影像。")
        if im.mode.startswith("I") or im.mode == "F":
            # Stretch high bit depth pan imagery only for display.
            gray = im.convert("F")
            lo, hi = gray.getextrema()
            if hi > lo:
                gray = gray.point(lambda x: (x-lo)*(255/(hi-lo)))
            return gray.convert("L")
        return im.convert("L" if im.mode in ("L", "1") else "RGB")


def to_qimage(im, enhance):
    if enhance:
        im = ImageOps.autocontrast(im, cutoff=(2, 2))
        curve = [round(255*(x/255)**.75) for x in range(256)]
        im = im.point(curve*len(im.getbands()))
    fmt = QImage.Format_Grayscale8 if im.mode == "L" else QImage.Format_RGB888
    data = im.tobytes()
    return QImage(data, im.width, im.height, im.width*len(im.getbands()), fmt).copy()


def read_json(path):
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        return payload if isinstance(payload, dict) else {}
    except (ValueError, OSError):
        return {}


def save_json(path, payload):
    atomic_write(path, json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8"))


def encode(b):
    return [b.length, b.width, b.angle, b.kind, b.directed]


def decode(args):
    b = Box(0, 0, *args[:4], directed=True)
    if b.kind not in (0, 1) or not 1 <= b.width <= b.length <= 1e5 or not -180 <= b.angle <= 180:
        raise ValueError()
    return b


class Preferences:
    def __init__(self, root=None):
        self.root = root or Path(QStandardPaths.writableLocation(QStandardPaths.AppLocalDataLocation))
        self.path = self.root / "preferences.json"
        self.state = read_json(self.path)
        self.brushes = list(DEFAULTS)
        self.presets = {}
        try:
            for x in self.state.get("brushes", []):
                b = decode(x)
                self.brushes[b.kind] = b
            for k, x in self.state.get("presets", {}).items():
                self.presets[k] = decode(x)
        except (TypeError, ValueError, AttributeError):
            pass

    def save(self):
        self.state["brushes"] = [encode(b) for b in self.brushes]
        self.state["presets"] = {k: encode(v) for k, v in self.presets.items()}
        save_json(self.path, self.state)

    def progress(self, image_path, label_path, grid):
        ident = (str(image_path.resolve()).casefold(), str(label_path.resolve()).casefold(),
                 grid.w, grid.h, grid.mode, image_path.stat().st_mtime_ns)
        key = hashlib.sha256(repr(ident).encode()).hexdigest()
        return self.root / "survey" / f"{key}.json"
