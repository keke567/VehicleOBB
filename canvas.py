"""Interactive source-coordinate viewport and clickable survey map."""
from math import hypot
from PyQt5.QtCore import Qt, QPointF, QRectF, QSize
from PyQt5.QtGui import QColor, QPainter, QPen, QPolygonF, QImage
from PyQt5.QtWidgets import QWidget

from labels import MARGIN, rotate

COLORS = ("#4cead4", "#ffb554")
BLUE = "#73afff"
WHITE = "#f6f9ff"


def pen(color, width=1, style=Qt.SolidLine):
    return QPen(QColor(color), width, style, Qt.SquareCap, Qt.MiterJoin)


class SurveyMap(QWidget):
    def __init__(self, owner):
        super().__init__()
        self.app = owner
        self.setMinimumHeight(84)
        self.setMaximumHeight(340)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("单击跳转到分块。蓝框是当前分块，青色是已检查的分块，白框是实际视野。")
        self.thumb = QImage()

    def sizeHint(self):
        return QSize(230, 180)

    def refresh(self):
        self.thumb = self.app.canvas.img.scaled(650, 700, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.update()

    def area(self):
        g = self.app.grid
        z = min((self.width()-4)/g.w, (self.height()-4)/g.h)
        return QRectF((self.width()-g.w*z)/2, (self.height()-g.h*z)/2, g.w*z, g.h*z)

    def mousePressEvent(self, e):
        if self.thumb.isNull() or e.button() != Qt.LeftButton:
            return
        r, g = self.area(), self.app.grid
        if r.contains(e.localPos()):
            self.app.jump(g.locate((e.x()-r.x())*g.w/r.width(), (e.y()-r.y())*g.h/r.height()))

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#0c1016"))
        if self.thumb.isNull():
            return
        a, g = self.app, self.app.grid
        r = self.area()
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.drawImage(r, self.thumb)
        z = r.width() / g.w
        p.translate(r.topLeft())

        def scaled(rect):
            return QRectF(*(n*z for n in rect))

        for i in a.checked:
            p.fillRect(scaled(g.rect(i)), QColor(48, 229, 181, 90))
        p.setPen(pen("#66ffffff"))
        if r.width()/g.cols > 4 and r.height()/g.rows > 4:
            for c in range(1, g.cols):
                x = c*r.width()/g.cols
                p.drawLine(QPointF(x, 0), QPointF(x, r.height()))
            for row in range(1, g.rows):
                y = row*r.height()/g.rows
                p.drawLine(QPointF(0, y), QPointF(r.width(), y))
        p.setPen(pen(WHITE))
        p.drawRect(scaled(a.canvas.visible().getRect()).intersected(QRectF(0, 0, r.width(), r.height())))
        tile = scaled(g.rect(a.tile))
        p.fillRect(tile, QColor(60, 137, 255, 75))
        p.setPen(pen(BLUE, 2))
        p.drawRect(tile)


class Canvas(QWidget):
    def __init__(self, owner):
        super().__init__()
        self.app = owner
        self.img = QImage()
        self.z = 1.
        self.center = QPointF()
        self.fit = "tile"
        self.space = self.hidden = False
        self.drag = self.cursor_pos = self.draft = None
        self.wheel_rest = 0
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.CrossCursor)
        self.smooth = True

    def reset_input(self):
        self.space = self.hidden = False
        self.cancel()
        self.cursor_pos = None
        self.wheel_rest = 0

    def cancel(self):
        self.drag = self.draft = None
        self.setCursor(Qt.OpenHandCursor if self.space else Qt.CrossCursor)
        self.update()

    def origin(self):
        return QPointF(self.width()/2, self.height()/2) - self.center*self.z

    def screen(self, x, y):
        return self.origin() + QPointF(x, y)*self.z

    def source(self, pos):
        xy = (pos-self.origin())/self.z
        return xy.x(), xy.y()

    def visible(self):
        return QRectF(*self.source(QPointF()), self.width()/self.z, self.height()/self.z)

    def refresh(self):
        a = self.app
        if self.img.isNull():
            return
        self.center = QPointF(max(0, min(self.img.width(), self.center.x())),
                              max(0, min(self.img.height(), self.center.y())))
        a.map.update()
        a.zoom_label.setText(f"{self.z:.2f}×")
        self.update()

    def frame(self, mode):
        if self.img.isNull():
            return
        self.cancel()
        self.fit = mode
        if mode == "tile":
            box = QRectF(*self.app.grid.rect(self.app.tile)).adjusted(-MARGIN, -MARGIN, MARGIN, MARGIN)
        else:
            box = QRectF(self.img.rect())
        self.center = box.center()
        self.z = min(80., self.width()/box.width(), self.height()/box.height())
        self.refresh()

    def resizeEvent(self, event):
        if self.fit:
            self.frame(self.fit)
        else:
            self.refresh()

    def zoom(self, ratio, pos=None):
        if self.img.isNull() or self.drag:
            return
        if pos is None:
            pos = QPointF(self.width()/2, self.height()/2)
        anchor = QPointF(*self.source(pos))
        low = min(self.width()/self.img.width(), self.height()/self.img.height(), 1.)
        self.z = max(low, min(80., self.z*ratio))
        self.fit = None
        self.center += anchor-QPointF(*self.source(pos))
        self.refresh()

    def hit(self, x, y):
        items = self.app.doc.boxes
        return min((i for i, b in enumerate(items) if b.contains(x, y)),
                   key=lambda i: hypot(x-items[i].x, y-items[i].y), default=None)

    def wheelEvent(self, e):
        if self.img.isNull() or self.drag:
            return
        pos = e.position() if hasattr(e, "position") else e.posF()
        self.cursor_pos = pos
        delta = e.angleDelta().y()
        if not delta:
            return
        self.wheel_rest += delta
        steps = int(self.wheel_rest/120)
        self.wheel_rest -= steps*120
        if not steps:
            return
        if e.modifiers() & Qt.ControlModifier:
            self.zoom(1.2**steps, pos)
        elif not self.hidden:
            self.app.wheel(steps, bool(e.modifiers() & Qt.ShiftModifier))
        e.accept()

    def mousePressEvent(self, e):
        if self.img.isNull():
            return
        self.setFocus()
        self.cursor_pos = e.localPos()
        a = self.app
        if self.drag:
            if e.button() == Qt.RightButton:
                a.escape()
            return
        pos = self.cursor_pos
        if e.button() == Qt.MiddleButton or (e.button() == Qt.LeftButton and self.space):
            self.drag = "pan", pos, self.center
            self.setCursor(Qt.ClosedHandCursor)
            return
        if self.hidden:
            return
        x, y = self.source(pos)
        if not QRectF(self.img.rect()).contains(x, y):
            return
        if e.button() == Qt.RightButton:
            a.select(self.hit(x, y))
            return
        if e.button() != Qt.LeftButton:
            return
        if e.modifiers() & Qt.ControlModifier:
            i = self.hit(x, y)
            if i is not None:
                a.select(i)
                b = a.current()
                u, _ = rotate(x-b.x, y-b.y, -b.angle)
                if abs(u) < b.length*.12:
                    a.notify("请点击更靠近车头的一端。")
                else:
                    a.direction(u < 0)
            return
        if a.mode == "T":
            self.drag = "draw", (x, y), a.current()
        else:
            i = self.hit(x, y)
            if i is not None:
                a.select(i)
                self.drag = "move", (x, y), a.current()
            elif a.selected is not None:
                a.select(None)
            else:
                a.place(a.current().change(x=x, y=y))
        self.update()

    def update_drag(self, pos):
        mode, start, old = self.drag
        if mode == "pan":
            self.fit = None
            self.center = old - (pos-start)/self.z
            self.refresh()
            return
        x, y = self.source(pos)
        if mode == "draw":
            self.draft = old.diagonal(start, (x, y))
        else:
            self.draft = old.change(x=old.x+x-start[0], y=old.y+y-start[1])
        self.app.readout(self.draft)

    def mouseMoveEvent(self, e):
        self.cursor_pos = e.localPos()
        if self.img.isNull():
            return
        if self.drag:
            self.update_drag(self.cursor_pos)
        x, y = self.source(self.cursor_pos)
        self.app.coord.setText(f"X  {x:.2f}    Y  {y:.2f}" if QRectF(self.img.rect()).contains(x, y) else "")
        self.update()

    def mouseReleaseEvent(self, e):
        if not self.drag:
            return
        mode, start, old = self.drag
        if mode != "pan" and e.button() != Qt.LeftButton:
            return
        self.cursor_pos = e.localPos()
        self.update_drag(e.localPos())
        b = self.draft
        self.cancel()
        a = self.app
        a.readout(a.current())
        if mode == "move" and hypot(old.x-b.x, old.y-b.y)*self.z >= 2:
            a.edit(b)
        elif mode == "draw":
            a.drawn(b, bool(e.modifiers() & Qt.ShiftModifier))

    def leaveEvent(self, e):
        self.cursor_pos = None
        self.app.coord.clear()
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#0a0e13"))
        if self.img.isNull():
            p.setPen(QColor("#aab8ce"))
            p.drawText(self.rect(), Qt.AlignCenter, "打开影像或将文件夹拖到这里")
            return
        a = self.app
        p.setRenderHint(QPainter.SmoothPixmapTransform, self.smooth or self.z < 1)
        r = self.visible().intersected(QRectF(self.img.rect()))
        p.drawImage(QRectF(self.screen(r.x(), r.y()), r.size()*self.z), self.img, r)
        if self.hidden:
            return
        p.setRenderHint(QPainter.Antialiasing)
        if self.fit == "tile":
            x, y, w, h = a.grid.rect(a.tile)
            tile = QRectF(self.screen(x, y), self.screen(x+w, y+h))
            p.setPen(pen("#ad9ac6ff", 1, Qt.DashLine))
            p.drawRect(tile)
            p.setPen(pen(BLUE, 2))
            for corner in (tile.topLeft(), tile.topRight(), tile.bottomLeft(), tile.bottomRight()):
                p.drawLine(corner, corner+QPointF(10 if corner.x() < tile.center().x() else -10, 0))
                p.drawLine(corner, corner+QPointF(0, 10 if corner.y() < tile.center().y() else -10))

        def outline(b, selected=False, preview=False):
            radius = b.length
            if not r.adjusted(-radius, -radius, radius, radius).contains(b.x, b.y):
                return
            color = COLORS[b.kind] if b.inside(self.img.width(), self.img.height()) else "#ff526c"
            pts = QPolygonF([self.screen(x, y) for x, y in b.corners()])
            style = Qt.DashLine if preview else Qt.SolidLine
            p.setPen(pen("#96000000", 3, style))
            p.drawPolygon(pts)
            p.setPen(pen(color, 1.7 if selected or preview else 1.4, style))
            p.drawPolygon(pts)
            if b.length*self.z >= 10:
                center = self.screen(b.x, b.y)
                tip = (pts[0]+pts[3])*.5
                f = QPointF(*rotate(1,0,b.angle))
                right = QPointF(-f.y(),f.x())
                base = tip - f*min(7., b.length*self.z*.25)
                ink = WHITE if b.directed else "#ffe050"
                for shade, size in (("#bf08121b", 3.6), (ink, 1.7)):
                    p.setPen(pen(shade,size))
                    p.drawLine(center,tip)
                    for sign in (-1,1):
                        p.drawLine(tip,base+right*(sign*3.))
                if (selected or preview) and b.length*self.z >= 42:
                    for pt, name in zip(pts, ("右前","右后","左后","左前")):
                        q = pt + right*(13 if name[0]=="右" else -13)
                        area = QRectF(q.x()-17,q.y()-10,34,20)
                        p.fillRect(area,QColor("#dc091521"))
                        p.setPen(QColor(ink))
                        p.drawText(area,Qt.AlignCenter,name)
            if selected:
                for q in pts:
                    p.fillRect(QRectF(q.x()-2.5, q.y()-2.5, 5, 5), QColor(WHITE))
            if selected or preview:
                center = self.screen(b.x, b.y)
                p.setPen(pen("#cb11151b", 4))
                p.drawPoint(center)
                p.setPen(pen(WHITE, 2))
                p.drawPoint(center)

        for i, b in enumerate(a.doc.boxes):
            if i != a.selected:
                outline(b)
        if self.draft is not None:
            outline(self.draft, True)
        elif a.selected is not None:
            outline(a.current(), True)
        elif self.cursor_pos is not None and not self.drag and not self.space and a.mode != "T":
            x, y = self.source(self.cursor_pos)
            if QRectF(self.img.rect()).contains(x, y) and self.hit(x, y) is None:
                outline(a.current().change(x=x, y=y), preview=True)
        if self.cursor_pos is not None and a.mode == "T" and not self.drag and not self.space:
            b = a.current()
            for angle in (b.angle, b.angle+90):
                direction = QPointF(*rotate(1, 0, angle))
                for sign in (-1, 1):
                    begin, end = (self.cursor_pos + direction*(sign*n) for n in (5, 34))
                    p.setPen(pen("#aa0a1018", 3))
                    p.drawLine(begin, end)
                    p.setPen(pen(COLORS[b.kind], 1.5))
                    p.drawLine(begin, end)
