"""A queued worker owns the sole database session from open through close."""

from queue import SimpleQueue

from PySide6.QtCore import QObject, QThread, Signal, Slot

from .dispatch import Dispatcher


class SessionThread(QThread):
    """Keep one Python thread state alive for the entire engine session."""

    def __init__(self, worker, parent):
        super().__init__(parent)
        self.worker = worker
        self.commands = SimpleQueue()

    @Slot(object)
    def enqueue(self, command):
        self.commands.put(command)

    def run(self):
        while (command := self.commands.get()) is not None:
            self.worker.run(command)

    def stop(self):
        self.commands.put(None)


class Worker(QObject):
    completed = Signal(object)

    def __init__(self):
        super().__init__()
        self.dispatcher = Dispatcher()

    @Slot(object)
    def run(self, command):
        self.completed.emit(self.dispatcher.dispatch(command))
