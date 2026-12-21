"""
Поддельные PySide6 и sounddevice для проверки приложения без экрана, звука и установки Qt.

Это не замена Qt: окна не рисуются. Зато весь код приложения РЕАЛЬНО выполняется:
виджеты хранят состояние (значения, тексты, списки), сигналы вызывают подключённые функции
(как в PySide: лишние аргументы отбрасываются), таймеры и плееры управляются из теста.
Любое обращение к несуществующему методу НАШЕГО класса или к неизвестному методу Qt даёт AttributeError -
именно так находятся ошибки вида «у класса нет метода toggle_test».
"""
import inspect
import os
import sys
import types


# ======================================================================
#  Перечисления (Qt.AlignCenter, QPainter.Antialiasing, ...)
# ======================================================================
class _EnumVal:
    def __init__(self, name, value=0):
        self.name, self.value = name, value

    def __or__(self, other):
        return _EnumVal("%s|%s" % (self.name, getattr(other, "name", other)), 0)
    __ror__ = __or__

    def __add__(self, n):
        return _EnumVal(self.name, self.value + n)

    def __eq__(self, other):
        return isinstance(other, _EnumVal) and (self.name, self.value) == (other.name, other.value)

    def __hash__(self):
        return hash((self.name, self.value))

    def __int__(self):
        return self.value

    def __getattr__(self, name):
        if name[:1].isupper():
            return _EnumVal(name)
        raise AttributeError(name)

    def __repr__(self):
        return "<%s>" % self.name


class _EnumMeta(type):
    def __getattr__(cls, name):
        if name[:1].isupper():
            return _EnumVal(name)
        raise AttributeError("%s.%s" % (cls.__name__, name))


class _EnumBase(metaclass=_EnumMeta):
    pass


class _QtMeta(type):
    def __getattr__(cls, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return _EnumVal(name)                    # у Qt есть и значения со строчной буквы (Qt.transparent)


class _QtNamespace(metaclass=_QtMeta):
    pass


# ======================================================================
#  Сигналы
# ======================================================================
def _call_slot(slot, args):
    if isinstance(slot, _BoundSignal):
        return slot.emit()
    try:
        params = list(inspect.signature(slot).parameters.values())
    except (TypeError, ValueError):
        return slot(*args)
    if any(p.kind == p.VAR_POSITIONAL for p in params):
        return slot(*args)
    n = len([p for p in params if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)])
    return slot(*args[:n])


class _BoundSignal:
    def __init__(self, owner):
        self.owner, self.slots = owner, []

    def connect(self, slot):
        self.slots.append(slot)

    def disconnect(self, slot=None):
        self.slots = [] if slot is None else [s for s in self.slots if s != slot]

    def emit(self, *args):
        if getattr(self.owner, "_blocked", False):
            return
        for slot in list(self.slots):
            _call_slot(slot, args)


class Signal:
    def __init__(self, *types_):
        self.name = None

    def __set_name__(self, owner, name):
        self.name = name

    def __get__(self, obj, owner):
        if obj is None:
            return self
        return obj.__dict__.setdefault("_sig_" + self.name, _BoundSignal(obj))


def _need_int(value, what):
    if isinstance(value, float):
        raise TypeError("%s: ожидалось целое число, получено float %r" % (what, value))
    return value


# ======================================================================
#  QtCore
# ======================================================================
class QObject:
    def __init__(self, parent=None, *a, **k):
        self._blocked = False
        self._parent = parent

    def blockSignals(self, flag):
        old, self._blocked = self._blocked, bool(flag)
        return old

    def parent(self):
        return self._parent

    def deleteLater(self):
        self._deleted = True


class QTimer(QObject):
    all = []
    pending = []
    timeout = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.interval_ms, self.active, self.single = 0, False, False
        QTimer.all.append(self)

    def setInterval(self, ms):
        self.interval_ms = _need_int(ms, "QTimer.setInterval")

    def setSingleShot(self, flag):
        self.single = flag

    def start(self, ms=None):
        if ms is not None:
            self.interval_ms = ms
        self.active = True

    def stop(self):
        self.active = False

    def isActive(self):
        return self.active

    @staticmethod
    def singleShot(ms, fn):
        _need_int(ms, "QTimer.singleShot")
        QTimer.pending.append(fn)

    @staticmethod
    def run_pending():
        fns, QTimer.pending = QTimer.pending, []
        for fn in fns:
            fn()


class QSettings:
    store = {}

    def __init__(self, *a):
        pass

    def value(self, key, default=None, type=None):
        v = QSettings.store.get(key, default)
        if type is bool and not isinstance(v, bool):
            return str(v).lower() == "true"
        if type is int:
            return int(v) if v not in (None, "") else 0
        if type is float:
            return float(v) if v not in (None, "") else 0.0
        return v

    def setValue(self, key, value):
        QSettings.store[key] = value


class QUrl:
    def __init__(self, path=""):
        self.path = path

    @staticmethod
    def fromLocalFile(path):
        return QUrl(path)

    def isLocalFile(self):
        return bool(self.path)

    def toLocalFile(self):
        return self.path

    def isEmpty(self):
        return not self.path


class QPointF:
    def __init__(self, x=0.0, y=0.0):
        self._x, self._y = x, y

    def x(self):
        return self._x

    def y(self):
        return self._y

    def toPoint(self):
        return QPoint(int(self._x), int(self._y))


class QPoint(QPointF):
    def __init__(self, x=0, y=0):
        super().__init__(_need_int(x, "QPoint"), _need_int(y, "QPoint"))

    def __eq__(self, other):
        return isinstance(other, QPoint) and (self._x, self._y) == (other._x, other._y)


class QRectF:
    def __init__(self, *a):
        if len(a) == 1:
            r = a[0]
            a = (r._x, r._y, r._w, r._h)
        elif len(a) == 0:
            a = (0, 0, 0, 0)
        self._x, self._y, self._w, self._h = a

    def left(self): return self._x
    def top(self): return self._y
    def right(self): return self._x + self._w
    def bottom(self): return self._y + self._h
    def width(self): return self._w
    def height(self): return self._h

    def adjusted(self, a, b, c, d):
        return QRectF(self._x + a, self._y + b, self._w - a + c, self._h - b + d)

    def contains(self, p):
        return self._x <= p.x() <= self._x + self._w and self._y <= p.y() <= self._y + self._h


QRect = QRectF
QSize = QPointF


class QEvent(_EnumBase):
    pass


class QEasingCurve(_EnumBase):
    pass


class QPropertyAnimation(QObject, metaclass=_EnumMeta):
    finished = Signal()

    def __init__(self, target=None, prop=None, parent=None):
        QObject.__init__(self, parent)
        self.target, self.prop, self._state = target, prop, "Stopped"
        self.start_value = self.end_value = None

    def setDuration(self, ms): pass
    def setEasingCurve(self, c): pass
    def setStartValue(self, v): self.start_value = v
    def setEndValue(self, v): self.end_value = v

    def start(self):
        # «мгновенное» завершение анимации: цель оказывается в конечной точке
        self.target.move(self.end_value)
        self.finished.emit()

    def stop(self): self._state = "Stopped"

    def state(self):
        return _EnumVal(self._state)


class _Qt(_QtNamespace):
    pass


Qt = _Qt


# ======================================================================
#  QtGui
# ======================================================================
class QColor:
    def __init__(self, *a):
        for v in a:
            if isinstance(v, float):
                raise TypeError("QColor: ожидалось целое число, получено float %r" % v)
        self.a = a

    def alpha(self):
        return self.a[3] if len(self.a) == 4 else 255


class _Permissive:
    """Принимает любые вызовы (для QBrush, QPen и т.п.)."""
    def __init__(self, *a, **k):
        self.args = a

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return lambda *a, **k: None


class QPen(_Permissive): pass
class QBrush(_Permissive): pass
class QIcon(_Permissive): pass
class QCursor(_Permissive): pass


class QLinearGradient(_Permissive):
    pass


class QFont(_EnumBase):
    def __init__(self, family="", size=-1, weight=-1):
        self._pt = _need_int(size, "QFont.size")
        self._px = -1

    def setPixelSize(self, n): self._px = _need_int(n, "QFont.setPixelSize")
    def pixelSize(self): return self._px
    def setPointSize(self, n): self._pt = _need_int(n, "QFont.setPointSize")
    def pointSize(self): return self._pt
    def setBold(self, flag): pass


class QFontMetricsF:
    def __init__(self, font): self.font = font
    def horizontalAdvance(self, text): return 9.0 * len(text)
    def height(self): return 24.0
    def ascent(self): return 18.0


class QPainterPath:
    def __init__(self, *a): pass
    def addRoundedRect(self, *a): pass
    def addEllipse(self, *a): pass
    def addText(self, *a): pass
    def moveTo(self, *a): pass
    def lineTo(self, *a): pass
    def closeSubpath(self): pass
    def united(self, other): return QPainterPath()


class QPixmap:
    def __init__(self, *a):
        self._null = False
        self.w, self.h = 256, 256
        if len(a) == 1 and isinstance(a[0], str):
            self._null = not os.path.exists(a[0])
        elif len(a) == 1 and isinstance(a[0], (_Permissive,)):
            pass
        elif len(a) == 2:
            self.w, self.h = _need_int(a[0], "QPixmap"), _need_int(a[1], "QPixmap")
        elif len(a) == 0:
            self._null = True

    def isNull(self): return self._null
    def width(self): return self.w
    def height(self): return self.h
    def rect(self): return QRectF(0, 0, self.w, self.h)
    def fill(self, c): pass

    def scaled(self, w, h, *a):
        out = QPixmap(max(1, int(w)), max(1, int(h)))
        return out

    def copy(self, x, y, w, h):
        return QPixmap(w, h)

    def save(self, path, fmt=None):
        with open(path, "wb") as f:
            f.write(b"fake-png")
        return True


class QPainter(_EnumBase):
    """Принимает любые вызовы рисования, но проверяет типы там, где настоящий Qt ругается."""
    painted = 0

    def __init__(self, device=None):
        QPainter.painted += 1

    def _ints(self, name, args):
        for v in args:
            if isinstance(v, float):
                raise TypeError("QPainter.%s: ожидались целые, получено float %r" % (name, v))

    def drawLine(self, *a):
        if len(a) == 4:
            self._ints("drawLine", a)

    def drawEllipse(self, *a):
        if len(a) == 4:
            self._ints("drawEllipse", a)

    def drawPixmap(self, *a):
        if len(a) == 3 and not isinstance(a[0], QRectF):
            self._ints("drawPixmap", a[:2])

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return lambda *a, **k: None


# ======================================================================
#  QtWidgets
# ======================================================================
class _Layout:
    def __init__(self, owner=None):
        self.owner = owner if isinstance(owner, QWidget) else None
        self.items = []
        if self.owner is not None:
            self.owner._layout = self

    def _adopt(self, w):
        if self.owner is not None:
            w.setParent(self.owner)

    def addWidget(self, w, *a):
        self.items.append(_Item(w))
        self._adopt(w)

    def addLayout(self, lay, *a):
        self.items.append(_Item(lay))
        lay.owner = lay.owner or self.owner
        for it in lay.items:
            if it.w is not None and self.owner is not None:
                it.w.setParent(self.owner)

    def addStretch(self, *a): pass
    def addSpacing(self, *a): pass
    def setContentsMargins(self, *a): pass
    def setSpacing(self, *a): pass
    def setColumnStretch(self, *a): pass
    def setRowStretch(self, *a): pass
    def count(self): return len(self.items)

    def takeAt(self, i):
        return self.items.pop(i)

    def addRow(self, label, field):
        self.items.append(_Item(field))
        if isinstance(field, QWidget):
            self._adopt(field)


class _Item:
    def __init__(self, thing):
        self.w = thing if isinstance(thing, QWidget) else None
        self.thing = thing

    def widget(self):
        return self.w


class QVBoxLayout(_Layout): pass
class QHBoxLayout(_Layout): pass
class QGridLayout(_Layout): pass
class QFormLayout(_Layout): pass


class QWidget(QObject, metaclass=_EnumMeta):
    def __init__(self, parent=None, *a):
        super().__init__(parent)
        self._children, self._layout = [], None
        self._explicit = parent is not None
        self._eff = False
        self._w, self._h = 800, 600
        self._text = ""
        self._enabled = True
        self._fullscreen = False
        self._minimized = False
        self._pos = QPoint(0, 0)
        self._parent = None
        if parent is not None:
            self.setParent(parent)

    # --- иерархия и видимость ---
    def setParent(self, parent):
        if self._parent is not None and self in self._parent._children:
            self._parent._children.remove(self)
        self._parent = parent
        if parent is not None:
            parent._children.append(self)
            self._explicit = self._explicit or True
            self._refresh(parent._eff)

    def parentWidget(self):
        return self._parent

    def window(self):
        w = self
        while w._parent is not None:
            w = w._parent
        return w

    def _refresh(self, parent_eff):
        new = self._explicit and parent_eff
        if new != self._eff:
            self._eff = new
            (self.showEvent if new else self.hideEvent)(None)
            for c in list(self._children):
                c._refresh(self._eff)

    def setVisible(self, v):
        self._explicit = bool(v)
        self._refresh(True if self._parent is None else self._parent._eff)

    def close(self):
        class _Ev:
            accepted = False
            def accept(self): self.accepted = True
            def ignore(self): pass
        ev = _Ev()
        self.closeEvent(ev)
        if ev.accepted:
            self.hide()
        return ev.accepted

    def show(self): self.setVisible(True)
    def hide(self): self.setVisible(False)
    def isVisible(self): return self._eff
    def isHidden(self): return not self._explicit
    def showFullScreen(self):
        self._fullscreen = True
        self.show()
    def isFullScreen(self): return self._fullscreen
    def isMinimized(self): return self._minimized

    # --- размеры ---
    def width(self): return self._w
    def height(self): return self._h
    def rect(self): return QRectF(0, 0, self._w, self._h)
    def resize(self, w, h): self._w, self._h = w, h
    def setFixedSize(self, w, h): self._w, self._h = _need_int(w, "setFixedSize"), _need_int(h, "setFixedSize")
    def setFixedWidth(self, w): self._w = _need_int(w, "setFixedWidth")
    def setFixedHeight(self, h): self._h = _need_int(h, "setFixedHeight")
    def setMinimumHeight(self, h): _need_int(h, "setMinimumHeight")
    def setMinimumWidth(self, w): _need_int(w, "setMinimumWidth")
    def setMinimumSize(self, w, h): _need_int(w, "setMinimumSize"); _need_int(h, "setMinimumSize")
    def setGeometry(self, x, y, w, h):
        self._pos, self._w, self._h = QPoint(int(x), int(y)), w, h
    def move(self, *a):
        self._pos = a[0] if len(a) == 1 else QPoint(*a)
    def pos(self): return self._pos

    # --- прочее ---
    def setEnabled(self, v): self._enabled = bool(v)
    def isEnabled(self): return self._enabled
    def setLayout(self, lay): self._layout = lay
    def layout(self): return self._layout
    def underMouse(self): return getattr(self, "_under_mouse", False)
    def update(self): self._updates = getattr(self, "_updates", 0) + 1
    def setObjectName(self, n): self._name = n
    def setStyleSheet(self, s): pass
    def setCursor(self, c): pass
    def unsetCursor(self): pass
    def setFocus(self): pass
    def setMouseTracking(self, f): pass
    def setFocusPolicy(self, p): pass
    def setAcceptDrops(self, f): pass
    def setWindowTitle(self, t): self._title = t
    def windowTitle(self): return getattr(self, "_title", "")
    def setWindowIcon(self, i): pass
    def raise_(self): pass
    def activateWindow(self): pass
    def setContentsMargins(self, *a): pass
    def setAttribute(self, *a): pass
    def setWindowFlag(self, *a): pass
    def setToolTip(self, t): pass
    def setSizePolicy(self, *a): pass

    # --- обработчики событий (как в Qt, по умолчанию ничего не делают) ---
    def showEvent(self, e): pass
    def hideEvent(self, e): pass
    def resizeEvent(self, e): pass
    def changeEvent(self, e): pass
    def closeEvent(self, e): e.accept()
    def paintEvent(self, e): pass
    def keyPressEvent(self, e): pass
    def mousePressEvent(self, e): pass
    def mouseReleaseEvent(self, e): pass
    def mouseMoveEvent(self, e): pass
    def mouseDoubleClickEvent(self, e): pass
    def enterEvent(self, e): pass
    def leaveEvent(self, e): pass
    def dragEnterEvent(self, e): pass
    def dropEvent(self, e): pass


class QFrame(QWidget): pass


class QLabel(QWidget):
    def __init__(self, text="", parent=None):
        super().__init__(parent)
        self._text = text
        self._pixmap = None
    def setText(self, t): self._text = t
    def text(self): return self._text
    def setPixmap(self, p): self._pixmap = p
    def pixmap(self): return self._pixmap
    def setAlignment(self, a): pass
    def setWordWrap(self, f): pass
    def setTextFormat(self, f): pass


class QAbstractButton(QWidget):
    clicked = Signal(bool)
    toggled = Signal(bool)

    def __init__(self, text="", parent=None):
        super().__init__(parent)
        self._text, self._checked, self._checkable = text, False, False

    def setText(self, t): self._text = t
    def text(self): return self._text
    def setCheckable(self, f): self._checkable = f
    def isChecked(self): return self._checked

    def setChecked(self, f):
        if f != self._checked:
            self._checked = f
            self.toggled.emit(f)

    def click(self):
        if not self._enabled:
            return
        if self._checkable:
            self.setChecked(not self._checked)
        self.clicked.emit(self._checked)


class QPushButton(QAbstractButton): pass
class QCheckBox(QAbstractButton):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self._checkable = True                    # у настоящего QCheckBox клик переключает галочку


class QLineEdit(QWidget):
    textChanged = Signal(str)

    def __init__(self, *a):
        super().__init__()
        self._text = ""
    def setText(self, t):
        self._text = t
        self.textChanged.emit(t)
    def text(self): return self._text
    def setPlaceholderText(self, t): pass
    def setReadOnly(self, f): pass


class QPlainTextEdit(QWidget):
    def __init__(self, *a):
        super().__init__()
        self._text = ""
    def setPlainText(self, t): self._text = t
    def toPlainText(self): return self._text


class _Ranged(QWidget):
    valueChanged = Signal(int)

    def __init__(self, *a):
        super().__init__()
        self._v, self._lo, self._hi = 0, 0, 99

    def setRange(self, lo, hi):
        self._lo, self._hi = _need_int(lo, "setRange"), _need_int(hi, "setRange")

    def value(self): return self._v

    def setValue(self, v):
        _need_int(v, "%s.setValue" % type(self).__name__)
        v = max(self._lo, min(self._hi, v))
        if v != self._v:
            self._v = v
            self.valueChanged.emit(v)


class QSpinBox(_Ranged):
    def setSuffix(self, s): pass


class QSlider(_Ranged):
    sliderMoved = Signal(int)

    def isSliderDown(self): return getattr(self, "_down", False)


class QProgressBar(_Ranged):
    def setTextVisible(self, f): pass


class QComboBox(QWidget):
    currentIndexChanged = Signal(int)
    activated = Signal(int)

    def __init__(self, *a):
        super().__init__()
        self.items, self.idx = [], -1

    def addItem(self, text, data=None):
        self.items.append((text, data))
        if self.idx == -1:
            self.idx = 0
            self.currentIndexChanged.emit(0)

    def clear(self):
        self.items, self.idx = [], -1

    def count(self): return len(self.items)
    def currentIndex(self): return self.idx
    def currentData(self): return self.items[self.idx][1] if self.idx >= 0 else None
    def currentText(self): return self.items[self.idx][0] if self.idx >= 0 else ""
    def itemData(self, i): return self.items[i][1]

    def findData(self, data):
        for i, (_, d) in enumerate(self.items):
            if d == data:
                return i
        return -1

    def setCurrentIndex(self, i):
        if i != self.idx and 0 <= i < len(self.items):
            self.idx = i
            self.currentIndexChanged.emit(i)

    def choose(self, i):
        """Выбор пользователем: как setCurrentIndex, но ещё и сигнал activated."""
        self.setCurrentIndex(i)
        self.activated.emit(i)

    def setMinimumWidth(self, w): pass


class QListWidgetItem:
    def __init__(self, text=""):
        self._text, self._data = text, {}
    def text(self): return self._text
    def setData(self, role, value): self._data[role] = value
    def data(self, role): return self._data.get(role)


class QListWidget(QWidget):
    currentItemChanged = Signal(object, object)

    def __init__(self, *a):
        super().__init__()
        self.items, self.cur = [], None

    def addItem(self, item): self.items.append(item)
    def count(self): return len(self.items)
    def clear(self): self.items, self.cur = [], None
    def currentItem(self): return self.cur

    def setCurrentItem(self, item):
        prev, self.cur = self.cur, item
        self.currentItemChanged.emit(item, prev)

    def setCurrentRow(self, row):
        self.setCurrentItem(self.items[row])


class QTableWidgetItem:
    def __init__(self, text=""):
        self._text, self._data = text, {}
    def text(self): return self._text
    def setData(self, role, value): self._data[role] = value
    def data(self, role): return self._data.get(role)


class _Header(_Permissive):
    pass


class QTableWidget(QWidget):
    doubleClicked = Signal(object)

    def __init__(self, rows=0, cols=0):
        super().__init__()
        self.cols, self.cells, self.row = cols, [], -1
        for _ in range(rows):
            self.insertRow(0)

    def rowCount(self): return len(self.cells)
    def columnCount(self): return self.cols
    def setHorizontalHeaderLabels(self, labels): self.cols = len(labels)

    def insertRow(self, r):
        self.cells.insert(r, [None] * self.cols)

    def setRowCount(self, n):
        if n < len(self.cells):
            self.row = -1                          # как в Qt: после удаления строк текущей строки нет
        while len(self.cells) > n:
            self.cells.pop()
        while len(self.cells) < n:
            self.insertRow(len(self.cells))

    def setItem(self, r, c, item): self.cells[r][c] = item
    def item(self, r, c): return self.cells[r][c]
    def currentRow(self): return self.row
    def selectRow(self, r): self.row = r
    def horizontalHeader(self): return _Header()
    def verticalHeader(self): return _Header()
    def setEditTriggers(self, t): pass
    def setSelectionBehavior(self, b): pass
    def setSelectionMode(self, m): pass


class QStackedWidget(QWidget):
    def __init__(self, *a):
        super().__init__()
        self.pages = []

    def addWidget(self, w):
        self.pages.append(w)
        w._explicit = len(self.pages) == 1
        w.setParent(self)

    def currentWidget(self):
        return next((p for p in self.pages if p._explicit), None)

    def setCurrentWidget(self, w):
        for p in self.pages:
            if p is not w:
                p.setVisible(False)
        w.setVisible(True)

    def setCurrentIndex(self, i): self.setCurrentWidget(self.pages[i])
    def currentIndex(self):
        cur = self.currentWidget()
        return self.pages.index(cur) if cur in self.pages else -1


class QTabWidget(QWidget):
    currentChanged = Signal(int)

    def __init__(self, *a):
        super().__init__()
        self.pages, self.cur = [], 0

    def addTab(self, w, title):
        self.pages.append(w)
        w._explicit = len(self.pages) == 1
        w.setParent(self)

    def widget(self, i): return self.pages[i]
    def currentIndex(self): return self.cur
    def count(self): return len(self.pages)

    def setCurrentIndex(self, i):
        if i == self.cur:
            return
        self.pages[self.cur].setVisible(False)
        self.cur = i
        self.pages[i].setVisible(True)
        self.currentChanged.emit(i)


class QDialog(QWidget):
    hooks = {}                      # имя класса диалога -> функция, имитирующая действия пользователя

    def __init__(self, parent=None):
        super().__init__(parent)
        self._explicit = False
        self._result = None

    def exec(self):
        self.show()
        hook = QDialog.hooks.get(type(self).__name__)
        if hook:
            hook(self)
        self.hide()
        return self._result if self._result is not None else QDialog.Rejected

    def done(self, result): self._result = result
    def accept(self): self.done(QDialog.Accepted)
    def reject(self): self.done(QDialog.Rejected)


class QMessageBox(_EnumBase):
    log = []
    answers = []                    # очередь ответов для question(); по умолчанию - «Да»

    @staticmethod
    def _record(kind, title, text):
        QMessageBox.log.append((kind, title, text))

    @staticmethod
    def information(parent, title, text, *a): QMessageBox._record("information", title, text)
    @staticmethod
    def warning(parent, title, text, *a): QMessageBox._record("warning", title, text)

    @staticmethod
    def question(parent, title, text, *a):
        QMessageBox._record("question", title, text)
        return QMessageBox.answers.pop(0) if QMessageBox.answers else _EnumVal("Yes")


class QInputDialog:
    next = ("Тестовый ученик", True)

    @staticmethod
    def getText(parent, title, label, echo=None, text="", *a, **k):
        name, ok = QInputDialog.next
        return (name if name is not None else text), ok


class QFileDialog:
    open_path = ""
    save_path = ""

    @staticmethod
    def getOpenFileName(*a, **k): return QFileDialog.open_path, ""
    @staticmethod
    def getSaveFileName(*a, **k): return QFileDialog.save_path, ""


class QMainWindow(QWidget):
    def setCentralWidget(self, w):
        w.setParent(self)
        self.central = w

    def centralWidget(self):
        return self.central


class QApplication(QObject):
    _inst = None

    def __init__(self, argv=None):
        super().__init__()
        QApplication._inst = self

    @staticmethod
    def instance(): return QApplication._inst
    def setStyleSheet(self, s): self.style = s
    def setApplicationName(self, n): pass
    def setWindowIcon(self, i): pass
    def exec(self): return 0


class QAbstractItemView(_EnumBase): pass
class QHeaderView(_EnumBase): pass
class QSizePolicy(_EnumBase): pass


# ======================================================================
#  QtMultimedia
# ======================================================================
class QAudioOutput(QObject):
    volumeChanged = Signal(float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._vol, self._muted = 1.0, False

    def volume(self): return self._vol
    def isMuted(self): return self._muted
    def setMuted(self, f): self._muted = f

    def setVolume(self, v):
        if v != self._vol:
            self._vol = v
            self.volumeChanged.emit(v)


class QVideoSink(QObject):
    videoFrameChanged = Signal(object)


class FakeFrame:
    def toImage(self): return QPixmap(640, 360)


class QMediaPlayer(QObject, metaclass=_EnumMeta):
    playbackStateChanged = Signal(object)
    durationChanged = Signal(int)
    positionChanged = Signal(int)
    errorOccurred = Signal(object, str)
    mediaStatusChanged = Signal(object)
    default_duration = 120000

    def __init__(self, parent=None):
        super().__init__(parent)
        self._state = _EnumVal("StoppedState")
        self._pos, self._dur, self.source, self.loops = 0, 0, None, None

    def setAudioOutput(self, o): pass
    def setVideoSink(self, s): pass
    def setVideoOutput(self, o): pass
    def setLoops(self, n): self.loops = n

    def setSource(self, url):
        self.source, self._pos = url, 0
        self._dur = 0 if (url is None or url.isEmpty()) else QMediaPlayer.default_duration
        self.durationChanged.emit(self._dur)

    def _set_state(self, name):
        new = _EnumVal(name)
        if new != self._state:
            self._state = new
            self.playbackStateChanged.emit(new)

    def play(self): self._set_state("PlayingState")
    def pause(self): self._set_state("PausedState")

    def stop(self):
        self._pos = 0
        self._set_state("StoppedState")

    def playbackState(self): return self._state
    def position(self): return self._pos
    def duration(self): return self._dur
    def setPosition(self, ms): self._pos = int(ms)
    def advance(self, ms): self._pos = min(self._dur or 10**9, self._pos + int(ms))


# ======================================================================
#  Подключение поддельных модулей
# ======================================================================
def _module(name, **attrs):
    m = types.ModuleType(name)
    m.__dict__.update(attrs)
    sys.modules[name] = m
    return m


def install():
    core = dict(Qt=Qt, QTimer=QTimer, QUrl=QUrl, QRectF=QRectF, QRect=QRect, QPointF=QPointF, QPoint=QPoint,
                QSize=QSize, QSettings=QSettings, QEvent=QEvent, QObject=QObject, Signal=Signal,
                QPropertyAnimation=QPropertyAnimation, QEasingCurve=QEasingCurve)
    gui = dict(QPainter=QPainter, QColor=QColor, QPen=QPen, QFont=QFont, QFontMetricsF=QFontMetricsF,
               QBrush=QBrush, QPainterPath=QPainterPath, QLinearGradient=QLinearGradient, QPixmap=QPixmap,
               QIcon=QIcon, QCursor=QCursor)
    widgets = dict(QWidget=QWidget, QVBoxLayout=QVBoxLayout, QHBoxLayout=QHBoxLayout, QGridLayout=QGridLayout,
                   QFormLayout=QFormLayout, QLabel=QLabel, QPushButton=QPushButton, QComboBox=QComboBox,
                   QLineEdit=QLineEdit, QTableWidget=QTableWidget, QTableWidgetItem=QTableWidgetItem,
                   QAbstractItemView=QAbstractItemView, QHeaderView=QHeaderView, QSpinBox=QSpinBox,
                   QCheckBox=QCheckBox, QSlider=QSlider, QProgressBar=QProgressBar, QMessageBox=QMessageBox,
                   QInputDialog=QInputDialog, QFileDialog=QFileDialog, QDialog=QDialog, QFrame=QFrame,
                   QMainWindow=QMainWindow, QStackedWidget=QStackedWidget, QTabWidget=QTabWidget,
                   QListWidget=QListWidget, QListWidgetItem=QListWidgetItem, QPlainTextEdit=QPlainTextEdit,
                   QAbstractButton=QAbstractButton, QApplication=QApplication, QSizePolicy=QSizePolicy)
    multimedia = dict(QMediaPlayer=QMediaPlayer, QAudioOutput=QAudioOutput, QVideoSink=QVideoSink)
    pkg = _module("PySide6")
    for name, attrs in (("QtCore", core), ("QtGui", gui), ("QtWidgets", widgets), ("QtMultimedia", multimedia)):
        setattr(pkg, name, _module("PySide6." + name, **attrs))

    # ----- sounddevice -----
    class PortAudioError(Exception):
        pass

    class _Stream:
        instances = []
        fail_open = False

        def __init__(self, device=None, channels=1, samplerate=44100, blocksize=512, dtype="float32",
                     latency="low", callback=None):
            if _Stream.fail_open:
                raise PortAudioError("нет устройства")
            self.callback, self.samplerate, self.blocksize, self.active, self.closed = callback, samplerate, blocksize, False, False
            type(self).instances.append(self)

        def start(self): self.active = True
        def stop(self): self.active = False
        def close(self): self.closed, self.active = True, False

    class InputStream(_Stream):
        instances = []

    class OutputStream(_Stream):
        instances = []

    devices = [
        {"name": "Микрофон A", "max_input_channels": 1, "max_output_channels": 0, "default_samplerate": 44100},
        {"name": "Динамики", "max_input_channels": 0, "max_output_channels": 2, "default_samplerate": 44100},
        {"name": "Микрофон B", "max_input_channels": 2, "max_output_channels": 0, "default_samplerate": 48000},
    ]

    def query_devices(device=None, kind=None):
        if device is None and kind is None:
            return devices
        if kind == "input":
            return next(d for d in devices if d["max_input_channels"] > 0)
        return devices[device]

    sd = _module("sounddevice", InputStream=InputStream, OutputStream=OutputStream, PortAudioError=PortAudioError,
                 query_devices=query_devices, query_hostapis=lambda i: {"devices": [0, 1, 2]},
                 default=types.SimpleNamespace(hostapi=0), _Stream=_Stream)
    return sd
