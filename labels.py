"""Rotated boxes in source pixel coordinates and transactional DOTA label files."""
from dataclasses import dataclass, replace, field
import json
import re
from functools import cached_property
import hashlib
from uuid import uuid4
from math import atan2, cos, degrees, hypot, isfinite, radians, sin, ceil
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

NAMES = ("small-vehicle", "large-vehicle")
TITLES = ("小型车", "大型车")
GRIDS = ((96, 64), (160, 112), (256, 176))
MARGIN = 14
TARGET = 4000

# JSON strings escape newlines. Match only numeric arrays in the indented output.
_NUMERIC_ARRAY = re.compile(r"\[\n +[-0-9.eE+]+(?:,\n +[-0-9.eE+]+)*\n +\]")


def readable_json(data):
    """Keep point pairs and box vectors together without rounding the source data."""
    text = json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2)
    return _NUMERIC_ARRAY.sub(lambda m: "[" + " ".join(m[0][1:-1].split()) + "]", text)



def angle180(a):
    return (a + 90) % 180 - 90


def rotate(x, y, angle):
    s, c = sin(radians(angle)), cos(radians(angle))
    return c*x - s*y, s*x + c*y


@dataclass(frozen=True)
class Box:
    x: float
    y: float
    length: float
    width: float
    angle: float
    kind: int
    difficulty: int = 0
    original: str = ""
    directed: bool = False
    uid: str = field(default_factory=lambda: uuid4().hex, compare=False)

    def change(self, **kwargs):
        return replace(self, original="", **kwargs)

    def template(self):
        return self.change(x=0, y=0, difficulty=0, directed=True)

    def corners(self):
        a, b = self.length * .5, self.width * .5
        return [(self.x + x, self.y + y)
                for u, v in ((a, b), (-a, b), (-a, -b), (a, -b))
                for x, y in (rotate(u, v, self.angle),)]

    def inside(self, w, h):
        if self.original:
            values = list(map(float, self.original.split()[:8]))
            pts = zip(values[::2],values[1::2])
        else:
            pts = self.corners()
        return all(-1e-6 <= x <= w + 1e-6 and -1e-6 <= y <= h + 1e-6
                   for x, y in pts)

    def contains(self, x, y):
        u, v = rotate(x - self.x, y - self.y, -self.angle)
        return abs(u) <= self.length/2 and abs(v) <= self.width/2

    def turn(self, delta):
        return self.change(angle=(self.angle + delta + 180) % 360 - 180)

    def resize(self, delta):
        ratio = self.length / self.width
        length = max(ratio, self.length + delta)
        return self.change(length=length, width=length/ratio)

    def diagonal(self, p, q):
        """Project the drawn diagonal onto the two axes of the current box."""
        x1, y1 = p
        x2, y2 = q
        u, v = rotate(x2 - x1, y2 - y1, -self.angle)
        # The release corner is always on the front edge, including axis swaps.
        if abs(u) >= abs(v):
            angle = self.angle if u >= 0 else self.turn(180).angle
        else:
            angle = self.turn(90 if v >= 0 else -90).angle
        return self.change(x=(x1+x2)/2, y=(y1+y2)/2,
                           length=max(abs(u), abs(v)), width=min(abs(u), abs(v)),
                           angle=angle, directed=True)

    def line(self):
        return self._line

    @cached_property
    def _line(self):
        if self.original:
            return self.original
        coords = " ".join(f"{v:.6f}" for p in self.corners() for v in p)
        return f"{coords} {NAMES[self.kind]} {self.difficulty}"

    @classmethod
    def parse(cls, line, directed=False):
        parts = line.split()
        if len(parts) != 10 or parts[8] not in NAMES:
            raise ValueError("需要 8 个顶点坐标、车辆类别及难度值")
        values = list(map(float, parts[:8]))
        difficulty = int(parts[9])
        if not all(map(isfinite, values)) or difficulty < 0:
            raise ValueError("坐标或难度值无效")
        pts = list(zip(values[::2], values[1::2]))
        x, y = sum(values[::2])/4, sum(values[1::2])/4
        sides = [(b[0]-a[0], b[1]-a[1]) for a, b in zip(pts, pts[1:] + pts[:1])]
        (dx, dy), (ex, ey), (fx, fy), _ = sides
        a, b = hypot(dx,dy), hypot(ex,ey)
        if (min(a,b) < .0001 or abs(dx*ex+dy*ey) > 3e-6*(a+b) or
                hypot(dx+fx,dy+fy) > 4e-6 or
                (directed and (dx*ey-dy*ex <= 0 or a < b-3e-6))):
            raise ValueError("角点顺序错误或未构成矩形，请核对车头和长短边")
        if directed:
            angle = degrees(atan2(fy-dy, fx-dx))
            if abs(a-b) < 3e-6:
                a = b = (a+b)/2
        else:
            u,v = sides[int(b>a)]
            a,b = max(a,b), min(a,b)
            angle = angle180(degrees(atan2(v,u)))
        return cls(x, y, a, b, angle, NAMES.index(parts[8]), difficulty, line, directed)

    def record(self):
        line = self.line()
        b = Box.parse(line, self.directed)
        result = dict(instance_id=self.uid, role=NAMES[b.kind], difficulty=b.difficulty,
                      directed=self.directed)
        if self.directed:
            coords = list(map(float, line.split()[:8]))
            result.update(corners=[coords[i:i+2] for i in range(0,8,2)],
                          rbbox=[b.x, b.y, b.length, b.width, round(b.angle % 360, 9) % 360])
        return result

    @cached_property
    def working_json(self):
        # An immutable box is shared across edits and undo states.
        return "    " + readable_json(self.record()).replace("\n", "\n    ")

    @classmethod
    def from_record(cls, item):
        try:
            pts = item["corners"]
            if len(pts) != 4 or any(len(p) != 2 for p in pts):
                raise ValueError()
            coords = " ".join(f"{v:.6f}" for p in pts for v in p)
            line = f"{coords} {item['role']} {item['difficulty']}"
            b = replace(cls.parse(line, True), uid=item["instance_id"])
            if (not isinstance(b.uid, str) or not b.uid or
                    any(item[k] != v for k,v in b.record().items())):
                raise ValueError()
            return b
        except (TypeError, ValueError, KeyError, OverflowError) as exc:
            raise ValueError("实例标识、四个角点与旋转框不匹配，请核对原始标注") from exc


DEFAULTS = (Box(0, 0, 12, 5, 0, 0, directed=True),
            Box(0, 0, 20, 7, 0, 1, directed=True))


@dataclass(frozen=True)
class Grid:
    w: int
    h: int
    mode: int

    @property
    def cols(self):
        return ceil(self.w / GRIDS[self.mode][0])

    @property
    def rows(self):
        return ceil(self.h / GRIDS[self.mode][1])

    @property
    def count(self):
        return self.cols * self.rows

    def rect(self, i):
        # Distribute edge pixels across all cells so the final strip isn't tiny.
        r, c = divmod(i, self.cols)
        return (c*self.w/self.cols, r*self.h/self.rows,
                self.w/self.cols, self.h/self.rows)

    def locate(self, x, y):
        col = max(0, min(self.cols-1, int(x/self.w*self.cols)))
        row = max(0, min(self.rows-1, int(y/self.h*self.rows)))
        return row*self.cols + col


def atomic_write(path: Path, data: bytes):
    path.parent.mkdir(exist_ok=True, parents=True)
    with NamedTemporaryFile(dir=path.parent, prefix=".obb-", suffix=".tmp",
                            delete=False) as temp:
        tmp = Path(temp.name)
        try:
            temp.write(data)
            temp.flush()
            os.fsync(temp.fileno())
        except Exception:
            temp.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


class Labels:
    """Keep the on-disk snapshot and history aligned. Never truncate on read errors."""
    def __init__(self, path, w, h, image=None):
        self.path, self.w, self.h = path, w, h
        self.side = path.parent / ".vehicle" / (path.stem + ".json")
        self.image = image
        self.signature = None
        self.before, self.after = [], []
        self.data = self.read()
        self.extra = self.read(self.side)
        records = None
        if self.extra is not None:
            meta = json.loads(self.extra)
            if (self.data is None or not isinstance(meta, dict) or
                    meta.get("version") != 1 or meta.get("size") != [w,h] or
                    meta.get("dota_sha256") != hashlib.sha256(self.data).hexdigest() or
                    (image and meta.get("image_sha256") != self.image_hash())):
                raise ValueError(f"{self.side} 与影像或 TXT 不匹配，请核对文件版本")
            records = meta.get("annotations")
            if not isinstance(records, list) or not all(isinstance(r,dict) for r in records):
                raise ValueError(f"{self.side} 标注列表损坏")
        self.boxes = ()
        self.header = []
        if self.data is not None:
            boxes = []
            for n, line in enumerate(self.data.decode("utf-8-sig").splitlines(), 1):
                if not line.strip():
                    continue
                if not boxes and line.lower().startswith(("imagesource:", "gsd:")):
                    self.header.append(line)
                    continue
                try:
                    if records is None:
                        b = Box.parse(line)
                    else:
                        if len(boxes) >= len(records):
                            raise ValueError("缺少对应实例")
                        item = records[len(boxes)]
                        if item.get("directed") is False:
                            b = replace(Box.parse(line), uid=item.get("instance_id"))
                        else:
                            b = Box.from_record(item)
                        if not isinstance(b.uid,str) or not b.uid or b.line() != line or b.record() != item:
                            raise ValueError("实例与 DOTA 不一致")
                    if not b.inside(w, h):
                        raise ValueError("顶点超出原图范围")
                    boxes.append(b)
                except ValueError as exc:
                    raise ValueError(f"{path}\n第 {n} 行无法读取，已保留原文件。\n{exc}") from exc
            if records is not None and (len(records) != len(boxes) or
                                        len({b.uid for b in boxes}) != len(boxes)):
                raise ValueError("标注数量不符或实例 ID 重复")
            self.boxes = tuple(boxes)

    def image_hash(self):
        if self.image and not self.signature:
            with self.image.open("rb") as f:
                self.signature = hashlib.file_digest(f, "sha256").hexdigest()
        return self.signature

    def read(self, path=None):
        try:
            return (path or self.path).read_bytes()
        except FileNotFoundError:
            return None

    def save(self, boxes):
        if self.read() != self.data or self.read(self.side) != self.extra:
            raise OSError(f"标签文件已被其他程序更改。请重新打开影像。\n{self.path}")
        lines = self.header + [box.line() for box in boxes]
        data = "".join(line + "\n" for line in lines).encode("utf-8")
        if len({b.uid for b in boxes}) != len(boxes) or any(
                not b.inside(self.w,self.h) for b in boxes):
            raise ValueError("实例 ID 重复或矩形超出图像范围")
        meta = dict(version=1, size=[self.w,self.h], image_sha256=self.image_hash(),
                    dota_sha256=hashlib.sha256(data).hexdigest())
        records = ",\n".join(b.working_json for b in boxes)
        header = readable_json(meta).removesuffix("\n}")
        extra = (header + ',\n  "annotations": [\n' + records + '\n  ]\n}\n').encode()
        if self.data != data:
            atomic_write(self.path, data)
        try:
            if self.extra != extra:
                atomic_write(self.side, extra)
        except OSError:
            if self.data != data:
                if self.data is None:
                    self.path.unlink()
                else:
                    atomic_write(self.path, self.data)
            raise
        self.extra, self.data, self.boxes = extra, data, boxes

    def commit(self, boxes):
        boxes = tuple(boxes)
        old = self.boxes
        if boxes == old:
            return
        self.save(boxes)
        self.before = self.before[-99:] + [old]
        self.after.clear()

    def undo(self, redo=False):
        source, target = (self.after, self.before) if redo else (self.before, self.after)
        if source:
            old = self.boxes
            self.save(source[-1])
            target.append(old)
            source.pop()
