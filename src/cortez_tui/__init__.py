"""Terminal interface shipped with the native Cortez launcher."""

from typing import ClassVar

from textual.app import App, ComposeResult
from textual.binding import BindingType
from textual.widgets import Footer, Header


class TerminalApp(App[None]):
    """An empty workspace with a way back to the shell."""

    TITLE = "Cortez"
    ENABLE_COMMAND_PALETTE = False
    BINDINGS: ClassVar[list[BindingType]] = [("q", "quit", "Quit")]

    def compose(self) -> ComposeResult:
        yield Header(icon="◐")
        yield Footer()
