"""Aero surfaces, navigation, and book covers shared by Sumi's desktop screens."""
from PySide6.QtCore import QLineF, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient
from PySide6.QtWidgets import QListWidget, QListWidgetItem, QStyle, QStyledItemDelegate, QWidget

BOOK_DATA = Qt.ItemDataRole.UserRole + 1
COVER_DATA = Qt.ItemDataRole.UserRole + 2


def sumi_icon(name):
    native = QIcon.fromTheme(name)
    if not native.isNull():
        return native
    image = QPixmap(48, 48)
    image.fill(Qt.GlobalColor.transparent)
    paint = QPainter(image)
    paint.setRenderHint(QPainter.RenderHint.Antialiasing)
    paint.scale(2, 2)
    paint.setPen(QPen(QColor("#4b8aa6"), 1.65, Qt.PenStyle.SolidLine,
                      Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))

    def line(x1, y1, x2, y2):
        paint.drawLine(QLineF(x1, y1, x2, y2))

    def box(x, y, w, h):
        paint.drawRoundedRect(QRectF(x, y, w, h), 1.6, 1.6)

    if name in {"bookmarks", "book"}:
        box(4.5, 5, 7.5, 15)
        box(12, 5, 7.5, 15)
        line(7, 9, 10, 9)
        line(14, 9, 17, 9)
    elif name == "edit-find":
        paint.drawEllipse(QRectF(4.5, 4.5, 11.5, 11.5))
        line(14.5, 14.5, 20, 20)
    elif name == "view-history":
        paint.drawEllipse(QRectF(4, 4, 16, 16))
        line(12, 7, 12, 12)
        line(12, 12, 15.5, 14)
    elif name == "folder-download":
        paint.drawArc(QRectF(4, 4, 16, 16), 0, 360 * 16)
        line(12, 7, 12, 16.5)
        line(12, 16.5, 8.5, 13)
        line(12, 16.5, 15.5, 13)
    elif name in {"preferences-system", "preferences-desktop-theme", "view-filter"}:
        for x, y in ((9, 6), (15, 12), (11, 18)):
            line(4, y, x - 2, y)
            line(x + 2, y, 20, y)
            paint.drawEllipse(QPointF(x, y), 2, 2)
    elif name == "network-server":
        paint.drawEllipse(QRectF(4, 4, 16, 16))
        paint.drawEllipse(QRectF(8, 4, 8, 16))
        line(4, 12, 20, 12)
    elif name == "list-add":
        line(12, 5, 12, 19)
        line(5, 12, 19, 12)
    elif name in {"go-previous", "go-first", "go-next", "go-last"}:
        left = name in {"go-previous", "go-first"}
        end = 7 if left else 17
        start = 17 if left else 7
        line(start, 12, end, 12)
        line(12, 7, end, 12)
        line(12, 17, end, 12)
    elif name in {"application-pdf", "document-open"}:
        box(6, 4, 12, 16)
        line(9, 9, 15, 9)
        line(9, 12, 15, 12)
        line(9, 15, 13.5, 15)
    else:
        paint.drawEllipse(QRectF(7, 7, 10, 10))
    paint.end()
    return QIcon(image)


def style_sheet(dark):
    ink, muted, accent = ("#eaf9ff", "#9ebdce", "#6ae0ff") if dark else ("#132b40", "#405b70", "#0057a0")
    surface, rim = ("#c01c364a", "#508ed1eb") if dark else ("#bbf5fcff", "#eaffffff")
    solid, field = ("#173244", "#cf132c3f") if dark else ("#effbff", "#d9f9feff")
    active = "#604bc7f2" if dark else "#483eafff"
    hover = "#406dc5e9" if dark else "#f2fbffff"
    line = "#407fabc5" if dark else "#607faecb"
    reader = "#0e1c2a" if dark else "#d7eaf1"
    return f"""
    QWidget {{ color: {ink}; }}
    QWidget#SideRail, QWidget#Glass, QListWidget#Rows {{
        background: {surface}; border: 1px solid {rim}; border-radius: 22px;
    }}
    QWidget#Glass {{ border-radius: 18px; }}
    QScrollArea#Summary, QScrollArea#Summary QLabel, QWidget#SummaryViewport {{
        background: transparent; border: 0;
    }}
    QWidget#ReaderBar {{ background: {surface}; border: 1px solid {rim}; border-radius: 22px; }}
    QScrollArea#Reader, QPdfView#Reader {{ background: {reader}; border: 1px solid {rim}; border-radius: 18px; }}
    QLabel#PageTitle {{ font-size: 34px; font-weight: 750; }}
    QLabel#Section {{ font-size: 19px; font-weight: 650; }}
    QLabel#Brand {{ font-size: 23px; font-weight: 750; }}
    QLabel#Muted {{ color: {muted}; }}
    QLabel#Accent {{ color: {accent}; font-weight: 650; }}
    QDialog, QMessageBox, QMenu {{ background: {solid}; }}
    QMenu {{ border: 1px solid {line}; padding: 5px; }}
    QMenu::item {{ padding: 7px 22px 7px 12px; }}
    QMenu::item:selected {{ color: {ink}; background: {active}; }}
    QPushButton, QComboBox, QLineEdit {{
        background: {field}; border: 1px solid {rim}; border-radius: 16px;
        min-height: 22px; padding: 7px 13px;
    }}
    QPushButton {{ font-weight: 550; }}
    QPushButton:hover, QComboBox:hover {{ background: {hover}; border-color: {line}; }}
    QPushButton:pressed, QPushButton:checked, QPushButton[primary="true"] {{
        background: {active}; color: {accent}; border-color: {line};
    }}
    QPushButton:disabled {{ color: {muted}; background: transparent; border-color: {line}; }}
    QPushButton:focus, QComboBox:focus, QLineEdit:focus {{ border-color: {accent}; }}
    QPushButton[nav="true"] {{
        background: transparent; border: 1px solid transparent; text-align: left;
        padding: 9px 13px; font-weight: 600;
    }}
    QPushButton[nav="true"]:hover {{ background: {hover}; }}
    QPushButton[nav="true"]:checked {{ background: {active}; color: {accent}; border-color: {rim}; }}
    QPushButton[nav="true"]:focus {{ border-color: {accent}; }}
    QComboBox {{ padding-right: 23px; }}
    QComboBox::drop-down {{ border: 0; width: 21px; }}
    QComboBox QAbstractItemView {{ background: {solid}; selection-background-color: {active}; }}
    QLineEdit {{ border-radius: 17px; padding-left: 13px; selection-background-color: {accent}; }}

    QScrollBar:vertical {{ background: transparent; width: 11px; margin: 4px 1px; }}
    QScrollBar::handle:vertical {{ background: {line}; border-radius: 4px; min-height: 28px; }}
    QScrollBar::handle:vertical:hover {{ background: {accent}; }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
    QListWidget, QScrollArea {{ background: transparent; border: none; }}
    QListWidget::item {{ padding: 8px; border-radius: 8px; }}
    QListWidget#Rows {{ padding: 8px; }}
    QListWidget#Rows::item {{ min-height: 28px; padding: 7px 11px; }}
    QListWidget::item:selected {{ color: {ink}; background: {active}; }}
    QListWidget::item:hover:!selected {{ background: {hover}; }}
    QStatusBar {{ background: {solid}; color: {muted}; }}
    QStatusBar::item {{ border: none; }}
    """


class Aero(QWidget):
    def __init__(self):
        super().__init__()
        self.dark = False

    def paintEvent(self, event):
        painter = QPainter(self)
        w, h = self.width(), self.height()
        painter.fillRect(self.rect(), QColor("#081e32" if self.dark else "#c1e9fa"))
        blooms = [
            (.89, .04, .79, "#16a0c9" if self.dark else "#94f4fe", .40 if self.dark else .86),
            (.04, .74, .71, "#17bb93" if self.dark else "#8cf0c0", .22 if self.dark else .70),
            (1, .95, .63, "#0e73ba" if self.dark else "#6cbbff", .34 if self.dark else .47),
            (.39, .21, .53, "#bdeaff" if self.dark else "#ffffff", .12 if self.dark else .84),
        ]
        for x, y, radius, color, opacity in blooms:
            gradient = QRadialGradient(x * w, y * h, max(w, h) * radius)
            tint = QColor(color)
            tint.setAlphaF(opacity)
            gradient.setColorAt(0, tint)
            tint.setAlpha(0)
            gradient.setColorAt(1, tint)
            painter.fillRect(self.rect(), gradient)


class CoverDelegate(QStyledItemDelegate):
    def __init__(self, shelf):
        super().__init__(shelf)
        self.shelf = shelf

    def sizeHint(self, option, index):
        size = self.shelf.gridSize()
        return QSize(size.width() - 3, size.height() - 3)

    def paint(self, painter, option, index):
        book = index.data(BOOK_DATA)
        rect = QRectF(option.rect).adjusted(3, 3, -3, -3)
        cover = QRectF(rect.x(), rect.y(), rect.width(), rect.height() - 63)
        dark = self.shelf.dark()
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        path = QPainterPath()
        path.addRoundedRect(rect, 14, 14)
        painter.setClipPath(path)
        painter.fillRect(rect, QColor("#e5305067" if dark else "#e8f7fdff"))
        art = index.data(COVER_DATA)
        if art and not art.isNull():
            # Crop around the center while preserving the original proportions.
            scale = min(art.width() / cover.width(), art.height() / cover.height())
            width, height = cover.width() * scale, cover.height() * scale
            sample = QRectF((art.width() - width) / 2, (art.height() - height) / 2, width, height)
            painter.drawPixmap(cover, art, sample)
        else:
            gradient = QLinearGradient(cover.topLeft(), cover.bottomRight())
            colors = (("#234e66", "#174159", "#276279") if dark else ("#efffff", "#b2e2f8", "#8dd2d7"))
            for position, color in zip((0, .56, 1), colors):
                gradient.setColorAt(position, QColor(color))
            painter.fillRect(cover, gradient)
            icon = sumi_icon("application-pdf" if "pdf" in book else "book")
            symbol = QRect(0, 0, 44, 44)
            symbol.moveCenter(cover.center().toPoint())
            icon.paint(painter, symbol)
        if hovered:
            painter.fillRect(cover, QColor(255, 255, 255, 23))
        if book.get("page_count", 0) > 0 and book.get("last_page") is not None:
            track = QRectF(cover.left() + 10, cover.bottom() - 10, cover.width() - 20, 4)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#ad14354e"))
            painter.drawRoundedRect(track, 2, 2)
            track.setWidth(track.width() * min((book["last_page"] + 1) / book["page_count"], 1))
            painter.setBrush(QColor("#67e1ff"))
            painter.drawRoundedRect(track, 2, 2)
        painter.setClipping(False)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QColor("#6ae0ff" if dark else "#0061ad") if selected else
                       QColor("#6499becf" if dark else "#faffffff"))
        painter.drawRoundedRect(rect, 14, 14)
        painter.setPen(QColor("#eaf9ff" if dark else "#132b40"))
        font = QFont(option.font)
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        title_rect = QRect(int(rect.left()) + 11, int(cover.bottom()) + 7, int(rect.width()) - 22, 38)
        painter.drawText(title_rect, Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignTop,
                         index.data(Qt.ItemDataRole.DisplayRole))
        font.setWeight(QFont.Weight.Normal)
        font.setPointSizeF(max(8, font.pointSizeF() - 1))
        painter.setFont(font)
        painter.setPen(QColor("#a8c6d6" if dark else "#405b70"))
        meta = painter.fontMetrics().elidedText(book.get("author") or ("PDF" if "pdf" in book else book.get("genre", "")),
                                               Qt.TextElideMode.ElideRight, title_rect.width())
        painter.drawText(QRect(title_rect.x(), int(rect.bottom()) - 21, title_rect.width(), 15), meta)
        painter.restore()


class Shelf(QListWidget):
    visible_changed = Signal()

    def __init__(self, dark):
        super().__init__()
        self.dark = dark
        self.setObjectName("Shelf")
        self.setViewMode(QListWidget.ViewMode.IconMode)
        self.setMovement(QListWidget.Movement.Static)
        self.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.setGridSize(QSize(172, 245))
        self.setMouseTracking(True)
        self.setUniformItemSizes(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setItemDelegate(CoverDelegate(self))
        self.verticalScrollBar().valueChanged.connect(self.visible_changed)
        self.verticalScrollBar().rangeChanged.connect(self.visible_changed)

    def resizeEvent(self, event):
        width = max(125, self.viewport().width() - 5)
        columns = max(1, width // 159)
        tile = max(125, min(204, width // columns))
        self.setGridSize(QSize(tile, round(tile * 1.28) + 60))
        super().resizeEvent(event)
        QTimer.singleShot(0, self.visible_changed.emit)

    def add_book(self, book, value, cover=None):
        tile = QListWidgetItem(book["title"])
        tile.setToolTip(book["title"])
        tile.setData(Qt.ItemDataRole.UserRole, value)
        tile.setData(BOOK_DATA, book)
        if cover is not None:
            tile.setData(COVER_DATA, cover)
        self.addItem(tile)
        return tile
