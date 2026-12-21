"""VocalLab Desktop - приложение для тренировки навыков вокала. Запуск: python main.py"""
import os
import sys

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from main_window import MainWindow, STYLE

ICON_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "icon.ico")


def main():
    if sys.platform == "win32":
        # без этого Windows группирует окно под значком Python, а не нашим
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("VocalLab.Desktop.1")
        except Exception:
            pass
    app = QApplication(sys.argv)
    app.setApplicationName("VocalLab Desktop")
    app.setWindowIcon(QIcon(ICON_FILE))
    app.setStyleSheet(STYLE)
    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
