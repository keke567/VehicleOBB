"""Window controls for the vehicle annotation desk."""
from PyQt5.QtCore import Qt, QRectF
from PyQt5.QtGui import QColor, QIcon, QPixmap, QPainter, QPen
from PyQt5.QtSvg import QSvgRenderer
from PyQt5.QtWidgets import (QWidget, QPushButton, QLabel, QHBoxLayout, QVBoxLayout,
                             QComboBox, QSizePolicy, QFrame)
from canvas import Canvas, SurveyMap, COLORS
from labels import TITLES

ICONS = {
    "logo": "M3 9V3h6 M15 3h6v6 M21 15v6h-6 M9 21H3v-6 M5.5 12l10-6 3.5 6-10 6z",
    "folder": "M2 6q0-2 2-2h5l2 3h9q2 0 2 2v9q0 2-2 2H4q-2 0-2-2z M2 10h20",
    "image": "M3 3h18v18H3z M3 17l5-5 4 4 4-6 5 6 M10 8a1.4 1.4 0 1 0-2.8 0 1.4 1.4 0 1 0 2.8 0",
    "out": "M20 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1v-5 M12 3v13 M7 11l5 5 5-5",
    "undo": "M9 5L3 11l6 6 M4 11h10q6 0 7 7",
    "redo": "M15 5l6 6-6 6 M20 11H10q-6 0-7 7",
    "left": "M15 5l-7 7 7 7",
    "right": "M9 5l7 7-7 7",
    "plus": "M5 12h14M12 5v14",
    "minus": "M5 12h14",
    "fit": "M3 9V4h5 M16 4h5v5 M21 15v5h-5 M8 20H3v-5 M8 9h8v6H8z",
    "tile": "M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z",
    "save": "M5 12l5 5 9-10",
    "copy": "M8 8h12v13H8z M4 16V3h11",
    "delete": "M3 6h18 M9 6V3h6v3 M6 6l1 15h10l1-15 M10 10v7 M14 10v7",
    "help": "M12 21a9 9 0 1 1 0-18 9 9 0 0 1 0 18z M9.3 9a2.7 2.7 0 1 1 4 2.4Q12 12 12 14 M12 17h.01",
    "contrast": "M12 21a9 9 0 1 1 0-18 9 9 0 0 1 0 18z M12 3v18 M16 5v14 M19 7v10",
}


def icon(name, color="#c5d1df"):
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
           f'<path d="{ICONS[name]}" fill="none" stroke="{color}" stroke-width="1.8" '
           f'stroke-linecap="round" stroke-linejoin="round"/></svg>')
    pix = QPixmap(64, 64)
    pix.fill(Qt.transparent)
    painter = QPainter(pix)
    QSvgRenderer(svg.encode()).render(painter, QRectF(0, 0, 64, 64))
    painter.end()
    return QIcon(pix)


STYLE = """
QWidget { color:#e3eaf4; background:#151b24; font-size:13px; }
QWidget#header { background:#181f2a; border-bottom:1px solid #2b3442; }
QWidget#tools { background:#121821; border-bottom:1px solid #28303c; }
QWidget#footer { background:#10151c; border-top:1px solid #2b3442; }
QFrame#rule {background:#2b3543;}
QLabel {background:transparent;}
QLabel#brand {font-size:16px; font-weight:700;}
QLabel#heading {font-size:14px; font-weight:600; color:#f3f6fb;}
QLabel#dim {color:#98aabe; font-size:12px;}
QLabel#mint {color:#55e7cf;font-weight:600;}
QLabel#number {color:#edf3ff; font-size:15px; font-weight:600;}
QLabel#hint {color:#b7c9df;}
QPushButton,QComboBox {
    padding:0 9px; border:1px solid #354153; border-radius:5px; background:#202936;
    min-height:30px;
}
QPushButton[flat="true"] {border-color:transparent;background:transparent;}
QPushButton:hover,QComboBox:hover {background:#2a394c; border-color:#536987;}
QPushButton:pressed {background:#354760;}
QPushButton:disabled {color:#617085; border-color:transparent;}
QPushButton:checked {background:#203854; border-color:#548fe0; color:#a9d2ff; font-weight:600;}
QPushButton#primary {background:#316dc6; border-color:#397cde; font-weight:600; color:white;}
QPushButton#primary:hover {background:#3e80e0;}
QPushButton#primary:disabled {background:#202936; color:#667487; border-color:transparent;}
QPushButton#small {color:#4cead4;min-height:36px;font-weight:600;}
QPushButton#large {color:#ffb554;min-height:36px;font-weight:600;}
QPushButton#small:checked {background:#143837; border-color:#37cbb8;}
QPushButton#large:checked {background:#402f21; border-color:#ed9f43;}
QComboBox { padding-right:6px; }
QComboBox::drop-down {width:22px; border:0;}
QComboBox QAbstractItemView {padding:3px; border:1px solid #354153; selection-background-color:#28549b; outline:none;}
QAbstractItemView::item {min-height:28px;}
QToolTip {color:white;background:#263345;border:1px solid #455976;padding:5px;}
QLineEdit {background:#0c111a;border:1px solid #536987;padding:7px;}
"""


def row(parent, margin=(0, 0, 0, 0), gap=6):
    layout = QHBoxLayout(parent)
    layout.setContentsMargins(*margin)
    layout.setSpacing(gap)
    return layout


def col(parent):
    layout = QVBoxLayout(parent)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(0)
    return layout


def label(layout, txt="", name="", stretch=0):
    w = QLabel(txt)
    w.setObjectName(name)
    layout.addWidget(w, stretch)
    return w


def button(layout, txt, fn, tip="", glyph=None, name="", flat=False, toggle=False, stretch=0):
    w = QPushButton(txt)
    w.setObjectName(name)
    w.setFlat(flat)
    w.setFocusPolicy(Qt.NoFocus)
    w.setCursor(Qt.PointingHandCursor)
    w.setCheckable(toggle)
    if glyph:
        w.setIcon(icon(glyph))
        if not txt:
            w.setFixedWidth(34)
    w.setToolTip(tip)
    w.clicked.connect(lambda checked=False: fn())
    layout.addWidget(w, stretch)
    return w


class DropDown(QComboBox):
    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor("#9bafc7"), 1.4))
        x, y = self.width()-14, self.height()//2
        painter.drawLine(x-4, y-2, x, y+2)
        painter.drawLine(x, y+2, x+4, y-2)

    def wheelEvent(self, event):
        event.ignore()


def combo(layout, fn, stretch=1):
    w = DropDown()
    w.setFocusPolicy(Qt.NoFocus)
    w.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
    w.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
    w.activated[int].connect(fn)
    layout.addWidget(w, stretch)
    return w


def rule(layout, vertical=False):
    w = QFrame()
    w.setObjectName("rule")
    if vertical:
        w.setFixedSize(1, 19)
    else:
        w.setFixedHeight(1)
    layout.addWidget(w)


def strip(layout, name="", margin=(0, 0, 0, 0), gap=6):
    w = QWidget()
    w.setObjectName(name)
    layout.addWidget(w)
    return row(w, margin, gap)


def build(a):
    a.setWindowTitle("车辆旋转框标注")
    a.setWindowIcon(icon("logo", COLORS[0]))
    a.setMinimumSize(1030, 672)
    a.resize(1440, 930)
    a.setStyleSheet(STYLE)
    main = col(a)
    top = strip(main, "header", (16, 11, 14, 11), 8)
    label(top).setPixmap(icon("logo", COLORS[0]).pixmap(27))
    label(top, "车辆旋转框标注", "brand")
    top.addSpacing(9)
    rule(top, True)
    top.addSpacing(6)
    button(top, " 打开目录", lambda: a.browse(True), "批量打开同一目录的影像   Ctrl+O", "folder", "primary")
    button(top, " 单张", lambda: a.browse(False), "打开一张影像", "image")
    top.addSpacing(8)
    a.prev_img = button(top, "", lambda: a.next_image(-1), "上一张   Page Up", "left", flat=True)
    a.files = combo(top, a.load_index)
    a.counter = label(top, "", "dim")
    a.next_img = button(top, "", lambda: a.next_image(1), "下一张   Page Down", "right", flat=True)
    top.addSpacing(6)
    a.saved = label(top, "", "mint")
    top.addSpacing(6)
    button(top, " 标签目录", a.choose_out, "更换标签目录并读取该目录的标注", "out")
    button(top, "", a.help, "使用说明   F1", "help", flat=True)

    body = row(None, gap=0)
    main.addLayout(body, 1)
    left = col(None)
    body.addLayout(left, 1)
    a.canvas = v = Canvas(a)
    tools = strip(left, "tools", (10, 6, 10, 6), 4)
    a.undo_btn = button(tools, "", a.undo, "撤销   Ctrl+Z", "undo", flat=True)
    a.redo_btn = button(tools, "", lambda: a.undo(True), "重做   Ctrl+Y", "redo", flat=True)
    rule(tools, True)
    button(tools, "", lambda: v.zoom(1/1.2), "缩小   Ctrl+滚轮", "minus", flat=True)
    a.zoom_label = label(tools, "1.00×")
    a.zoom_label.setFixedWidth(56)
    a.zoom_label.setAlignment(Qt.AlignCenter)
    button(tools, "", lambda: v.zoom(1.2), "放大   Ctrl+滚轮", "plus", flat=True)
    button(tools, " 全图 F", lambda: v.frame("all"), "适应原图", "fit", flat=True)
    button(tools, " 分块 Z", a.at_cursor, "定位光标所在分块，或回到当前分块", "tile", flat=True)
    tools.addStretch(1)
    a.stretch = button(tools, " 增强", a.display, "仅增强显示对比度，不改动原图", "contrast", toggle=True)
    a.pixels = button(tools, "像素", a.display, "关闭平滑插值，查看原始像素边界", toggle=True)
    left.addWidget(v, 1)
    msg = strip(left, "tools", (14, 9, 14, 9))
    a.hint = label(msg, "", "hint", 1)
    a.hint.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    a.coord = label(msg, "", "dim")

    right = QWidget()
    right.setFixedWidth(308)
    body.addWidget(right)
    side = col(right)
    side.setContentsMargins(15, 12, 15, 12)
    side.setSpacing(9)

    head = strip(side)
    label(head, "车辆类别", "heading", 1)
    a.total = label(head, "本图 0 辆", "dim")
    buttons = strip(side)
    a.classes = [button(buttons, title, lambda i=i: a.classify(i), f"{i+1}   {title}",
                        name=("small", "large")[i], toggle=True, stretch=1)
                 for i, title in enumerate(TITLES)]
    rule(side)
    head = strip(side)
    a.target = label(head, "标注模板", "heading", 1)
    a.status = label(head, "连续落框", "mint")
    modes = strip(side)
    a.modes = {k: button(modes, f"{k}  {txt}", lambda k=k: a.set_mode(k), tip, toggle=True, stretch=1)
               for k, txt, tip in (("R", "角度", "滚轮旋转 3°，按住 Shift 每格 0.5°"),
                                   ("S", "大小", "滚轮调整长边 0.5 px，按住 Shift 每格 0.1 px"),
                                   ("T", "拖框", "从车尾角拖到车头对角，松手即保存。Shift 仅记模板"))}
    direction = strip(side, gap=3)
    label(direction, "车尾角 → 车头对角", "dim", 1)
    button(direction, "反向 V", lambda: a.direction(True), "翻转选中车辆或当前模板的车头")
    a.pending = button(direction, "旧框 N", a.next_pending, "定位缺少方向的旧版标注")
    readings = strip(side, margin=(1, 1, 1, 1))
    a.numbers = []
    for i, title in enumerate(("长 × 宽  / px", "长宽比", "角度")):
        values = col(None)
        readings.addLayout(values, (5, 3, 3)[i])
        label(values, title, "dim")
        values.addSpacing(2)
        a.numbers.append(label(values, "", "number"))
    presets = strip(side)
    a.templates = combo(presets, a.use_preset)
    a.add_preset = button(presets, "", a.save_preset, "将当前参数另存为命名模板", "plus")
    a.del_preset = button(presets, "", a.remove_preset, "管理并删除已存的模板", "minus")
    actions = strip(side)
    a.pick = button(actions, " 取作模板  E", a.sample, "取用选中框的类别、大小和方向", "copy", stretch=1)
    a.drop = button(actions, " 删除  Del", a.delete, "删除选中框", "delete", stretch=1)
    rule(side)
    nav = strip(side)
    label(nav, "分块检查", "heading")
    nav.addSpacing(5)
    a.grids = combo(nav, a.choose_grid)
    a.grids.addItems(["精细  96 × 64", "标准  160 × 112", "快速  256 × 176"])
    a.map = SurveyMap(a)
    side.addWidget(a.map, 1)
    progress = strip(side)
    a.position = label(progress, "", "", 1)
    a.progress = label(progress, "", "dim")
    nav = strip(side)
    a.back = button(nav, "A", lambda: a.jump(a.tile-1), "上一块", "left")
    a.check = button(nav, "检查完成  ↵", a.review, "确认当前块已检查，自动定位下一块", name="primary", stretch=1)
    a.forward = button(nav, "D", lambda: a.jump(a.tile+1), "下一块", "right")
    footer = strip(main, "footer", (14, 6, 15, 6), 12)
    a.path = label(footer, "", "dim", 1)
    a.path.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    a.project_total = label(footer, "", "mint")
    a.project_total.setToolTip("当前项目已保存的原图车辆数。导出时按实例 ID 校验，重叠切片不重复计数。")
    button(footer, "数据说明", a.save_report, "保存当前项目的实例数、分组和逐图统计，可在标注途中使用")
    button(footer, "导入数据集", a.import_dataset, "从 RareVehicles 整景标注恢复独立项目")
    button(footer, "导出数据集", a.export_dataset, "导出本项目影像、车辆标注、数据说明和车辆明细", name="primary")
