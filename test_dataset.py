"""Round trips for working labels, GeoTIFFs, and overlapping tiles."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PIL import Image

from dataset import export_dataset, import_dataset, plan, read_csv, META, reference, progress_report
from labels import Box, Labels, atomic_write


class DatasetTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.img = self.root/"17_A.png"
        Image.new("RGB",(920,512)).save(self.img)
        self.path = self.root/"annfiles"/"17_A.txt"
        self.doc = Labels(self.path,920,512,self.img)
        self.b = Box(510,250,20,8,0,0,directed=True)

    def export(self):
        return export_dataset([self.img],self.path.parent,self.root)

    def test_axes(self):
        for angle, rf in ((0,[520,254]),(90,[506,260]),(180,[500,246]),(270,[514,240])):
            b = self.b.turn(angle)
            rec = b.record()
            self.assertEqual(rec["corners"][0],rf)
            self.assertEqual(rec["rbbox"],[510,250,20,8,angle])
            self.assertEqual(Box.from_record(rec).line(),b.line())
        for i in range(-180,180):
            b = self.b.turn(i+.123)
            self.assertEqual(Box.from_record(b.record()).record(),b.record())

    def test_legacy_and_corruption(self):
        self.path.parent.mkdir()
        self.path.write_text(self.b.line())
        d = Labels(self.path,920,512,self.img)
        self.assertFalse(d.boxes[0].directed)
        with self.assertRaisesRegex(ValueError,"待定"):
            self.export()
        self.assertFalse((self.root/"RareVehicles").exists())
        d.commit((self.b,))
        d.undo()
        self.assertFalse(Labels(self.path,920,512,self.img).boxes[0].directed)
        d.undo(True)
        meta = json.loads(d.extra)
        meta["annotations"][0]["rbbox"][4] = 180
        d.side.write_text(json.dumps(meta))
        with self.assertRaises(ValueError):
            self.export()

    def test_bad_geometry(self):
        for pts in ("1 1 2 2 1 2 2 1","1 1 2 1 2 1 1 1","1 1 3 1 4 2 2 2",
                    "1 1 1 2 3 2 3 1", "1 1 2 1 2 5 1 5"):
            with self.assertRaises(ValueError):
                Box.parse(pts+" small-vehicle 0", True)

    def test_pair_rollback(self):
        self.doc.save((self.b,))
        def write(path, data):
            if path == self.doc.side:
                raise OSError("locked")
            atomic_write(path,data)
        with patch("labels.atomic_write",side_effect=write), self.assertRaises(OSError):
            self.doc.commit((self.b.turn(180),))
        self.assertEqual(self.doc.data,self.path.read_bytes())
        self.assertEqual(self.doc.extra,self.doc.side.read_bytes())

    def test_tiles(self):
        self.doc.save((self.b,))
        ds = self.export()
        coco = json.loads((ds/"real/metadata_annotations/RareVehicles_Train_Coco_Annotations_tiled.json").read_bytes())
        a,b = coco["annotations"]
        self.assertEqual(a["instance_id"], b["instance_id"])
        summary = (ds/"数据说明.txt").read_text(encoding="utf-8-sig")
        self.assertIn("车辆实例合计  1 个",summary)
        self.assertIn("切片标注 2 条",summary)
        self.assertIn("还差 3999 个",summary)
        rows = read_csv(ds/"车辆明细.csv")
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]["实例ID"],self.b.uid)
        self.assertEqual(rows[0]["右车头(x,y)"],"(520.00, 254.00)")
        self.assertEqual(a["truncated"],1)
        self.assertEqual(a["partialDec"],.6)
        self.assertEqual(a["bbox"],[500,246,12,8])
        self.assertEqual(b["rbbox"],[100,250,20,8,0])
        self.assertEqual(b["corners"],[[110,254],[90,254],[90,246],[110,246]])
        restored = import_dataset(ds,self.root)
        loaded = Labels(restored/"annfiles"/self.path.name,920,512,restored/"images/17_A.tif")
        self.assertEqual(loaded.data,self.doc.data)
        self.assertEqual(loaded.boxes[0].record(),self.b.record())
        with self.assertRaises(ValueError):
            self.export()

    def test_geo(self):
        import rasterio
        from rasterio.transform import from_origin
        path = self.root/"18_B.tif"
        with rasterio.open(path,"w",driver="GTiff",width=920,height=512,count=1,
                           dtype="uint8",crs="EPSG:32650",
                           transform=from_origin(500000,4000000,.3,.3)):
            pass
        Labels(self.path.parent/"18_B.txt",920,512,path).save((self.b.turn(234),))
        self.doc.save(())
        ds = export_dataset([self.img,path],self.path.parent,self.root)
        meta = ds/"real/metadata_annotations"
        rows = read_csv(meta/META)
        self.assertEqual({r["Train"] for r in rows},{"1","0"})
        data = json.loads((meta/"RareVehicles_Public_All_Annotations.geojson").read_bytes())
        xy = data["features"][0]["geometry"]["coordinates"][0][0]
        self.assertAlmostEqual(xy[0],117,places=2)
        self.assertAlmostEqual(xy[1],36.14,places=2)
        tile = next(ds.rglob("18_B_tile_2.png"))
        self.assertAlmostEqual(reference(tile)[1].c,500123.0)
        restored = import_dataset(ds,self.root)
        self.assertEqual(reference(restored/"images/18_B.tif"),reference(path))

    def test_manual_split(self):
        other = self.root/"17_B.png"
        self.assertEqual(plan([self.img,other],20)[1][-1],"train")
        (self.root/"splits.csv").write_text("file_name,loc_id,cat_id,split\n17_A.png,17,A,train\n17_B.png,17,B,test\n")
        with self.assertRaises(ValueError):
            plan([self.img,other],20)

    def test_partial_progress(self):
        other = self.root/"18_X.png"
        Image.new("RGB",(920,512)).save(other)
        self.doc.save((self.b,))
        report = progress_report([self.img,other],self.path.parent)
        self.assertIn("缺少标签 1 张",report.text())
        self.assertIn("未保存标签",report.text())
        self.assertEqual(len(report.ids),1)
        Labels(self.path.parent/"18_X.txt",920,512,other).save((self.b,))
        with self.assertRaisesRegex(ValueError,"重复"):
            progress_report([self.img,other],self.path.parent)

    def test_six_scenes_over_4000(self):
        paths = []
        for n in range(6):
            path = self.root/f"{n}_A.png"
            paths.append(path)
            Image.new("L",(800,600),n).save(path)
            boxes = tuple(Box(10+(i%32)*24, 10+(i//32)*25, 12, 6, n*60, i%2,
                              directed=True) for i in range(667))
            Labels(self.path.parent/(path.stem+".txt"),800,600,path).save(boxes)
        ds = export_dataset(paths,self.path.parent,self.root)
        rows = read_csv(ds/"车辆明细.csv")
        self.assertEqual(len(rows),4002)
        self.assertEqual(len({r["实例ID"] for r in rows}),4002)
        self.assertEqual(sum(r["集合"]=="训练集" for r in rows),3335)
        self.assertEqual(sum(r["集合"]=="测试集" for r in rows),667)
        self.assertEqual(len(list((ds/"real/train/PS-RGB").glob("*.tif"))),5)
        self.assertEqual(len(list((ds/"real/test/PS-RGB").glob("*.tif"))),1)
        text = (ds/"数据说明.txt").read_text(encoding="utf-8-sig")
        self.assertIn("超出 2 个",text)
        self.assertIn("小型车 2004    大型车 1998",text)
        restored = import_dataset(ds,self.root)
        check = progress_report(sorted((restored/"images").glob("*.tif")),restored/"annfiles")
        self.assertEqual(check.ids,{r["实例ID"] for r in rows})
