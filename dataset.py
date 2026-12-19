"""RarePlanes real-data layout, adapted to directed vehicles."""
from collections import Counter
from contextlib import contextmanager
import csv
import hashlib
import json
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory
import warnings
import xml.etree.ElementTree as ET

from PIL import Image
from labels import Box, Labels, NAMES, readable_json
from reports import Report, Scene
from project import read_image

SIZE, STRIDE = 512, 410
CRS84 = {"type": "name", "properties": {"name": "urn:ogc:def:crs:OGC:1.3:CRS84"}}
META = "RareVehicles_Public_Metadata.csv"
SPLIT_FIELDS = ("file_name", "loc_id", "cat_id", "split")


def write_json(path, data):
    with path.open("w", encoding="utf8") as f:
        f.write(readable_json(data) + "\n")


def write_csv(path, fields, rows):
    with path.open("w", encoding="utf8", newline="") as f:
        writer = csv.DictWriter(f, fields)
        writer.writeheader()
        writer.writerows(rows)


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


@contextmanager
def staging(dest, name):
    final = dest / name
    if final.exists():
        raise ValueError(f"{final} 已存在，请选其他父目录，以免覆盖。")
    with TemporaryDirectory(dir=dest) as temp:
        root = Path(temp)/name
        root.mkdir()
        yield root
        root.rename(final)


def identifiers(loc, cat):
    if not (re.fullmatch(r"[0-9]+", str(loc)) and
            re.fullmatch(r"[A-Za-z0-9_-]+", str(cat))):
        raise ValueError(f"无效的地点或影像 ID {loc}_{cat}")
    return int(loc), cat


def plan(paths, ratio):
    manifest = paths[0].parent/"splits.csv"
    rows = {}
    if manifest.exists():
        for row in read_csv(manifest):
            if not set(SPLIT_FIELDS) <= row.keys() or row["file_name"] in rows:
                raise ValueError("splits.csv 需要 file_name,loc_id,cat_id,split，文件名不可重复")
            rows[row["file_name"]] = row
    items, groups, used = [], {}, set()
    for path in paths:
        if manifest.exists():
            row = rows.get(path.name)
            if not row or row["split"] not in ("train","test"):
                raise ValueError(f"splits.csv 缺少有效划分 {path.name}")
            loc, cat = identifiers(row["loc_id"], row["cat_id"])
            if groups.setdefault(loc,row["split"]) != row["split"]:
                raise ValueError(f"地点 {loc} 同时出现在训练和测试集")
        else:
            match = re.fullmatch(r"([0-9]+)_([A-Za-z0-9_-]+)", path.stem)
            if match:
                loc, cat = identifiers(*match.groups())
            else:
                token = hashlib.sha256(path.name.encode()).hexdigest()
                loc, cat = int(token[:8],16), "LOCAL"+token[8:20].upper()
            groups[loc] = None
        key = f"{loc}_{cat}".casefold()
        if key in used:
            raise ValueError(f"整景标识重复 {key}")
        used.add(key)
        items.append((path,loc,cat))
    if not rows:
        ids = sorted(groups, key=lambda i: hashlib.sha256(str(i).encode()).digest())
        n = round(len(ids)*ratio/100)
        if 0 < ratio < 100:
            n = min(len(ids)-1, max(n,1))
        groups = {loc: ("test" if i<n else "train") for i,loc in enumerate(ids)}
    return [(p,loc,cat,groups[loc]) for p,loc,cat in items]


def reference(path):
    if path.suffix.lower() not in (".tif",".tiff") and not Path(str(path)+".aux.xml").exists():
        return None
    import rasterio
    from rasterio.errors import NotGeoreferencedWarning
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", NotGeoreferencedWarning)
        with rasterio.open(path) as src:
            if not src.crs or src.transform.is_identity:
                return None
            if not src.transform.determinant:
                raise ValueError(f"影像地理变换不可逆 {path}")
            return src.crs, src.transform


def write_pam(path, ref, x=0, y=0):
    if not ref:
        return
    crs, trans = ref
    trans = trans @ trans.translation(x,y)
    root = ET.Element("PAMDataset")
    ET.SubElement(root,"SRS").text = crs.to_wkt()
    ET.SubElement(root,"GeoTransform").text = ", ".join(map(str, trans.to_gdal()))
    ET.ElementTree(root).write(str(path)+".aux.xml", encoding="utf-8")


def polygon(points, ref, x=0, y=0):
    if ref:
        from rasterio.warp import transform
        crs, trans = ref
        xy = [trans @ (u+x,v+y) for u,v in points]
        lon, lat = transform(crs,"EPSG:4326", *zip(*xy))
        if any(abs(a)>180 or abs(b)>90 for a,b in zip(lon,lat)):
            raise ValueError("经纬度越界，请检查影像地理参考")
        points = [list(pair) for pair in zip(lon,lat)]
    return dict(type="Polygon", coordinates=[points+points[:1]])


def collection(features, geo, **extra):
    return dict(type="FeatureCollection", crs=CRS84 if geo else None,
                coordinate_space="CRS84" if geo else "image_pixels",
                features=features, **extra)


def area(pts):
    return abs(sum(a*d-c*b for (a,b),(c,d) in zip(pts,pts[1:]+pts[:1]))) / 2


def clip(points):
    # Sutherland–Hodgman against the four tile boundaries.
    for axis,limit,sign in ((0,0,1),(1,0,1),(0,SIZE,-1),(1,SIZE,-1)):
        out = []
        for a,b in zip(points[-1:]+points,points):
            da,db = sign*(a[axis]-limit),sign*(b[axis]-limit)
            if da*db < 0:
                q = [u+(v-u)*da/(da-db) for u,v in zip(a,b)]
                q[axis] = limit
                out.append(q)
            if db >= 0:
                out.append(b)
        points = out
    return points


def offsets(n):
    end = max(0,n-SIZE)
    return range(0, end + STRIDE, STRIDE)


def tile_records(features, x, y, ref):
    for feature in features:
        attrs = feature["properties"]
        cx,cy,length,width,_ = attrs["rbbox"]
        radius = (length+width)/2
        if cx+radius <= x or cy+radius <= y or cx-radius >= x+SIZE or cy-radius >= y+SIZE:
            continue
        pts = [[u-x,v-y] for u,v in attrs["corners"]]
        visible = clip(pts)
        pixels = area(visible)
        if pixels < 1e-8:
            continue
        fraction = min(1., pixels/area(pts))
        cx,cy,*dims = attrs["rbbox"]
        props = dict(attrs, corners=pts, rbbox=[cx-x, cy-y, *dims],
                     partialDec=fraction, truncated=int(fraction < 1-1e-8),
                     area_pixels=pixels)
        xs,ys = zip(*visible)
        bbox = [min(xs),min(ys),max(xs)-min(xs),max(ys)-min(ys)]
        yield (dict(type="Feature", geometry=polygon(visible,ref,x,y), properties=props),
               dict(props, segmentation=[[v for p in visible+visible[:1] for v in p]],
                    bbox=bbox, area=pixels, category_id=props["role_id"], iscrowd=0))


def tiles(folder, image, key, features, ref, coco):
    number = 0
    for y in offsets(image.height):
        for x in offsets(image.width):
            number += 1
            records = list(tile_records(features,x,y,ref))
            if not records:
                continue
            name = f"{key}_tile_{number}"
            dest = folder/"PS-RGB_tiled"/(name+".png")
            image.crop((x,y,x+SIZE,y+SIZE)).convert("RGB").save(dest)
            write_pam(dest,ref,x,y)
            tile_id = len(coco["images"])+1
            info = dict(id=tile_id,file_name=dest.name,width=SIZE,height=SIZE,
                        source_image_id=key, offset=[x,y])
            coco["images"].append(info)
            write_json(folder/"geojson_vehicle_tiled"/(name+".geojson"),
                       collection([f for f,_ in records],bool(ref),image=info))
            for _,ann in records:
                coco["annotations"].append(dict(ann,image_id=tile_id,id=len(coco["annotations"])+1))


def progress_report(paths, labels, ratio=20, progress=None):
    """Include missing and empty scenes so a partial project can also be reviewed."""
    report = Report()
    for index,(path,loc,cat,split) in enumerate(plan(paths,ratio)):
        if progress:
            progress(index,len(paths),path.name)
        with Image.open(path) as image:
            doc = Labels(labels/(path.stem+".txt"), *image.size, path)
        records = [b.record() for b in doc.boxes]
        report.add(Scene(path.name,split,loc,records,doc.data is not None))
    return report


def export_dataset(paths, labels, dest, ratio=20, progress=None):
    with staging(dest,"RareVehicles") as root:
        real = root/"real"
        metadata = real/"metadata_annotations"
        metadata.mkdir(parents=True)
        data = {}
        for split in ("train","test"):
            for sub in ("PS-RGB","PS-RGB_tiled","geojson_vehicle","geojson_vehicle_tiled"):
                (real/split/sub).mkdir(parents=True)
            data[split] = dict(annotations=[],images=[],licenses=[],
                               info=dict(description="RareVehicles",version=1),
                               categories=[dict(id=i+1,name=n) for i,n in enumerate(NAMES)])
        rows, all_features, report = [], [], Report()
        counts = Counter()
        for path,loc,cat,split in plan(paths,ratio):
            if progress:
                progress(len(rows),len(paths),path.name)
            key = f"{loc}_{cat}"
            folder = real/split
            image = read_image(path)
            doc = Labels(labels/(path.stem+".txt"), *image.size, path)
            if doc.data is None:
                raise ValueError(f"{path.name} 缺少标签。无车图请先按 Ctrl+S 确认。")
            pending = [i+1 for i,b in enumerate(doc.boxes) if not b.directed]
            if pending:
                raise ValueError(f"{path.name} 有 {len(pending)} 个旧框的方向待定。按 N 定位，再用 Ctrl + 单击车头端补录，或按 T 重画。")
            ref = reference(path)
            target = folder/"PS-RGB"/(key+".tif")
            if path.suffix.lower() in (".tif",".tiff"):
                shutil.copyfile(path,target)
            else:
                image.convert("RGB").save(target, compression="tiff_deflate")
            write_pam(target,ref)
            info = dict(image_id=key,loc_id=loc,cat_id=cat,Train=int(split=="train"),
                        Test=int(split=="test"),source_name=path.name,width=image.width,
                        height=image.height,sha256=digest(target),
                        coordinate_space="CRS84" if ref else "image_pixels")
            rows.append(info)
            features = []
            for b in doc.boxes:
                attrs = b.record()
                counts[attrs["role"]] += 1
                attrs.update(loc_id=loc,cat_id=cat,role_id=b.kind+1,is_vehicle=1,
                             Public_Train=info["Train"],Public_Test=info["Test"],
                             area_pixels=area(attrs["corners"]))
                features.append(dict(type="Feature",properties=attrs,
                                     geometry=polygon(attrs["corners"],ref)))
            write_json(folder/"geojson_vehicle"/(key+".geojson"), collection(features,bool(ref),image=info))
            report.add(Scene(path.name,split,loc,[f["properties"] for f in features]))
            all_features.extend(features)
            tiles(folder,image,key,features,ref,data[split])
        report.save(root/"数据说明.txt",data)
        report.write_index(root/"车辆明细.csv")
        for split,coco in data.items():
            write_json(metadata/f"RareVehicles_{split.title()}_Coco_Annotations_tiled.json",coco)
        write_csv(metadata/META,rows[0].keys(),rows)
        write_csv(metadata/"RareVehicles_Public_Role_Counts.csv",["role","count"],
                  [dict(role=k,count=counts[k]) for k in NAMES])
        # Do not combine geographic and local coordinates in a single collection.
        spaces = {r["coordinate_space"] for r in rows}
        for space in spaces:
            keys = {(r["loc_id"],r["cat_id"]) for r in rows if r["coordinate_space"]==space}
            items = [f for f in all_features if (f["properties"]["loc_id"],f["properties"]["cat_id"]) in keys]
            suffix = "_pixels" if len(spaces)>1 and space=="image_pixels" else ""
            write_json(metadata/f"RareVehicles_Public_All_Annotations{suffix}.geojson",
                       collection(items,space=="CRS84"))
    return dest/"RareVehicles"


def same_geometry(expected, actual):
    if actual.get("type") != "Polygon" or len(actual["coordinates"]) != 1:
        return False
    ring = actual["coordinates"][0]
    return len(ring) == 5 and all(len(pt) == 2 and abs(pt[0]-u) <= 1e-9 and abs(pt[1]-v) <= 1e-9
                                  for pt,(u,v) in zip(ring,expected["coordinates"][0]))


def import_dataset(src, dest, progress=None):
    real = src/"real"
    rows = read_csv(real/"metadata_annotations"/META)
    if not rows:
        raise ValueError("元数据中没有影像")
    with staging(dest,"VehicleProject") as root:
        folder = root/"images"
        folder.mkdir()
        manifest, seen = [], set()
        for row in rows:
            if progress:
                progress(len(manifest),len(rows),row["image_id"])
            loc,cat = identifiers(row["loc_id"],row["cat_id"])
            key = f"{loc}_{cat}"
            split = {("1","0"):"train", ("0","1"):"test"}.get((row["Train"], row["Test"]))
            target = folder/(key+".tif")
            if not split or row["image_id"] != key or target.exists():
                raise ValueError(f"重复影像或无效的划分 {key}")
            source = real/split/"PS-RGB"/target.name
            payload = json.loads((real/split/"geojson_vehicle"/(key+".geojson")).read_bytes())
            info = payload["image"]
            im = read_image(source)
            ref = reference(source)
            if (row != {k:str(v) for k,v in info.items()} or digest(source)!=info["sha256"]
                    or im.size!=(info["width"],info["height"]) or
                    info["coordinate_space"] != ("CRS84" if ref else "image_pixels")):
                raise ValueError(f"{key} 影像、标注或元数据不匹配")
            boxes = []
            for feature in payload["features"]:
                props = feature["properties"]
                b = Box.from_record(props)
                expected = polygon(props["corners"],ref)
                if (b.uid in seen or props["loc_id"]!=loc or props["cat_id"]!=cat or
                        props["role_id"]!=b.kind+1 or not b.inside(*im.size) or
                        props["Public_Train"] != info["Train"] or props["Public_Test"] != info["Test"] or
                        not same_geometry(expected,feature["geometry"])):
                    raise ValueError(f"{key} 实例重复、越界或与整景不符")
                boxes.append(b)
                seen.add(b.uid)
            shutil.copyfile(source,target)
            write_pam(target,ref)
            Labels(root/"annfiles"/(key+".txt"), *im.size, target).save(tuple(boxes))
            manifest.append(dict(file_name=target.name,loc_id=loc,cat_id=cat,split=split))
        write_csv(folder/"splits.csv",SPLIT_FIELDS,manifest)
        plan(list(folder.glob("*.tif")),0)
    return dest/"VehicleProject"
