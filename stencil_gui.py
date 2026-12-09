#!/usr/bin/env python3
"""Stencilo — editor för tatueringsstenciler, A4 termisk skrivare (203 dpi).

Flera motiv och text på samma ark, flytta/skala/rotera, line-art-omvandling,
exakt bredd i mm, spegelvänt för transferpapper, preview av exakt det
skrivhuvudet får.
"""
import json
import math
import os
import sys
import threading
import time
from pathlib import Path
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageOps
from PyQt6.QtCore import Qt, QRectF, QPointF, QSettings, QTimer, QThread, QUrl, pyqtSignal
from PyQt6.QtGui import (QPixmap, QImage, QFont, QFontMetrics, QPainter, QPen, QColor, QIcon,
                         QKeySequence, QShortcut, QFontDatabase)
from PyQt6.QtWidgets import (QApplication, QWidget, QLabel, QPushButton, QSlider, QSpinBox,
                             QDoubleSpinBox, QCheckBox, QFileDialog, QVBoxLayout, QHBoxLayout,
                             QFormLayout, QFrame, QGroupBox, QLineEdit, QFontComboBox, QComboBox, QScrollArea,
                             QListWidget, QDialog, QInputDialog)

from m08f import config
import stencil
import fontshop
import online

try:                                   # måste importeras före QApplication skapas
    from PyQt6.QtWebEngineWidgets import QWebEngineView
    HAVE_WEB = True
except ImportError:                    # pragma: no cover
    QWebEngineView = None
    HAVE_WEB = False

DPI = stencil.DPI
SHEET_W = 1664                 # dots = 208 mm, A4-huvudets skrivbara bredd
SHEET_H = round(297 / 25.4 * DPI)
SHEET_MM = (SHEET_W / DPI * 25.4, SHEET_H / DPI * 25.4)
STYLES = stencil.STYLES
convert = stencil.convert
IMG_FILTER = "Motiv (*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff *.pdf);;Alla filer (*)"
PROJECT_FILTER = "Stencilprojekt (*.stencil);;Alla filer (*)"
TPL_DIR = Path.home() / ".local/share/stencilo/templates"


def mm2d(mm):
    return round(mm / 25.4 * DPI)


def render_text(text, family, px):
    """Text -> L-bild med Qt:s fontmotor, så alla installerade typsnitt fungerar."""
    f = QFont(family)
    f.setPixelSize(max(6, int(px)))
    fm = QFontMetrics(f)
    r = fm.boundingRect(text)
    w, h = max(1, r.width() + 8), max(1, fm.height() + 4)
    qi = QImage(w, h, QImage.Format.Format_Grayscale8)
    qi.fill(255)
    p = QPainter(qi)
    p.setFont(f)
    p.setPen(QPen(QColor(0, 0, 0)))
    p.drawText(4, fm.ascent() + 2, text)
    p.end()
    stride = qi.bytesPerLine()
    buf = qi.bits()
    buf.setsize(stride * h)
    img = Image.frombuffer("L", (w, h), bytes(buf), "raw", "L", stride, 1)
    box = ImageOps.invert(img).getbbox()
    return img.crop(box) if box else img


# --- modell -----------------------------------------------------------------
class Item:
    def __init__(self, kind, src="", mm=50.0, x=0, y=0, style="Auto", thr=128,
                 rot=0, font="DejaVu Sans", text="", detail=70,
                 bright=0, contrast=0, thick=0, angle=0.0, crop=None):
        self.kind, self.src, self.mm = kind, src, mm
        self.x, self.y = x, y
        self.style, self.thr, self.rot = style, thr, rot
        self.font, self.text = font, text
        self.detail = detail
        self.bright, self.contrast = bright, contrast      # -100..100
        self.thick = thick                                 # -2..5, växer/krymper linjerna
        self.angle = angle                                 # fri rotation i grader
        self.crop = crop                                   # (l,t,r,b) som andelar av originalet
        self._cache = None
        self._key = None

    def key(self):
        return (self.kind, self.src, round(self.mm, 2), self.style, self.thr,
                self.rot, self.font, self.text, self.detail,
                self.bright, self.contrast, self.thick, round(self.angle, 1),
                tuple(round(v, 4) for v in self.crop) if self.crop else None)

    def bitmap(self):
        if self._cache is not None and self._key == self.key():
            return self._cache
        w = max(1, mm2d(self.mm))
        if self.kind == "text":
            bw = convert(render_text(self.text or "Text", self.font, w), "Tröskel", 150)
        else:
            raw = ImageOps.exif_transpose(Image.open(self.src)).convert("L")
            if self.crop:
                W, H = raw.size
                l, t, r, b = self.crop
                box = (int(l * W), int(t * H), int(r * W), int(b * H))
                if box[2] - box[0] > 4 and box[3] - box[1] > 4:
                    raw = raw.crop(box)
            h = max(1, round(raw.height * w / raw.width))
            g = raw.resize((w, h), Image.LANCZOS)
            if self.bright:
                g = ImageEnhance.Brightness(g).enhance(1 + self.bright / 100)
            if self.contrast:
                g = ImageEnhance.Contrast(g).enhance(1 + self.contrast / 100)
            bw = convert(g, self.style, self.thr, self.detail)
        if self.thick:                       # svart=0: MinFilter göder, MaxFilter tunnar
            l = bw.convert("L")
            k = 2 * abs(int(self.thick)) + 1
            l = l.filter(ImageFilter.MinFilter(k) if self.thick > 0 else ImageFilter.MaxFilter(k))
            bw = l.point(lambda v: 255 if v > 128 else 0, mode="1")
        if self.angle:
            bw = bw.rotate(self.angle, resample=Image.NEAREST, expand=False, fillcolor=1)
        if self.rot:
            bw = bw.transpose({90: Image.Transpose.ROTATE_90, 180: Image.Transpose.ROTATE_180,
                               270: Image.Transpose.ROTATE_270}[self.rot])
        self._cache, self._key = bw, self.key()
        return bw

    def crop_to_content(self):
        """Beskär bort tomma kanter (fotat papper, skannad teckning)."""
        raw = ImageOps.exif_transpose(Image.open(self.src)).convert("L")
        box = ImageOps.invert(raw.point(lambda v: 255 if v > 244 else 0)).getbbox()
        if box:
            W, H = raw.size
            self.crop = (box[0] / W, box[1] / H, box[2] / W, box[3] / H)
            return True
        return False

    def rect(self):
        w, h = self.bitmap().size
        return QRectF(self.x, self.y, w, h)

    def to_dict(self):
        return {k: v for k, v in self.__dict__.items() if not k.startswith("_")}

    @classmethod
    def from_dict(cls, d):
        return cls(**d)


def compose(items):
    """Lägg alla motiv på ett vitt ark. L-arbetsyta: maskerad paste på 1-bitars
    canvas ger odefinierade värden (1 i stället för 255), så tröskla sist."""
    canvas = Image.new("L", (SHEET_W, SHEET_H), 255)
    for it in items:
        bmp = it.bitmap().convert("L")
        canvas.paste(bmp, (int(it.x), int(it.y)), mask=ImageOps.invert(bmp))
    return canvas.point(lambda v: 255 if v > 128 else 0, mode="1")


# --- flera ark ---------------------------------------------------------------
def content_box(items):
    """Utsträckningen i dots för alla motiv, även när den är större än ett ark."""
    if not items:
        return 0, 0, 0, 0
    l = min(it.x for it in items)
    t = min(it.y for it in items)
    r = max(it.x + it.rect().width() for it in items)
    b = max(it.y + it.rect().height() for it in items)
    return int(math.floor(l)), int(math.floor(t)), int(math.ceil(r)), int(math.ceil(b))


def split_sheets(items, overlap_mm=5):
    """Dela motivet jämnt över så många ark som behövs, med passmärken i hörnen.

    overlap_mm gör att intilliggande ark delar en remsa, så linjer inte kapas mitt
    i ett streck när motiven läggs ihop på huden.
    """
    if not items:
        return []
    l, t, r, b = content_box(items)
    big = Image.new("L", (max(1, r - l), max(1, b - t)), 255)
    for it in items:
        bmp = it.bitmap().convert("L")
        big.paste(bmp, (int(it.x) - l, int(it.y) - t), mask=ImageOps.invert(bmp))
    W, H = big.size
    cols, rows = max(1, math.ceil(W / SHEET_W)), max(1, math.ceil(H / SHEET_H))
    tw, th = math.ceil(W / cols), math.ceil(H / rows)
    ov = mm2d(overlap_mm)
    out = []
    for ry in range(rows):
        for cx in range(cols):
            box = (max(0, cx * tw - ov), max(0, ry * th - ov),
                   min(W, (cx + 1) * tw + ov), min(H, (ry + 1) * th + ov))
            tile = big.crop(box)
            sheet = Image.new("L", (SHEET_W, SHEET_H), 255)
            sheet.paste(tile, (8, 8))
            d = ImageDraw.Draw(sheet)
            x1, y1 = 8 + tile.width, 8 + tile.height
            for x, y in ((8, 8), (x1, 8), (8, y1), (x1, y1)):      # passkors strax utanför
                d.line((x - 16, y, x + 16, y), fill=0, width=2)
                d.line((x, y - 16, x, y + 16), fill=0, width=2)
            out.append(sheet.point(lambda v: 255 if v > 128 else 0, mode="1"))
    return out


class Canvas(QLabel):
    """Arket: visa sammansatt 1-bitarsbild, välj/flytta/skala motiv."""
    changed = pyqtSignal()
    selected = pyqtSignal(object)
    dropped = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self.setMinimumSize(520, 380)
        self.setMouseTracking(True)
        self.setAcceptDrops(True)
        self.items = []
        self.sel = None
        self.grid = False
        self._pm = None
        self._drag = None
        self.setStyleSheet("background:#0f1114; border-radius:8px;")

    # --- geometri ---
    def view_rect(self):
        s = min(self.width() / SHEET_W, self.height() / SHEET_H)
        w, h = SHEET_W * s, SHEET_H * s
        return QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h), s

    def to_dots(self, p):
        r, s = self.view_rect()
        return QPointF((p.x() - r.x()) / s, (p.y() - r.y()) / s)

    # --- ritning ---
    def refresh(self):
        self._pm = QPixmap.fromImage(self._qimage(compose(self.items)))
        self.update()

    @staticmethod
    def _qimage(img):
        g = img.convert("L")
        q = QImage(g.tobytes(), g.width, g.height, g.width, QImage.Format.Format_Grayscale8)
        return q.copy()

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(15, 17, 20))
        r, s = self.view_rect()
        p.fillRect(r, QColor(255, 255, 255))
        if self._pm:
            p.drawPixmap(r, self._pm, QRectF(0, 0, SHEET_W, SHEET_H))
        if self.grid:
            p.setPen(QPen(QColor(70, 150, 105, 90), 1, Qt.PenStyle.DotLine))
            step = mm2d(10)
            x = 0
            while x <= SHEET_W:
                p.drawLine(QPointF(r.x() + x * s, r.top()), QPointF(r.x() + x * s, r.bottom()))
                x += step
            y = 0
            while y <= SHEET_H:
                p.drawLine(QPointF(r.left(), r.y() + y * s), QPointF(r.right(), r.y() + y * s))
                y += step
        for it in self.items:
            ir = it.rect()
            rr = QRectF(r.x() + ir.x() * s, r.y() + ir.y() * s, ir.width() * s, ir.height() * s)
            if it is self.sel:
                p.setPen(QPen(QColor(90, 190, 120), 2, Qt.PenStyle.DashLine))
                p.drawRect(rr)
                for cx, cy in ((rr.left(), rr.top()), (rr.right(), rr.top()),
                               (rr.left(), rr.bottom()), (rr.right(), rr.bottom())):
                    p.fillRect(QRectF(cx - 3, cy - 3, 6, 6), QColor(90, 190, 120))
                label = f"{ir.width() / DPI * 25.4:.1f} × {ir.height() / DPI * 25.4:.1f} mm"
                f = p.font(); f.setPixelSize(11); p.setFont(f)
                tm = p.fontMetrics()
                tw, th = tm.horizontalAdvance(label) + 8, tm.height() + 2
                tx = min(max(rr.left(), r.left()), r.right() - tw)
                ty = rr.bottom() + 4 if rr.bottom() + 4 + th < r.bottom() else rr.top() - th - 4
                p.fillRect(QRectF(tx, ty, tw, th), QColor(24, 27, 32, 230))
                p.setPen(QColor(200, 240, 210))
                p.drawText(QRectF(tx, ty, tw, th), Qt.AlignmentFlag.AlignCenter, label)
            else:
                p.setPen(QPen(QColor(150, 155, 165, 110), 1, Qt.PenStyle.DotLine))
                p.drawRect(rr)
        p.end()

    # --- interaktion ---
    def pick(self, dp):
        for it in reversed(self.items):
            if it.rect().contains(dp):
                return it
        return None

    def mousePressEvent(self, e):
        dp = self.to_dots(e.position())
        self.sel = self.pick(dp)
        if self.sel:
            self._drag = dp - QPointF(self.sel.x, self.sel.y)
            self.items.remove(self.sel)
            self.items.append(self.sel)          # överst
        self.selected.emit(self.sel)
        self.refresh()

    def mouseMoveEvent(self, e):
        if self.sel is None or self._drag is None:
            return
        dp = self.to_dots(e.position())
        self.sel.x = max(-SHEET_W, min(SHEET_W, dp.x() - self._drag.x()))
        self.sel.y = max(-SHEET_H, min(SHEET_H, dp.y() - self._drag.y()))
        self.refresh()

    def mouseReleaseEvent(self, e):
        self._drag = None
        self.changed.emit()

    def wheelEvent(self, e):
        if self.sel is None:
            return
        self.sel.mm = max(5.0, min(1200.0, self.sel.mm * (1.08 if e.angleDelta().y() > 0 else 1 / 1.08)))
        self.changed.emit()
        self.refresh()

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        for u in e.mimeData().urls():
            self.dropped.emit(u.toLocalFile())
            break


QSS = """
QWidget { background:#16181c; color:#d8dbe0; font-size:13px; }
QLabel#hint { color:#71767f; }
QLabel#status { color:#9aa0a8; }
QLabel#err { color:#e0605a; }
QPushButton { background:#242830; border:1px solid #333944; border-radius:6px; padding:7px 10px; }
QPushButton:hover { background:#2c313b; }
QPushButton:disabled { color:#5b6068; }
QPushButton#go { background:#3d7a52; border-color:#4a8f61; font-weight:600; }
QPushButton#go:hover { background:#468a5d; }
QGroupBox { border:1px solid #262b34; border-radius:8px; margin-top:14px; padding-top:8px; }
QGroupBox::title { subcontrol-origin: margin; left:10px; padding:0 4px; color:#8b94a3; }
QSpinBox, QDoubleSpinBox, QLineEdit, QComboBox, QFontComboBox {
    background:#1d2026; border:1px solid #333944; border-radius:5px; padding:4px; }
QComboBox QAbstractItemView { background:#1d2026; selection-background-color:#2c313b; }
QSpinBox::up-button, QDoubleSpinBox::up-button, QSpinBox::down-button,
QDoubleSpinBox::down-button { background:#2c313b; width:16px; border:none; }
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow { image:none; width:0; height:0;
    border-left:4px solid transparent; border-right:4px solid transparent; border-bottom:5px solid #8b94a3; }
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow { image:none; width:0; height:0;
    border-left:4px solid transparent; border-right:4px solid transparent; border-top:5px solid #8b94a3; }
QCheckBox { spacing:8px; }
QCheckBox::indicator { width:15px; height:15px; border:1px solid #4a515e; border-radius:4px; background:#1d2026; }
QCheckBox::indicator:checked { background:#3d7a52; border-color:#4a8f61; }
QSlider::groove:horizontal { height:4px; background:#2c313b; border-radius:2px; }
QSlider::handle:horizontal { width:16px; margin:-7px 0; border-radius:8px; background:#8b94a3; }
QSlider::handle:horizontal:hover { background:#a8b1bf; }
"""


class Work(QThread):
    """Kör en funktion i bakgrunden så fönstret inte fryser."""
    ok = pyqtSignal(object)
    bad = pyqtSignal(str)

    def __init__(self, fn):
        super().__init__()
        self.fn = fn

    def run(self):
        try:
            self.ok.emit(self.fn())
        except Exception as e:
            self.bad.emit(str(e))


class FontPicker(QDialog):
    """dafont inuti appen: bläddra, titta på typsnittet, klicka Download — klart."""

    HOME = "https://www.dafont.com/"

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Typsnitt – dafont")
        self.resize(1280, 860)
        self.setMinimumSize(880, 620)
        lay = QVBoxLayout(self)
        if not HAVE_WEB:
            lay.addWidget(QLabel("QtWebEngine saknas: .venv/bin/pip install PyQt6-WebEngine"))
            return
        bar = QHBoxLayout()
        b_back = QPushButton("←")
        b_home = QPushButton("dafont")
        self.note = QLabel("klicka Download på ett typsnitt — det blir valbart i appen direkt")
        self.note.setObjectName("hint")
        bar.addWidget(b_back)
        bar.addWidget(b_home)
        bar.addWidget(self.note, 1)
        lay.addLayout(bar)
        self.web = QWebEngineView()
        lay.addWidget(self.web, 1)
        b_back.clicked.connect(self.web.back)
        b_home.clicked.connect(lambda: self.web.setUrl(QUrl(self.HOME)))
        prof = self.web.page().profile()
        prof.setDownloadPath(str(fontshop.INBOX))
        prof.downloadRequested.connect(self.on_download)
        self.web.setZoomFactor(0.9)                  # dafont får plats även i en smal ruta
        self.web.setUrl(QUrl(self.HOME))

    def on_download(self, item):
        fontshop.INBOX.mkdir(parents=True, exist_ok=True)
        item.setDownloadDirectory(str(fontshop.INBOX))
        item.isFinishedChanged.connect(lambda: self.finished(item))
        item.accept()
        self.note.setText(f"tar emot {item.downloadFileName()} …")

    def finished(self, item):
        if not item.isFinished():
            return
        p = Path(item.downloadDirectory()) / item.downloadFileName()
        new = fontshop.import_paths([p])
        win = self.parent()
        fams = win.load_fonts() if isinstance(win, StencilApp) else []
        if new:
            self.note.setText(f"inlagt: {', '.join(new)} — valt i listan")
            if fams:
                win.family.setCurrentFont(QFont(fams[-1]))
                win.apply_props()
        else:
            self.note.setText(f"{p.name}: inga nya typsnitt")


class StencilApp(QWidget):
    sent = pyqtSignal(bool, str)

    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"Stencilo {stencil.__version__}")
        self.cfg = config.load()
        self.set = QSettings("stencilo", "stencilo")
        self._undo, self._redo = [], []
        self.queue, self.queue_i = [], 0
        self.project = None

        self.canvas = Canvas()
        self.canvas.changed.connect(self.sync_props)
        self.canvas.changed.connect(self.update_size)
        self.canvas.changed.connect(self.snapshot)
        self.canvas.selected.connect(self.on_select)
        self.canvas.dropped.connect(self.add_path)

        b_img = QPushButton("+ Bild"); b_img.clicked.connect(self.add_image)
        b_txt = QPushButton("+ Text"); b_txt.clicked.connect(self.add_text)
        self.b_font = QPushButton("Typsnitt …")
        self.b_font.setToolTip("Öppnar dafont inuti appen — bläddra och klicka Download, "
                               "typsnittet blir valbart direkt")
        self.b_font.clicked.connect(self.get_fonts)
        add = QHBoxLayout(); add.addWidget(b_img); add.addWidget(b_txt); add.addWidget(self.b_font)

        self.mm = QDoubleSpinBox(); self.mm.setRange(5, 1200); self.mm.setSingleStep(5); self.mm.setSuffix(" mm")
        self.mm.setValue(120)
        self.mm.valueChanged.connect(self.apply_props)
        self.rotbtn = QPushButton("Rotera 90°"); self.rotbtn.clicked.connect(self.rotate)
        self.style = QComboBox(); self.style.addItems(STYLES); self.style.currentTextChanged.connect(self.apply_props)
        self.thr = QSlider(Qt.Orientation.Horizontal); self.thr.setRange(0, 255)
        self.thr.valueChanged.connect(self.apply_props)
        self.thrval = QLabel("128")
        thr_row = QHBoxLayout(); thr_row.addWidget(self.thr, 1); thr_row.addWidget(self.thrval)
        self.det = QSlider(Qt.Orientation.Horizontal); self.det.setRange(0, 100); self.det.setValue(70)
        self.det.valueChanged.connect(self.apply_props)
        self.detval = QLabel("70")
        det_row = QHBoxLayout(); det_row.addWidget(self.det, 1); det_row.addWidget(self.detval)
        self.family = QFontComboBox(); self.family.currentFontChanged.connect(self.apply_props)
        self.words = QLineEdit(); self.words.setPlaceholderText("text"); self.words.textChanged.connect(self.apply_props)
        b_dup = QPushButton("Duplicera"); b_dup.clicked.connect(self.duplicate)
        b_del = QPushButton("Ta bort"); b_del.clicked.connect(self.delete)

        form = QFormLayout()
        self.mm_label = QLabel("Bredd")
        form.addRow(self.mm_label, self.mm)
        form.addRow("Stil", self.style)
        form.addRow("Styrka", thr_row)
        form.addRow("Detalj", det_row)
        form.addRow(self.rotbtn)
        row = QHBoxLayout(); row.addWidget(b_dup); row.addWidget(b_del)
        form.addRow(row)
        self.size_lbl = QLabel("")
        self.size_lbl.setObjectName("hint")
        form.addRow(self.size_lbl)
        sel_box = QGroupBox("Motiv"); sel_box.setLayout(form)

        def slider(lo, hi, val):
            s = QSlider(Qt.Orientation.Horizontal); s.setRange(lo, hi); s.setValue(val)
            lab = QLabel(str(val)); lab.setFixedWidth(30)
            s.valueChanged.connect(lambda v, l=lab: l.setText(str(int(v))))
            s.valueChanged.connect(self.apply_props)
            h = QHBoxLayout(); h.addWidget(s, 1); h.addWidget(lab)
            return s, h

        self.bright, row_b = slider(-100, 100, 0)
        self.contrast, row_c = slider(-100, 100, 0)
        self.thick, row_t = slider(-2, 5, 0)
        self.angle, row_a = slider(-45, 45, 0)
        b_crop = QPushButton("Beskär tomma kanter"); b_crop.clicked.connect(self.crop_sel)
        b_undo = QPushButton("Ångra"); b_undo.clicked.connect(self.undo)
        b_redo = QPushButton("Gör om"); b_redo.clicked.connect(self.redo)
        ur = QHBoxLayout(); ur.addWidget(b_undo); ur.addWidget(b_redo)
        adj = QFormLayout()
        adj.addRow("Ljus", row_b)
        adj.addRow("Kontrast", row_c)
        adj.addRow("Tjocklek", row_t)
        adj.addRow("Vinkel", row_a)
        adj.addRow(b_crop)
        adj.addRow(ur)
        adjust_box = QGroupBox("Justera"); adjust_box.setLayout(adj)
        self.adjust_box = adjust_box

        self.text_box = QGroupBox("Text")
        tf = QFormLayout(self.text_box)
        tf.addRow("Typsnitt", self.family)
        tf.addRow("Ord", self.words)

        self.provider = QComboBox(); self.provider.addItems(list(online.MODELS))
        saved = self.set.value("ai_provider", "Gemini")
        self.provider.setCurrentText(saved if saved in ("Gemini", "OpenAI") else "Gemini")
        self.provider.currentTextChanged.connect(self.provider_changed)
        self.agent, self.agent_base = None, None
        self.model = QLineEdit(self.set.value("ai_model", "") or online.MODELS[self.provider.currentText()])
        self.key = QLineEdit(self.set.value("ai_key", ""))
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        self.key.setPlaceholderText("din API-nyckel, sparas bara lokalt")
        self.prompt = QLineEdit(); self.prompt.setPlaceholderText("t.ex. tigerhuvud, linjeteckning, svartvitt")
        self.gen = QPushButton("Skapa motiv"); self.gen.clicked.connect(self.generate)
        self.ai_note = QLabel("letar efter lokal agent …")
        self.ai_note.setObjectName("hint"); self.ai_note.setWordWrap(True)
        af = QFormLayout()
        af.addRow("Tjänst", self.provider)
        af.addRow("Modell", self.model)
        af.addRow("Nyckel", self.key)
        af.addRow("Motiv", self.prompt)
        af.addRow(self.gen)
        af.addRow(self.ai_note)
        ai_box = QGroupBox("AI-motiv"); ai_box.setLayout(af)

        self.dens = QSpinBox(); self.dens.setRange(1, 8); self.dens.setFixedWidth(80)
        self.dens.setValue(int(self.set.value("dens", 6)))
        self.mirror = QCheckBox("Spegelvänd (transferpapper)")
        self.mirror.setToolTip("Av som default: arket blir som du ser det på skärmen. "
                               "Kryssa i om du skriver på transferpapper som läggs med baksidan mot huden.")
        self.mirror.setChecked(False)
        b_prev = QPushButton("Spara preview …"); b_prev.clicked.connect(self.save_preview)
        self.go = QPushButton("Skriv ut"); self.go.setObjectName("go"); self.go.clicked.connect(self.print_it)
        b_save = QPushButton("Spara projekt"); b_save.clicked.connect(self.save_project)
        b_load = QPushButton("Öppna projekt"); b_load.clicked.connect(self.load_project)
        b_split = QPushButton("Dela över flera ark"); b_split.clicked.connect(self.split_now)
        b_tpl = QPushButton("Spara som mall"); b_tpl.clicked.connect(self.save_template)
        pf = QFormLayout()
        pf.addRow("Täthet", self.dens)
        pf.addRow(self.mirror)
        self.grid_chk = QCheckBox("Rutnät 10 mm")
        self.grid_chk.toggled.connect(self.toggle_grid)
        pf.addRow(self.grid_chk)
        pf.addRow(self.go)
        pf.addRow(b_split)
        pf.addRow(b_prev)
        pf.addRow(b_save)
        pf.addRow(b_load)
        pf.addRow(b_tpl)
        self.tpl = QComboBox()
        b_tpl_in = QPushButton("Infoga mall"); b_tpl_in.clicked.connect(self.insert_template)
        pf.addRow(self.tpl)
        pf.addRow(b_tpl_in)
        print_box = QGroupBox("Utskrift"); print_box.setLayout(pf)

        self.status = QLabel(""); self.status.setObjectName("status")
        self.hint = QLabel("klicka = välj · dra = flytta · hjul = skala · Del = ta bort")
        self.hint.setObjectName("hint"); self.hint.setWordWrap(True)

        side = QFrame(); side.setFixedWidth(272)
        sl = QVBoxLayout(side); sl.setContentsMargins(0, 0, 8, 0)
        sl.addLayout(add); sl.addWidget(sel_box); sl.addWidget(adjust_box)
        sl.addWidget(self.text_box)
        sl.addWidget(ai_box)
        sl.addWidget(print_box); sl.addWidget(self.status); sl.addWidget(self.hint); sl.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidget(side)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFixedWidth(300)

        lay = QHBoxLayout(self); lay.setContentsMargins(12, 12, 12, 12)
        lay.addWidget(self.canvas, 1); lay.addWidget(scroll)

        self.sent.connect(self._sent)
        self._seen_fonts = {p for d in fontshop.WATCH_DIRS if d.exists() for p in d.glob("*")}
        self.font_timer = QTimer(self, interval=3000, timeout=self.scan_fonts)
        self.font_timer.start()
        self.load_fonts()
        QShortcut(QKeySequence("Ctrl+O"), self, self.add_image)
        QShortcut(QKeySequence("Ctrl+P"), self, self.print_it)
        QShortcut(QKeySequence("Ctrl+S"), self, self.save_project)
        QShortcut(QKeySequence("Ctrl+D"), self, self.duplicate)
        QShortcut(QKeySequence(Qt.Key.Key_Delete), self, self.delete)
        QShortcut(QKeySequence.StandardKey.Undo, self, self.undo)
        QShortcut(QKeySequence.StandardKey.Redo, self, self.redo)
        self.on_select(None)
        self.check_printer()
        self.refresh_templates()
        self.snapshot()
        probe = Work(online.find_agent)               # lokal agent? körs i bakgrunden
        probe.ok.connect(self._agent_found)
        probe.bad.connect(lambda _m: self._agent_found(None))
        probe.start()
        self._probe = probe

    def toggle_grid(self, on):
        self.canvas.grid = bool(on)
        self.canvas.update()

    # --- status ---
    def check_printer(self):
        dev = self.cfg["device"]
        if os.path.exists(dev):
            self.status.setObjectName("status"); self.status.setStyleSheet(QSS)
            self.status.setText(f"skrivare: {dev}")
        else:
            self._err(f"skrivaren hittas inte ({dev}) – sätt den i USB-läge")

    def _err(self, msg):
        self.status.setObjectName("err"); self.status.setStyleSheet(QSS)
        self.status.setText(msg)

    # --- val ---
    def on_select(self, it):
        has = it is not None
        for w in (self.mm, self.rotbtn):
            w.setEnabled(has)
        lab = self.mm_label
        if lab:
            lab.setText("Storlek" if has and it.kind == "text" else "Bredd")
        self.style.setEnabled(has and it.kind == "image")
        self.thr.setEnabled(has and it.kind == "image")
        self.det.setEnabled(has and it.kind == "image")
        self.adjust_box.setEnabled(has and it.kind == "image")
        self.text_box.setVisible(has and it.kind == "text")
        if has:
            self.sync_props()

    def sync_props(self):
        it = self.canvas.sel
        if not it:
            self.size_lbl.setText("")
            return
        ws = (self.mm, self.style, self.thr, self.det, self.family, self.words,
              self.bright, self.contrast, self.thick, self.angle)
        for w in ws:
            w.blockSignals(True)
        self.mm.setValue(it.mm)
        self.style.setCurrentText(it.style)
        self.thr.setValue(it.thr); self.thrval.setText(str(it.thr))
        self.det.setValue(it.detail); self.detval.setText(str(it.detail))
        self.family.setCurrentFont(QFont(it.font))
        self.words.setText(it.text)
        self.bright.setValue(it.bright)
        self.contrast.setValue(it.contrast)
        self.thick.setValue(it.thick)
        self.angle.setValue(int(it.angle))
        for w in ws:
            w.blockSignals(False)
        self.update_size()

    def update_size(self):
        """Exakt storlek och placering i mm mot arket — inget gissande."""
        it = self.canvas.sel
        if not it:
            self.size_lbl.setText("")
            return
        w, h = it.bitmap().size
        wm, hm = w / DPI * 25.4, h / DPI * 25.4
        xm, ym = it.x / DPI * 25.4, it.y / DPI * 25.4
        out = []
        if xm < -0.5 or ym < -0.5 or xm + wm > SHEET_MM[0] + 0.5 or ym + hm > SHEET_MM[1] + 0.5:
            out.append("  ⚠ utanför arket")
        self.size_lbl.setText(
            f"{wm:.1f} × {hm:.1f} mm\n"
            f"vid {xm:.0f}, {ym:.0f} mm på ark {SHEET_MM[0]:.0f} × {SHEET_MM[1]:.0f} mm"
            + ("".join(out)))

    def apply_props(self, *_):
        it = self.canvas.sel
        if not it:
            return
        it.mm = self.mm.value()
        it.style = self.style.currentText()
        it.thr = self.thr.value()
        it.detail = self.det.value()
        it.font = self.family.currentFont().family()
        it.text = self.words.text()
        it.bright = self.bright.value()
        it.contrast = self.contrast.value()
        it.thick = self.thick.value()
        it.angle = float(self.angle.value())
        self.thrval.setText(str(it.thr))
        self.detval.setText(str(it.detail))
        try:
            self.canvas.refresh()
            self.update_size()
            self.snapshot()
        except Exception as e:
            self._err(str(e))

    # --- beskär / ångra ---
    def crop_sel(self):
        it = self.canvas.sel
        if not it or it.kind != "image":
            return
        if it.crop_to_content():
            it._cache = None
            self.canvas.refresh()
            self.update_size()
            self.snapshot()
            self.status.setText("beskuren till motivet")
        else:
            self._err("hittade inget motiv att beskära till")

    def snapshot(self):
        cur = json.dumps([i.to_dict() for i in self.canvas.items], sort_keys=True)
        if self._undo and self._undo[-1] == cur:
            return
        self._undo.append(cur)
        del self._undo[:-40]
        self._redo.clear()

    def _restore(self, txt):
        self.canvas.items = [Item.from_dict(d) for d in json.loads(txt)]
        self.canvas.sel = None
        self.canvas.selected.emit(None)
        self.canvas.refresh()

    def undo(self):
        if len(self._undo) < 2:
            return
        self._redo.append(self._undo.pop())
        self._restore(self._undo[-1])

    def redo(self):
        if not self._redo:
            return
        st = self._redo.pop()
        self._undo.append(st)
        self._restore(st)

    # --- flera ark / mallar ---
    def split_now(self):
        if not self.canvas.items:
            return self._err("lägg till minst ett motiv")
        tiles = split_sheets(self.canvas.items)
        self.queue, self.queue_i = tiles, 0
        l, t, r, b = content_box(self.canvas.items)
        cols = max(1, math.ceil((r - l) / SHEET_W))
        rows = max(1, math.ceil((b - t) / SHEET_H))
        self.status.setObjectName("status"); self.status.setStyleSheet(QSS)
        self.status.setText(f"{cols}×{rows} = {len(tiles)} ark · ark 1/{len(tiles)}: "
                            "lägg i papper och tryck Skriv ut")

    def refresh_templates(self):
        self.tpl.clear()
        if TPL_DIR.exists():
            for p in sorted(TPL_DIR.glob("*.png")):
                self.tpl.addItem(p.stem, str(p))
        if not self.tpl.count():
            self.tpl.addItem("(inga mallar än)", None)

    def save_template(self):
        it = self.canvas.sel
        if it and it.kind == "image" and Path(it.src).exists():
            src = Path(it.src)
        elif self.canvas.items:
            src = Path("/tmp/_mall.png")
            compose(self.canvas.items).save(src)
        else:
            return self._err("inget att spara som mall")
        name, ok = QInputDialog.getText(self, "Spara som mall", "Namn:",
                                        text=time.strftime("%Y-%m-%d %H%M"))
        clean = "".join(c for c in (name or "") if c.isalnum() or c in " -_").strip()
        if not ok or not clean:
            return
        TPL_DIR.mkdir(parents=True, exist_ok=True)
        dst = TPL_DIR / f"{clean}.png"
        Image.open(src).convert("L").save(dst)
        self.refresh_templates()
        self.tpl.setCurrentIndex(self.tpl.count() - 1)
        self.status.setText(f"mall sparad: {dst.name}")

    def insert_template(self):
        p = self.tpl.currentData()
        if p:
            self.add_path(p)

    # --- typsnitt ---
    def load_fonts(self):
        """Registrera typsnittsmappen i Qt: gäller direkt, ingen systeminstallation."""
        fams = []
        if not fontshop.FONT_DIR.exists():
            return fams
        for f in sorted(fontshop.FONT_DIR.glob("*")):
            if f.suffix.lower() in fontshop.EXTS:
                i = QFontDatabase.addApplicationFont(str(f))
                if i >= 0:
                    fams += QFontDatabase.applicationFontFamilies(i)
        return fams

    def get_fonts(self):
        FontPicker(self).exec()

    # --- AI-motiv ---
    def _agent_found(self, res):
        """Lokal agent (OmniRoute/Ollama) används som standard när den finns."""
        if not res:
            self.agent, self.agent_base = None, None
            if online.have_agy():
                self.provider.setCurrentText("Agy")
                self.ai_note.setText("använder Gemini Pro-prenumerationen via agy "
                                     "(nano-banana-3) – ingen nyckel behövs")
                self.provider_changed("Agy")
                return
            self.provider.setCurrentText("Gemini")
            found = online.find_key()
            if found:
                prov, key, where = found
                self.provider.setCurrentText(prov)
                if not self.key.text():
                    self.key.setText(key)
                self.auto_key = key
                self.ai_note.setText(f"{prov}-nyckel hittad i {where} – klar att använda")
            else:
                self.ai_note.setText("ingen lokal agent hittad – ange API-nyckel "
                                     "(Gemini eller OpenAI) för att kunna skapa motiv")
            self.provider_changed(self.provider.currentText())
            return
        name, base, key = res
        self.agent, self.agent_base = name, base
        self.agent_key = key
        self.agent_needs_key = bool(key is None and "nyckel krävs" in name)
        if self.agent_needs_key:
            self.ai_note.setText(f"hittade {name} – klistra in agentens nyckel, "
                                 "eller välj Gemini/OpenAI med din egen")
        else:
            self.ai_note.setText(f"använder {name} – ingen nyckel behövs")
        self.provider.setCurrentText("Agent")
        if key and not self.key.text():
            self.key.setText(key)
        self.provider_changed("Agent")

    def provider_changed(self, p):
        self.model.setText(online.MODELS.get(p, ""))
        self.model.setEnabled(p != "Agy")             # agy väljer bildverktyget själv
        use_agent = p == "Agent" and bool(self.agent_base)
        free = p == "Agy" or (use_agent and not getattr(self, "agent_needs_key", False))
        self.key.setEnabled(not free)
        self.key.setPlaceholderText("behövs inte – lokal agent" if free
                                    else "din API-nyckel, sparas bara lokalt")
        if p == "Agent" and not self.agent_base:
            self.ai_note.setText("ingen lokal agent hittad – välj Gemini eller OpenAI "
                                 "och klistra in en API-nyckel")

    def generate(self):
        prompt = self.prompt.text().strip()
        if not prompt:
            return self._err("skriv vad bilden ska föreställa")
        prov = self.provider.currentText()
        key = self.key.text().strip()
        if prov == "Agy" and not online.have_agy():
            return self._err("agy hittas inte på datorn – välj Gemini/OpenAI och ange nyckel")
        if prov not in ("Agy", "Agent") and not key:
            return self._err("ange en API-nyckel – ingen lokal agent används")
        if prov == "Agent" and not self.agent_base:
            return self._err("ingen lokal agent hittad – välj Gemini/OpenAI och ange nyckel")
        if prov == "Agent" and getattr(self, "agent_needs_key", False) and not key:
            return self._err("agenten kräver en nyckel – klistra in den i Nyckel-fältet")
        if key and key != getattr(self, "auto_key", None):
            self.set.setValue("ai_key", key)          # automatisk nyckel kopieras inte hit
        self.set.setValue("ai_provider", prov)
        self.set.setValue("ai_model", self.model.text().strip())
        model = self.model.text().strip() or None
        base = self.agent_base if prov == "Agent" else None
        self.gen.setEnabled(False)
        self.status.setObjectName("status"); self.status.setStyleSheet(QSS)
        self.status.setText("skapar motiv …")
        png = Path(f"/tmp/ai_{time.strftime('%H%M%S')}.png")
        w = Work(lambda: online.gen_image(prov, key, prompt, model, base))
        w.ok.connect(lambda data: self._generated(png, data, prompt))
        w.bad.connect(self._gen_failed)
        w.start()
        self._genwork = w                             # håll liv i tråden

    def _generated(self, png, data, prompt):
        png.write_bytes(data)
        self.gen.setEnabled(True)
        if self.add_path(str(png)):
            self.status.setText(f"AI-motiv: {prompt}")

    def _gen_failed(self, msg):
        self.gen.setEnabled(True)
        self._err(f"AI-motiv misslyckades: {msg}")

    def scan_fonts(self):
        """Plockar upp nya zip/ttf/otf i Downloads och gör dem valbara."""
        new = []
        for d in fontshop.WATCH_DIRS:
            for p in (d.glob("*") if d.exists() else []):
                if p in self._seen_fonts or p.suffix.lower() not in (".zip", ".ttf", ".otf"):
                    continue
                self._seen_fonts.add(p)
                new += fontshop.import_paths([p])
        if new:
            self.load_fonts()
            if self.canvas.sel and self.canvas.sel.kind == "text":
                self.apply_props()
            self.status.setObjectName("status"); self.status.setStyleSheet(QSS)
            self.status.setText(f"typsnitt inlagt: {', '.join(new)}")

    # --- objekt ---
    def add_image(self):
        p, _ = QFileDialog.getOpenFileName(self, "Välj motiv", str(Path.home()), IMG_FILTER)
        if p:
            self.add_path(p)

    def add_path(self, p):
        if Path(p).suffix.lower() in (".zip", ".ttf", ".otf"):
            new = fontshop.import_paths([p])
            self.load_fonts()
            self.status.setText(f"typsnitt inlagt: {', '.join(new)}" if new
                                else "inga nya typsnitt i filen")
            return True
        try:
            Image.open(p).verify()
        except Exception as e:
            self._err(f"kunde inte läsa {Path(p).name}: {e}")
            return False
        it = Item("image", src=p, mm=self.mm.value(), x=SHEET_W // 2 - mm2d(self.mm.value()) // 2, y=200)
        self.canvas.items.append(it)
        self.canvas.sel = it
        self.canvas.selected.emit(it)
        self.canvas.refresh()
        self.snapshot()
        return True

    def add_text(self):
        it = Item("text", mm=25, x=SHEET_W // 2 - 400, y=SHEET_H // 2,
                  font="DejaVu Sans", text="Tattoo")
        self.canvas.items.append(it)
        self.canvas.sel = it
        self.canvas.selected.emit(it)
        self.canvas.refresh()
        self.snapshot()
        self.words.setFocus(); self.words.selectAll()

    def rotate(self):
        if self.canvas.sel:
            self.canvas.sel.rot = (self.canvas.sel.rot + 90) % 360
            self.canvas.refresh()
            self.snapshot()

    def duplicate(self):
        it = self.canvas.sel
        if not it:
            return
        c = Item.from_dict(it.to_dict())
        c.x += mm2d(5); c.y += mm2d(5)
        self.canvas.items.append(c)
        self.canvas.sel = c
        self.canvas.selected.emit(c)
        self.canvas.refresh()
        self.snapshot()

    def delete(self):
        if self.canvas.sel in self.canvas.items:
            self.canvas.items.remove(self.canvas.sel)
            self.canvas.sel = None
            self.canvas.selected.emit(None)
            self.canvas.refresh()
            self.snapshot()

    # --- fil / utskrift ---
    def save_preview(self):
        p, _ = QFileDialog.getSaveFileName(self, "Spara preview",
                                           str(Path.home() / "stencil.png"), "PNG (*.png)")
        if p:
            (self.queue[self.queue_i] if self.queue else compose(self.canvas.items)).save(p)
            self.status.setText(f"sparad: {p}")

    def save_project(self):
        p, _ = QFileDialog.getSaveFileName(self, "Spara projekt",
                                           self.project or str(Path.home() / "motiv.stencil"),
                                           PROJECT_FILTER)
        if not p:
            return
        Path(p).write_text(json.dumps([i.to_dict() for i in self.canvas.items], indent=1))
        self.project = p
        self.status.setText(f"sparad: {p}")

    def load_project(self):
        p, _ = QFileDialog.getOpenFileName(self, "Öppna projekt", str(Path.home()), PROJECT_FILTER)
        if not p:
            return
        self.canvas.items = [Item.from_dict(d) for d in json.loads(Path(p).read_text())]
        self.canvas.sel = None
        self.canvas.selected.emit(None)
        self.canvas.refresh()
        self.project = p
        self.status.setText(f"öppnad: {p}")

    def print_it(self):
        if self.queue:
            canvas = self.queue[self.queue_i]
        else:
            if not self.canvas.items:
                return self._err("lägg till minst ett motiv")
            canvas = compose(self.canvas.items)
        self.set.setValue("dens", self.dens.value())
        if self.mirror.isChecked():
            canvas = canvas.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
        canvas.save("/tmp/stencil_last.png")
        self.go.setEnabled(False)
        self.status.setObjectName("status"); self.status.setStyleSheet(QSS)
        self.status.setText("skickar …")
        dens, wd = self.dens.value(), self.cfg["width_dots"]

        def work():
            try:
                stencil.send(canvas, dens, 3, wd, self.cfg)
                self.sent.emit(True, "Skickat – kontrollera arket")
            except Exception as e:
                self.sent.emit(False, str(e))

        threading.Thread(target=work, daemon=True).start()

    def _sent(self, ok, msg):
        self.go.setEnabled(True)
        if not ok:
            return self._err(msg)
        if self.queue:
            self.queue_i += 1
            if self.queue_i < len(self.queue):
                self.status.setObjectName("status"); self.status.setStyleSheet(QSS)
                self.status.setText(f"ark {self.queue_i + 1}/{len(self.queue)} – "
                                    "lägg i nästa papper och tryck Skriv ut")
            else:
                n = len(self.queue)
                self.queue, self.queue_i = [], 0
                self.status.setText(f"klart – {n} ark skrivna")
            return
        self.status.setObjectName("status"); self.status.setStyleSheet(QSS)
        self.status.setText(msg)


def self_test():
    """Körs utan skärm: geometri, rotation och sammansättning."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    global _APP
    _APP = QApplication([])
    p = Path("/tmp/_sg_selftest.png")
    img = Image.new("L", (100, 50), 255)
    for x in range(50):
        for y in range(50):
            img.putpixel((x, y), 0)
    img.save(p)
    it = Item("image", src=str(p), mm=25.4, x=10, y=10)
    assert it.bitmap().size == (203, 102), it.bitmap().size
    it.rot = 90
    assert it.bitmap().size == (102, 203), it.bitmap().size
    it.rot = 0
    c = compose([it])
    assert c.size == (SHEET_W, SHEET_H)
    assert c.getpixel((20, 20)) == 0 and c.getpixel((150, 20)) == 255, "placering"
    assert c.getpixel((5, 5)) == 255, "utanför motivet ska vara vitt"
    assert Item("text", mm=20, text="Ab").bitmap().width > 0
    # dela över flera ark: ett motiv 2 ark brett ska ge 2 rutor med passkors
    wide = Item("image", src=str(Path("/tmp/_sg_wide.png")), mm=400, x=0, y=0)
    Image.new("L", (100, 60), 0).save("/tmp/_sg_wide.png")
    wide._cache = None
    tiles = split_sheets([wide])
    assert len(tiles) == 2, len(tiles)
    assert all(t.size == (SHEET_W, SHEET_H) for t in tiles)
    assert tiles[0].getpixel((8, 8)) == 0, "passkors ska vara svart"
    Path("/tmp/_sg_wide.png").unlink()
    p.unlink()
    print("gui self-test ok")


def main():
    if "--self-test" in sys.argv:
        return self_test()
    app = QApplication(sys.argv)
    app.setApplicationName("Stencilo")
    app.setDesktopFileName("stencilo")         # matchar ~/.local/share/applications/stencilo.desktop
    app.setWindowIcon(QIcon(str(Path(__file__).with_name("icon.png"))))
    app.setStyle("Fusion")
    app.setStyleSheet(QSS)
    w = StencilApp()
    w.resize(1000, 640)
    if len(sys.argv) > 1:
        w.add_path(sys.argv[1])
    w.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
