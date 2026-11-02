"""Responsive desktop workspace for the three B5-A converters."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import assert_never
from uuid import UUID, uuid4

from PySide6.QtCore import Qt, QTimer, Signal, Slot
from PySide6.QtGui import (
    QAction,
    QCloseEvent,
    QDragEnterEvent,
    QDropEvent,
    QKeySequence,
    QResizeEvent,
)
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..bundle_models import (
    BundleInspection,
    BundleState,
    DependencyMappings,
    PackageContainer,
    SkeletonFormat,
)
from ..conversion.atlas import CanonicalAtlas
from ..conversion.models import CanonicalSkeleton
from ..conversion.qualification import inspect_features
from .contracts import (
    AtlasConversionJob,
    AtlasConversionResult,
    AtlasInspectionJob,
    AtlasInspectionResult,
    BundleConversionJob,
    BundleConversionResult,
    BundleInspectionJob,
    BundleInspectionResult,
    JobFailure,
    JobProgress,
    JobRequest,
    JobResult,
    JobState,
    SkeletonConversionJob,
    SkeletonConversionResult,
    SkeletonInspectionJob,
    SkeletonInspectionResult,
    Tool,
)
from .jobs import JobController
from .services import ConversionCapability, DesktopServices
from .settings import ApplicationSettings
from .viewer_page import SpineViewerPage

_STYLE = """
QWidget { background:#171a1f; color:#e4e7eb; font-size:14px; }
QFrame#topbar, QFrame#sidebar, QFrame#inspector, QFrame#bottom { background:#20242a; }
QLabel#brand {font-size:18px;font-weight:700;color:#f4f6f8} QLabel#muted {color:#a1a9b4}
QLabel#title {font-size:22px;font-weight:650;color:#f3f5f7}
QPushButton {background:#2b3139;border:1px solid #414954;border-radius:7px;
              padding:9px 13px;min-height:22px}
QPushButton:hover {background:#353d47} QPushButton:disabled {color:#737c88;background:#24282e}
QPushButton:focus, QComboBox:focus, QLineEdit:focus, QTreeWidget:focus {
    border:1px solid #8bc4ff; }
QPushButton#primary {background:#2768a7;color:white;font-weight:600}
QTreeWidget,QPlainTextEdit,QTextEdit,QComboBox,QListWidget,QLineEdit {
    background:#1c2026;border:1px solid #343b44;border-radius:7px}
QPlainTextEdit,QTextEdit {padding:9px} QComboBox,QLineEdit {padding:7px 9px}
QTreeWidget::item {padding:5px} QListWidget::item {padding:10px 12px; margin:3px;}
QListWidget::item:selected {background:#284b68;border-left:3px solid #72b7ef;}
QSplitter::handle {background:#343b44; width:2px;}
"""


class IntakePanel(QFrame):
    dropped = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self.setAcceptDrops(True)
        layout = QVBoxLayout(self)
        self.hint = QLabel("Open or drop an asset to inspect supported conversions.")
        self.hint.setObjectName("muted")
        self.hint.setWordWrap(True)
        actions = QHBoxLayout()
        self.open_button = QPushButton("Open file…")
        self.folder_button = QPushButton("Open folder…")
        actions.addWidget(self.open_button)
        actions.addWidget(self.folder_button)
        actions.addStretch(1)
        layout.addWidget(self.hint)
        layout.addLayout(actions)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        urls = event.mimeData().urls()
        if len(urls) == 1:
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        urls = event.mimeData().urls()
        if urls:
            self.dropped.emit(urls[0].toLocalFile())
            event.acceptProposedAction()


class ToolPage(QWidget):
    def __init__(self, tool: Tool) -> None:
        super().__init__()
        self.tool = tool
        layout = QVBoxLayout(self)
        self.title = QLabel(tool.value)
        self.title.setObjectName("title")
        self.subtitle = QLabel("Inspect source metadata and choose an eligible backend route.")
        self.subtitle.setObjectName("muted")
        self.subtitle.setWordWrap(True)
        self.intake = IntakePanel()
        layout.addWidget(self.title)
        layout.addWidget(self.subtitle)
        layout.addWidget(self.intake)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Asset / field", "Type / property", "Value", "Details"])
        self.tree.setColumnWidth(0, 280)
        self.tree.setColumnWidth(1, 150)
        self.tree.setColumnWidth(2, 170)
        self.tree.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        layout.addWidget(self.tree, 1)
        self.controls = QFrame()
        controls = QVBoxLayout(self.controls)
        row = QHBoxLayout()
        self.target = QComboBox()
        self.target.setAccessibleName("Target Spine version")
        self.version_policy = QComboBox()
        self.version_policy.setAccessibleName("Atlas source version")
        self.version_policy.setVisible(tool is Tool.ATLAS)
        self.version_policy.addItem("Choose source patch…", "")
        if tool is Tool.ATLAS:
            for version in DesktopServices.atlas_source_versions():
                self.version_policy.addItem(version, version)
        self.version_policy.addItem("Choose source patch…", "")
        self.format = QComboBox()
        self.format.setAccessibleName("Output format")
        self.destination = QLabel("No output selected")
        self.destination.setObjectName("muted")
        self.destination.setWordWrap(True)
        self.destination.setMinimumWidth(120)
        self.output_button = QPushButton("Output…")
        row.addWidget(QLabel("Target"))
        row.addWidget(self.target)
        row.addWidget(QLabel("Source patch"))
        row.addWidget(self.version_policy)
        row.addWidget(QLabel("Format"))
        row.addWidget(self.format)
        row.addWidget(self.output_button)
        row.addWidget(self.destination, 1)
        controls.addLayout(row)
        auth = QHBoxLayout()
        self.experimental = QCheckBox("Authorize experimental structural conversion")
        self.source_risk = QCheckBox("Authorize known source export risk")
        auth.addWidget(self.experimental)
        auth.addWidget(self.source_risk)
        auth.addStretch(1)
        controls.addLayout(auth)
        buttons = QHBoxLayout()
        self.validate_button = QPushButton("Validate")
        self.convert_button = QPushButton("Convert")
        self.convert_button.setObjectName("primary")
        self.cancel_button = QPushButton("Cancel")
        self.open_output_button = QPushButton("Open output location")
        self.open_viewer_button = QPushButton("Open in Spine Viewer")
        for button in (
            self.validate_button,
            self.convert_button,
            self.cancel_button,
            self.open_output_button,
            self.open_viewer_button,
        ):
            buttons.addWidget(button)
        buttons.addStretch(1)
        controls.addLayout(buttons)
        layout.addWidget(self.controls)
        self.experimental.setVisible(tool is not Tool.ATLAS)
        self.source_risk.setVisible(tool is not Tool.ATLAS)
        self.format.setVisible(tool is not Tool.ATLAS)
        self.validate_button.setEnabled(False)
        self.convert_button.setEnabled(False)
        self.cancel_button.setEnabled(False)
        self.open_output_button.setEnabled(False)
        self.open_viewer_button.setEnabled(False)
        self.mapping_controls = QFrame()
        self.mapping_layout = QVBoxLayout(self.mapping_controls)
        self.mapping_controls.setVisible(False)
        self.mapping_scroll = QScrollArea()
        self.mapping_scroll.setWidgetResizable(True)
        self.mapping_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.mapping_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.mapping_scroll.setMaximumHeight(120)
        self.mapping_scroll.setWidget(self.mapping_controls)
        layout.addWidget(self.mapping_scroll)


class MainWindow(QMainWindow):
    def __init__(self, service: DesktopServices | None = None) -> None:
        super().__init__()
        self.settings = ApplicationSettings()
        self.services = service or DesktopServices()
        self.jobs = JobController(self.services, self)
        self._active: dict[Tool, UUID] = {}
        self._job_tools: dict[UUID, Tool] = {}
        self._source: dict[Tool, Path] = {}
        self._outputs: dict[Tool, Path] = {}
        self._inspection: BundleInspection | None = None
        self._skeleton: CanonicalSkeleton | None = None
        self._skeleton_capabilities: tuple[ConversionCapability, ...] = ()
        self._atlas: CanonicalAtlas | None = None
        self._atlas_version: str | None = None
        self._bundle_mappings = DependencyMappings()
        self._generation: dict[Tool, int] = {tool: 0 for tool in Tool}
        self._closing = False
        self._viewer_shutdown_complete = False
        self._last_bundle_result: tuple[str, ...] = ()
        self._last_bundle_selection: str | None = None
        self._request_generation: dict[UUID, tuple[Tool, int]] = {}
        self._requests: dict[UUID, JobRequest] = {}
        self.setWindowTitle("FNX Spine Forge")
        self.setMinimumSize(900, 600)
        self.setStyleSheet(_STYLE)
        self._build()
        self.resize(self.settings.window_size(self.size()))
        self.jobs.finished.connect(self._job_finished)
        self.jobs.failed.connect(self._job_failed)
        self.jobs.progress.connect(self._job_progress)
        self.jobs.state_changed.connect(self._job_state)
        self.jobs.cleaned.connect(self._job_cleaned)
        self.viewer_page.shutdownFinished.connect(self._viewer_shutdown_finished)
        self.problems_toggle.toggled.connect(self._toggle_problems)

    def _build(self) -> None:
        root = QWidget()
        layout = QVBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        top = QFrame()
        top.setObjectName("topbar")
        top_row = QHBoxLayout(top)
        brand = QLabel("FNX Spine Forge")
        brand.setObjectName("brand")
        self.source_label = QLabel("No project selected")
        self.source_label.setObjectName("muted")
        top_row.addWidget(brand)
        top_row.addSpacing(18)
        top_row.addWidget(self.source_label, 1)
        layout.addWidget(top)
        body = QHBoxLayout()
        self.navigation = QListWidget()
        self.navigation.setMaximumWidth(205)
        self.navigation.setMinimumWidth(170)
        self.pages = QStackedWidget()
        self.tool_pages: dict[Tool, ToolPage] = {}
        for tool in Tool:
            self.navigation.addItem(QListWidgetItem(tool.value))
            page = ToolPage(tool)
            self.tool_pages[tool] = page
            self.pages.addWidget(page)
        self.viewer_page = SpineViewerPage()
        self.pages.addWidget(self.viewer_page)
        self.navigation.currentRowChanged.connect(self.pages.setCurrentIndex)
        self.navigation.currentRowChanged.connect(self._navigation_changed)
        self.viewer_page.assetOpened.connect(self._viewer_asset_opened)
        self.navigation.currentRowChanged.connect(self._navigation_changed)
        self.viewer_page.assetOpened.connect(self._viewer_asset_opened)
        self.navigation.setCurrentRow(0)
        body.addWidget(self.navigation)
        body.addWidget(self.pages, 1)
        layout.addLayout(body, 1)
        inspector = QFrame()
        inspector.setObjectName("inspector")
        self._app_inspector = inspector
        inspector_layout = QVBoxLayout(inspector)
        self.inspector_title = QLabel("INSPECTOR")
        self.inspector_title.setWordWrap(True)
        self.inspector_details = QLabel(
            "Choose a source to inspect metadata, dependencies and backend qualifications."
        )
        self.inspector_details.setObjectName("muted")
        self.inspector_details.setWordWrap(True)
        inspector_layout.addWidget(self.inspector_title)
        inspector_layout.addWidget(self.inspector_details, 1)
        body.addWidget(inspector)
        bottom = QFrame()
        bottom.setObjectName("bottom")
        bottom_layout = QVBoxLayout(bottom)
        heading = QHBoxLayout()
        self.status = QLabel("Ready")
        self.status.setObjectName("muted")
        self.problems_toggle = QToolButton()
        self.problems_toggle.setText("Show problems")
        self.problems_toggle.setCheckable(True)
        heading.addWidget(self.status, 1)
        heading.addWidget(self.problems_toggle)
        bottom_layout.addLayout(heading)
        self.problems = QPlainTextEdit()
        self.problems.setReadOnly(True)
        self.problems.setMaximumHeight(120)
        self.problems.setMaximumBlockCount(500)
        self.problems.setPlaceholderText("Problems and qualification diagnostics appear here.")
        bottom_layout.addWidget(self.problems)
        self.problems.hide()
        layout.addWidget(bottom)
        self.setCentralWidget(root)
        for tool, page in self.tool_pages.items():
            page.intake.open_button.clicked.connect(self._button_callback(self._open, tool))
            page.intake.folder_button.clicked.connect(
                self._button_callback(self._open_folder, tool)
            )
            page.intake.dropped.connect(self._path_callback(tool))
            page.target.currentTextChanged.connect(self._text_callback(tool))
            page.format.currentTextChanged.connect(self._text_callback(tool))
            page.experimental.toggled.connect(self._authorization_callback(tool))
            page.output_button.clicked.connect(self._button_callback(self._choose_output, tool))
            page.convert_button.clicked.connect(self._button_callback(self._convert, tool))
            page.cancel_button.clicked.connect(self._button_callback(self._cancel, tool))
            page.validate_button.clicked.connect(self._button_callback(self._validate, tool))
            page.open_output_button.clicked.connect(self._button_callback(self._open_output, tool))
            page.open_viewer_button.clicked.connect(
                self._button_callback(self._open_in_viewer, tool)
            )
            page.tree.itemSelectionChanged.connect(self._selection_callback(tool))
            page.version_policy.currentTextChanged.connect(self._atlas_source_callback)
        for index, tool in enumerate(Tool):
            action = QAction(tool.value, self)
            action.setShortcut(QKeySequence(f"Ctrl+{index + 1}"))
            action.triggered.connect(self._navigate_callback(index))
            self.addAction(action)
        self.navigation.addItem(QListWidgetItem("Spine Viewer"))
        viewer_action = QAction("Spine Viewer", self)
        viewer_action.setShortcut(QKeySequence("Ctrl+4"))
        viewer_action.triggered.connect(self._navigate_callback(len(Tool)))
        self.addAction(viewer_action)
        open_action = QAction("Open source", self)
        open_action.setShortcut(QKeySequence.StandardKey.Open)
        open_action.triggered.connect(self._button_callback(self._open, Tool.BUNDLE))
        self.addAction(open_action)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._app_inspector.setVisible(event.size().width() >= 1200)

    def _navigation_changed(self, index: int) -> None:
        if index == len(Tool):
            self.source_label.setText(
                self.viewer_page.source.text() or "Drop a Spine export or choose Open Asset"
            )
            return
        tools = tuple(Tool)
        if 0 <= index < len(tools):
            source = self._source.get(tools[index])
            self.source_label.setText(str(source) if source is not None else "No project selected")

    def _viewer_asset_opened(self, path: str) -> None:
        self.source_label.setText(path)
        self.source_label.setToolTip(path)

    def _button_callback(
        self, callback: Callable[[Tool], None], tool: Tool
    ) -> Callable[[bool], None]:
        def invoke(_checked: bool = False) -> None:
            callback(tool)

        return invoke

    def _path_callback(self, tool: Tool) -> Callable[[str], None]:
        def invoke(path: str) -> None:
            self._load_source(tool, path)

        return invoke

    def _text_callback(self, tool: Tool) -> Callable[[str], None]:
        def invoke(_text: str) -> None:
            if tool is Tool.SKELETON and self._skeleton is not None:
                self._refresh_controls(tool)
                return
            self._refresh_controls(tool)

        return invoke

    def _authorization_callback(self, tool: Tool) -> Callable[[bool], None]:
        def refresh(_authorized: bool) -> None:
            self._refresh_controls(tool)

        return refresh

    @Slot(str)
    def _atlas_source_callback(self, _text: str) -> None:
        page = self.tool_pages[Tool.ATLAS]
        selected = page.version_policy.currentText()
        self._atlas_version = (
            selected if selected in self.services.atlas_source_versions() else None
        )
        if self._atlas is None:
            return
        current_target = page.target.currentText()
        page.target.blockSignals(True)
        page.target.clear()
        targets = list(self.services.atlas_targets(self._atlas_version or ""))
        page.target.addItems(targets)
        if current_target in targets:
            page.target.setCurrentText(current_target)
        elif targets:
            page.target.setCurrentText(targets[0])
        page.target.blockSignals(False)
        self._refresh_controls(Tool.ATLAS)

    def _selection_callback(self, tool: Tool) -> Callable[[], None]:
        def invoke() -> None:
            self._selection_changed(tool)

        return invoke

    def _navigate_callback(self, index: int) -> Callable[[bool], None]:
        def invoke(_checked: bool = False) -> None:
            self.navigation.setCurrentRow(index)

        return invoke

    def _open(self, tool: Tool) -> None:
        if tool is Tool.BUNDLE:
            path, _ = QFileDialog.getOpenFileName(self, "Open bundle", "", "ZIP archives (*.zip)")
        elif tool is Tool.SKELETON:
            path, _ = QFileDialog.getOpenFileName(
                self, "Open skeleton", "", "Skeletons (*.json *.skel)"
            )
        elif tool is Tool.ATLAS:
            path, _ = QFileDialog.getOpenFileName(self, "Open atlas", "", "Atlas files (*.atlas)")
        else:
            assert_never(tool)
        if path:
            self._load_source(tool, path)

    def _open_folder(self, tool: Tool) -> None:
        path = QFileDialog.getExistingDirectory(self, "Open source folder")
        if path:
            self._load_source(tool, path)

    def _load_source(self, tool: Tool, source: str) -> None:
        path = Path(source)
        if tool is Tool.BUNDLE:
            if not path.exists() or not (path.is_dir() or path.suffix.lower() == ".zip"):
                self._show_problem("INVALID_SOURCE", "Choose a readable folder or ZIP archive.")
                return
        elif not path.is_file():
            self._show_problem("INVALID_SOURCE", "Choose a readable source file.")
            return
        if self._source.get(tool) != path:
            self._reset_inspection(tool)
        self._source[tool] = path
        self.source_label.setText(str(path))
        self.source_label.setToolTip(str(path))
        self.status.setText("Inspecting source in background…")
        self.problems.clear()
        self.problems_toggle.setChecked(False)
        self.tool_pages[tool].tree.clear()
        self._submit_inspection(tool, path, self._bundle_mappings)
        self._refresh_controls(tool)

    def _reset_inspection(self, tool: Tool) -> None:
        page = self.tool_pages[tool]
        page.convert_button.setEnabled(False)
        page.open_viewer_button.setEnabled(False)
        if tool is Tool.BUNDLE:
            self._last_bundle_result = ()
            self._last_bundle_selection = None
        if tool is Tool.BUNDLE:
            self._inspection = None
            self._bundle_mappings = DependencyMappings()
            page.mapping_controls.setVisible(False)
            self.inspector_title.setText("INSPECTOR")
            self.inspector_details.setText("Inspecting bundle dependencies…")
        elif tool is Tool.SKELETON:
            self._skeleton = None
            self._skeleton_capabilities = ()
            self.inspector_title.setText("INSPECTOR")
            self.inspector_details.setText("Inspecting skeleton features…")
        elif tool is Tool.ATLAS:
            self._atlas = None
            self._atlas_version = None
            page.version_policy.setCurrentIndex(0)
            page.target.clear()
            self.inspector_title.setText("INSPECTOR")
            self.inspector_details.setText("Inspecting atlas pages and regions…")
        else:
            assert_never(tool)

    def _choose_output(self, tool: Tool) -> None:
        page = self.tool_pages[tool]
        if tool is Tool.BUNDLE:
            container = page.format.currentText().lower()
            if container == PackageContainer.FOLDER.value:
                path = QFileDialog.getExistingDirectory(self, "Choose output folder")
            else:
                path, _ = QFileDialog.getSaveFileName(
                    self, "Choose output ZIP", "converted.zip", "ZIP archives (*.zip)"
                )
        else:
            suffix = ".atlas"
            if tool is Tool.SKELETON:
                suffix = (
                    ".skel" if page.format.currentText() == SkeletonFormat.BINARY.value else ".json"
                )
            path, _ = QFileDialog.getSaveFileName(self, "Choose output", f"converted{suffix}")
        if path:
            self._outputs[tool] = Path(path)
            page.open_viewer_button.setEnabled(False)
            page.destination.setText(path)
            page.destination.setToolTip(path)
            page.validate_button.setEnabled(True)
            self._refresh_controls(tool)

    def _refresh_controls(self, tool: Tool) -> None:
        page = self.tool_pages[tool]
        source = self._source.get(tool)
        target = page.target.currentText()
        qualified = False
        if tool is Tool.BUNDLE and self._inspection is not None:
            selected: list[str] = [item.text(0) for item in page.tree.selectedItems()]
            if not selected:
                selected = [
                    bundle.bundle_id
                    for bundle in self._inspection.manifest.bundles
                    if self._inspection.states[bundle.bundle_id] is BundleState.READY
                ][:1]
            qualified = any(
                (row := self._inspection.targets.get(bundle, {}).get(target)) is not None
                and row.qualification.qualified
                for bundle in selected
            )
            page.target.blockSignals(True)
            current = target
            page.target.clear()
            versions = sorted({v for rows in self._inspection.targets.values() for v in rows})
            page.target.addItems(versions)
            fallback = versions[0] if versions else ""
            page.target.setCurrentText(current if current in versions else fallback)
            page.target.blockSignals(False)
        elif tool is Tool.SKELETON and self._skeleton is not None:
            selected_format = page.format.currentText()
            capability = self._skeleton_capabilities
            allowed = {
                entry.target_version
                for entry in capability
                if entry.qualification.qualified or page.experimental.isChecked()
            }
            qualified = target == self._skeleton.version or target in allowed
            page.target.blockSignals(True)
            current = target
            page.target.clear()
            target_versions = [self._skeleton.version, *sorted(allowed)]
            page.target.addItems(target_versions)
            page.target.setCurrentText(
                current if current in target_versions else self._skeleton.version
            )
            page.target.blockSignals(False)
            formats = self.services.skeleton_output_formats(
                self._skeleton,
                page.target.currentText(),
                experimental=page.experimental.isChecked(),
            )
            page.format.blockSignals(True)
            page.format.clear()
            page.format.addItems([f.value for f in formats])
            if selected_format in [f.value for f in formats]:
                page.format.setCurrentText(selected_format)
            page.format.blockSignals(False)
        elif tool is Tool.ATLAS and self._atlas is not None and self._atlas_version:
            atlas_capability = self.services.atlas_capability(self._atlas_version, target)
            qualified = atlas_capability.qualification.qualified
            page.target.blockSignals(True)
            current = target
            page.target.clear()
            atlas_targets = list(self.services.atlas_targets(self._atlas_version))
            page.target.addItems(atlas_targets)
            page.target.setCurrentText(current if current in atlas_targets else "")
            page.target.blockSignals(False)
        unresolved = False
        if tool is Tool.BUNDLE and self._inspection is not None:
            chosen_ids = [item.text(0) for item in page.tree.selectedItems()]
            if not chosen_ids:
                chosen_ids = [
                    bundle.bundle_id
                    for bundle in self._inspection.manifest.bundles
                    if self._inspection.states[bundle.bundle_id] is BundleState.READY
                ][:1]
            unresolved = any(
                self._inspection.states.get(bundle_id) is not BundleState.READY
                for bundle_id in chosen_ids
            )
        authorized = page.experimental.isChecked() or qualified
        output = self._outputs.get(tool)
        extension_matches = True
        if output is not None and tool is Tool.SKELETON:
            expected = (
                ".skel" if page.format.currentText() == SkeletonFormat.BINARY.value else ".json"
            )
            extension_matches = output.suffix.lower() == expected
        elif output is not None and tool is Tool.ATLAS:
            extension_matches = output.suffix.lower() == ".atlas"
        elif output is not None and tool is Tool.BUNDLE:
            container_value = page.format.currentText().lower()
            extension_matches = (
                container_value == PackageContainer.FOLDER.value
                if output.is_dir()
                else output.suffix.lower() == ".zip"
            )
        page.validate_button.setEnabled(
            output is not None
            and output.exists()
            and tool not in self._active
            and self.jobs.accepting
        )
        page.cancel_button.setEnabled(tool in self._active)
        inspected = (
            self._inspection is not None
            if tool is Tool.BUNDLE
            else self._skeleton is not None
            if tool is Tool.SKELETON
            else self._atlas is not None
        )
        page.convert_button.setEnabled(
            source is not None
            and inspected
            and output is not None
            and authorized
            and extension_matches
            and tool not in self._active
            and not unresolved
            and self.jobs.accepting
        )

    def _convert(self, tool: Tool) -> None:
        page = self.tool_pages[tool]
        source = self._source.get(tool)
        output = self._outputs.get(tool)
        if source is None or output is None or tool in self._active or not self.jobs.accepting:
            return
        inspected = (
            self._inspection is not None
            if tool is Tool.BUNDLE
            else self._skeleton is not None
            if tool is Tool.SKELETON
            else self._atlas is not None
        )
        if not inspected:
            self._show_problem("SOURCE_NOT_INSPECTED", "Inspect a valid source before conversion.")
            return
        target = page.target.currentText()
        if tool is Tool.BUNDLE:
            selected_values: list[str] = []
            for item in page.tree.selectedItems():
                kind = item.text(1)
                bundle_id = item.text(0)
                if kind == "bundle" and isinstance(bundle_id, str):
                    selected_values.append(bundle_id)
            selected = tuple(selected_values)
            if not selected and self._inspection:
                selected = tuple(
                    bundle.bundle_id
                    for bundle in self._inspection.manifest.bundles
                    if self._inspection.states[bundle.bundle_id] is BundleState.READY
                )
            if not selected:
                self._show_problem(
                    "NO_READY_BUNDLE", "Select at least one complete logical bundle."
                )
                return
            if not page.experimental.isChecked():
                chosen = (
                    self._inspection.targets.get(selected[0], {}).get(target)
                    if self._inspection
                    else None
                )
                if chosen is None or not chosen.qualification.qualified:
                    self._show_problem(
                        "EXPERIMENTAL_AUTHORIZATION_REQUIRED",
                        "This backend route is not qualified for the inspected features. "
                        "Authorize experimental structural conversion to proceed.",
                    )
                    return
            request: JobRequest = BundleConversionJob(
                uuid4(),
                source,
                output,
                target,
                selected,
                self._bundle_mappings,
                PackageContainer.FOLDER
                if page.format.currentText().lower() == PackageContainer.FOLDER.value
                else PackageContainer.ZIP,
                SkeletonFormat.JSON,
                page.experimental.isChecked(),
                page.source_risk.isChecked(),
            )
        elif tool is Tool.SKELETON:
            if not page.experimental.isChecked() and target != (
                self._skeleton.version if self._skeleton else ""
            ):
                capability = next(
                    (c for c in self._skeleton_capabilities if c.target_version == target),
                    None,
                )
                if capability is None or not capability.qualification.qualified:
                    self._show_problem(
                        "UNQUALIFIED_ROUTE",
                        "This feature profile has no qualified target route.",
                    )
                    return
            request = SkeletonConversionJob(
                uuid4(),
                source,
                output,
                target,
                SkeletonFormat(page.format.currentText()),
                page.experimental.isChecked(),
                page.source_risk.isChecked(),
            )
        elif tool is Tool.ATLAS:
            if self._atlas_version is None:
                self._show_problem(
                    "ATLAS_SOURCE_VERSION_REQUIRED",
                    "Choose the source patch exported by Spine.",
                )
                return
            if target not in self.services.atlas_targets(self._atlas_version):
                self._show_problem(
                    "ATLAS_ROUTE_UNAVAILABLE",
                    "The Atlas backend has no exact migration edge for this source and target.",
                )
                return
            capability = self.services.atlas_capability(self._atlas_version, target)
            if not page.experimental.isChecked() and not capability.qualification.qualified:
                self._show_problem(
                    "UNQUALIFIED_ROUTE",
                    "This atlas route has no end-to-end qualification evidence. Authorize "
                    "experimental structural conversion to continue.",
                )
                return
            request = AtlasConversionJob(
                uuid4(),
                source,
                output,
                self._atlas_version,
                target,
                page.experimental.isChecked(),
            )
        else:
            assert_never(tool)
        submitted = self._submit_job(tool, request)
        if submitted is not None:
            page.cancel_button.setEnabled(True)
            self._refresh_controls(tool)
            self.status.setText(f"{tool.value}: conversion queued")

    def _cancel(self, tool: Tool) -> None:
        job_id = self._active.get(tool)
        if job_id:
            self.jobs.cancel(job_id)

    def _validate(self, tool: Tool) -> None:
        if tool in self._active:
            self._show_problem("JOB_ACTIVE", "Wait for the current job to finish first.")
            return
        path = self._outputs.get(tool)
        if path is None or not path.exists():
            self._show_problem("OUTPUT_MISSING", "The selected output does not exist.")
            return
        job_id = uuid4()
        if tool is Tool.BUNDLE:
            request: JobRequest = BundleInspectionJob(job_id, path, DependencyMappings(), True)
        elif tool is Tool.SKELETON:
            request = SkeletonInspectionJob(job_id, path, True)
        else:
            request = AtlasInspectionJob(job_id, path, True)
        submitted = self._submit_job(tool, request)
        if submitted is not None:
            self.status.setText("Validating output in background…")

    def _open_output(self, tool: Tool) -> None:
        path = self._outputs.get(tool)
        if path and path.exists():
            from PySide6.QtCore import QUrl
            from PySide6.QtGui import QDesktopServices

            location = path if path.is_dir() else path.parent
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(location)))

    def _open_in_viewer(self, tool: Tool) -> None:
        output = self._outputs.get(tool)
        if output is None or not output.exists():
            self._show_problem(
                "VIEWER_HANDOFF_UNAVAILABLE", "A successfully published output is required."
            )
            return
        bundle_id: str | None = None
        source: Path = output
        if tool is Tool.BUNDLE:
            if output.is_dir():
                report = self._last_bundle_result
                choices = list(report) if report else []
                if len(choices) == 1:
                    bundle_id = choices[0]
                elif choices:
                    selected, accepted = QInputDialog.getItem(
                        self, "Select logical bundle", "Bundle to preview", choices, 0, False
                    )
                    if accepted:
                        bundle_id = selected
                else:
                    self._show_problem(
                        "VIEWER_HANDOFF_UNAVAILABLE",
                        "No authoritative converted bundle identity is available.",
                    )
                    return
            else:
                bundle_id = self._last_bundle_selection
        elif tool is Tool.SKELETON:
            bundle_id = output.name
            source = output.parent
        else:
            source = output.parent
            candidates, _ = QFileDialog.getOpenFileName(
                self, "Select associated skeleton", str(source), "Spine skeletons (*.json *.skel)"
            )
            if candidates:
                bundle_id = Path(candidates).name
        if bundle_id is None:
            self._show_problem(
                "VIEWER_DEPENDENCY_REQUIRED",
                "Choose a complete skeleton asset set. An atlas alone does not contain "
                "a skeleton or animation.",
            )
            return
        self.viewer_page.load_selection(source, bundle_id)
        self.navigation.setCurrentRow(len(Tool))

    @Slot(JobResult)
    def _job_finished(self, result: JobResult) -> None:
        tool = self._job_tools.pop(result.job_id, None)
        if tool is None:
            return
        request = self._requests.pop(result.job_id, None)
        generation_row = self._request_generation.pop(result.job_id, None)
        validation_result = self._is_validation_request(request)
        if self._active.get(tool) == result.job_id:
            del self._active[tool]
        if generation_row is not None and generation_row[1] != self._generation[tool]:
            self._close_if_idle()
            return
        page = self.tool_pages[tool]
        page.cancel_button.setEnabled(False)
        value = result.value
        if isinstance(value, BundleInspectionResult):
            if validation_result:
                self.status.setText("Output validation passed")
                self._show_problem("VALIDATION_PASSED", f"Validated {self._outputs.get(tool, '')}")
                self._refresh_controls(tool)
                self._close_if_idle()
                return
            self._inspection = value.inspection
            self._populate_bundle(value.inspection)
        elif isinstance(value, SkeletonInspectionResult):
            if validation_result:
                self.status.setText("Output validation passed")
                self._show_problem("VALIDATION_PASSED", f"Validated {self._outputs.get(tool, '')}")
                self._refresh_controls(tool)
                self._close_if_idle()
                return
            self._skeleton = value.skeleton
            self._skeleton_capabilities = value.capabilities
            self._populate_skeleton(value.skeleton)
        elif isinstance(value, AtlasInspectionResult):
            if validation_result:
                self.status.setText("Output validation passed")
                self._show_problem("VALIDATION_PASSED", f"Validated {self._outputs.get(tool, '')}")
                self._refresh_controls(tool)
                self._close_if_idle()
                return
            self._atlas = value.atlas
            self._populate_atlas(value.atlas, self._source[tool])
        elif isinstance(value, SkeletonConversionResult):
            self.status.setText(f"Conversion published: {value.destination}")
            page.open_output_button.setEnabled(True)
            page.open_viewer_button.setEnabled(True)
            page.validate_button.setEnabled(True)
        elif isinstance(value, BundleConversionResult):
            self.status.setText(f"Bundle published: {value.destination}")
            page.open_output_button.setEnabled(True)
            page.open_viewer_button.setEnabled(True)
            self._last_bundle_result = tuple(value.bundle.report.selected_bundle_ids)
            self._last_bundle_selection = (
                self._last_bundle_result[0] if len(self._last_bundle_result) == 1 else None
            )
            page.validate_button.setEnabled(True)
        elif isinstance(value, AtlasConversionResult):
            self.status.setText(f"Atlas published: {value.destination}")
            page.open_output_button.setEnabled(True)
            page.open_viewer_button.setEnabled(True)
            page.validate_button.setEnabled(True)
        page.intake.hint.setText(f"Source: {self._source.get(tool, '')}")
        self._refresh_controls(tool)
        self._close_if_idle()

    @Slot(JobFailure)
    def _job_failed(self, failure: JobFailure) -> None:
        tool = self._job_tools.pop(failure.job_id, None)
        if tool is None:
            return
        request = self._requests.pop(failure.job_id, None)
        generation_row = self._request_generation.pop(failure.job_id, None)
        if self._active.get(tool) == failure.job_id:
            del self._active[tool]
        if generation_row is not None and generation_row[1] != self._generation[tool]:
            self._show_problem(
                failure.code, f"Earlier {tool.value} job {failure.job_id}: {failure.message}"
            )
            self._close_if_idle()
            return
        self.tool_pages[tool].cancel_button.setEnabled(False)
        self.status.setText("Job cancelled" if failure.cancelled else "Job failed")
        code = "OUTPUT_VALIDATION_FAILED" if self._is_validation_request(request) else failure.code
        self._show_problem(code, failure.message)
        self._refresh_controls(tool)
        self._close_if_idle()

    @Slot(JobProgress)
    def _job_progress(self, progress: JobProgress) -> None:
        if progress.job_id in self._job_tools:
            asset = f" · {progress.event.asset_id}" if progress.event.asset_id else ""
            self.status.setText(f"{progress.event.stage.value}{asset}")

    @Slot(UUID, JobState)
    def _job_state(self, job_id: UUID, state: JobState) -> None:
        if state is JobState.CANCELLATION_REQUESTED:
            self.status.setText("Cancellation requested; waiting for a safe backend boundary")

    @Slot(UUID)
    def _job_cleaned(self, _job_id: UUID) -> None:
        self._close_if_idle()

    def _populate_bundle(self, inspection: BundleInspection) -> None:
        page = self.tool_pages[Tool.BUNDLE]
        page.tree.clear()
        self.problems.clear()
        self.problems_toggle.setChecked(False)
        for bundle in inspection.manifest.bundles:
            item = QTreeWidgetItem(
                [
                    bundle.bundle_id,
                    "Logical bundle",
                    inspection.states[bundle.bundle_id].value,
                    ", ".join(bundle.versions),
                ]
            )
            item.setData(0, Qt.ItemDataRole.UserRole, "bundle")
            item.setData(0, Qt.ItemDataRole.UserRole + 1, bundle.bundle_id)
            page.tree.addTopLevelItem(item)
            for asset_path in (bundle.bundle_id, *bundle.atlases, *bundle.texture_pages):
                asset = next((a for a in inspection.manifest.assets if a.path == asset_path), None)
                if asset:
                    child = QTreeWidgetItem(
                        [
                            asset.path,
                            asset.kind.value,
                            asset.spine_version or "—",
                            str(asset.byte_size),
                        ]
                    )
                    child.setData(0, Qt.ItemDataRole.UserRole, "asset")
                    item.addChild(child)
        for diagnostic in inspection.manifest.diagnostics:
            self._show_problem(
                f"{diagnostic.severity.value.upper()} {diagnostic.code}", diagnostic.message
            )
        page.mapping_controls.setVisible(True)
        self._render_mapping_choices(inspection)
        page.format.clear()
        page.format.addItem("ZIP", PackageContainer.ZIP.value)
        page.format.addItem("Folder", PackageContainer.FOLDER.value)
        self.status.setText(f"Discovered {len(inspection.manifest.bundles)} logical bundles")
        self._refresh_controls(Tool.BUNDLE)

    def _populate_skeleton(self, skeleton: CanonicalSkeleton) -> None:
        page = self.tool_pages[Tool.SKELETON]
        page.tree.clear()
        for label, count in (
            ("Bones", len(skeleton.bones)),
            ("Slots", len(skeleton.slots)),
            ("Skins", len(skeleton.skins)),
            ("Animations", len(skeleton.animations)),
        ):
            page.tree.addTopLevelItem(QTreeWidgetItem([label, "Count", str(count), ""]))
        features = sorted(
            feature.value for feature in inspect_features(skeleton.semantic, skeleton.document)
        )
        page.tree.addTopLevelItem(
            QTreeWidgetItem(["Feature categories", "Detected", ", ".join(features), ""])
        )
        self.inspector_title.setText(f"Skeleton {skeleton.version}")
        self.inspector_details.setText(
            f"Format: {self._source[Tool.SKELETON].suffix.lstrip('.').upper()}\n"
            f"Bones: {len(skeleton.bones)}\nSlots: {len(skeleton.slots)}\n"
            f"Skins: {len(skeleton.skins)}\nAnimations: {len(skeleton.animations)}\n"
            f"Features: {', '.join(features)}"
        )
        page.target.blockSignals(True)
        page.target.clear()
        versions = [skeleton.version, *(c.target_version for c in self._skeleton_capabilities)]
        candidate_versions = [
            version
            for version in versions
            if version == skeleton.version
            or any(
                capability.target_version == version
                and (capability.qualification.qualified or page.experimental.isChecked())
                for capability in self._skeleton_capabilities
            )
        ]
        page.target.addItems(candidate_versions)
        page.target.setCurrentText(skeleton.version)
        page.target.blockSignals(False)
        self.status.setText(f"Inspected skeleton · Spine {skeleton.version}")
        self._refresh_controls(Tool.SKELETON)

    def _populate_atlas(self, atlas: CanonicalAtlas, source: Path) -> None:
        page = self.tool_pages[Tool.ATLAS]
        page.tree.clear()
        for index, atlas_page in enumerate(atlas.pages):
            page_item = QTreeWidgetItem([atlas_page.name, "Page", str(atlas_page.attributes), ""])
            page.tree.addTopLevelItem(page_item)
            for region, region_page in zip(atlas.regions, atlas.region_pages, strict=True):
                if index == region_page:
                    values = dict(region.attributes)
                    page_item.addChild(
                        QTreeWidgetItem(
                            [
                                region.name,
                                "Region",
                                f"rotate={values.get('rotate', 'false')} "
                                f"size={values.get('size', values.get('bounds', '—'))}",
                                str(values),
                            ]
                        )
                    )
        detected_versions: tuple[str, ...] = ()
        try:
            associated = self.services.inspect_bundle(source.parent)
            detected_versions = tuple(
                sorted(
                    {
                        version
                        for bundle in associated.manifest.bundles
                        if source.name in bundle.atlases
                        for version in bundle.versions
                    }
                )
            )
        except (OSError, ValueError):
            detected_versions = ()
        detected = detected_versions[0] if len(detected_versions) == 1 else None
        if detected in self.services.atlas_source_versions():
            page.version_policy.setCurrentText(detected)
        self.inspector_title.setText(
            f"Atlas · source patch detected from associated skeleton: {detected}"
            if detected is not None
            else "Atlas · exact source patch is not encoded independently"
        )
        self.inspector_details.setText(
            f"Pages: {len(atlas.pages)}\nRegions: {len(atlas.regions)}\n"
            +
            (
                f"Associated skeleton evidence: Spine {detected}."
                if detected is not None
                else (
                    "Source patch evidence is unavailable. Choose it when the conversion route "
                    "requires it."
                )
            )
            + " Texture images remain unchanged."
        )
        page.target.blockSignals(True)
        page.target.clear()
        selected_version = page.version_policy.currentText()
        self._atlas_version = (
            selected_version if selected_version in self.services.atlas_source_versions() else None
        )
        if self._atlas_version is not None:
            page.target.addItems(list(self.services.atlas_targets(self._atlas_version)))
        if self._atlas_version is None:
            page.target.clear()
        page.target.blockSignals(False)
        self.status.setText(
            "Atlas parsed; source patch detected from associated skeleton"
            if detected is not None
            else "Atlas parsed; source patch evidence is unavailable"
        )
        self._refresh_controls(Tool.ATLAS)

    def _render_mapping_choices(self, inspection: BundleInspection) -> None:
        page = self.tool_pages[Tool.BUNDLE]
        while self.tool_pages[Tool.BUNDLE].mapping_layout.count():
            item = self.tool_pages[Tool.BUNDLE].mapping_layout.takeAt(0)
            if item is None:
                continue
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        for diagnostic in inspection.manifest.diagnostics:
            if diagnostic.code not in {"AMBIGUOUS_ATLAS", "AMBIGUOUS_TEXTURE"}:
                continue
            if diagnostic.code == "AMBIGUOUS_ATLAS":
                candidates_value = diagnostic.context.get("atlases", ())
                if not isinstance(candidates_value, (list, tuple)):
                    continue
                candidates = tuple(value for value in candidates_value if isinstance(value, str))
                key = (diagnostic.path or "", "atlas")
            else:
                candidates_value = diagnostic.context.get("candidates", ())
                if not isinstance(candidates_value, (list, tuple)):
                    continue
                candidates = tuple(value for value in candidates_value if isinstance(value, str))
                requested = diagnostic.context.get("referenced_page")
                key = (diagnostic.path or "", requested if isinstance(requested, str) else "")
            if len(candidates) < 2:
                continue
            row = QHBoxLayout()
            row.addWidget(QLabel(f"{diagnostic.code}: {key[0]} / {key[1]}"))
            choice = QComboBox()
            choice.addItem("Choose candidate…", "")
            for candidate in candidates:
                choice.addItem(candidate, candidate)
            selected = (
                self._bundle_mappings.atlases.get(key[0])
                if diagnostic.code == "AMBIGUOUS_ATLAS"
                else self._bundle_mappings.textures.get(key)
            )
            if selected in candidates:
                choice.setCurrentIndex(candidates.index(selected) + 1)
            choice.currentTextChanged.connect(self._mapping_changed_callback(diagnostic.code, key))
            row.addWidget(choice, 1)
            page.mapping_layout.addLayout(row)

    def _mapping_changed_callback(self, code: str, key: tuple[str, str]) -> Callable[[str], None]:
        def update(value: str) -> None:
            self._mapping_changed(code, key, value)

        return update

    def _mapping_changed(self, code: str, key: tuple[str, str], value: str) -> None:
        if not value:
            return
        atlases = dict(self._bundle_mappings.atlases)
        textures = dict(self._bundle_mappings.textures)
        if code == "AMBIGUOUS_ATLAS":
            atlases[key[0]] = value
        else:
            textures[(key[0], key[1])] = value
        self._bundle_mappings = DependencyMappings(atlases, textures)
        source = self._source.get(Tool.BUNDLE)
        if source is not None:
            self._submit_inspection(Tool.BUNDLE, source, self._bundle_mappings)

    def _submit_inspection(
        self, tool: Tool, source: Path, mappings: DependencyMappings = DependencyMappings()
    ) -> None:
        previous = self._active.get(tool)
        if previous is not None:
            self.jobs.cancel(previous)
        self._generation[tool] += 1
        generation = self._generation[tool]
        if tool is Tool.BUNDLE:
            request: JobRequest = BundleInspectionJob(uuid4(), source, mappings)
        elif tool is Tool.SKELETON:
            request = SkeletonInspectionJob(uuid4(), source)
        else:
            request = AtlasInspectionJob(uuid4(), source)
        self._submit_job(tool, request, generation)

    def _submit_job(
        self, tool: Tool, request: JobRequest, generation: int | None = None
    ) -> UUID | None:
        try:
            self.jobs.submit(request)
        except (OSError, RuntimeError, ValueError) as exc:
            self._show_problem("JOB_SUBMISSION", str(exc))
            self._refresh_controls(tool)
            return None
        self._active[tool] = request.job_id
        self._job_tools[request.job_id] = tool
        self._requests[request.job_id] = request
        self._request_generation[request.job_id] = (
            tool,
            self._generation[tool] if generation is None else generation,
        )
        self._refresh_controls(tool)
        return request.job_id

    @staticmethod
    def _is_validation_request(request: JobRequest | None) -> bool:
        return (
            isinstance(
                request,
                (BundleInspectionJob, SkeletonInspectionJob, AtlasInspectionJob),
            )
            and request.output_validation
        )

    def _selection_changed(self, tool: Tool) -> None:
        page = self.tool_pages[tool]
        selected = page.tree.selectedItems()
        if tool is Tool.BUNDLE and selected and self._inspection:
            item = selected[0]
            label = item.text(0)
            bundle = next(
                (item for item in self._inspection.manifest.bundles if item.bundle_id == label),
                None,
            )
            if bundle:
                dependencies = "\n".join(
                    f"{dependency.status.value}: {dependency.requested} → "
                    f"{dependency.resolved or 'unresolved'}"
                    for dependency in bundle.dependencies
                )
                target_rows = self._inspection.targets.get(bundle.bundle_id, {})
                routes = "\n".join(
                    f"{version}: {'qualified' if row.qualification.qualified else 'restricted'} · "
                    f"{', '.join(row.qualification.unqualified_features)}"
                    for version, row in target_rows.items()
                )
                self.inspector_title.setText(bundle.bundle_id)
                self.inspector_details.setText(
                    f"State: {self._inspection.states[bundle.bundle_id].value}\n"
                    f"Skeleton: {bundle.bundle_id}\n"
                    f"Atlases: {', '.join(bundle.atlases) or 'missing'}\n"
                    f"Texture pages: {', '.join(bundle.texture_pages) or 'missing'}\n"
                    f"{dependencies}\n\nBackend routes:\n{routes}"
                )
        self._refresh_controls(tool)

    def _show_problem(self, code: str, message: str) -> None:
        entry = f"{code}: {message}"
        self.status.setText(entry)
        if entry not in self.problems.toPlainText().splitlines():
            self.problems.appendPlainText(entry)
        self.problems_toggle.setChecked(True)

    def _toggle_problems(self, expanded: bool) -> None:
        self.problems.setVisible(expanded)
        self.problems_toggle.setText("Hide problems" if expanded else "Show problems")

    def _close_if_idle(self) -> None:
        if self._closing and self.jobs.active_count == 0:
            self.close()

    @Slot()
    def _viewer_shutdown_finished(self) -> None:
        self._viewer_shutdown_complete = True
        if self._closing:
            QTimer.singleShot(0, self._close_if_idle)

    def closeEvent(self, event: QCloseEvent) -> None:
        self.jobs.stop_accepting()
        self.jobs.cancel_all()
        if self.jobs.active_count:
            self._closing = True
            self.status.setText("Shutdown pending: waiting for safe worker completion…")
            event.ignore()
            return
        if not self._viewer_shutdown_complete:
            self._closing = True
            self.status.setText("Closing viewer session and releasing WebGL resources…")
            if self.viewer_page.shutdown():
                self._viewer_shutdown_complete = True
                self.settings.set_window_size(self.size())
                event.accept()
                return
            event.ignore()
            return
        self.settings.set_window_size(self.size())
        event.accept()
