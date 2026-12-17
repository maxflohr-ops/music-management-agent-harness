"""Music Industry Management Harness: an agent team for artist managers that proves its work."""
from .act import Act
from .brain import Brain
from .dream import dream
from .hands import Hands
from .log import EventLog
from .loop import Agent

__version__ = "0.3.2rc1"
__all__ = ["Act", "Agent", "Brain", "Hands", "EventLog", "dream"]
