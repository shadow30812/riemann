"""
PageFullScreen: a web page's own full screen (a video's full-screen button,
F on YouTube), shown as browsers show it: the page alone covers the screen,
with none of Riemann's bars, the folder view or the other pane of a split.

It follows Qt's simplebrowser example: the page moves to a view in a
top-level window of its own, shown full screen on the main window's screen,
and moves back to the tab's view when full screen ends. Nothing in the main
window is hidden or restored, and Riemann's own full screen (F11, F on local
files) is left as it was. While the page is away the tab's view has none:
calling that view's page() then would make a blank one, so a tab that closes
during full screen calls restore first.

Esc ends it, as does the page itself (F again on YouTube) or closing the
window. ended is emitted once the page is back in the tab's view.
"""

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWebEngineCore import QWebEnginePage
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QVBoxLayout, QWidget


class PageFullScreen(QWidget):
    ended = Signal()

    def __init__(self, home: QWebEngineView) -> None:
        super().__init__(None, Qt.WindowType.Window)
        self._home = home
        self.page = home.page()
        self.view = QWebEngineView(self)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.view)
        self.view.setPage(self.page)
        self._escape = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        self._escape.activated.connect(self.leave)
        main = home.window()
        self.setWindowTitle(main.windowTitle())
        self.setGeometry(main.geometry())
        self.showFullScreen()
        self.view.setFocus()

    @property
    def active(self) -> bool:
        return self._home is not None

    def leave(self) -> None:
        """Asks the page to leave full screen; it answers with a request that ends in restore."""
        self.page.triggerAction(QWebEnginePage.WebAction.ExitFullScreen)

    def restore(self) -> None:
        """Gives the page back to the tab's view and closes the window."""
        if self._home is None:
            return
        home, self._home = self._home, None
        home.setPage(self.page)
        self.hide()
        self.deleteLater()
        home.setFocus()
        self.ended.emit()

    def closeEvent(self, event) -> None:
        if self._home is not None:
            self.leave()
            self.restore()
        super().closeEvent(event)
