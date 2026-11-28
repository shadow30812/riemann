"""A tab dragged out of the tab strip opens in a window of its own (TabsMixin.tear_off_tab)."""

from unittest.mock import MagicMock

from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt
from PySide6.QtGui import QDropEvent
from PySide6.QtWidgets import QLabel

from riemann.ui.components import DraggableTabBar, DraggableTabWidget
from riemann.window.common import on_owner


def make_window(qtbot):
    from riemann.app import RiemannWindow

    window = RiemannWindow(incognito=False, restore_session=False)
    qtbot.addWidget(window)
    return window


def test_a_torn_off_tab_gets_a_window_with_only_that_tab(qtbot):
    window = make_window(qtbot)
    page = QLabel("page")
    window.tabs_main.addTab(page, "Torn")
    before = window.tabs_main.count()
    new = window.tear_off_tab(window.tabs_main, page, QPoint(300, 300))
    assert new is not None and new is not window
    qtbot.addWidget(new)
    assert window.tabs_main.indexOf(page) == -1
    assert window.tabs_main.count() == before - 1
    assert new.tabs_main.count() == 1 and new.tabs_main.widget(0) is page
    assert new.tabs_main.tabText(0) == "Torn"
    assert page.window() is new


def test_the_last_tab_of_a_window_stays(qtbot):
    window = make_window(qtbot)
    while window.tabs_main.count() > 1:
        widget = window.tabs_main.widget(0)
        window.tabs_main.removeTab(0)
        widget.deleteLater()
    only = window.tabs_main.widget(0)
    assert window.tear_off_tab(window.tabs_main, only) is None
    assert window.tabs_main.widget(0) is only


def test_an_incognito_tear_off_shares_the_web_profile(qtbot):
    from riemann.app import RiemannWindow

    window = RiemannWindow(incognito=True)
    qtbot.addWidget(window)
    page = QLabel("private")
    window.tabs_main.addTab(page, "Private")
    new = window.tear_off_tab(window.tabs_main, page)
    qtbot.addWidget(new)
    assert new.incognito and new.web_profile is window.web_profile
    assert new in RiemannWindow._torn_off_incognito


def test_dropping_a_tab_on_its_own_page_leaves_it_to_the_tear_off(qtbot):
    tabs = DraggableTabWidget()
    qtbot.addWidget(tabs)
    tabs.resize(400, 300)
    page = QLabel("a")
    tabs.addTab(page, "A")
    tabs.addTab(QLabel("b"), "B")
    DraggableTabBar._dragged_widget = page
    DraggableTabBar._dragged_source = tabs
    try:
        mime = QMimeData()
        mime.setData("application/x-riemann-tab", b"tab")
        event = QDropEvent(
            QPointF(200, 250), Qt.DropAction.MoveAction, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
        )
        tabs.dropEvent(event)
        assert not event.isAccepted()
        assert DraggableTabBar._dragged_widget is page
    finally:
        DraggableTabBar._dragged_widget = None
        DraggableTabBar._dragged_source = None


def test_tab_signals_reach_the_window_that_holds_the_tab_now(qtbot):
    window = make_window(qtbot)
    page = QLabel("page")
    window.tabs_main.addTab(page, "Torn")
    new = window.tear_off_tab(window.tabs_main, page)
    qtbot.addWidget(new)
    new._retitle_tab = MagicMock()
    window._retitle_tab = MagicMock()
    on_owner(page, "_retitle_tab", page)
    new._retitle_tab.assert_called_once_with(page)
    window._retitle_tab.assert_not_called()
