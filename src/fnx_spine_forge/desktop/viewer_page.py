"""Native Qt host for the existing B4 official Spine WebGL viewer."""

from __future__ import annotations

import base64
import hashlib
import json
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from secrets import token_urlsafe

from PySide6.QtCore import QEvent, QObject, QRunnable, Qt, QThreadPool, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QColor, QDragEnterEvent, QDropEvent, QResizeEvent
from PySide6.QtWebEngineCore import (
    QWebEnginePage,
    QWebEngineProfile,
    QWebEngineUrlRequestInfo,
    QWebEngineUrlRequestInterceptor,
)
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSlider,
    QSplitter,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import delete as delete_qobject

from ..bundle import BundleService
from ..bundle_models import BundleInspection, DependencyMappings
from ..json_types import (
    JSONDocument,
    JSONValue,
    decode_json_array,
    decode_json_object,
    encode_json,
    require_json_object,
)
from ..models import FileType
from ..source import AssetSource, SourceSelection
from ..viewer.binary_policy import approved_binary_identity
from ..viewer.protocol import Command, ViewerRequest
from ..viewer.server import ViewerServer
from ..viewer.service import BinarySelection, ViewerAssetSet, ViewerService
from .resources import ApplicationResources


@dataclass(frozen=True, slots=True)
class AssetSelection:
    source: SourceSelection
    bundle_id: str
    binary: BinarySelection | None = None
    mappings: DependencyMappings = field(default_factory=DependencyMappings)


def _string_candidates(value: JSONValue) -> tuple[str, ...]:
    if isinstance(value, (list, tuple)):
        candidates: list[str] = []
        for item in value:
            if not isinstance(item, str):
                return ()
            candidates.append(item)
        return tuple(candidates)
    return ()


class _WorkSignals(QObject):
    completed = Signal(object)


@dataclass(frozen=True, slots=True)
class _PreparedAssets:
    generation: int
    assets: tuple[ViewerAssetSet, ...] | None
    error: str | None


class _PrepareWork(QRunnable):
    def __init__(self, selection: AssetSelection, generation: int, signals: _WorkSignals) -> None:
        super().__init__()
        self.selection = selection
        self.generation = generation
        self.signals = signals

    @Slot()
    def run(self) -> None:
        try:
            asset = ViewerService().prepare(
                self.selection.source,
                self.selection.bundle_id,
                self.selection.mappings,
                binary=self.selection.binary,
            )
            self.signals.completed.emit(_PreparedAssets(self.generation, (asset,), None))
        except Exception as error:
            self.signals.completed.emit(_PreparedAssets(self.generation, None, str(error)))


class _PrepareComparisonWork(QRunnable):
    def __init__(
        self,
        selections: tuple[AssetSelection, AssetSelection],
        generation: int,
        signals: _WorkSignals,
    ) -> None:
        super().__init__()
        self.selections = selections
        self.generation = generation
        self.signals = signals

    @Slot()
    def run(self) -> None:
        try:
            service = ViewerService()
            assets = tuple(
                service.prepare(
                    selection.source,
                    selection.bundle_id,
                    selection.mappings,
                    binary=selection.binary,
                )
                for selection in self.selections
            )
            self.signals.completed.emit(_PreparedAssets(self.generation, assets, None))
        except Exception as error:
            self.signals.completed.emit(_PreparedAssets(self.generation, None, str(error)))


class _LocalOnly(QWebEngineUrlRequestInterceptor):
    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._origin: str | None = None

    def allow_origin(self, origin: str) -> None:
        self._origin = origin

    def interceptRequest(self, info: QWebEngineUrlRequestInfo) -> None:
        url = info.requestUrl()
        if url.scheme() == "blob":
            return
        if (
            url.scheme() != "http"
            or url.host() != "127.0.0.1"
            or self._origin is None
            or url.port() != QUrl(self._origin).port()
        ):
            info.block(True)


class _LockedPage(QWebEnginePage):
    def __init__(self, profile: QWebEngineProfile, parent: QWidget) -> None:
        super().__init__(profile, parent)
        self.origin: str | None = None

    def acceptNavigationRequest(
        self, url: QUrl | str, nav_type: QWebEnginePage.NavigationType, main: bool
    ) -> bool:
        del nav_type, main
        if self.origin is None:
            return False
        target = QUrl(url) if isinstance(url, str) else url
        return (
            target.scheme() == "http"
            and target.host() == "127.0.0.1"
            and target.port() == QUrl(self.origin).port()
        )


class SpineViewerPage(QWidget):
    """Owns the WebEngine profile, viewer server and active B4 session."""

    shutdownFinished = Signal()
    assetOpened = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._pool = QThreadPool(self)
        self._signals = _WorkSignals(self)
        self._signals.completed.connect(self._prepared)
        self._pending_asset: ViewerAssetSet | None = None
        self._pending_assets: tuple[ViewerAssetSet, ...] | None = None
        self._load_generation = 0
        self._comparison_mode = False
        self._server: ViewerServer | None = None
        self._session_id: str | None = None
        self._request_counter = 0
        self._ready = False
        self._native_styles_applied = False
        self._comparison_styles_applied = False
        self._camera: JSONDocument | None = None
        self._animation_pending: str | None = None
        self._inspector_snapshot: str | None = None
        self._waiting: Callable[[JSONDocument | None, str | None], None] | None = None
        self._waiting_request_id: str | None = None
        self._command_timeout: QTimer | None = None
        self._command_queue: list[
            tuple[Command, JSONDocument, Callable[[JSONDocument | None, str | None], None]]
        ] = []
        self._disposing_server: ViewerServer | None = None
        self._dispose_request_id: str | None = None
        self._dispose_session_id: str | None = None
        self._dispose_poll_count = 0
        self._shutting_down = False
        self._shutdown_released = False
        self._shutdown_complete = False
        self._webengine_started = False
        self.setAcceptDrops(True)
        self._profile = QWebEngineProfile(self)
        self._interceptor = _LocalOnly(self._profile)
        self._profile.setUrlRequestInterceptor(self._interceptor)
        self.view = QWebEngineView(self)
        self.view.setAcceptDrops(True)
        self.view.installEventFilter(self)
        self.page = _LockedPage(self._profile, self.view)
        self.page.setBackgroundColor(QColor("#171a1f"))
        self.view.setPage(self.page)
        self.page.loadFinished.connect(self._load_finished)
        self.page.renderProcessTerminated.connect(self._renderer_terminated)

        self.open_button = QPushButton("Open Asset…")
        self.open_folder_button = QPushButton("Open folder…")
        self.compare_button = QPushButton("Compare two assets…")
        self.source = QLineEdit()
        self.source.setReadOnly(True)
        self.source.setPlaceholderText("Drop a Spine export here or choose Open Asset")
        self.skeleton_name = QLineEdit()
        self.skeleton_name.setPlaceholderText("Detected skeleton")
        self.load_button = QPushButton("Load")
        self.load_button.setObjectName("primary")
        self.runtime = QLabel("No active session")
        self.status = QLabel("Choose a Spine JSON export or an asset folder.")
        self.status.setWordWrap(True)
        self.animations = QComboBox()
        self.skins = QComboBox()
        self.play = QPushButton("Play")
        self.resume = QPushButton("Resume")
        self.pause = QPushButton("Pause")
        self.stop = QPushButton("Stop")
        self.fit = QPushButton("Fit")
        self.zoom_in = QPushButton("Zoom +")
        self.zoom_out = QPushButton("Zoom −")
        self.pan_left = QPushButton("←")
        self.pan_right = QPushButton("→")
        self.pan_up = QPushButton("↑")
        self.pan_down = QPushButton("↓")
        self.step = QPushButton("Step 1/60")
        self.capture = QPushButton("Capture PNG…")
        self.pose = QPushButton("Inspect pose")
        self.loop = QPushButton("Loop: On")
        self.speed = QComboBox()
        self.speed.addItems(["0.25×", "0.5×", "0.75×", "1×", "1.25×", "1.5×", "2×"])
        self.speed.setCurrentText("1×")
        self.mix = QDoubleSpinBox()
        self.mix.setRange(0, 10)
        self.mix.setSingleStep(0.1)
        self.mix.setValue(0.15)
        self.mix.setSuffix(" s mix")
        self.timeline = QSlider()
        self.timeline.setOrientation(Qt.Orientation.Horizontal)
        self.time_label = QLabel("0.000 / 0.000 s")
        self.debug = QComboBox()
        self.debug.addItems(["Debug off", "Bones", "Geometry", "Clipping", "Paths", "Bounds"])
        self.background = QComboBox()
        self.background.addItems(["Transparent", "Slate", "White", "Black"])
        self.inspector = QTextEdit()
        self.inspector.setReadOnly(True)
        self.inspector.setPlaceholderText(
            "Runtime, animation, skin, bone, slot and attachment data appears here."
        )
        self.diagnostics = QTextEdit()
        self.diagnostics.setReadOnly(True)
        self.diagnostics.setMaximumHeight(75)
        self.diagnostics.setPlaceholderText("Viewer diagnostics")
        self.diagnostics.hide()

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        top = QHBoxLayout()
        title = QLabel("Spine Viewer")
        title.setObjectName("title")
        top.addWidget(title)
        top.addWidget(self.runtime, 1)
        top.addWidget(self.open_button)
        top.addWidget(self.open_folder_button)
        top.addWidget(self.compare_button)
        root.addLayout(top)
        source_row = QHBoxLayout()
        source_row.addWidget(self.source, 2)
        source_row.addWidget(self.skeleton_name, 1)
        source_row.addWidget(self.load_button)
        root.addLayout(source_row)
        self.skeleton_name.setReadOnly(True)
        self.skeleton_name.hide()
        self.load_button.hide()
        self._splitter = QSplitter()
        self._splitter.setChildrenCollapsible(False)
        self._splitter.addWidget(self.view)
        self._splitter.addWidget(self.inspector)
        self._splitter.setStretchFactor(0, 5)
        self._splitter.setStretchFactor(1, 1)
        self._splitter.setSizes([900, 270])
        root.addWidget(self._splitter, 1)
        transport = QWidget()
        transport_layout = QVBoxLayout(transport)
        transport_layout.setContentsMargins(0, 0, 0, 0)
        transport_row = QHBoxLayout()
        for control in (self.play, self.pause, self.resume, self.stop, self.step, self.loop):
            transport_row.addWidget(control)
        transport_row.addStretch(1)
        transport_layout.addLayout(transport_row)
        selection_row = QHBoxLayout()
        selection_row.addWidget(QLabel("Animation"))
        selection_row.addWidget(self.animations, 2)
        selection_row.addWidget(QLabel("Skin"))
        selection_row.addWidget(self.skins, 1)
        selection_row.addWidget(QLabel("Speed"))
        selection_row.addWidget(self.speed)
        selection_row.addWidget(self.mix)
        transport_layout.addLayout(selection_row)
        self.playback_controls = transport
        root.addWidget(transport)
        timeline = QHBoxLayout()
        timeline.addWidget(self.time_label)
        timeline.addWidget(self.timeline, 1)
        camera_row = QHBoxLayout()
        for control in (
            self.pan_left,
            self.pan_right,
            self.pan_up,
            self.pan_down,
            self.zoom_out,
            self.zoom_in,
            self.fit,
        ):
            camera_row.addWidget(control)
        camera_row.addStretch(1)
        display_row = QHBoxLayout()
        display_row.addWidget(QLabel("Debug"))
        display_row.addWidget(self.debug)
        display_row.addWidget(QLabel("Background"))
        display_row.addWidget(self.background)
        display_row.addStretch(1)
        display_row.addWidget(self.capture)
        display_row.addWidget(self.pose)
        viewport = QWidget()
        viewport_layout = QVBoxLayout(viewport)
        viewport_layout.setContentsMargins(0, 0, 0, 0)
        viewport_layout.addLayout(timeline)
        viewport_layout.addLayout(camera_row)
        viewport_layout.addLayout(display_row)
        self.viewport_controls = viewport
        root.addWidget(viewport)
        root.addWidget(self.status)
        root.addWidget(self.diagnostics)

        self.open_button.clicked.connect(self._choose_source)
        self.open_folder_button.clicked.connect(self.choose_folder)
        self.compare_button.clicked.connect(self._choose_comparison)
        self.load_button.clicked.connect(self._load_from_fields)
        self.play.clicked.connect(lambda: self._command(Command.PLAY, {}, self._command_done))
        self.resume.clicked.connect(lambda: self._command(Command.RESUME, {}, self._command_done))
        self.pause.clicked.connect(lambda: self._command(Command.PAUSE, {}, self._command_done))
        self.stop.clicked.connect(lambda: self._command(Command.STOP, {}, self._command_done))
        self.fit.clicked.connect(
            lambda: self._command(Command.RESET_CAMERA, {}, self._command_done)
        )
        self.zoom_in.clicked.connect(lambda: self._adjust_camera(0, 0, 0.8))
        self.zoom_out.clicked.connect(lambda: self._adjust_camera(0, 0, 1.25))
        self.pan_left.clicked.connect(lambda: self._adjust_camera(-1, 0, 1))
        self.pan_right.clicked.connect(lambda: self._adjust_camera(1, 0, 1))
        self.pan_up.clicked.connect(lambda: self._adjust_camera(0, 1, 1))
        self.pan_down.clicked.connect(lambda: self._adjust_camera(0, -1, 1))
        self.step.clicked.connect(
            lambda: self._command(Command.STEP, {"seconds": 1 / 60}, self._command_done)
        )
        self.capture.clicked.connect(self._capture_frame)
        self.pose.clicked.connect(lambda: self._command(Command.CAPTURE_POSE, {}, self._show_pose))
        self.animations.currentTextChanged.connect(self._animation_changed)
        self.skins.currentTextChanged.connect(self._skin_changed)
        self.speed.currentTextChanged.connect(self._speed_changed)
        self.loop.clicked.connect(self._toggle_loop)
        self.debug.currentTextChanged.connect(self._debug_changed)
        self.background.currentTextChanged.connect(self._background_changed)
        self.timeline.sliderReleased.connect(self._seek)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._poll_state)
        self._timer.start(200)
        self._set_controls(False)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().urls():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        urls = event.mimeData().urls()
        if len(urls) == 1:
            local_path = urls[0].toLocalFile()
            if local_path:
                self.open_asset(Path(local_path))
                event.acceptProposedAction()
        elif urls:
            self._show_error(
                "MULTIPLE_ASSETS_DROPPED", "Drop one export folder, file, or ZIP at a time."
            )
            event.acceptProposedAction()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched is self.view and event.type() == QEvent.Type.DragEnter:
            if isinstance(event, QDragEnterEvent) and event.mimeData().urls():
                event.acceptProposedAction()
                return True
        if watched is self.view and event.type() == QEvent.Type.Drop:
            if isinstance(event, QDropEvent):
                self.dropEvent(event)
                return True
        return super().eventFilter(watched, event)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self.inspector.setVisible(event.size().width() >= 980)

    def _choose_source(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Open Spine asset",
            "",
            "Spine assets (*.json *.skel *.atlas *.zip);;All files (*)",
        )
        if path:
            self.open_asset(Path(path))

    def choose_folder(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Open Spine export folder")
        if path:
            self.open_asset(Path(path))

    def open_asset(self, selected: Path) -> None:
        """Discover the skeleton with B1 and require a choice when several are present."""
        source: SourceSelection = (
            selected
            if selected.is_file() and selected.suffix.lower() == ".zip"
            else selected.parent if selected.is_file() else selected
        )
        if selected.is_file() and selected.suffix.lower() == ".skel":
            try:
                approved_binary_identity(selected.read_bytes())
            except ValueError as error:
                self._show_error("UNTRUSTED_BINARY_DISABLED", str(error))
                return
        try:
            inspection = BundleService().inspect_source(source)
        except (OSError, ValueError) as error:
            self._show_error("ASSET_DISCOVERY_FAILED", str(error))
            return
        candidates: list[AssetSelection] = [
            AssetSelection(source, asset.path)
            for asset in inspection.manifest.assets
            if asset.kind is FileType.SKELETON_JSON
        ]
        if selected.is_file() and selected.suffix.lower() == ".json":
            candidates = [item for item in candidates if item.bundle_id == selected.name]
        if selected.is_file() and selected.suffix.lower() == ".skel":
            candidates = []
        bundle_by_id = {bundle.bundle_id: bundle for bundle in inspection.manifest.bundles}
        include_binary = not selected.is_file() or selected.suffix.lower() in {
            ".skel",
            ".atlas",
            ".zip",
        }
        with AssetSource(source) as reader:
            binary_assets = tuple(
                asset
                for asset in inspection.manifest.assets
                if asset.kind is FileType.SKELETON_BINARY
                and include_binary
                and (selected.suffix.lower() != ".skel" or asset.path == selected.name)
            )
            for asset in binary_assets:
                try:
                    identity = approved_binary_identity(reader.read(asset.path))
                except ValueError:
                    continue
                bundle = bundle_by_id.get(asset.path)
                atlas_candidates = list(bundle.atlases) if bundle is not None else []
                if not atlas_candidates:
                    associated = {
                        atlas
                        for related in inspection.manifest.bundles
                        if identity.version in related.versions
                        for atlas in related.atlases
                    }
                    atlas_candidates = sorted(associated) or [
                        item.path
                        for item in inspection.manifest.assets
                        if item.kind is FileType.ATLAS
                    ]
                if not atlas_candidates:
                    continue
                if len(atlas_candidates) == 1:
                    atlas = atlas_candidates[0]
                else:
                    atlas, accepted = QInputDialog.getItem(
                        self,
                        "Select atlas",
                        "Choose an atlas associated with this approved binary:",
                        atlas_candidates,
                        0,
                        False,
                    )
                    if not accepted:
                        continue
                candidates.append(
                    AssetSelection(
                        source,
                        asset.path,
                        BinarySelection(identity.version, atlas),
                    )
                )
        if not candidates:
            binary_found = any(
                asset.kind is FileType.SKELETON_BINARY
                for asset in inspection.manifest.assets
            )
            detail = (
                "A binary skeleton was found, but no matching B4 approval and atlas were available."
                if binary_found
                else "No supported Spine skeleton was found in this export."
            )
            self._show_error(
                "UNTRUSTED_BINARY_DISABLED" if binary_found else "UNSUPPORTED_SKELETON_FORMAT",
                detail,
            )
            return
        if len(candidates) == 1:
            candidate = candidates[0]
        else:
            labels = [
                f"{item.bundle_id} · Spine {item.binary.export_version} · approved binary"
                if item.binary is not None
                else f"{item.bundle_id} · JSON"
                for item in candidates
            ]
            selected_label, accepted = QInputDialog.getItem(
                self,
                "Select skeleton",
                "This export contains several skeletons:",
                labels,
                0,
                False,
            )
            if not accepted:
                return
            candidate = candidates[labels.index(selected_label)]
        bundle_id = candidate.bundle_id
        mappings = self._choose_dependencies(
            inspection, bundle_id, candidate.binary.atlas if candidate.binary is not None else None
        )
        if mappings is None:
            return
        if selected.is_file() and selected.suffix.lower() == ".zip":
            source = selected
        elif selected.is_file():
            source = selected.parent
        else:
            source = selected
        display_path = (
            selected
            if selected.is_file() and selected.suffix.lower() == ".zip"
            else source / bundle_id
        )
        self.source.setText(str(display_path))
        self.skeleton_name.setText(bundle_id)
        self.assetOpened.emit(str(display_path))
        self.load_selection(source, bundle_id, candidate.binary, mappings)

    def _choose_dependencies(
        self, inspection: BundleInspection, bundle_id: str, binary_atlas: str | None
    ) -> DependencyMappings | None:
        atlas_choices: dict[str, str] = {}
        if binary_atlas is None:
            for diagnostic in inspection.manifest.diagnostics:
                if diagnostic.code != "AMBIGUOUS_ATLAS" or diagnostic.path != bundle_id:
                    continue
                candidates = _string_candidates(diagnostic.context.get("atlases"))
                if not candidates:
                    continue
                selected, accepted = QInputDialog.getItem(
                    self,
                    "Select atlas",
                    f"Choose an atlas for {bundle_id} from B1 inspection:",
                    list(candidates),
                    0,
                    False,
                )
                if not accepted:
                    return None
                atlas_choices[bundle_id] = selected
        selected_atlases = set(atlas_choices.values())
        if binary_atlas is not None:
            selected_atlases.add(binary_atlas)
        else:
            selected_atlases.update(
                atlas
                for bundle in inspection.manifest.bundles
                if bundle.bundle_id == bundle_id
                for atlas in bundle.atlases
            )
        texture_choices: dict[tuple[str, str], str] = {}
        for diagnostic in inspection.manifest.diagnostics:
            if diagnostic.code != "AMBIGUOUS_TEXTURE" or diagnostic.path not in selected_atlases:
                continue
            page = diagnostic.context.get("referenced_page")
            candidates = _string_candidates(diagnostic.context.get("candidates"))
            if not isinstance(page, str) or not candidates:
                continue
            selected, accepted = QInputDialog.getItem(
                self,
                "Select texture page",
                f"Choose a texture for atlas page {page} from B1 inspection:",
                list(candidates),
                0,
                False,
            )
            if not accepted:
                return None
            texture_choices[(diagnostic.path, page)] = selected
        return DependencyMappings(atlases=atlas_choices, textures=texture_choices)

    def _choose_comparison(self) -> None:
        selected: list[AssetSelection] = []
        for label in ("Original", "Converted"):
            path, _ = QFileDialog.getOpenFileName(
                self,
                f"Select {label} Spine skeleton",
                "",
                "Spine assets (*.json *.skel)",
            )
            if not path:
                return
            source = Path(path)
            selected.append(AssetSelection(source.parent, source.name))
        if (
            selected[0].source == selected[1].source
            and selected[0].bundle_id == selected[1].bundle_id
        ):
            self._show_error(
                "VISUAL_COMPARISON_UNAVAILABLE", "Choose two distinct skeleton assets."
            )
            return
        self.load_comparison((selected[0], selected[1]))

    def load_comparison(self, selections: tuple[AssetSelection, AssetSelection]) -> None:
        self._load_generation += 1
        generation = self._load_generation
        self._pending_asset = None
        self._pending_assets = None
        self.load_button.setEnabled(False)
        self.status.setText("Preparing two independently admitted runtime sessions…")
        self._clear_diagnostics()
        self._set_controls(False)
        self._dispose_host()
        self._pool.start(_PrepareComparisonWork(selections, generation, self._signals))

    def _load_from_fields(self) -> None:
        raw_source, bundle_id = self.source.text().strip(), self.skeleton_name.text().strip()
        if not raw_source or not bundle_id:
            QMessageBox.information(
                self,
                "Select a skeleton",
                "Choose a skeleton file or enter its inspected filename and asset folder.",
            )
            return
        source_path = Path(raw_source)
        if source_path.is_file():
            bundle_id = source_path.name
            source_path = source_path.parent
        if not source_path.exists():
            self._show_error("INVALID_SOURCE", "The selected asset folder does not exist.")
            return
        # Binary admission is SHA-256 allowlist based. This UI intentionally does not
        # infer a binary version or trust a converted .skel based on its extension.
        self.load_selection(source_path, bundle_id)

    def load_selection(
        self,
        source: SourceSelection,
        bundle_id: str,
        binary: BinarySelection | None = None,
        mappings: DependencyMappings | None = None,
    ) -> None:
        self._load_generation += 1
        generation = self._load_generation
        selection = AssetSelection(source, bundle_id, binary, mappings or DependencyMappings())
        if isinstance(source, Path):
            display_path = source / bundle_id if source.is_dir() else source
            self.source.setText(str(display_path))
        else:
            self.source.setText(bundle_id)
        self.skeleton_name.setText(bundle_id)
        self._pending_asset = None
        self._pending_assets = None
        self.load_button.setEnabled(False)
        self.status.setText("Inspecting dependencies and preparing an immutable viewer snapshot…")
        self._clear_diagnostics()
        self._set_controls(False)
        self._dispose_host()
        self._pool.start(_PrepareWork(selection, generation, self._signals))

    @Slot(object)
    def _prepared(self, value: object) -> None:
        if not isinstance(value, _PreparedAssets) or value.generation != self._load_generation:
            return
        self.load_button.setEnabled(True)
        if value.error is not None:
            self._show_error("VIEWER_ADMISSION_FAILED", value.error)
            return
        assets = value.assets
        if (
            assets is None
            or not assets
            or not all(isinstance(asset, ViewerAssetSet) for asset in assets)
        ):
            self._show_error("VIEWER_ADMISSION_FAILED", "Viewer preparation returned no asset set.")
            return
        if len(assets) == 2:
            self._pending_assets = (assets[0], assets[1])
        elif len(assets) == 1:
            self._pending_asset = assets[0]
        else:
            self._show_error(
                "VIEWER_ADMISSION_FAILED", "Viewer preparation returned an invalid asset count."
            )
            return
        if self._server is not None or self._disposing_server is not None:
            return
        self._launch_pending_asset()
        self._launch_pending_comparison()

    def _launch_asset(self, asset_value: ViewerAssetSet) -> None:
        self._comparison_mode = False
        self._native_styles_applied = False
        self._set_comparison_layout(False)
        self._webengine_started = True
        web_root = ApplicationResources.viewer_web()
        server = ViewerServer((asset_value,), web_root)
        url = server.start()
        self._server = server
        self._ready = False
        self._session_id = None
        self.page.origin = url
        self._interceptor.allow_origin(url)
        self.status.setText("Loading official runtime and resolving atlas pages…")
        self.view.load(QUrl(url + "frame.html?index=0"))

    def _launch_comparison(self, assets: tuple[ViewerAssetSet, ViewerAssetSet]) -> None:
        self._ready = False
        self._session_id = None
        self._comparison_mode = True
        self._native_styles_applied = False
        self._comparison_styles_applied = False
        self._set_comparison_layout(True)
        self._webengine_started = True
        self._set_controls(False)
        web_root = ApplicationResources.viewer_web()
        server = ViewerServer(assets, web_root)
        url = server.start()
        self._server = server
        self.page.origin = url
        self._interceptor.allow_origin(url)
        self.status.setText("Two independent official Spine sessions · comparison not yet captured")
        self.view.load(QUrl(url + "index.html?left=0&right=1"))

    @Slot(bool)
    def _load_finished(self, succeeded: bool) -> None:
        if not succeeded:
            self._show_error(
                "WEBENGINE_LOAD_FAILED", "The local B4 viewer document failed to load."
            )
            return
        if self._comparison_mode and not self._native_styles_applied:
            self._native_styles_applied = True
            self.page.runJavaScript("document.body.classList.add('qt-host', 'qt-compare')")
            QTimer.singleShot(100, self._apply_comparison_styles)
        # A document load is only transport readiness. The runtime must report READY.
        self._poll_state()

    def _poll_state(self) -> None:
        if self._server is None:
            return
        if self._comparison_mode:
            if not self._comparison_styles_applied:
                self._apply_comparison_styles()
            return
        self.page.runJavaScript(
            "(() => { const v=window.fnxViewer; if (!v) return ''; "
            "return JSON.stringify({state:v.state,sessionId:v.sessionId,info:v.info()}); })()",
            self._state_reply,
        )
        self.page.runJavaScript(
            "window.fnxBridge ? window.fnxBridge.takeEvents() : '[]'", self._event_reply
        )

    def _state_reply(self, value: object) -> None:
        if not isinstance(value, str) or not value:
            return
        try:
            state = decode_json_object(value, "B4 viewer state")
            state_name, session_id = state.get("state"), state.get("sessionId")
            info = state.get("info")
            if (
                not isinstance(state_name, str)
                or not isinstance(session_id, str)
                or not isinstance(info, dict)
            ):
                raise ValueError("Invalid B4 state response")
        except ValueError as error:
            self._show_error("INVALID_VIEWER_RESPONSE", str(error))
            return
        self._session_id = session_id
        self._ready = state_name in {"READY", "PLAYING", "PAUSED", "STOPPED"}
        if self._ready:
            if not self._native_styles_applied:
                self._native_styles_applied = True
                self.page.runJavaScript("document.body.classList.add('qt-host')")
            self._set_controls(True)
            self.status.setText("Spine runtime READY · official WebGL playback active")
            self._render_info(info)
        elif state_name == "FAILED":
            self._set_controls(False)
            self.status.setText(
                "Runtime load failed. See diagnostics; reload the asset to recover."
            )
        elif state_name in {"LOADING_RUNTIME", "LOADING_ASSETS", "INITIALIZING"}:
            self.status.setText(f"Official runtime: {state_name.replace('_', ' ').lower()}…")

    def _set_comparison_layout(self, comparison: bool) -> None:
        self.playback_controls.setVisible(not comparison)
        self.viewport_controls.setVisible(not comparison)
        self.inspector.setVisible(not comparison)

    def _apply_comparison_styles(self) -> None:
        if not self._comparison_mode or self._comparison_styles_applied or self._server is None:
            return
        generation = self._load_generation

        def completed(value: object) -> None:
            self._comparison_styles_result(generation, value)

        self.page.runJavaScript(
            "(() => { const frames=Array.from(document.querySelectorAll('#sessions iframe')); "
            "const ready=frames.length===2 && frames.every(frame=>frame.contentDocument?.body); "
            "if(ready) for(const frame of frames) "
            "frame.contentDocument.body.classList.add('qt-host'); "
            "return ready; })()",
            completed,
        )

    def _comparison_styles_result(self, generation: int, value: object) -> None:
        if generation != self._load_generation or not self._comparison_mode:
            return
        if value is True:
            self._comparison_styles_applied = True
        else:
            QTimer.singleShot(100, self._apply_comparison_styles)

    def _event_reply(self, value: object) -> None:
        if not isinstance(value, str) or len(value) > 128_000:
            return
        try:
            events = self._decode_array(value, "B4 viewer events")
        except ValueError:
            return
        for event in events:
            row = require_json_object(event, "B4 viewer event")
            name = row.get("event")
            detail = row.get("detail")
            if isinstance(name, str) and name in {
                "RUNTIME_ERROR",
                "RUNTIME_WARNING",
                "ANIMATION_COMPLETE",
            }:
                self.diagnostics.append(f"{name}: {json.dumps(detail, ensure_ascii=False)[:4000]}")

    def _command(
        self,
        command: Command,
        payload: JSONDocument,
        callback: Callable[[JSONDocument | None, str | None], None],
    ) -> None:
        if self._waiting is not None:
            self._command_queue.append((command, payload, callback))
            return
        self._dispatch_command(command, payload, callback)

    def _dispatch_command(
        self,
        command: Command,
        payload: JSONDocument,
        callback: Callable[[JSONDocument | None, str | None], None],
    ) -> None:
        session = self._session_id
        if not self._ready or session is None:
            callback(None, "No READY Spine session")
            return
        self._request_counter += 1
        request_id = f"desktop-{self._request_counter}-{token_urlsafe(5)}"
        request_data: JSONDocument = {
            "protocolVersion": 1,
            "sessionId": session,
            "requestId": request_id,
            "command": command.value,
            "payload": payload,
        }
        request = ViewerRequest.decode(encode_json(request_data).decode("utf-8"))
        encoded = json.dumps(json.dumps(request.to_dict(), separators=(",", ":")))
        self._waiting = callback
        self._waiting_request_id = request_id
        generation = self._load_generation
        self._waiting_submission: tuple[str, int] | None = (request_id, generation)
        timeout = QTimer(self)
        timeout.setSingleShot(True)
        timeout.timeout.connect(lambda: self._command_timed_out(request_id, generation))
        timeout.start(10_000)
        self._command_timeout = timeout
        self.page.runJavaScript(f"window.fnxBridge.submit({encoded})", self._submitted)

    def _command_timed_out(self, request_id: str, generation: int) -> None:
        if (
            request_id != self._waiting_request_id
            or generation != self._load_generation
            or self._waiting is None
        ):
            return
        self._finish_wait(None, "B4 viewer command timed out")

    def _submitted(self, accepted: object) -> None:
        pending = self._waiting_submission
        if pending is None:
            return
        request_id, generation = pending
        if accepted is not True:
            self._finish_wait(None, "B4 typed bridge rejected the request")
            return
        QTimer.singleShot(25, lambda: self._take_replies(request_id, generation))

    def _take_replies(self, request_id: str, generation: int) -> None:
        if self._waiting is None or generation != self._load_generation:
            return
        self.page.runJavaScript(
            "window.fnxBridge ? window.fnxBridge.takeReplies() : '[]'",
            self._replies,
        )

    def _replies(self, value: object) -> None:
        pending = self._waiting_submission
        if pending is None:
            return
        request_id, generation = pending
        if self._waiting is None or generation != self._load_generation:
            return
        if not isinstance(value, str) or len(value) > 20 * 1024 * 1024:
            self._finish_wait(None, "Invalid or oversized B4 reply")
            return
        try:
            replies = self._decode_array(value, "B4 viewer replies")
            if not replies:
                QTimer.singleShot(25, lambda: self._take_replies(request_id, generation))
                return
            reply = require_json_object(replies[0], "B4 viewer reply")
            if reply.get("sessionId") != self._session_id:
                raise ValueError("Stale or malformed B4 reply")
            if reply.get("requestId") != request_id:
                QTimer.singleShot(25, lambda: self._take_replies(request_id, generation))
                return
            if reply.get("success") is not True:
                self._finish_wait(None, json.dumps(reply.get("diagnostics", "B4 command failed")))
                return
            result = reply.get("result")
            self._finish_wait(result if isinstance(result, dict) else None, None)
        except ValueError as error:
            self._finish_wait(None, str(error))

    @staticmethod
    def _decode_array(value: str, context: str) -> list[JSONValue]:
        return decode_json_array(value, context)

    def _finish_wait(self, result: JSONDocument | None, error: str | None) -> None:
        callback, self._waiting = self._waiting, None
        self._waiting_request_id = None
        self._waiting_submission = None
        if self._command_timeout is not None:
            self._command_timeout.stop()
            self._command_timeout.deleteLater()
            self._command_timeout = None
        if callback is not None:
            callback(result, error)
        if self._waiting is None and self._command_queue:
            command, payload, queued_callback = self._command_queue.pop(0)
            self._dispatch_command(command, payload, queued_callback)

    def _command_done(self, result: JSONDocument | None, error: str | None) -> None:
        if error:
            self.diagnostics.append(error)
            self._animation_pending = None
        elif result is not None:
            self._render_info(result)

    def _render_info(self, info: JSONDocument) -> None:
        animations_value = info.get("animations", [])
        skins_value = info.get("skins", [])
        if isinstance(animations_value, list):
            current: object = self.animations.currentData()
            parsed_animations: list[tuple[str, float]] = []
            for animation in animations_value:
                if isinstance(animation, dict) and isinstance(animation.get("name"), str):
                    duration_value = animation.get("duration", 0)
                    duration = (
                        float(duration_value) if isinstance(duration_value, (int, float)) else 0.0
                    )
                    parsed_animations.append((animation["name"], duration))
            existing_names: list[object] = []
            for index in range(self.animations.count()):
                item_name: object = self.animations.itemData(index)
                existing_names.append(item_name)
            parsed_names = [name for name, _duration in parsed_animations]
            if existing_names != parsed_names:
                self.animations.blockSignals(True)
                self.animations.clear()
                for name, duration in parsed_animations:
                    self.animations.addItem(f"{name} · {duration:.3f}s", name)
                selected = 0
                for index in range(self.animations.count()):
                    item_value: object = self.animations.itemData(index)
                    if item_value == current:
                        selected = index
                        break
                if self.animations.count():
                    self.animations.setCurrentIndex(selected)
                self.animations.blockSignals(False)
        if isinstance(skins_value, list):
            skin_names = [skin for skin in skins_value if isinstance(skin, str)]
            existing_skins: list[object] = []
            for index in range(self.skins.count()):
                skin_name: object = self.skins.itemData(index)
                existing_skins.append(skin_name)
            if existing_skins != [None, *skin_names]:
                current_skin: object = self.skins.currentData()
                self.skins.blockSignals(True)
                self.skins.clear()
                self.skins.addItem("Default skin", None)
                for skin in skin_names:
                    self.skins.addItem(skin, skin)
                index = self.skins.findData(current_skin)
                self.skins.setCurrentIndex(max(0, index))
                self.skins.blockSignals(False)
        animation = info.get("animation")
        if isinstance(animation, str) and self._animation_pending is None:
            index = self.animations.findData(animation)
            if index >= 0:
                self.animations.setCurrentIndex(index)
        if isinstance(animation, str) and animation == self._animation_pending:
            self._animation_pending = None
        playback_duration = info.get("duration", 0)
        time_value = info.get("animationTime", 0)
        if isinstance(playback_duration, (int, float)) and isinstance(time_value, (int, float)):
            self.time_label.setText(f"{time_value:.3f} / {playback_duration:.3f} s")
            self.timeline.setMaximum(max(0, round(playback_duration * 1000)))
            if not self.timeline.isSliderDown():
                self.timeline.setValue(max(0, round(time_value * 1000)))
        family = info.get("family")
        revision = info.get("revision")
        version = info.get("exportVersion")
        camera = info.get("camera")
        self._camera = camera if isinstance(camera, dict) else None
        self.runtime.setText(
            f"Spine {version} · official {family}@{revision}" if family else "Runtime READY"
        )
        state = info.get("state")
        loop_state = info.get("loop")
        if isinstance(state, str):
            loop_text = "on" if loop_state is True else "off" if loop_state is False else "—"
            self.status.setText(f"{state} · loop {loop_text}")
        if isinstance(loop_state, bool):
            self.loop.setText("Loop: On" if loop_state else "Loop: Off")
        inspector_info = {
            key: value
            for key, value in info.items()
            if key not in {"time", "animationTime", "progress"}
        }
        inspector_text = json.dumps(inspector_info, indent=2, ensure_ascii=False)
        if inspector_text != self._inspector_snapshot:
            self._inspector_snapshot = inspector_text
            self.inspector.setPlainText(inspector_text)

    def _animation_changed(self, _text: str) -> None:
        name: object = self.animations.currentData()
        if isinstance(name, str) and self._ready:
            self._animation_pending = name
            self._command(
                Command.SET_ANIMATION,
                {"name": name, "mix": self.mix.value()},
                self._command_done,
            )

    def _skin_changed(self, _text: str) -> None:
        if self._ready:
            skin: object = self.skins.currentData()
            if skin is None or isinstance(skin, str):
                self._command(Command.SET_SKIN, {"name": skin}, self._command_done)

    def _speed_changed(self, text: str) -> None:
        if self._ready:
            scale = float(text.rstrip("×"))
            self._command(Command.SET_SPEED, {"scale": scale}, self._command_done)

    def _adjust_camera(self, dx: float, dy: float, scale: float) -> None:
        camera = self._camera
        if not self._ready or camera is None:
            return
        x, y = camera.get("x"), camera.get("y")
        width, height, zoom = camera.get("width"), camera.get("height"), camera.get("zoom")
        if not all(isinstance(value, (int, float)) for value in (x, y, width, height, zoom)):
            return
        if not isinstance(x, (int, float)) or not isinstance(y, (int, float)):
            return
        if not isinstance(width, (int, float)) or not isinstance(height, (int, float)):
            return
        if not isinstance(zoom, (int, float)):
            return
        updated: JSONDocument = {
            "x": float(x) + dx * float(width) * 0.05,
            "y": float(y) + dy * float(height) * 0.05,
            "width": max(0.01, float(width) * scale),
            "height": max(0.01, float(height) * scale),
            "zoom": max(0.01, min(100, float(zoom) / scale)),
        }
        self._camera = updated
        self._command(Command.SET_CAMERA, updated, self._command_done)

    def _background_changed(self, name: str) -> None:
        if not self._ready:
            return
        colors: dict[str, JSONValue] = {
            "Transparent": [0, 0, 0, 0],
            "Slate": [0.12, 0.14, 0.17, 1],
            "White": [1, 1, 1, 1],
            "Black": [0, 0, 0, 1],
        }
        self._command(
            Command.SET_BACKGROUND,
            {"rgba": colors.get(name, colors["Transparent"])},
            self._command_done,
        )

    def _toggle_loop(self) -> None:
        enabled = self.loop.text().endswith("On")
        self.loop.setText("Loop: Off" if enabled else "Loop: On")
        if self._ready:
            self._command(Command.SET_LOOP, {"enabled": not enabled}, self._command_done)

    def _debug_changed(self, text: str) -> None:
        if not self._ready:
            return
        options: JSONDocument = {
            "bones": False,
            "regions": False,
            "meshTriangles": False,
            "meshHull": False,
            "clipping": False,
            "boundingBoxes": False,
            "paths": False,
            "origin": False,
            "bounds": False,
        }
        if text == "Bones":
            options["bones"] = True
        elif text == "Geometry":
            options["regions"] = options["meshTriangles"] = options["meshHull"] = True
        elif text == "Clipping":
            options["clipping"] = True
        elif text == "Paths":
            options["paths"] = True
        elif text == "Bounds":
            options["boundingBoxes"] = options["bounds"] = True
        self._command(Command.SET_DEBUG, options, self._command_done)

    def _seek(self) -> None:
        if self._ready:
            self._command(
                Command.SEEK, {"seconds": self.timeline.value() / 1000}, self._command_done
            )

    def _show_pose(self, result: JSONDocument | None, error: str | None) -> None:
        if error:
            self.diagnostics.append(error)
        elif result is not None:
            self.inspector.setPlainText(json.dumps(result, indent=2, ensure_ascii=False))

    def _capture_frame(self) -> None:
        self._command(Command.CAPTURE_FRAME, {}, self._save_capture)

    def _save_capture(self, result: JSONDocument | None, error: str | None) -> None:
        if error:
            self._show_error("FRAME_CAPTURE_FAILED", error)
            return
        if (
            result is None
            or not isinstance(result.get("png"), str)
            or not isinstance(result.get("sha256"), str)
        ):
            self._show_error("FRAME_CAPTURE_FAILED", "B4 returned an incomplete frame capture.")
            return
        try:
            data_url_value = result["png"]
            if not isinstance(data_url_value, str):
                raise ValueError("Capture data URL is invalid")
            data_url = data_url_value
            if not data_url.startswith("data:image/png;base64,"):
                raise ValueError("Capture is not a PNG data URL")
            png = base64.b64decode(data_url.partition(",")[2], validate=True)
            digest_value = result["sha256"]
            if not isinstance(digest_value, str):
                raise ValueError("Capture checksum is invalid")
            if hashlib.sha256(png).hexdigest() != digest_value or not png.startswith(
                b"\x89PNG\r\n\x1a\n"
            ):
                raise ValueError("Capture checksum or PNG signature mismatch")
            path, _ = QFileDialog.getSaveFileName(
                self, "Save Spine frame", "spine-frame.png", "PNG image (*.png)"
            )
            if not path:
                return
            image_path = Path(path)
            metadata_path = image_path.with_suffix(".capture.json")
            metadata = {key: value for key, value in result.items() if key != "png"}
            _publish_capture_pair(image_path, metadata_path, png, encode_json(metadata))
            self.status.setText(
                "FRAME_CAPTURED · RUNTIME_VERIFIED · VISUAL_REFERENCE_UNVERIFIED · "
                f"{image_path} (+ {metadata_path.name})"
            )
        except (ValueError, OSError) as capture_error:
            self._show_error("FRAME_CAPTURE_FAILED", str(capture_error))

    def _set_controls(self, enabled: bool) -> None:
        for control in (
            self.play,
            self.resume,
            self.pause,
            self.stop,
            self.fit,
            self.step,
            self.capture,
            self.pose,
            self.loop,
            self.speed,
            self.mix,
            self.animations,
            self.skins,
            self.timeline,
            self.debug,
            self.background,
            self.zoom_in,
            self.zoom_out,
            self.pan_left,
            self.pan_right,
            self.pan_up,
            self.pan_down,
        ):
            control.setEnabled(enabled)

    def _show_error(self, code: str, message: str) -> None:
        explanation = self._diagnostic_explanation(code, message)
        self.status.setText(explanation)
        entry = f"{code}: {message}"
        if entry not in self.diagnostics.toPlainText().splitlines():
            self.diagnostics.append(entry)
        self.diagnostics.show()

    @staticmethod
    def _diagnostic_explanation(code: str, message: str) -> str:
        if code == "VIEWER_ADMISSION_FAILED" and "TEXTURE_MISSING" in message:
            page = message.split("TEXTURE_MISSING:", 1)[1].strip()
            return (
                f"Texture page “{page}” is missing. Add it beside the atlas and reopen the asset."
            )
        if code == "VIEWER_ADMISSION_FAILED" and "TEXTURE_AMBIGUOUS" in message:
            return "More than one texture matches this atlas page. Choose a candidate to continue."
        if code == "VIEWER_ADMISSION_FAILED" and "IMAGE_UNSUPPORTED" in message:
            return "This texture format is unsupported by the viewer or the image data is invalid."
        if code == "VIEWER_ADMISSION_FAILED" and "IMAGE_TOO_LARGE" in message:
            return "This texture exceeds the viewer’s safe image size limits."
        if code == "VIEWER_ADMISSION_FAILED":
            return f"The asset could not be admitted: {message}"
        return message

    def _clear_diagnostics(self) -> None:
        self.diagnostics.clear()
        self.diagnostics.hide()

    def _renderer_terminated(self, status: object, code: object) -> None:
        self._ready = False
        self._set_controls(False)
        self._cancel_pending_commands("Qt WebEngine renderer terminated")
        servers = [
            server for server in (self._server, self._disposing_server) if server is not None
        ]
        self._server = None
        self._disposing_server = None
        self._session_id = None
        self._dispose_request_id = None
        self._dispose_session_id = None
        self._dispose_poll_count = 0
        for index, server in enumerate(servers):
            if all(server is not prior for prior in servers[:index]):
                self._close_old_server(server)
        self._show_error(
            "WEBENGINE_RENDERER_TERMINATED",
            f"Qt renderer stopped ({status}, {code}); reload to create a fresh session.",
        )
        if self._shutting_down:
            self._release_webengine()

    def _dispose_host(self) -> None:
        old_server = self._server
        old_session = self._session_id
        self._ready = False
        self._session_id = None
        self._cancel_pending_commands("Viewer session replaced")
        self._set_controls(False)
        if old_server is not None:
            self._server = None
            if old_session is None:
                if self._comparison_mode:
                    self._disposing_server = old_server
                    self._dispose_poll_count = 0
                    self.page.runJavaScript(
                        "JSON.stringify(Array.from(document.querySelectorAll('iframe'))"
                        ".map(frame => frame.contentWindow?.fnxViewer?.sessionId ?? null))",
                        self._comparison_sessions,
                    )
                    return
                self._close_old_server(old_server)
                if self._shutting_down:
                    self._release_webengine()
                else:
                    self._launch_pending_asset()
                return
            request_id = f"desktop-dispose-{token_urlsafe(5)}"
            request = ViewerRequest.decode(
                encode_json(
                    {
                        "protocolVersion": 1,
                        "sessionId": old_session,
                        "requestId": request_id,
                        "command": Command.DISPOSE.value,
                        "payload": {},
                    }
                ).decode("utf-8")
            )
            self._disposing_server = old_server
            self._dispose_request_id = request_id
            self._dispose_session_id = old_session
            self._dispose_poll_count = 0
            encoded = json.dumps(json.dumps(request.to_dict(), separators=(",", ":")))
            self.page.runJavaScript(
                f"window.fnxBridge ? window.fnxBridge.submit({encoded}) : false",
                self._dispose_submitted,
            )

    def _dispose_submitted(self, accepted: object) -> None:
        if accepted is not True:
            self._finish_disposal(False)
            return
        QTimer.singleShot(25, self._poll_disposal)

    def _comparison_sessions(self, value: object) -> None:
        if not isinstance(value, str):
            self._retry_comparison_disposal()
            return
        try:
            sessions = self._decode_array(value, "B4 comparison sessions")
        except ValueError:
            self._finish_disposal(False)
            return
        if len(sessions) != 2 or any(not isinstance(session, str) for session in sessions):
            self._retry_comparison_disposal()
            return
        requests: list[JSONDocument] = []
        for index, session_value in enumerate(sessions):
            if not isinstance(session_value, str):
                self._finish_disposal(False)
                return
            request = ViewerRequest.decode(
                encode_json(
                    {
                        "protocolVersion": 1,
                        "sessionId": session_value,
                        "requestId": f"desktop-compare-dispose-{index}-{token_urlsafe(5)}",
                        "command": Command.DISPOSE.value,
                        "payload": {},
                    }
                ).decode("utf-8")
            )
            requests.append(request.to_dict())
        requests_json = json.dumps(json.dumps(requests, separators=(",", ":")))
        script = (
            "(() => { const requests=JSON.parse(" + requests_json + "); "
            "const frames=Array.from(document.querySelectorAll('iframe')); "
            "return Promise.all(requests.map((request,index)=>"
            "frames[index].contentWindow.fnxViewer.request(request).then(reply=>reply.success)))"
            ".then(values=>JSON.stringify(values)).catch(()=>JSON.stringify([false,false])); })()"
        )
        self.page.runJavaScript(script, self._comparison_disposed)

    def _retry_comparison_disposal(self) -> None:
        self._dispose_poll_count += 1
        if self._dispose_poll_count >= 40:
            self._finish_disposal(False)
        else:
            QTimer.singleShot(
                25,
                lambda: self.page.runJavaScript(
                    "JSON.stringify(Array.from(document.querySelectorAll('iframe'))"
                    ".map(frame => frame.contentWindow?.fnxViewer?.sessionId ?? null))",
                    self._comparison_sessions,
                ),
            )

    def _comparison_disposed(self, value: object) -> None:
        if not isinstance(value, str):
            self._finish_disposal(False)
            return
        try:
            results = self._decode_array(value, "B4 comparison disposal")
            self._finish_disposal(len(results) == 2 and all(result is True for result in results))
        except ValueError:
            self._finish_disposal(False)

    def _poll_disposal(self) -> None:
        self.page.runJavaScript(
            "window.fnxBridge ? window.fnxBridge.takeReplies() : '[]'",
            self._disposal_reply,
        )

    def _disposal_reply(self, value: object) -> None:
        if not isinstance(value, str) or len(value) > 20 * 1024 * 1024:
            self._finish_disposal(False)
            return
        try:
            replies = self._decode_array(value, "B4 disposal reply")
            for item in replies:
                reply = require_json_object(item, "B4 disposal reply")
                if _matches_disposal(reply, self._dispose_request_id, self._dispose_session_id):
                    self._finish_disposal(reply.get("success") is True)
                    return
        except ValueError:
            self._finish_disposal(False)
            return
        self._dispose_poll_count += 1
        if self._dispose_poll_count >= 40:
            self._finish_disposal(False)
        else:
            QTimer.singleShot(25, self._poll_disposal)

    def _finish_disposal(self, acknowledged: bool) -> None:
        server, self._disposing_server = self._disposing_server, None
        self._dispose_request_id = None
        self._dispose_session_id = None
        if server is not None:
            if not acknowledged:
                self.diagnostics.append(
                    "VIEWER_DISPOSAL_UNACKNOWLEDGED: local capabilities revoked"
                )
            self._close_old_server(server)
        if self._shutting_down:
            self._release_webengine()
        else:
            self._launch_pending_asset()
            self._launch_pending_comparison()

    def _launch_pending_asset(self) -> None:
        asset, self._pending_asset = self._pending_asset, None
        if asset is not None:
            self._comparison_mode = False
            self._launch_asset(asset)

    def _launch_pending_comparison(self) -> None:
        assets, self._pending_assets = self._pending_assets, None
        if assets is not None and len(assets) == 2:
            self._launch_comparison((assets[0], assets[1]))

    @Slot(object)
    def _close_old_server(self, server: ViewerServer) -> None:
        server.close()

    def shutdown(self) -> bool:
        if self._shutting_down:
            return self._shutdown_complete
        self._shutting_down = True
        self._timer.stop()
        self._cancel_pending_commands("Viewer is shutting down")
        if self._server is None:
            if self._disposing_server is None:
                if not self._webengine_started:
                    delete_qobject(self.view)
                    delete_qobject(self._profile)
                    self._shutdown_complete = True
                    return True
                self._release_webengine()
            return False
        self._dispose_host()
        return False

    def _release_webengine(self) -> None:
        if self._shutdown_released:
            return
        self._shutdown_released = True
        self.view.stop()
        self.page.destroyed.connect(self._page_released)
        self._profile.destroyed.connect(self._emit_shutdown_finished)
        self.page.deleteLater()

    @Slot(QObject)
    def _page_released(self, page: QObject) -> None:
        del page
        self.view.deleteLater()
        self._profile.deleteLater()

    @Slot()
    def _emit_shutdown_finished(self) -> None:
        self._shutdown_complete = True
        self.shutdownFinished.emit()

    def _cancel_pending_commands(self, reason: str) -> None:
        if self._command_timeout is not None:
            self._command_timeout.stop()
            self._command_timeout.deleteLater()
            self._command_timeout = None
        callbacks = [self._waiting] if self._waiting is not None else []
        callbacks.extend(callback for _command, _payload, callback in self._command_queue)
        self._waiting = None
        self._waiting_request_id = None
        self._waiting_submission = None
        self._command_queue.clear()
        for callback in callbacks:
            callback(None, reason)


def _publish_capture_pair(
    image_path: Path, metadata_path: Path, image: bytes, metadata: bytes
) -> None:
    """Publish a PNG and its sidecar without overwriting or leaving half a pair."""
    if image_path == metadata_path:
        raise ValueError("Capture image and metadata destinations must be different")
    image_fd: int | None = None
    metadata_fd: int | None = None
    image_created = False
    metadata_created = False
    try:
        image_fd = _reserve_exclusive(image_path)
        image_created = True
        metadata_fd = _reserve_exclusive(metadata_path)
        metadata_created = True
        with os.fdopen(image_fd, "wb", closefd=True) as target:
            image_fd = None
            target.write(image)
            target.flush()
        with os.fdopen(metadata_fd, "wb", closefd=True) as target:
            metadata_fd = None
            target.write(metadata)
            target.flush()
    except OSError as publication_error:
        if image_fd is not None:
            os.close(image_fd)
        if metadata_fd is not None:
            os.close(metadata_fd)
        cleanup_errors: list[str] = []
        for created, path in (
            (metadata_created, metadata_path),
            (image_created, image_path),
        ):
            if created:
                try:
                    path.unlink(missing_ok=True)
                except OSError as cleanup_error:
                    cleanup_errors.append(f"{path}: {cleanup_error}")
        if cleanup_errors:
            raise OSError(
                f"Capture publication failed ({publication_error}); rollback incomplete: "
                + "; ".join(cleanup_errors)
            ) from publication_error
        raise


def _reserve_exclusive(path: Path) -> int:
    return os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)


def _matches_disposal(reply: JSONDocument, request_id: str | None, session_id: str | None) -> bool:
    return (
        request_id is not None
        and session_id is not None
        and reply.get("requestId") == request_id
        and reply.get("sessionId") == session_id
    )
