from abc import ABC, abstractmethod

from .browser import Browser


class IBrowser(ABC):
    """Abstract lifecycle manager for a browser process (LSP).
    Implementations manage the process lifecycle (start/stop) and expose the active Browser driver.
    """
    driver: Browser | None = None

    @abstractmethod
    def start(self) -> Browser:
        """Starts the browser process and returns the active Browser wrapper."""

    @abstractmethod
    def stop(self) -> None:
        """Stops and terminates the browser process."""

