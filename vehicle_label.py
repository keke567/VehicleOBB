"""Local desktop editor for very small vehicles in remote sensing imagery."""
import sys
from uuid import uuid4
from pathlib import Path

from PyQt5.QtCore import Qt, QTimer, QEvent
from PyQt5.QtGui import QFont
from PyQt5.QtWidgets import (QApplication, QWidget, QMessageBox, QFileDialog,
                             QInputDialog, QProgressDialog)
from PIL import Image
from labels import Labels, Grid, TITLES, GRIDS, TARGET
from project import (Preferences, SAMPLE, images, read_image, to_qimage,
                     read_json, save_json, other_label_count)
from panel import build


class Editor(QWidget):
    def __init__(self, prefs=None):
        super().__init__()
        self.prefs = prefs or Preferences()
        self.brushes = self.prefs.brushes
        self.paths = []
        self.doc = self.selected = self.source = self.out = None
        self.tile, self.index = 0, -1
        self.checked = set()
        self.kind = 0
        self.mode = "R"
        self.settings_failed = False
        self.other_count = 0
        self.split_ratio = 20
        self.notify_timer = QTimer(self)
        self.notify_timer.setSingleShot(True)
        self.notify_timer.timeout.connect(self.instructions)
        self.store_timer = QTimer(self)
        self.store_timer.setSingleShot(True)
        self.store_timer.timeout.connect(self.store)
        build(self)
        self.setAcceptDrops(True)
        grid = self.prefs.state.get("grid", 1)
        self.grids.setCurrentIndex(grid if grid in range(len(GRIDS)) else 1)
        self.refresh_presets()
        self.sync()

    def start(self, argv):
        if argv:
            self.open_project(Path(argv[0]).resolve(), Path(argv[1]).resolve() if len(argv) > 1 else None)
            return
        state = self.prefs.state
        if state.get("source") and Path(state["source"]).exists():
            if self.open_project(Path(state["source"]), Path(state["out"]), state.get("last")):
                return
        if SAMPLE.is_file():
            self.open_project(SAMPLE, SAMPLE.parent.parent/"annfiles")
        else:
            self.browse(True)

    def browse(self, directory):
        base = str(self.paths[self.index].parent) if self.paths else ""
        if directory:
            path = QFileDialog.getExistingDirectory(self, "选择影像目录", base)
        else:
            path = QFileDialog.getOpenFileName(self, "选择影像", base,
                      "影像 (*.png *.jpg *.jpeg *.tif *.tiff *.bmp *.webp)")[0]
        if path:
            self.open_project(Path(path))

    def dragEnterEvent(self, event):
        urls = event.mimeData().urls()
        if len(urls) == 1 and urls[0].isLocalFile():
            event.acceptProposedAction()

    def dropEvent(self, event):
        self.open_project(Path(event.mimeData().urls()[0].toLocalFile()))
        event.acceptProposedAction()

    def choose_out(self):
        if not self.paths:
            self.browse(True)
            return
        path = QFileDialog.getExistingDirectory(self, "切换标签目录，读取新目录的标注（原目录保留）", str(self.out))
        if path:
            self.open_project(self.source, Path(path), self.paths[self.index].name)

    def open_project(self, source, out=None, last=None):
        try:
            paths = images(source)
            if out is None:
                folder = paths[0].parent
                default = (folder.parent if folder.name.lower() == "images" else folder)/"annfiles"
                dialog = QMessageBox(self)
                dialog.setWindowTitle("选择自动保存位置")
                dialog.setText(f"将读取并更新同名 DOTA 标签。\n\n{default}\n\n影像文件保持原样。")
                use = dialog.addButton("使用此目录", QMessageBox.AcceptRole)
                pick = dialog.addButton("选择其他目录", QMessageBox.ActionRole)
                dialog.addButton("取消", QMessageBox.RejectRole)
                dialog.setDefaultButton(use)
                dialog.exec_()
                if dialog.clickedButton() == pick:
                    path = QFileDialog.getExistingDirectory(self, "选择自动保存标签的文件夹", str(folder))
                    if not path:
                        return False
                    out = Path(path)
                elif dialog.clickedButton() == use:
                    out = default
                else:
                    return False
            out.mkdir(exist_ok=True, parents=True)
            idx = next((i for i, p in enumerate(paths) if p.name == last), 0)
            return self.load_index(idx, (source, out, paths))
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "无法打开项目", str(exc))
            return False

    def load_index(self, i, project=None):
        source, out, paths = project or (self.source, self.out, self.paths)
        if not (0 <= i < len(paths)):
            return False
        image_path = paths[i]
        try:
            im = read_image(image_path)
            doc = Labels(out / (image_path.stem+".txt"), im.width, im.height, image_path)
            grid = Grid(*im.size, self.grids.currentIndex())
            progress = self.prefs.progress(image_path, doc.path, grid)
            view = to_qimage(im, self.stretch.isChecked())
        except (OSError, ValueError, MemoryError, Image.DecompressionBombError, SyntaxError) as exc:
            self.files.setCurrentIndex(self.index)
            QMessageBox.warning(self, "影像或标注读取失败", f"{image_path}\n{exc}")
            return False
        self.canvas.reset_input()
        self.selected = None
        self.mode = "R"
        self.source, self.out, self.paths = source, out, paths
        self.index, self.im, self.doc = i, im, doc
        self.other_count = other_label_count(paths, out, image_path)
        if project:
            self.split_ratio = 20
            self.files.clear()
            self.files.addItems([p.name for p in paths])
        self.files.setCurrentIndex(i)
        self.files.setToolTip(str(image_path))
        self.counter.setText(f"{i+1} / {len(paths)}")
        self.setWindowTitle(f"{image_path.name}   ·   车辆旋转框标注 1.1")
        self.path.setToolTip(str(doc.path))
        self.path.setText(f"{im.width} × {im.height}    /    DOTA    {doc.path}")
        self.canvas.img = view
        self.canvas.smooth = not self.pixels.isChecked()
        self.map.refresh()
        self.load_grid(grid, progress)
        self.store()
        self.canvas.setFocus()
        if image_path == SAMPLE:
            self.notify("按 T 从车尾角拖到车头对角，松手即保存。之后单击车心连续标注。", 4800)
        return True

    def display(self):
        if self.doc:
            self.canvas.smooth = not self.pixels.isChecked()
            self.canvas.img = to_qimage(self.im, self.stretch.isChecked())
            self.map.refresh()
            self.canvas.update()

    def load_grid(self, grid, path):
        self.grid, self.progress_path = grid, path
        state = read_json(path)
        restore = self.doc.data is not None or state.get("empty_scan", False)
        self.checked = {i for i in state.get("done", []) if i in range(grid.count)} if restore else set()
        default = grid.locate(884, 447) if self.paths[self.index] == SAMPLE else 0
        self.jump(min(grid.count-1, max(0, int(state.get("tile", default)))), save=False)

    def choose_grid(self, mode):
        if not self.doc or self.grid.mode == mode:
            return
        g = Grid(*self.im.size, mode)
        xy = self.canvas.center
        try:
            path = self.prefs.progress(self.paths[self.index], self.doc.path, g)
        except OSError as exc:
            self.grids.setCurrentIndex(self.grid.mode)
            QMessageBox.warning(self, "不能读取分块记录", str(exc))
            return
        self.load_grid(g, path)
        self.jump(g.locate(xy.x(), xy.y()))
        self.store()
        self.notify("各分块尺寸分别记录检查进度，所有分块共用本图标签。")

    def next_image(self, direction):
        self.load_index(self.index+direction)

    def jump(self, tile, save=True):
        if not self.doc or not 0 <= tile < self.grid.count:
            return
        self.selected = None
        if self.mode == "T":
            self.mode = "R"
        self.tile = tile
        self.canvas.frame("tile")
        self.sync()
        if save:
            self.store_progress()

    def at_cursor(self):
        if self.doc:
            pos = self.canvas.cursor_pos
            if pos is not None:
                self.jump(self.grid.locate(*self.canvas.source(pos)))
            else:
                self.jump(self.tile)

    def review(self):
        if self.canvas.fit != "tile":
            self.jump(self.tile)
            self.notify("已回到当前分块，核对蓝色边框内的车辆后再按 Enter。")
            return
        count = self.grid.count
        if self.doc.data is not None or len(self.checked | {self.tile}) == count:
            if not self.persist(lambda: self.doc.save(self.doc.boxes)):
                return
        self.checked.add(self.tile)
        if len(self.checked) == count:
            self.store_progress()
            self.sync()
            self.notify("本图所有分块已检查。按 Page Down 转到下一张。", 5000)
        else:
            self.jump(next((self.tile+k) % count for k in range(1, count)
                           if (self.tile+k) % count not in self.checked))

    def store(self):
        self.store_timer.stop()
        if self.doc:
            self.prefs.state.update(source=str(self.source), out=str(self.out),
                                    last=self.paths[self.index].name, grid=self.grid.mode)
        try:
            self.prefs.save()
        except OSError as exc:
            self.preference_error(exc)

    def store_progress(self):
        try:
            save_json(self.progress_path, {"tile": self.tile, "done": sorted(self.checked),
                                           "empty_scan": self.doc.data is None})
        except OSError as exc:
            self.preference_error(exc)

    def preference_error(self, exc):
        if not self.settings_failed:
            self.settings_failed = True
            QMessageBox.warning(self, "本地设置写入失败", f"无法记住模板或检查进度。车辆标签另存到标签目录。\n{exc}")

    def persist(self, fn):
        try:
            fn()
        except (OSError, ValueError) as exc:
            self.sync()
            QMessageBox.critical(self, "保存失败", f"本次操作未生效，原有标签保留。\n{exc}")
            return False
        return True

    def current(self):
        if self.selected is not None:
            return self.doc.boxes[self.selected]
        return self.brushes[self.kind]

    def sync(self):
        self.notify_timer.stop()
        active = self.selected is not None
        b = self.current()
        self.target.setText(f"已选车辆  #{self.selected+1}" if active else "标注模板")
        self.status.setText("修改单框" if active else ("拖动对角线" if self.mode == "T" else "连续落框"))
        self.pick.setEnabled(active)
        self.drop.setEnabled(active)
        self.undo_btn.setEnabled(bool(self.doc and self.doc.before))
        self.redo_btn.setEnabled(bool(self.doc and self.doc.after))
        self.prev_img.setEnabled(self.index > 0)
        self.next_img.setEnabled(self.index+1 < len(self.paths))
        self.back.setEnabled(bool(self.doc and self.tile > 0))
        self.forward.setEnabled(bool(self.doc and self.tile < self.grid.count-1))
        self.check.setEnabled(bool(self.doc))
        self.templates.setEnabled(not active)
        for key, btn in self.modes.items():
            btn.setChecked(key == self.mode)
        boxes = self.doc.boxes if self.doc else ()
        pending = sum(not x.directed for x in boxes)
        self.total.setText(f"本图 {len(boxes)} 辆")
        self.pending.setVisible(bool(pending))
        total = "请核对标签" if self.other_count is None else f"{self.other_count+len(boxes)} / {TARGET}"
        self.project_total.setText(f"项目实例  {total}" if self.doc else "")
        for k, btn in enumerate(self.classes):
            btn.setChecked(b.kind == k)
            btn.setText(f"{k+1}  {TITLES[k]}   {sum(x.kind == k for x in boxes)}")
        if self.doc:
            self.saved.setText("✓ 已保存" if self.doc.data is not None else "待标注")
            self.position.setText(f"分块  {self.tile+1} / {self.grid.count}")
            self.progress.setText(f"已检查  {len(self.checked)} / {self.grid.count}")
            self.check.setText("已检查  ↵" if self.tile in self.checked else "检查完成  ↵")
        self.readout(b)
        self.instructions()
        self.canvas.update()
        self.map.update()

    def readout(self, b):
        self.numbers[0].setText(f"{b.length:.1f} × {b.width:.1f}")
        self.numbers[1].setText(f"{b.length/b.width:.2f}" if b.width else "—")
        self.numbers[2].setText(f"{b.angle % 360:.1f}°" if b.directed else f"{b.angle % 360:.0f}°?")

    def instructions(self):
        if not self.doc:
            msg = "可拖放一个文件夹或一张影像"
        elif self.mode == "T":
            msg = "从车尾角拖到车头对角，松手即保存   ·   Shift 只记模板   ·   Esc 取消"
        elif self.selected is not None and not self.current().directed:
            msg = "旧框缺方向   ·   Ctrl + 单击车头端，或按 T 从车尾向车头重画"
        elif self.selected is not None:
            msg = "拖动移框   ·   V 反向   ·   E 取作模板   ·   Esc 取消选中"
        else:
            what = "旋转" if self.mode == "R" else "调大小"
            msg = f"单击车心连续标注   ·   滚轮{what}   ·   V 反向   ·   T 拖框"
        self.hint.setText(msg)

    def notify(self, msg, ms=3200):
        self.hint.setText(msg)
        self.notify_timer.start(ms)

    def select(self, i):
        self.canvas.cancel()
        self.selected = i
        if self.mode == "T":
            self.mode = "R"
        self.sync()

    def escape(self):
        self.select(None)

    def set_mode(self, mode):
        self.canvas.cancel()
        self.mode = mode
        self.canvas.wheel_rest = 0
        self.sync()

    def direction(self, flip=False):
        if self.canvas.drag:
            return
        b = self.current()
        if flip:
            b = b.turn(180)
        self.adjust(b.change(directed=True))

    def next_pending(self):
        boxes = self.doc.boxes
        start = 0 if self.selected is None else self.selected+1
        for n in range(len(boxes)):
            i = (start+n) % len(boxes)
            b = boxes[i]
            if not b.directed:
                self.jump(self.grid.locate(b.x, b.y))
                self.select(i)
                break

    def classify(self, k):
        if self.selected is not None:
            self.edit(self.current().change(kind=k))
        else:
            self.kind = k
        self.sync()

    def wheel(self, steps, fine):
        b = self.current()
        if self.mode == "S":
            self.adjust(b.resize(steps*(.1 if fine else .5)))
        else:
            self.adjust(b.turn(steps*(.5 if fine else 3)))

    def adjust(self, b):
        if self.selected is not None:
            self.edit(b)
        elif not self.doc or b.length <= max(self.im.size):
            self.brushes[b.kind] = b.template()
            self.store_timer.start(300)
            self.sync()

    def valid(self, b, ignore=None):
        if b.width < .999999:
            self.notify("框的短边至少为 1 像素。请放大后沿车辆两角拖框。")
            return False
        if not b.inside(*self.im.size):
            self.notify("红框超出原图，未写入。请移动中心或缩小框。")
            return False
        for i, other in enumerate(self.doc.boxes):
            if i != ignore and b.contains(other.x, other.y) and other.contains(b.x, b.y):
                self.notify(f"与已有车辆 #{i+1} 的中心重叠，未写入。可右键选中该车调整。")
                return False
        return True

    def place(self, b):
        b = b.change(uid=uuid4().hex, directed=True)
        if self.valid(b) and self.persist(lambda: self.doc.commit((*self.doc.boxes, b))):
            self.sync()
            return True
        return False

    def edit(self, b):
        i = self.selected
        if i is None or not self.valid(b, i):
            return False
        boxes = list(self.doc.boxes)
        boxes[i] = b
        if self.persist(lambda: self.doc.commit(boxes)):
            self.sync()
            return True
        return False

    def drawn(self, b, template_only):
        if self.selected is not None:
            if self.edit(b):
                self.set_mode("R")
            return
        if b.width < .999999 or not b.inside(*self.im.size):
            self.notify("请在影像内拖出短边至少 1 像素的框。")
            return
        if template_only or self.place(b):
            self.brushes[self.kind] = b.template()
            self.store()
            self.set_mode("R")
            self.notify("模板已更新，未新增标注。" if template_only else "已标 1 辆并更新模板。单击下一辆的中心继续。")

    def delete(self):
        if self.selected is None:
            return
        boxes = list(self.doc.boxes)
        del boxes[self.selected]
        if self.persist(lambda: self.doc.commit(boxes)):
            self.escape()

    def undo(self, redo=False):
        if self.doc and self.persist(lambda: self.doc.undo(redo)):
            self.escape()

    def sample(self):
        if self.selected is not None:
            self.set_brush(self.current())
            self.notify("已取用选中车辆的模板，可直接连续落框。")

    def set_brush(self, b):
        self.kind = b.kind
        self.brushes[b.kind] = b.template()
        self.escape()
        self.store()

    def refresh_presets(self):
        self.templates.clear()
        self.templates.addItem("选用已存模板…")
        for name, b in self.prefs.presets.items():
            self.templates.addItem(f"{TITLES[b.kind]} · {name}", name)
        self.del_preset.setEnabled(bool(self.prefs.presets))

    def use_preset(self, i):
        if i:
            self.set_brush(self.prefs.presets[self.templates.itemData(i)])
        self.templates.setCurrentIndex(0)

    def save_preset(self):
        b = self.current().template()
        key, ok = QInputDialog.getText(self, "另存模板", "模板名称",
                         text=f"{b.length:.1f}×{b.width:.1f}  {b.angle:.1f}°")
        key = key.strip()
        if not ok or not key:
            return
        if key in self.prefs.presets:
            if QMessageBox.question(self, "重名模板", f"替换模板「{key}」？") != QMessageBox.Yes:
                return
        self.prefs.presets[key] = b
        self.store()
        self.refresh_presets()

    def remove_preset(self):
        key, ok = QInputDialog.getItem(self, "删除模板", "选择要删除的模板",
                                      list(self.prefs.presets), editable=False)
        if ok and key in self.prefs.presets:
            if QMessageBox.question(self, "删除模板", f"删除「{key}」？已有标注将保留。") == QMessageBox.Yes:
                del self.prefs.presets[key]
                self.store()
                self.refresh_presets()

    def keyPressEvent(self, e):
        k, mods = e.key(), e.modifiers()
        ctrl, shift = mods & Qt.ControlModifier, mods & Qt.ShiftModifier
        v = self.canvas
        if k == Qt.Key_Escape:
            self.escape()
            return
        if v.drag:
            return
        if e.isAutoRepeat() and k not in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down):
            return
        if k == Qt.Key_F1:
            self.help()
        elif ctrl and k == Qt.Key_O:
            self.browse(True)
        elif not self.doc:
            return
        elif ctrl:
            if k == Qt.Key_Z:
                self.undo(bool(shift))
            elif k == Qt.Key_Y:
                self.undo(True)
            elif k == Qt.Key_S and self.persist(lambda: self.doc.save(self.doc.boxes)):
                self.sync()
                self.notify("本图标签已保存。")
        elif k in (Qt.Key_1, Qt.Key_2):
            self.classify(k - Qt.Key_1)
        elif k in (Qt.Key_R, Qt.Key_S, Qt.Key_T):
            self.set_mode(chr(k))
        elif k == Qt.Key_V:
            self.direction(True)
        elif k == Qt.Key_N:
            self.next_pending()
        elif k == Qt.Key_Q:
            self.adjust(self.current().turn(90))
        elif k == Qt.Key_0:
            self.adjust(self.current().change(angle=0))
        elif k == Qt.Key_H:
            v.hidden = True
            v.update()
        elif k == Qt.Key_Space:
            v.space = True
            v.setCursor(Qt.OpenHandCursor)
            v.update()
        elif k == Qt.Key_E:
            self.sample()
        elif k == Qt.Key_Delete:
            self.delete()
        elif k in (Qt.Key_Enter, Qt.Key_Return):
            self.review()
        elif k in (Qt.Key_PageUp, Qt.Key_PageDown):
            self.next_image(-1 if k == Qt.Key_PageUp else 1)
        elif k in (Qt.Key_A, Qt.Key_D):
            self.jump(self.tile+(-1 if k == Qt.Key_A else 1))
        elif k == Qt.Key_F:
            v.frame("all")
        elif k == Qt.Key_Z:
            self.at_cursor()
        elif self.selected is not None:
            arrows = {Qt.Key_Left: (-1, 0), Qt.Key_Right: (1, 0),
                      Qt.Key_Up: (0, -1), Qt.Key_Down: (0, 1)}
            if k in arrows:
                x, y = arrows[k]
                b = self.current()
                step = 1 if shift else .25
                self.edit(b.change(x=b.x+x*step, y=b.y+y*step))

    def keyReleaseEvent(self, e):
        if not e.isAutoRepeat():
            if e.key() == Qt.Key_Space:
                self.canvas.space = False
                if not self.canvas.drag:
                    self.canvas.setCursor(Qt.CrossCursor)
            elif e.key() == Qt.Key_H:
                self.canvas.hidden = False
            self.canvas.update()

    def event(self, e):
        if e.type() == QEvent.WindowDeactivate and hasattr(self, "canvas"):
            self.canvas.reset_input()
            self.readout(self.current())
        return super().event(e)

    def closeEvent(self, event):
        self.store()
        super().closeEvent(event)

    def save_report(self):
        if not self.doc:
            return
        from dataset import progress_report
        dest, _ = QFileDialog.getSaveFileName(self, "另存数据说明",
            str(self.out.parent/"数据说明.txt"), "文本文件 (*.txt)")
        if not dest:
            return
        target = Path(dest)
        if target.resolve() in {(self.out/(p.stem+".txt")).resolve() for p in self.paths}:
            QMessageBox.warning(self, "请选择其他文件名", "此文件是工作标签，不能用数据说明覆盖。")
            return

        def create(progress):
            report = progress_report(self.paths, self.out, self.split_ratio, progress)
            report.save(target)
            return f"本项目共 {len(report.ids)} 个车辆实例。\n{target}"

        self.run_conversion(create)

    def export_dataset(self):
        from dataset import export_dataset, plan
        if not self.doc:
            return
        if not (self.paths[0].parent/"splits.csv").exists():
            dlg = QInputDialog(self)
            dlg.setWindowTitle("导出数据集")
            dlg.setInputMode(QInputDialog.IntInput)
            dlg.setIntRange(0,100)
            dlg.setIntValue(self.split_ratio)
            dlg.setOkButtonText("选择输出目录")
            dlg.setCancelButtonText("取消")

            def preview(ratio):
                try:
                    jobs = plan(self.paths,ratio)
                except ValueError as exc:
                    dlg.setLabelText(str(exc))
                    return
                n = sum(job[3]=="test" for job in jobs)
                groups = len({job[1] for job in jobs})
                dlg.setLabelText(f"共 {len(jobs)} 张原图，{groups} 个地点组。训练 {len(jobs)-n} 张，测试 {n} 张。\n"
                                 "同一地点的影像一起划分。测试地点占比 (%)")

            dlg.intValueChanged.connect(preview)
            preview(self.split_ratio)
            if not dlg.exec_():
                return
            self.split_ratio = dlg.intValue()
        dest = QFileDialog.getExistingDirectory(self, "选择输出父目录，将新建 RareVehicles")
        if dest:
            self.run_conversion(lambda cb: export_dataset(self.paths, self.out, Path(dest), self.split_ratio, cb))

    def import_dataset(self):
        from dataset import import_dataset
        src = QFileDialog.getExistingDirectory(self, "选择已导出的 RareVehicles 根目录")
        if src:
            dest = QFileDialog.getExistingDirectory(self, "选择工作目录，将新建 VehicleProject")
            if dest:
                result = self.run_conversion(lambda cb: import_dataset(Path(src), Path(dest), cb))
                if result:
                    self.open_project(result/"images", result/"annfiles")

    def run_conversion(self, fn):
        progress = QProgressDialog("准备数据集…", "取消", 0, 1, self)
        progress.setWindowTitle("车辆数据集")
        progress.setWindowModality(Qt.WindowModal)
        progress.setMinimumDuration(0)
        def update(index, total, name):
            progress.setMaximum(total)
            progress.setLabelText(f"{index+1} / {total}   {name}")
            progress.setValue(index)
            QApplication.processEvents()
            if progress.wasCanceled():
                raise InterruptedError()
        try:
            result = fn(update)
        except InterruptedError:
            return
        except Exception as exc:
            QMessageBox.warning(self, "数据集处理失败", str(exc))
            return
        finally:
            progress.close()
        QMessageBox.information(self, "数据集处理完成", str(result))
        return result

    def help(self):
        box = QMessageBox(self)
        box.setWindowTitle("标注操作   /   F1")
        box.setTextFormat(Qt.RichText)
        box.setText("""<h3>从一辆车开始</h3>
        <b>1 / 2</b>　小型车 / 大型车，分别记忆模板。<br>
        <b>R</b>　滚轮调角度，<b>Q</b> 转 90°，<b>0</b> 回水平。<br>
        <b>S</b>　滚轮等比缩放。按 <b>Shift</b> 细调角度或大小。<br>
        <b>T</b>　从车尾角拖到车头对角，松手保存并记住模板。<br>
        　　　 按住 <b>Shift</b> 松开只更新模板。<b>＋</b> 另存命名模板。<br>
        <b>V</b>　箭头指向车头，按 V 反转。<br>
        未选中时设置模板，之后按白箭头连续落框。选中时只改该车。<br>
        <b>Ctrl + 单击车头端</b>　修正方向。N 可定位旧版无方向框。<br>
        <b>左键</b>　依次点同排车身中心，虚线预览，实线已保存。
        <h3>修正标注</h3>
        点已有框选中，拖动或方向键移框（0.25 px，Shift 为 1 px）。<br>
        选中后 <b>R / S / T</b> 和 <b>1 / 2</b> 只改该框，T 重画替换。<br>
        <b>E</b> 取作模板　<b>Del</b> 删除　<b>Esc</b> 退出选中或取消拖动<br>
        <b>Ctrl+Z / Ctrl+Y</b> 撤销 / 重做　<b>Ctrl+S</b> 保存（含空图）
        <h3>分块检查</h3>
        <b>Ctrl+滚轮</b> 缩放　<b>空格拖动 / 中键</b> 平移　按住 <b>H</b> 看原图<br>
        <b>F</b> 全图　<b>Z</b> 到光标所在块　<b>A / D</b> 前后块　<b>Page Up / Down</b> 切图<br>
        蓝色虚线内按车心归属检查，线外留有相邻区域。<br>
        <b>Enter</b> 确认本块并前往未检查块。每次修改自动保存原图 DOTA 坐标。""")
        box.exec_()


def check_install(app):
    """Exercise the packaged image codecs, rendering and output in an isolated folder."""
    from tempfile import TemporaryDirectory
    if not SAMPLE.is_file():
        return 2
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        editor = Editor(Preferences(root))
        editor.setAttribute(Qt.WA_DontShowOnScreen)
        editor.show()
        if not editor.open_project(SAMPLE, root/"annfiles"):
            return 3
        app.processEvents()
        editor.place(editor.current().change(x=820.25, y=472.5, angle=-9))

        editor.classify(1)
        editor.place(editor.current().change(x=831.25, y=489.5, angle=-8))

        from dataset import export_dataset, import_dataset, polygon
        from rasterio.crs import CRS
        from rasterio.transform import from_origin
        ref = CRS.from_epsg(32650), from_origin(500000,4000000,.3,.3)
        if abs(polygon([[0,0],[1,0],[0,1]],ref)["coordinates"][0][0][0]-117) > .001:
            return 6
        ds = export_dataset([SAMPLE],editor.out,root)
        if not (ds/"数据说明.txt").exists() or not (ds/"车辆明细.csv").exists():
            return 7
        restored = import_dataset(ds,root)
        image = next((restored/"images").glob("*.tif"))
        loaded = Labels(restored/"annfiles"/(image.stem+".txt"), *editor.im.size, image)
        if [b.record() for b in loaded.boxes] != [b.record() for b in editor.doc.boxes]:
            return 5
        ok = ([b.kind for b in loaded.boxes] == [0, 1] and
              abs(loaded.boxes[0].x-820.25) < .0001 and not editor.grab().isNull())
        editor.close()
        return 0 if ok else 4


def main():
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps)
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName("VehicleOBB")
    app.setFont(QFont("Microsoft YaHei UI", 10))
    if sys.argv[1:] == ["--self-test"]:
        return check_install(app)
    editor = Editor()
    editor.showMaximized()
    editor.start(sys.argv[1:])
    return app.exec_()


if __name__ == "__main__":
    sys.exit(main())
