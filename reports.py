"""Human-readable whole-image counts and vehicle index shared by export and progress."""
from collections import Counter
import csv
from dataclasses import dataclass
from pathlib import Path

from labels import NAMES, TITLES, TARGET, atomic_write

SPLITS = {"train": "训练集", "test": "测试集"}


@dataclass
class Scene:
    name: str
    split: str
    loc_id: int
    records: list
    labeled: bool = True

    def __post_init__(self):
        self.counts = Counter(r["role"] for r in self.records)
        self.pending = sum(not r["directed"] for r in self.records)


class Report:
    """An instance is counted once on a source image, never on overlapping tiles."""
    def __init__(self):
        self.scenes = []
        self.ids = set()

    def add(self, scene):
        for record in scene.records:
            uid = record["instance_id"]
            if uid in self.ids:
                raise ValueError(f"{scene.name} 与已有标注重复使用实例 ID {uid}")
            self.ids.add(uid)
        self.scenes.append(scene)

    def text(self, tiles=None):
        total = len(self.ids)
        locations = len({s.loc_id for s in self.scenes})
        missing = sum(not s.labeled for s in self.scenes)
        pending = sum(s.pending for s in self.scenes)
        progress = f"还差 {TARGET-total} 个" if total < TARGET else f"已达到 {TARGET} 个，超出 {total-TARGET} 个"
        title = "RareVehicles 车辆标注数据说明" if tiles is not None else "车辆标注进度 · 按当前设置预估划分"
        lines = [title, "", f"车辆实例合计  {total} 个    目标 {TARGET} 个，{progress}",
                 f"原图 {len(self.scenes)} 张，地点分组 {locations} 个，已有标签 {len(self.scenes)-missing} 张"]
        if missing or pending:
            lines.append(f"缺少标签 {missing} 张，已计入但缺少方向的旧框 {pending} 个。")
        lines.extend(["", "分组统计"])
        for key, name in [*SPLITS.items(), (None, "总　计")]:
            selected = [s for s in self.scenes if key is None or s.split == key]
            small, large = [sum(s.counts[role] for s in selected) for role in NAMES]
            lines.append(f"{name}    原图 {len(selected)} 张    小型车 {small}    大型车 {large}    共 {small+large} 个")
        lines.extend(["", "逐图统计"])
        for scene in self.scenes:
            small, large = (scene.counts[k] for k in NAMES)
            detail = f"小型车 {small}，大型车 {large}，共 {small+large} 个" if scene.labeled else "未保存标签"
            lines.append(f"{SPLITS[scene.split]}  {scene.name}    {detail}")
        lines.extend(["", "计数方法",
                      "按原图中的车辆标注计数。四点和旋转框合计为一个实例，同一实例在重叠切片中只计一次。",
                      "训练集、测试集均计入总数。同一地点分组的所有原图及其切片归入同一集合。"])
        if tiles is not None:
            count = sum(len(c["images"]) for c in tiles.values())
            annotations = sum(len(c["annotations"]) for c in tiles.values())
            lines.extend([f"含车辆切片 {count} 张，切片标注 {annotations} 条，仅供参考。",
                          "", "坐标说明",
                          "右车头 → 右车尾 → 左车尾 → 左车头。左右以车辆前进方向为准。",
                          "中心、车长和车宽以原图像素为单位，车头朝右为 0°，顺时针增加至 360° 之前。",
                          "车辆明细.csv 每个实例一行，显示值保留两位小数，训练使用原始精度的 JSON。"])
        return "\n".join(lines)+"\n"

    def save(self, path: Path, tiles=None):
        atomic_write(path, self.text(tiles).encode("utf-8-sig"))

    def write_index(self, path):
        with path.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(["原图","集合","图内序号","车型","中心X","中心Y","车长(px)","车宽(px)",
                             "车头角度(°)","右车头(x,y)","右车尾(x,y)","左车尾(x,y)","左车头(x,y)","实例ID"])
            for scene in self.scenes:
                for n, item in enumerate(scene.records, 1):
                    x, y, length, width, angle = item["rbbox"]
                    writer.writerow([csv_text(scene.name),SPLITS[scene.split],n,TITLES[NAMES.index(item["role"])],
                                     f"{x:.2f}",f"{y:.2f}",f"{length:.2f}",f"{width:.2f}",
                                     f"{round(angle,2)%360:.2f}",
                                     *(f"({u:.2f}, {v:.2f})" for u,v in item["corners"]),
                                     csv_text(item["instance_id"])])


def csv_text(value):
    return "'" + value if value.lstrip().startswith(("=", "+", "-", "@")) else value
