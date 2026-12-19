"""Run with python -m unittest -v in this directory."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PIL import Image
from PyQt5.QtCore import Qt, QPointF, QPoint
from PyQt5.QtGui import QWheelEvent
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QMessageBox, QFileDialog, QInputDialog

from labels import Box, Grid, Labels, DEFAULTS, rotate
from project import read_image, images, to_qimage, Preferences, SAMPLE
from vehicle_label import Editor


class ModelTest(unittest.TestCase):
    def test_angled_diagonal_and_round_trip(self):
        for angle in (-90, -87, -13, 0, 32.5, 89.7):
            a = DEFAULTS[1].turn(angle)
            dx, dy = rotate(18, -6, angle)
            b = a.diagonal((42, 50), (42+dx, 50+dy))
            c = Box.parse(b.line())
            self.assertAlmostEqual(c.angle, angle, places=4)
            self.assertAlmostEqual(c.width, 6, places=5)
            self.assertAlmostEqual(c.length, 18, places=5)
            self.assertEqual(c.kind, 1)
            self.assertTrue(c.contains(b.x, b.y))
            self.assertAlmostEqual(c.resize(.1).length/c.resize(.1).width, 3, places=5)
            self.assertEqual(c.line(), b.line())

    def test_release_corner_is_front(self):
        for angle in (-172,-90,-20,0,35,90,175):
            for du,dv in [(12,5),(-12,5),(12,-5),(-12,-5),(5,12),(-5,12),(5,-12),(-5,-12)]:
                end = rotate(du,dv,angle)
                b = DEFAULTS[0].turn(angle).diagonal((0,0),end)
                self.assertTrue(b.directed)
                c = Box.from_record(b.record())
                local = rotate(end[0]-c.x, end[1]-c.y, -c.angle)
                self.assertAlmostEqual(local[0],6,places=5)
                self.assertAlmostEqual(abs(local[1]),2.5,places=5)

    def test_grid(self):
        for mode in range(3):
            grid = Grid(1195, 1514, mode)
            self.assertEqual(grid.locate(1195, 1514), grid.count-1)
            for i in range(grid.count):
                x, y, w, h = grid.rect(i)
                self.assertEqual(grid.locate(x+w/2, y+h/2), i)
                self.assertAlmostEqual(w*h*grid.count, 1195*1514)

    def test_original_labels_and_write_failure(self):
        with TemporaryDirectory() as root:
            path = Path(root)/"标签.txt"
            path.write_text("0 0 12 0 12 6 0 6 small-vehicle 1\n", encoding="utf8")
            doc = Labels(path, 100, 100)
            old = doc.boxes
            data = path.read_bytes()
            with patch("labels.os.replace", side_effect=PermissionError()), self.assertRaises(OSError):
                doc.commit(())
            self.assertEqual(old, doc.boxes)
            self.assertEqual(data, path.read_bytes())
            self.assertFalse(doc.before)
            self.assertEqual(len(list(path.parent.iterdir())), 1)
            path.write_text("unrecognized", encoding="utf8")
            with self.assertRaises(OSError):
                doc.commit(())
            with self.assertRaises(ValueError):
                Labels(path, 100, 100)
            self.assertEqual(path.read_bytes(), b"unrecognized")

    def test_read_pan(self):
        with TemporaryDirectory() as root:
            path = Path(root)/"原图.TIF"
            im = Image.new("I;16", (21, 12))
            im.putpixel((12, 9), 13000)
            im.save(path)
            gray = read_image(path)
            self.assertEqual(to_qimage(gray, False).pixelColor(12, 9).red(), 255)
            self.assertEqual(to_qimage(gray, True).pixelColor(0, 0).red(), 0)
            im.save(path.with_suffix(".png"))
            with self.assertRaises(ValueError):
                images(path.parent)


class InteractionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.dir = TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.root = Path(self.dir.name)
        self.out = self.root/"标签"
        self.conf = self.root/"设置"
        self.w = Editor(Preferences(self.conf))
        self.w.setAttribute(Qt.WA_DontShowOnScreen)
        self.w.resize(1330, 820)
        self.w.show()
        self.addCleanup(self.w.close)
        self.assertTrue(self.w.open_project(SAMPLE, self.out))
        self.app.processEvents()
        self.v = self.w.canvas
        self.txt = self.out/"停车场.txt"

    def key(self, key, mods=Qt.NoModifier):
        QTest.keyClick(self.v, key, mods)

    def click(self, x, y, button=Qt.LeftButton):
        QTest.mouseClick(self.v, button, pos=self.v.screen(x, y).toPoint())

    def drag(self, start, end, mods=Qt.NoModifier, button=Qt.LeftButton):
        QTest.mousePress(self.v, button, mods, self.v.screen(*start).toPoint())
        QTest.mouseRelease(self.v, button, mods, self.v.screen(*end).toPoint())

    def wheel(self, step, mods=Qt.NoModifier):
        pos = QPointF(312, 249)
        event = QWheelEvent(pos, pos, QPoint(), QPoint(0, 120*step),
                            Qt.NoButton, mods, Qt.NoScrollPhase, False)
        self.app.sendEvent(self.v, event)

    def test_stamp_edit_undo_reload(self):
        w = self.w
        self.assertFalse(self.txt.exists())
        self.key(Qt.Key_T)
        self.drag((802, 452), (814, 457), Qt.ShiftModifier)
        self.assertEqual(w.mode, "R")
        self.assertFalse(self.txt.exists())
        self.wheel(-2)
        self.assertEqual(w.current().angle, -6)
        self.key(Qt.Key_T)
        self.drag((802, 452), (814, 456))
        self.assertEqual(len(w.doc.boxes), 1)
        a = w.current()
        self.assertAlmostEqual(a.angle, -6)
        self.assertEqual(w.doc.boxes[0].line(), self.txt.read_text().strip())
        self.click(808, 466)
        self.assertEqual(len(w.doc.boxes), 2)
        self.click(808, 466)
        self.assertEqual(w.selected, 1)
        self.key(Qt.Key_S)
        self.wheel(1, Qt.ShiftModifier)
        self.assertAlmostEqual(w.current().length, a.length+.1)
        self.assertEqual(a, w.brushes[0])
        self.key(Qt.Key_R)
        self.wheel(-1, Qt.ShiftModifier)
        self.assertEqual(w.current().angle, -6.5)
        self.key(Qt.Key_2)
        self.assertIn("large-vehicle 0", self.txt.read_text())
        x = w.current().x
        self.key(Qt.Key_Left)
        self.assertAlmostEqual(w.current().x, x-.25)
        self.drag((808, 466), (810, 468))
        self.assertAlmostEqual(w.current().x, 809.75, delta=.25)
        self.key(Qt.Key_E)
        self.assertIsNone(w.selected)
        self.assertEqual(w.current().kind, 1)
        self.click(810, 468, Qt.RightButton)
        self.key(Qt.Key_Delete)
        self.assertEqual(len(self.txt.read_text().splitlines()), 1)
        self.key(Qt.Key_Z, Qt.ControlModifier)
        data = self.txt.read_bytes()
        self.assertEqual(len(data.splitlines()), 2)
        self.key(Qt.Key_Y, Qt.ControlModifier)
        self.assertEqual(len(w.doc.boxes), 1)
        self.key(Qt.Key_Z, Qt.ControlModifier)
        self.key(Qt.Key_Return)
        tile = w.tile
        self.assertEqual(len(w.checked), 1)
        w.close()
        new = Editor(Preferences(self.conf))
        self.addCleanup(new.close)
        new.start([])
        self.assertEqual(len(new.doc.boxes), 2)
        self.assertEqual(new.tile, tile)
        self.assertEqual(len(new.checked), 1)
        self.assertEqual(self.txt.read_bytes(), data)
        self.assertEqual(new.brushes, w.brushes)

    def test_immediate_stamp_flip_and_pick_head(self):
        self.click(808,466)
        self.assertTrue(self.w.doc.boxes[0].directed)
        self.assertIn("rbbox", self.w.doc.side.read_text(encoding="utf8"))
        self.click(808,466)
        front = self.w.current().record()
        self.key(Qt.Key_V)
        flipped = self.w.current().record()
        self.assertEqual(flipped["corners"], front["corners"][2:]+front["corners"][:2])
        self.assertEqual(flipped["rbbox"][4],180)
        QTest.mouseClick(self.v,Qt.LeftButton,Qt.ControlModifier,self.v.screen(813,466).toPoint())
        self.assertEqual(self.w.current().record(),front)
        self.key(Qt.Key_E)
        self.click(808,478)
        boxes = Labels(self.txt,*self.w.im.size,SAMPLE).boxes
        self.assertEqual(boxes[0].record(),front)
        self.assertTrue(boxes[1].directed)
        self.assertNotEqual(boxes[0].uid,boxes[1].uid)

    def test_drag_release_sets_head_and_next_click(self):
        self.key(Qt.Key_T)
        self.drag((814,457),(802,452))
        self.click(808,468)
        self.assertEqual([b.record()["rbbox"][-1] for b in self.w.doc.boxes], [180,180])
        self.assertIn("2 / 4000",self.w.project_total.text())
        self.key(Qt.Key_Z, Qt.ControlModifier)
        self.assertIn("1 / 4000",self.w.project_total.text())
        self.key(Qt.Key_Y, Qt.ControlModifier)
        self.assertIn("2 / 4000",self.w.project_total.text())
        self.assertFalse(self.w.pending.isVisible())
        target = self.root/"进度.txt"
        with patch.object(QFileDialog,"getSaveFileName",return_value=(str(target),"")), \
             patch.object(QMessageBox,"information"):
            self.w.save_report()
        self.assertIn("车辆实例合计  2 个", target.read_text(encoding="utf-8-sig"))

    def test_split_preview(self):
        folder = self.root/"six"
        folder.mkdir()
        for n in range(6):
            Image.new("L",(100,100)).save(folder/f"{n}_A.png")
        self.w.open_project(folder,self.out)
        self.click(50,50)
        self.key(Qt.Key_PageDown)
        self.assertIn("1 / 4000", self.w.project_total.text())
        with patch.object(QInputDialog,"exec_",autospec=True,return_value=0):
            self.w.export_dataset()
        dlg = self.w.findChild(QInputDialog)
        self.assertIn("训练 5 张，测试 1 张",dlg.labelText())
        dlg.setIntValue(50)
        self.assertIn("训练 3 张，测试 3 张",dlg.labelText())

    def test_zoom_and_pan(self):
        v = self.v
        pos = QPointF(312, 249)
        xy = v.source(pos)
        self.wheel(4, Qt.ControlModifier)
        self.assertAlmostEqual(xy[0], v.source(pos)[0])
        self.assertAlmostEqual(xy[1], v.source(pos)[1])
        start = v.center.x()
        self.drag((810, 466), (820, 466), button=Qt.MiddleButton)
        self.assertAlmostEqual(v.center.x(), start-10, delta=.25)
        self.click(810, 466)
        b = Box.parse(self.txt.read_text().strip())
        self.assertAlmostEqual(b.x, 810, delta=.1)
        self.assertAlmostEqual(b.y, 466, delta=.1)
        self.key(Qt.Key_F)
        self.assertEqual(v.fit, "all")
        self.key(Qt.Key_Z)
        self.assertEqual(v.fit, "tile")
        self.key(Qt.Key_H)
        self.assertFalse(v.hidden)

    def test_directory_and_empty_scan(self):
        w = self.w
        source = self.root/"图像"
        source.mkdir()
        for name in ("图10.png", "图2.png"):
            Image.new("L", (240, 80)).save(source/name)
        self.assertTrue(w.open_project(source, self.out))
        self.assertEqual(w.paths[0].name, "图2.png")
        self.key(Qt.Key_Return)
        self.assertFalse(w.doc.path.exists())
        self.key(Qt.Key_Return)
        self.assertEqual(w.doc.path.read_bytes(), b"")
        self.key(Qt.Key_PageDown)
        self.assertEqual(w.index, 1)
        self.click(2, 2)
        self.assertFalse(w.doc.path.exists())
        self.click(55, 32)
        self.assertEqual(len(w.doc.boxes), 1)
        self.key(Qt.Key_PageUp)
        self.assertEqual(len(w.checked), 2)
        self.assertEqual(len(w.doc.boxes), 0)
        self.key(Qt.Key_PageDown)
        self.assertEqual(len(w.doc.boxes), 1)

    def test_failed_save_is_rolled_back(self):
        with patch("labels.os.replace", side_effect=PermissionError("denied")), \
                patch.object(QMessageBox, "critical") as alert:
            self.click(805, 475)
            self.assertEqual(alert.call_count, 1)
        self.assertFalse(self.w.doc.boxes)
        self.assertFalse(self.txt.exists())


if __name__ == "__main__":
    unittest.main()
