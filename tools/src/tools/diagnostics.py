"""Persistent diagnostics for intermittent Python and native Tk failures."""
import faulthandler
import logging
import os
import platform
import sys
from contextlib import contextmanager
from logging.handlers import RotatingFileHandler
from pathlib import Path


@contextmanager
def session_diagnostics(directory=None):
    directory = Path(directory) if directory else Path(__file__).resolve().parents[2] / ".gui_state" / "logs"
    directory.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("benchmark.gui")
    logger.setLevel(logging.INFO)
    handler = RotatingFileHandler(directory / "runtime.log", maxBytes=2_000_000, backupCount=2, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s pid=%(process)d %(message)s"))
    logger.addHandler(handler)
    native = (directory / f"native-{os.getpid()}.log").open("a", encoding="utf-8")
    enable_native = not faulthandler.is_enabled()
    try:
        if enable_native:
            faulthandler.enable(file=native, all_threads=True)
        logger.info("Session started: Python=%s OS=%s", sys.version.split()[0], platform.platform())
        yield logger
    finally:
        if enable_native:
            faulthandler.disable()
        native.close()
        logger.removeHandler(handler)
        handler.close()
