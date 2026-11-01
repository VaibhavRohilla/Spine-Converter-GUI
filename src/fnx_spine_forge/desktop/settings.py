"""Validated, versioned primitive settings for the desktop shell."""

from __future__ import annotations

from PySide6.QtCore import QByteArray, QSettings, QSize


class ApplicationSettings:
    """Own the persisted desktop preferences and validate every read."""

    _SCHEMA_VERSION = 1

    def __init__(self, settings: QSettings | None = None) -> None:
        self._settings = settings or QSettings("FNX", "SpineForge")
        stored_version = self._settings.value("schemaVersion", 0, int)
        if stored_version != self._SCHEMA_VERSION:
            self._settings.clear()
            self._settings.setValue("schemaVersion", self._SCHEMA_VERSION)

    def window_size(self, default: QSize) -> QSize:
        width = self._settings.value("window/width", default.width(), int)
        height = self._settings.value("window/height", default.height(), int)
        if (
            isinstance(width, int)
            and isinstance(height, int)
            and width >= 960
            and height >= 620
        ):
            return QSize(width, height)
        return default

    def set_window_size(self, size: QSize) -> None:
        if size.width() < 960 or size.height() < 620:
            return
        self._settings.setValue("window/width", size.width())
        self._settings.setValue("window/height", size.height())

    def splitter_state(self) -> QByteArray:
        value = self._settings.value("window/splitter", QByteArray(), QByteArray)
        return value if isinstance(value, QByteArray) else QByteArray()

    def set_splitter_state(self, state: QByteArray) -> None:
        self._settings.setValue("window/splitter", state)
