"""
Helpers shared by the window modules: window_class() returns RiemannWindow
without a circular import (the mixins create new windows and reach the window
registry through it). on_owner(widget, name) calls a window method on the
window that holds a tab now, so a tab's signals follow it when it is dragged
to another window. The last-used folder for file dialogs lives in
core.settings, bundled files in core.assets.
"""


def window_class():
    """RiemannWindow, imported when first needed."""
    from ..app import RiemannWindow

    return RiemannWindow



def on_owner(widget, name: str, *args) -> None:
    """Calls the method name of the window that holds widget, if it is a Riemann window."""
    import shiboken6

    if widget is None or not shiboken6.isValid(widget):
        return
    method = getattr(widget.window(), name, None)
    if callable(method) and hasattr(widget.window(), "tabs_main"):
        method(*args)
