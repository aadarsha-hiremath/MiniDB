"""Compare the same fixed, disposable workload across installed Studio builds."""

import json
import platform
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

from PySide6.QtCore import QEventLoop, QTimer, qVersion
from PySide6.QtWidgets import QApplication

from minidb import Database
from minidb_studio.settings import Settings
from minidb_studio.window import Window


def main():
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    app.setStyle("Fusion")
    with TemporaryDirectory() as folder:
        root = Path(folder)
        path = root / "bench.mdb"
        with Database.create(path) as db, db.transaction():
            db.execute("CREATE TABLE samples(n INT, tag TEXT)")
            for i in range(2000):
                db.insert("samples", {"n": i, "tag": f"Room {i:04}"})
            db.create_index("numbers", "samples", "n")
        w = Window(Settings(root / "settings.json"))
        w.show()
        app.processEvents()

        def execute(name, *args):
            loop = QEventLoop()
            timer = QTimer()
            timer.setSingleShot(True)
            timer.timeout.connect(loop.quit)
            w.worker.completed.connect(loop.quit)
            try:
                timer.start(30000)
                if not w.submit(name, *args):
                    raise RuntimeError(name)
                loop.exec()
                if w.busy or w.notice.text():
                    raise RuntimeError(w.notice.text() or f"{name} timed out")
            finally:
                w.worker.completed.disconnect(loop.quit)
                timer.stop()

        def measure(call):
            start = perf_counter()
            call()
            app.processEvents()
            return (perf_counter() - start) * 1000

        def select():
            for i in range(40):
                w.results.selectRow(i % 12)
                app.processEvents()

        sql = "SELECT n, tag FROM samples WHERE n >= 0 ORDER BY n"
        samples = []
        try:
            execute("open", str(path))
            w.editor.setPlainText(sql)
            for cycle in range(8):
                t = measure(lambda: execute("sql", sql, True))
                assert len(w.results.dataset.rows) == 2000
                assert w.measurement.omitted and len(w.measurement.events) == 256
                a = measure(select)
                m = measure(w.map_btn.click)
                assert w.map_open and w.map_view.reads.columnCount() == 256
                b = measure(select)
                assert w.trace_panel.selected == w.measurement.locations[3]
                c = measure(w.map_view.back.click)
                if cycle:
                    samples.append([t, a, m, b, c])
            print(
                json.dumps(
                    {
                        "os": platform.system(),
                        "python": platform.python_version(),
                        "qt": qVersion(),
                        "platform": app.platformName(),
                        "size": [w.width(), w.height()],
                        "reads": w.measurement.reads,
                        "rows": 2000,
                        "cycles": len(samples),
                        "median_ms": {
                            key: round(median(series), 3)
                            for key, series in zip(
                                [
                                    "query",
                                    "workbench_40",
                                    "open_map",
                                    "map_40",
                                    "return",
                                ],
                                zip(*samples),
                            )
                        },
                    }
                )
            )
        finally:
            w.editor.document().setModified(False)
            w.close()
            loop = QEventLoop()
            w.thread.finished.connect(loop.quit)
            QTimer.singleShot(10000, loop.quit)
            if not w.stopped:
                loop.exec()
            app.processEvents()
            if not w.thread.wait(3000):
                raise RuntimeError("Worker did not stop")


if __name__ == "__main__":
    main()
