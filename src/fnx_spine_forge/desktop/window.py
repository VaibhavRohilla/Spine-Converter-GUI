"""Responsive desktop workspace for the three B5-A converters."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import assert_never
from uuid import UUID, uuid4

from PySide6.QtCore import QPoint, Qt, QTimer, Signal, Slot
from PySide6.QtGui import (
    QAction,
    QCloseEvent,
    QDragEnterEvent,
    QDropEvent,
    QImageReader,
    QKeySequence,
    QPixmap,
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
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..binary import BinaryCodecRegistry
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
from ..models import Asset, FileType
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

_THEME = {
    "app": "#0B0E13",
    "workspace": "#10151D",
    "panel": "#151B25",
    "border": "#293241",
    "text": "#F1F5F9",
    "muted": "#94A3B8",
    "accent": "#3B82F6",
    "success": "#22C55E",
    "warning": "#F59E0B",
    "error": "#EF4444",
}


def _build_stylesheet() -> str:
    app = _THEME["app"]
    panel = _THEME["panel"]
    field = _THEME["workspace"]
    border = _THEME["border"]
    text = _THEME["text"]
    muted = _THEME["muted"]
    accent = _THEME["accent"]
    return f"""
QWidget {{ background:{app}; color:{text}; font-size:13px; }}
QFrame#topbar, QFrame#sidebar, QFrame#inspector, QFrame#bottom {{ background:{panel}; }}
QLabel#brand {{font-size:18px;font-weight:700;color:{text}}} QLabel#muted {{color:{muted}}}
QLabel#title {{font-size:21px;font-weight:650;color:{text}}}
QPushButton {{background:{panel};border:1px solid {border};border-radius:7px;
              padding:9px 13px;min-height:22px}}
QPushButton:hover {{background:#202B3A}} QPushButton:disabled {{color:#64748B;background:{field}}}
QPushButton:focus, QComboBox:focus, QLineEdit:focus, QTreeWidget:focus {{
    border:1px solid {accent};
}}
QPushButton#primary {{background:#2563EB;color:white;font-weight:600}}
QPushButton#primary:disabled {{background:{field};color:#64748B}}
QTreeWidget,QPlainTextEdit,QTextEdit,QComboBox,QListWidget,QLineEdit {{
    background:{field};border:1px solid {border};border-radius:7px}}
QPlainTextEdit,QTextEdit {{padding:9px}} QComboBox,QLineEdit {{padding:7px 9px}}
QTreeWidget::item {{padding:5px}} QListWidget::item {{padding:10px 12px; margin:3px;}}
QListWidget::item:selected {{background:#1D3556;border-left:3px solid {accent};}}
QSplitter::handle {{background:{border}; width:3px;}}
"""


_STYLE = _build_stylesheet()


def _folder_asset_path(source_root: Path, asset_name: str) -> Path:
    root = source_root.resolve()
    path = (root / asset_name).resolve()
    if not path.is_relative_to(root):
        raise ValueError("Inspected asset path escapes its selected source folder")
    return path


def _bundle_output_path(path: str, container: PackageContainer) -> Path:
    destination = Path(path)
    if container is PackageContainer.ZIP and destination.suffix.lower() != ".zip":
        destination = destination.with_name(f"{destination.name}.zip")
    elif container is PackageContainer.FOLDER and destination.suffix.lower() == ".zip":
        destination = destination.with_suffix("")
    return destination


def _folder_output_path(parent: Path, folder_name: str) -> Path:
    name = folder_name.strip()
    invalid_characters = '<>:"|?*'
    reserved_names = {"CON", "PRN", "AUX", "NUL"} | {
        f"{prefix}{index}"
        for prefix in ("COM", "LPT")
        for index in range(1, 10)
    }
    if (
        not name
        or name in {".", ".."}
        or "/" in name
        or "\\" in name
        or any(character in invalid_characters or ord(character) < 32 for character in name)
        or name.endswith((".", " "))
        or name.split(".", maxsplit=1)[0].upper() in reserved_names
    ):
        raise ValueError("Enter one valid folder name, without a path or invalid characters.")
    return parent / name


def _bundle_output_dialog_options() -> QFileDialog.Option:
    return (
        QFileDialog.Option.DontUseNativeDialog
        | QFileDialog.Option.DontConfirmOverwrite
    )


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
        self.tree.setMaximumHeight(160)
        self.controls = QFrame()
        controls = QVBoxLayout(self.controls)
        row = QHBoxLayout()
        self.source_version = QLabel("Not inspected")
        self.source_version.setAccessibleName("Detected source Spine version")
        self.source_version.setObjectName("muted")
        self.source_format = QLabel("—")
        self.source_format.setAccessibleName("Detected source format")
        self.source_format.setObjectName("muted")
        self.target = QComboBox()
        self.target.setAccessibleName("Target Spine version")
        self.target.setEditable(False)
        self.version_policy = QComboBox()
        self.version_policy.setAccessibleName("Atlas source version")
        self.version_policy.setVisible(tool is Tool.ATLAS)
        if tool is Tool.ATLAS:
            self.version_policy.addItem("Not selected · inspect only", "")
            for version in DesktopServices.atlas_source_versions():
                self.version_policy.addItem(version, version)
        self.format = QComboBox()
        self.format.setAccessibleName("Output format")
        self.destination = QLabel("No output selected")
        self.destination.setObjectName("muted")
        self.destination.setWordWrap(True)
        self.destination.setMinimumWidth(120)
        self.output_button = QPushButton("Output…")
        row.addWidget(QLabel("Source version"))
        row.addWidget(self.source_version)
        self.source_format_label = QLabel("Source format")
        row.addWidget(self.source_format_label)
        row.addWidget(self.source_format)
        row.addWidget(QLabel("Target version"))
        row.addWidget(self.target)
        self.source_patch_label = QLabel("Source patch")
        self.source_patch_label.setVisible(tool is Tool.ATLAS)
        row.addWidget(self.source_patch_label)
        row.addWidget(self.version_policy)
        self.format_label = QLabel("Format")
        row.addWidget(self.format_label)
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
        self.validate_button = QPushButton("Validate output")
        self.validate_button.setToolTip("Validate an output file or folder after conversion.")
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
        self.controls.setMaximumHeight(170)
        self.experimental.setVisible(True)
        self.source_risk.setVisible(tool is not Tool.ATLAS)
        self.format.setVisible(tool is not Tool.ATLAS)
        self.format_label.setVisible(tool is not Tool.ATLAS)
        self.version_policy.setVisible(tool is Tool.ATLAS)
        self.source_format_label.setVisible(tool is not Tool.ATLAS)
        self.source_format.setVisible(tool is not Tool.ATLAS)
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
        self.mapping_scroll.setMaximumHeight(90)
        self.mapping_scroll.setVisible(False)
        self.asset_list = QListWidget()
        self.asset_list.setMinimumWidth(180)
        self.asset_list.setAccessibleName("Discovered assets")
        self.asset_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.preview_label = QLabel("Select an asset to preview")
        self.preview_label.setObjectName("muted")
        self.preview_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_label.setMinimumHeight(200)
        self.preview_label.setScaledContents(False)
        self.preview_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        preview_panel = QWidget()
        preview_layout = QVBoxLayout(preview_panel)
        preview_layout.addWidget(self.preview_label, 1)
        self.preview_path: Path | None = None
        self.preview_pixmap: QPixmap | None = None
        self.fit_button = QPushButton("Fit preview")
        self.fit_button.setMaximumWidth(120)
        preview_layout.addWidget(self.fit_button, 0, Qt.AlignmentFlag.AlignRight)
        self.asset_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.asset_splitter.addWidget(self.asset_list)
        self.asset_splitter.addWidget(preview_panel)
        self.asset_splitter.setStretchFactor(0, 1)
        self.asset_splitter.setStretchFactor(1, 3)
        layout.addWidget(self.asset_splitter, 1)
        self.details_toggle = QToolButton()
        self.details_toggle.setText("Show metadata and conversion options")
        self.details_toggle.setCheckable(True)
        details = QWidget()
        details_layout = QVBoxLayout(details)
        details_layout.setContentsMargins(0, 0, 0, 0)
        details_layout.addWidget(self.tree)
        details_layout.addWidget(self.mapping_scroll)
        details_layout.addWidget(self.controls)
        details.setVisible(False)
        self.details_toggle.toggled.connect(details.setVisible)
        self.details_toggle.toggled.connect(self._details_toggled)
        layout.addWidget(self.details_toggle)
        layout.addWidget(details)

    @Slot(bool)
    def _details_toggled(self, visible: bool) -> None:
        self.details_toggle.setText(
            "Hide metadata and conversion options"
            if visible
            else "Show metadata and conversion options"
        )


class MainWindow(QMainWindow):
    def __init__(self, service: DesktopServices | None = None) -> None:
        super().__init__()
        self.settings = ApplicationSettings()
        self.services = service or DesktopServices()
        self.jobs = JobController(self.services, self)
        self._active: dict[Tool, UUID] = {}
        self._job_tools: dict[UUID, Tool] = {}
        self._source: dict[Tool, Path] = {}
        self._asset_paths: dict[int, Path] = {}
        self._asset_kinds: dict[int, FileType] = {}
        self._tree_item_kinds: dict[int, str] = {}
        self._tree_bundle_ids: dict[int, str] = {}
        self._viewer_source: Path | None = None
        self._viewer_generation = 0
        self._atlas_page_index = 0
        self._selected_targets: dict[Tool, str] = {}
        self._outputs: dict[Tool, Path] = {}
        self._success_output: Path | None = None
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
        self._target_bundle_selection: tuple[str, ...] = ()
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
        self.viewer_page.assetOpened.connect(self._viewer_asset_opened)
        self.navigation.currentRowChanged.connect(self.pages.setCurrentIndex)
        self.navigation.currentRowChanged.connect(self._navigation_changed)
        self.navigation.setCurrentRow(0)
        body.addWidget(self.navigation)
        body.addWidget(self.pages, 1)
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
        layout.addLayout(body, 1)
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
        self.success_banner = QFrame()
        self.success_banner.setObjectName("successBanner")
        success_layout = QHBoxLayout(self.success_banner)
        self.success_message = QLabel("Conversion completed")
        self.success_message.setStyleSheet(f"color:{_THEME['success']}; font-weight:600")
        self.success_destination = QLabel("")
        self.success_destination.setObjectName("muted")
        self.open_success = QPushButton("Open Output")
        self.reveal_success = QPushButton("Reveal in Finder")
        self.close_success = QToolButton()
        self.close_success.setText("×")
        for widget in (
            self.success_message,
            self.success_destination,
            self.open_success,
            self.reveal_success,
            self.close_success,
        ):
            success_layout.addWidget(widget)
        self.open_success.clicked.connect(self._open_success_output)
        self.reveal_success.clicked.connect(self._reveal_success_output)
        self.close_success.clicked.connect(self.success_banner.hide)
        self.success_banner.hide()
        layout.addWidget(self.success_banner)
        self.setCentralWidget(root)
        for tool, page in self.tool_pages.items():
            page.asset_list.itemDoubleClicked.connect(self._item_callback(tool))
            page.asset_list.currentItemChanged.connect(self._asset_selection_callback(tool))
            page.asset_list.customContextMenuRequested.connect(self._asset_context_callback(tool))
            page.fit_button.clicked.connect(self._fit_callback(tool))
            page.intake.open_button.clicked.connect(self._button_callback(self._open, tool))
            page.intake.folder_button.clicked.connect(
                self._button_callback(self._open_folder, tool)
            )
            page.intake.dropped.connect(self._path_callback(tool))
            page.target.currentTextChanged.connect(self._text_callback(tool))
            page.target.currentIndexChanged.connect(self._target_changed_callback(tool))
            page.format.currentTextChanged.connect(self._format_changed_callback(tool))
            page.experimental.toggled.connect(self._authorization_callback(tool))
            page.source_risk.toggled.connect(self._authorization_callback(tool))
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
        index = self.navigation.currentRow()
        if 0 <= index < len(Tool):
            self._fit_preview(tuple(Tool)[index])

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
        self._viewer_generation += 1
        self._viewer_source = Path(path)
        self.source_label.setText(path)
        self.source_label.setToolTip(path)
        self.inspector_title.setText(f"Viewer asset · {Path(path).name}")
        self.inspector_details.setText(
            f"Active Viewer session asset:\n{path}\n\n"
            "Converter inspection remains scoped to its selected source."
        )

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
        def invoke(text: str) -> None:
            self._selected_targets[tool] = text
            if tool is Tool.SKELETON:
                self._refresh_skeleton_formats()
            self._refresh_controls(tool)

        return invoke

    def _refresh_skeleton_formats(self) -> None:
        if self._skeleton is None:
            return
        page = self.tool_pages[Tool.SKELETON]
        selected_format = page.format.currentText()
        formats = self.services.skeleton_output_formats(
            self._skeleton,
            self._selected_target(Tool.SKELETON),
            experimental=page.experimental.isChecked(),
        )
        if not formats and self.services.skeletons.planner.structural_plan(
            self._skeleton.version, self._selected_target(Tool.SKELETON)
        ).route:
            # Output encoding availability is separate from route qualification.
            # Show JSON when an exact structural route exists; authorization still
            # gates Convert in _refresh_controls and _convert.
            formats = (SkeletonFormat.JSON,)
        page.format.blockSignals(True)
        page.format.clear()
        page.format.addItems([output_format.value for output_format in formats])
        if not formats and self._selected_target(Tool.SKELETON) == self._skeleton.version:
            page.format.addItem(SkeletonFormat.JSON.value)
            if any(
                capability.version == self._skeleton.version and capability.encode
                for capability in BinaryCodecRegistry().capabilities()
            ):
                page.format.addItem(SkeletonFormat.BINARY.value)
        if selected_format in [page.format.itemText(i) for i in range(page.format.count())]:
            page.format.setCurrentText(selected_format)
        elif page.format.count():
            page.format.setCurrentIndex(0)
        page.format.blockSignals(False)

    def _format_changed_callback(self, tool: Tool) -> Callable[[str], None]:
        def invoke(_format: str) -> None:
            if tool is Tool.BUNDLE:
                output = self._outputs.get(tool)
                if output is not None:
                    container = (
                        PackageContainer.FOLDER
                        if self.tool_pages[tool].format.currentText().lower()
                        == PackageContainer.FOLDER.value
                        else PackageContainer.ZIP
                    )
                    normalized = _bundle_output_path(str(output), container)
                    self._outputs[tool] = normalized
                    page = self.tool_pages[tool]
                    page.destination.setText(str(normalized))
                    page.destination.setToolTip(str(normalized))
            self._refresh_controls(tool)

        return invoke

    def _target_changed_callback(self, tool: Tool) -> Callable[[int], None]:
        def invoke(index: int) -> None:
            page = self.tool_pages[tool]
            value = page.target.itemText(index) if index >= 0 else ""
            if value:
                self._selected_targets[tool] = value
            if tool is Tool.SKELETON:
                self._refresh_skeleton_formats()
            self._refresh_controls(tool)

        return invoke

    def _selected_target(self, tool: Tool) -> str:
        return self._selected_targets.get(tool, "")

    def _authorization_callback(self, tool: Tool) -> Callable[[bool], None]:
        def refresh(_authorized: bool) -> None:
            if tool is Tool.ATLAS:
                self._refresh_target_candidates(tool)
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
        self._refresh_target_candidates(Tool.ATLAS)
        self._refresh_controls(Tool.ATLAS)

    def _selection_callback(self, tool: Tool) -> Callable[[], None]:
        def invoke() -> None:
            self._selection_changed(tool)

        return invoke

    def _fit_callback(self, tool: Tool) -> Callable[[bool], None]:
        def fit(_checked: bool = False) -> None:
            self._fit_preview(tool)

        return fit

    def _item_callback(self, tool: Tool) -> Callable[[QListWidgetItem], None]:
        def invoke(item: QListWidgetItem) -> None:
            path = self._asset_paths.get(id(item))
            if path is None:
                return
            suffix = path.suffix.lower()
            if suffix in {".png", ".jpg", ".jpeg", ".webp"}:
                self._preview_image(path, tool)
            elif suffix == ".atlas":
                self.inspector_title.setText(path.name)
                self.inspector_details.setText(
                    "Atlas asset in this bundle. Choose Atlas Converter in navigation "
                    "to inspect or convert the atlas independently."
                )
            elif suffix in {".json", ".skel"}:
                self.inspector_title.setText(path.name)
                self.inspector_details.setText(
                    "Skeleton asset · "
                    f"{self._asset_kinds.get(id(item), FileType.SKELETON_JSON).value}\n"
                    f"{path}\nDouble-clicking keeps this asset bundle in Bundle Converter."
                )

        return invoke

    def _navigate_callback(self, index: int) -> Callable[[bool], None]:
        def invoke(_checked: bool = False) -> None:
            self.navigation.setCurrentRow(index)

        return invoke

    def _open(self, tool: Tool) -> None:
        if tool is Tool.BUNDLE:
            paths, _ = QFileDialog.getOpenFileNames(
                self,
                "Open assets",
                "",
                "Supported assets (*.zip *.json *.skel *.atlas *.png *.jpg *.jpeg *.webp);;"
                "Spine skeletons (*.json *.skel);;Atlas files (*.atlas);;"
                "Images (*.png *.jpg *.jpeg *.webp);;ZIP archives (*.zip)",
            )
            if paths:
                self._open_bundle_selection(tuple(Path(value) for value in paths))
            return
        elif tool is Tool.SKELETON:
            path, _ = QFileDialog.getOpenFileName(
                self,
                "Open skeleton",
                "",
                "Spine skeletons (*.json *.skel);;JSON skeleton (*.json);;Binary skeleton (*.skel)",
            )
        elif tool is Tool.ATLAS:
            path, _ = QFileDialog.getOpenFileName(
                self, "Open atlas", "", "Atlas files (*.atlas *.atlas.txt)"
            )
        else:
            assert_never(tool)
        if path:
            self._load_source(tool, path)

    def _open_bundle_selection(self, paths: tuple[Path, ...]) -> None:
        """Load a selected bundle or asset set into the Bundle Converter."""
        if not paths:
            return
        bundles = tuple(path for path in paths if path.is_dir() or path.suffix.lower() == ".zip")
        if bundles:
            if len(bundles) != 1 or len(paths) != 1:
                self._show_problem(
                    "MIXED_BUNDLE_SELECTION",
                    "Select one folder or ZIP at a time, or select source asset files together.",
                )
                return
            self._load_source(Tool.BUNDLE, str(bundles[0]))
            self.navigation.setCurrentRow(list(Tool).index(Tool.BUNDLE))
            return

        supported = {".json", ".skel", ".atlas", ".txt", ".png", ".jpg", ".jpeg", ".webp"}
        invalid = tuple(path for path in paths if path.suffix.lower() not in supported)
        if invalid:
            self._show_problem(
                "UNSUPPORTED_SELECTION",
                "Every selected file must be a Spine skeleton, atlas, or supported texture image.",
            )
            return

        roots = {path.resolve().parent for path in paths}
        if len(roots) != 1 or any(not path.is_file() for path in paths):
            self._show_problem(
                "INVALID_ASSET_SET",
                "Select readable files from one folder so relative dependencies stay together.",
            )
            return

        self._load_source(Tool.BUNDLE, str(next(iter(roots))))
        self.navigation.setCurrentRow(list(Tool).index(Tool.BUNDLE))

    def _open_folder(self, tool: Tool) -> None:
        path = QFileDialog.getExistingDirectory(self, "Open source folder")
        if path:
            self._load_source(tool, path)

    def _load_source(self, tool: Tool, source: str) -> None:
        path = Path(source)
        if path.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}:
            self._preview_image(path, tool)
            return
        if tool is Tool.BUNDLE:
            if not path.exists() or not (path.is_dir() or path.suffix.lower() == ".zip"):
                self._show_problem("INVALID_SOURCE", "Choose a readable folder or ZIP archive.")
                return
        elif not path.is_file():
            self._show_problem("INVALID_SOURCE", "Choose a readable source file.")
            return
        if self._source.get(tool) != path:
            self._reset_inspection(tool)
            self._selected_targets.pop(tool, None)
            self.tool_pages[tool].experimental.setChecked(False)
            self.tool_pages[tool].source_risk.setChecked(False)
        self._source[tool] = path
        self.tool_pages[tool].source_version.setText("Inspecting…")
        self.tool_pages[tool].source_format.setText(path.suffix.lstrip(".").upper() or "Folder")
        self.source_label.setText(str(path))
        self.source_label.setToolTip(str(path))
        self.status.setText("Inspecting source in background…")
        self.problems.clear()
        self.problems_toggle.setChecked(False)
        self.tool_pages[tool].tree.clear()
        self._submit_inspection(tool, path, self._bundle_mappings)
        self._refresh_controls(tool)

    def _populate_asset_explorer(self, inspection: BundleInspection) -> None:
        page = self.tool_pages[Tool.BUNDLE]
        page.asset_list.clear()
        self._asset_paths.clear()
        self._asset_kinds.clear()
        source = self._source.get(Tool.BUNDLE)
        source_root = source.resolve() if source is not None and source.is_dir() else None
        for asset in inspection.manifest.assets:
            item = QListWidgetItem(self._asset_label(asset))
            asset_path = Path(asset.path)
            if source_root is not None:
                asset_path = _folder_asset_path(source_root, asset.path)
            self._asset_paths[id(item)] = asset_path
            self._asset_kinds[id(item)] = asset.kind
            item.setToolTip(
                f"{asset.kind.value} · {asset.byte_size:,} bytes · "
                f"Spine {asset.spine_version or 'version unavailable'} · {asset.path}"
            )
            page.asset_list.addItem(item)

    @staticmethod
    def _asset_label(asset: Asset) -> str:
        icon = {
            FileType.SKELETON_JSON: "◈",
            FileType.SKELETON_BINARY: "◈",
            FileType.ATLAS: "▦",
            FileType.TEXTURE: "▧",
        }.get(asset.kind, "·")
        return f"{icon}  {asset.filename or Path(asset.path).name}  ·  {asset.kind.value}"

    def _open_asset_item(self, item: QListWidgetItem) -> None:
        path = self._asset_paths.get(id(item))
        if path is None:
            return
        suffix = path.suffix.lower()
        if suffix in {".png", ".jpg", ".jpeg", ".webp"}:
            self._preview_image(path, Tool.BUNDLE)
        elif suffix == ".atlas":
            self.inspector_title.setText(path.name)
            self.inspector_details.setText(
                "Atlas asset in this bundle. Choose Atlas Converter in navigation "
                "to inspect or convert the atlas independently."
            )
        elif suffix in {".json", ".skel"}:
            self.inspector_title.setText(path.name)
            self.inspector_details.setText(
                "Skeleton asset in this bundle. Choose Skeleton Converter in navigation "
                "to inspect or convert the skeleton independently."
            )

    def _preview_image(self, path: Path, tool: Tool) -> None:
        page = self.tool_pages[tool]
        reader = QImageReader(str(path))
        image = reader.read()
        if image.isNull():
            self._show_problem("IMAGE_DECODE_FAILED", reader.errorString())
            page.preview_label.setText(f"Could not decode {path.name}: {reader.errorString()}")
            return
        page.preview_path = path
        page.preview_pixmap = QPixmap(image)
        self._fit_preview(tool)
        fmt = reader.format().toStdString().upper()
        page.preview_label.setToolTip(
            f"{image.width()} × {image.height()} · {fmt} · "
            f"{path.stat().st_size:,} bytes · alpha {'yes' if image.hasAlphaChannel() else 'no'}"
        )
        page.preview_label.setAccessibleName(page.preview_label.toolTip())
        self.inspector_title.setText(path.name)
        self.inspector_details.setText(page.preview_label.toolTip())
        self.source_label.setText(str(path))
        self.status.setText(f"Image preview · {path.name}")

    def _fit_preview(self, tool: Tool) -> None:
        pixmap = self.tool_pages[tool].preview_pixmap
        if pixmap is None:
            return
        label = self.tool_pages[tool].preview_label
        label.setPixmap(
            pixmap.scaled(
                label.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )

    def _open_success_output(self) -> None:
        path = self._success_output
        if path is None or not path.exists():
            return
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices

        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def _reveal_success_output(self) -> None:
        path = self._success_output
        if path is None or not path.exists():
            return
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices

        location = path if path.is_dir() else path.parent
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(location)))

    def _show_conversion_success(self, output: Path, description: str) -> None:
        self._success_output = output
        self.success_message.setText("Conversion completed")
        self.success_destination.setText(description)
        self.success_destination.setToolTip(str(output))
        self.success_banner.show()

    def _asset_selection_callback(
        self, tool: Tool
    ) -> Callable[[QListWidgetItem | None, QListWidgetItem | None], None]:
        def selected(current: QListWidgetItem | None, _previous: QListWidgetItem | None) -> None:
            if current is None:
                return
            path_value = self._asset_paths.get(id(current))
            asset_kind = self._asset_kinds.get(id(current))
            if path_value is None or asset_kind is None:
                return
            if asset_kind is FileType.TEXTURE:
                self._preview_image(path_value, tool)
            elif asset_kind is FileType.ATLAS:
                self._preview_atlas_page(path_value, Tool.BUNDLE)
            elif asset_kind in {FileType.SKELETON_JSON, FileType.SKELETON_BINARY}:
                self.inspector_title.setText(path_value.name)
                self.inspector_details.setText(
                    f"Skeleton asset · {asset_kind.value}\n{path_value}\n"
                    "Double-click to inspect conversion metadata or open it in Viewer."
                )

        return selected

    def _preview_atlas_page(self, atlas_path: Path, tool: Tool) -> None:
        if self._atlas is None or self._source.get(Tool.ATLAS) != atlas_path:
            try:
                atlas = self.services.inspect_atlas(atlas_path)
            except (OSError, ValueError, UnicodeError) as exc:
                self._show_problem("ATLAS_INSPECTION_FAILED", str(exc))
                return
            if not atlas.pages:
                self._show_problem("ATLAS_NO_PAGES", f"Atlas has no pages: {atlas_path}")
                return
            page_index = min(self._atlas_page_index, len(atlas.pages) - 1)
            image_path = atlas_path.parent / atlas.pages[page_index].name
            if not image_path.is_file():
                self._show_problem(
                    "ATLAS_PAGE_MISSING", f"Atlas page image is missing: {image_path}"
                )
                return
            self._preview_image(image_path, tool)
            self.inspector_title.setText(f"Atlas page · {atlas.pages[page_index].name}")
            self.inspector_details.setText(
                f"Atlas: {atlas_path.name}\nPage {page_index + 1} of {len(atlas.pages)}\n"
                f"Regions: {sum(index == page_index for index in atlas.region_pages)}"
            )
            return
        if not self._atlas.pages:
            self._show_problem("ATLAS_NO_PAGES", f"Atlas has no pages: {atlas_path}")
            return
        page_index = min(self._atlas_page_index, len(self._atlas.pages) - 1)
        image_path = atlas_path.parent / self._atlas.pages[page_index].name
        if image_path.is_file():
            self._preview_image(image_path, tool)
            self.inspector_title.setText(f"Atlas page · {self._atlas.pages[page_index].name}")
            self.inspector_details.setText(
                f"Atlas: {atlas_path.name}\nPage {page_index + 1} of {len(self._atlas.pages)}\n"
                f"Regions: {sum(index == page_index for index in self._atlas.region_pages)}"
            )
        else:
            self._show_problem("ATLAS_PAGE_MISSING", f"Atlas page image is missing: {image_path}")

    def _asset_context_callback(self, tool: Tool) -> Callable[[QPoint], None]:
        def show(position: QPoint) -> None:
            menu = QMenu(self)
            preview = menu.addAction("Preview")
            inspect = menu.addAction("Inspect / open")
            selected = menu.exec(self.tool_pages[tool].asset_list.mapToGlobal(position))
            item = self.tool_pages[tool].asset_list.currentItem()
            if item is not None and selected is preview:
                self._asset_selection_callback(tool)(item, None)
            elif item is not None and selected is inspect:
                self._item_callback(tool)(item)

        return show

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
            page.mapping_scroll.setVisible(False)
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
            page.version_policy.setEnabled(True)
            page.version_policy.setVisible(True)
            page.source_patch_label.setVisible(True)
            page.version_policy.setCurrentIndex(0)
            page.target.clear()
            self._selected_targets.pop(tool, None)
            self.inspector_title.setText("INSPECTOR")
            self.inspector_details.setText("Inspecting atlas pages and regions…")
        else:
            assert_never(tool)

    def _choose_output(self, tool: Tool) -> None:
        page = self.tool_pages[tool]
        if tool is Tool.BUNDLE:
            container = page.format.currentText().lower()
            if container == PackageContainer.FOLDER.value:
                parent = QFileDialog.getExistingDirectory(
                    self, "Choose parent folder for export"
                )
                if not parent:
                    return
                folder_name, accepted = QInputDialog.getText(
                    self, "Name export folder", "New folder name:", text="converted"
                )
                if not accepted:
                    return
                try:
                    output = _folder_output_path(Path(parent), folder_name)
                except ValueError as exc:
                    self._show_problem("INVALID_OUTPUT_NAME", str(exc))
                    return
                path = str(output)
            else:
                path, _ = QFileDialog.getSaveFileName(
                    self,
                    "Choose output ZIP",
                    "converted.zip",
                    "ZIP archives (*.zip)",
                    options=_bundle_output_dialog_options(),
                )
                if path:
                    path = str(_bundle_output_path(path, PackageContainer.ZIP))
        else:
            suffix = ".atlas"
            if tool is Tool.SKELETON:
                suffix = (
                    ".skel" if page.format.currentText() == SkeletonFormat.BINARY.value else ".json"
                )
            path, _ = QFileDialog.getSaveFileName(self, "Choose output", f"converted{suffix}")
        if path:
            output = Path(path)
            if output.exists():
                self._show_problem(
                    "OUTPUT_EXISTS",
                    f"The destination already exists. Choose a new output path: {output}",
                )
                return
            self._outputs[tool] = output
            page.open_viewer_button.setEnabled(False)
            page.destination.setText(str(output))
            page.destination.setToolTip(str(output))
            page.validate_button.setEnabled(output.exists())
            self._refresh_controls(tool)

    def _refresh_controls(self, tool: Tool) -> None:
        page = self.tool_pages[tool]
        source = self._source.get(tool)
        target = self._selected_targets.get(tool, "")
        qualified = False
        route_available = False
        source_risk_required = False
        if tool is Tool.BUNDLE and self._inspection is not None:
            selected: list[str] = [
                self._tree_bundle_ids[id(item)]
                for item in page.tree.selectedItems()
                if id(item) in self._tree_bundle_ids
            ]
            if not selected:
                selected = [
                    bundle.bundle_id
                    for bundle in self._inspection.manifest.bundles
                    if self._inspection.states[bundle.bundle_id] is BundleState.READY
                ][:1]
            selection_key = tuple(selected)
            if selection_key != self._target_bundle_selection:
                self._target_bundle_selection = selection_key
                self._refresh_target_candidates(Tool.BUNDLE)
                target = self._selected_targets.get(tool, "")
            qualified = bool(selected) and all(
                (row := self._inspection.targets.get(bundle, {}).get(target)) is not None
                and row.qualification.qualified
                for bundle in selected
            )
            route_available = bool(selected) and all(
                (row := self._inspection.targets.get(bundle, {}).get(target)) is not None
                and bool(row.route)
                for bundle in selected
            )
            source_risk_required = bool(selected) and any(
                (row := self._inspection.targets.get(bundle, {}).get(target)) is not None
                and row.source_risk_authorization_required
                for bundle in selected
            )
        elif tool is Tool.SKELETON and self._skeleton is not None:
            capability = self._skeleton_capabilities
            qualified = target == self._skeleton.version or any(
                entry.target_version == target and entry.qualification.qualified
                for entry in capability
            )
            route_available = target == self._skeleton.version or (
                self._skeleton is not None
                and bool(
                    self.services.skeletons.planner.structural_plan(
                        self._skeleton.version, target
                    ).route
                )
            )
        elif tool is Tool.ATLAS and self._atlas is not None and self._atlas_version:
            atlas_capability = self.services.atlas_capability(self._atlas_version, target)
            qualified = atlas_capability.qualification.qualified
            route_available = target in self.services.atlas_targets(self._atlas_version)
        unresolved = False
        if tool is Tool.BUNDLE and self._inspection is not None:
            chosen_ids = [
                self._tree_bundle_ids[id(item)]
                for item in page.tree.selectedItems()
                if id(item) in self._tree_bundle_ids
            ]
            explicitly_selected = bool(chosen_ids)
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
            # A visible invalid logical bundle must never inherit an implicit READY selection.
            if explicitly_selected and unresolved:
                qualified = False
                route_available = False
        structurally_authorized = qualified or (
            page.experimental.isChecked() and route_available
        )
        source_risk_authorized = not source_risk_required or page.source_risk.isChecked()
        authorized = structurally_authorized and source_risk_authorized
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
                output.suffix.lower() != ".zip"
                if container_value == PackageContainer.FOLDER.value
                else output.suffix.lower() == ".zip"
            )
        destination_available = output is not None and not output.exists()
        format_available = tool is not Tool.SKELETON or bool(
            page.format.currentData() or page.format.currentText()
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
            and destination_available
            and authorized
            and bool(target)
            and extension_matches
            and format_available
            and tool not in self._active
            and not unresolved
            and self.jobs.accepting
        )
        blocked_reasons: list[str] = []
        if source is None:
            blocked_reasons.append("Choose a source first.")
        if not inspected:
            blocked_reasons.append("Wait for source inspection to finish.")
        if not target:
            blocked_reasons.append("Select a target version.")
        if output is None:
            blocked_reasons.append("Choose an output destination.")
        elif output.exists():
            blocked_reasons.append("The output destination already exists; choose a new name.")
        if not extension_matches:
            blocked_reasons.append("Choose an output destination that matches the selected format.")
        if not format_available:
            blocked_reasons.append("No output format is available for this skeleton route.")
        if not qualified and not (page.experimental.isChecked() and route_available):
            blocked_reasons.append("Authorize experimental structural conversion for this route.")
        if source_risk_required and not page.source_risk.isChecked():
            blocked_reasons.append("Authorize the known source export risk.")
        if unresolved:
            blocked_reasons.append("Resolve the selected bundle dependencies first.")
        page.convert_button.setToolTip("\n".join(blocked_reasons))

    def _refresh_target_candidates(self, tool: Tool) -> None:
        """Render backend candidates without replacing a user's selected target."""
        page = self.tool_pages[tool]
        selected = self._selected_targets.get(tool, "")
        candidates: list[tuple[str, str, bool]] = []
        if tool is Tool.BUNDLE and self._inspection is not None:
            versions = sorted({v for rows in self._inspection.targets.values() for v in rows})
            for version in versions:
                selected_ids = [
                    bundle_id
                    for item in page.tree.selectedItems()
                    if (bundle_id := item.text(0)) in self._inspection.targets
                ]
                if not selected_ids:
                    selected_ids = [
                        bundle.bundle_id
                        for bundle in self._inspection.manifest.bundles
                        if self._inspection.states[bundle.bundle_id] is BundleState.READY
                    ][:1]
                matching = [
                    targets[version]
                    for bundle_id, targets in self._inspection.targets.items()
                    if bundle_id in selected_ids and version in targets
                ]
                qualified = bool(matching) and all(row.qualification.qualified for row in matching)
                executable = bool(matching) and all(bool(row.route) for row in matching)
                diagnostics: list[str] = []
                for row in matching:
                    for diagnostic in row.qualification.missing_evidence:
                        if diagnostic not in diagnostics:
                            diagnostics.append(diagnostic)
                reason = "Qualified" if qualified else "; ".join(diagnostics)
                if not reason:
                    reason = (
                        "Registered route requires experimental authorization"
                        if executable
                        else "No registered route for selected source"
                    )
                candidates.append(
                    (version, reason, qualified or (page.experimental.isChecked() and executable))
                )
        elif tool is Tool.SKELETON and self._skeleton is not None:
            candidates.append((self._skeleton.version, "Same-version serialization", True))
            for capability in self._skeleton_capabilities:
                q = capability.qualification
                reason = "Qualified" if q.qualified else "; ".join(q.missing_evidence)
                if not reason:
                    reason = "Registered route requires experimental authorization"
                candidates.append(
                    (
                        capability.target_version,
                        reason,
                        q.qualified or page.experimental.isChecked(),
                    )
                )
        elif tool is Tool.ATLAS and self._atlas is not None:
            source_versions = (
                (self._atlas_version,)
                if self._atlas_version is not None
                else self.services.atlas_source_versions()
            )
            by_target: dict[str, tuple[str, bool]] = {}
            for source_version in source_versions:
                for version in self.services.atlas_targets(source_version):
                    if self._atlas_version is None:
                        by_target[version] = (
                            "Source version evidence required to qualify this route",
                            False,
                        )
                        continue
                    capability = self.services.atlas_capability(source_version, version)
                    q = capability.qualification
                    reason = "Qualified" if q.qualified else "; ".join(q.missing_evidence)
                    if not reason:
                        reason = "Registered route requires experimental authorization"
                    enabled = q.qualified or page.experimental.isChecked()
                    previous = by_target.get(version)
                    if previous is None or (enabled and not previous[1]):
                        by_target[version] = (reason, enabled)
            candidates.extend(
                (version, reason, enabled)
                for version, (reason, enabled) in sorted(by_target.items())
            )
        page.target.blockSignals(True)
        page.target.clear()
        for version, reason, enabled in candidates:
            status = (
                "Qualified"
                if reason == "Qualified"
                else "Experimental"
                if enabled
                else "Unavailable"
            )
            page.target.addItem(version)
            index = page.target.count() - 1
            page.target.setItemData(index, version, Qt.ItemDataRole.UserRole)
            page.target.setItemData(index, f"{status}: {reason}", Qt.ItemDataRole.ToolTipRole)
        selected_index = next(
            (i for i in range(page.target.count()) if page.target.itemText(i) == selected), -1
        )
        has_selectable_candidate = any(enabled for _, _, enabled in candidates)
        if selected_index >= 0:
            page.target.setCurrentIndex(selected_index)
            self._selected_targets[tool] = selected
        elif page.target.count() and not selected and has_selectable_candidate:
            page.target.setCurrentIndex(0)
            self._selected_targets[tool] = page.target.currentText()
        else:
            # Keep the requested value across transient candidate refreshes. It remains visibly
            # selected (as an unavailable item) so the route blocker is actionable and explicit.
            if selected:
                page.target.addItem(selected)
                page.target.setItemData(page.target.count() - 1, selected, Qt.ItemDataRole.UserRole)
                page.target.setItemData(
                    page.target.count() - 1,
                    "Unavailable for the current source or selection; choose another route.",
                    Qt.ItemDataRole.ToolTipRole,
                )
                page.target.setCurrentIndex(page.target.count() - 1)
            else:
                page.target.setCurrentIndex(-1)
        page.target.blockSignals(False)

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
        target = self._selected_target(tool)
        if not target:
            self._show_problem("TARGET_REQUIRED", "Select an available destination version.")
            return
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
            source_risk_required = False
            if self._inspection is not None:
                source_risk_required = any(
                    (row := self._inspection.targets.get(bundle, {}).get(target)) is not None
                    and row.source_risk_authorization_required
                    for bundle in selected
                )
            if source_risk_required and not page.source_risk.isChecked():
                self._show_problem(
                    "SOURCE_EXPORT_RISK_AUTHORIZATION_REQUIRED",
                    "This source version has a known export risk. "
                    "Authorize that risk before converting.",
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
            skeleton = self._skeleton
            if skeleton is None:
                self._show_problem("SOURCE_NOT_INSPECTED", "Inspect a skeleton before converting.")
                return
            selected_format = page.format.currentText()
            try:
                output_format = SkeletonFormat(selected_format)
            except ValueError:
                self._show_problem(
                    "SKELETON_OUTPUT_FORMAT_UNAVAILABLE",
                    "No supported output format is available for this skeleton route. "
                    "Choose another target version or authorize an available route.",
                )
                self._refresh_controls(tool)
                return
            if not page.experimental.isChecked() and target != (skeleton.version):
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
                output_format,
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
            source = (
                request.source if isinstance(request, AtlasInspectionJob) else self._source[tool]
            )
            self._populate_atlas(value.atlas, source)
        elif isinstance(value, SkeletonConversionResult):
            self.status.setText(f"Conversion published: {value.destination}")
            target_version = (
                request.target_version if isinstance(request, SkeletonConversionJob) else ""
            )
            self._show_conversion_success(
                value.destination,
                f"{value.source_version} → {target_version} · {value.destination}",
            )
            page.open_output_button.setEnabled(True)
            page.open_viewer_button.setEnabled(True)
            page.validate_button.setEnabled(True)
        elif isinstance(value, BundleConversionResult):
            self.status.setText(f"Bundle published: {value.destination}")
            target = request.target_version if isinstance(request, BundleConversionJob) else ""
            source_versions = sorted(
                {
                    version
                    for bundle_id in value.bundle.report.selected_bundle_ids
                    for bundle in (self._inspection.manifest.bundles if self._inspection else ())
                    if bundle.bundle_id == bundle_id
                    for version in bundle.versions
                }
            )
            source_label = ", ".join(source_versions) or "source version unavailable"
            output_format = "ZIP" if value.destination.suffix.lower() == ".zip" else "Folder"
            self._show_conversion_success(
                value.destination,
                f"{source_label} → Spine {target} · {output_format} · {value.destination}",
            )
            page.open_output_button.setEnabled(True)
            page.open_viewer_button.setEnabled(True)
            self._last_bundle_result = tuple(value.bundle.report.selected_bundle_ids)
            self._last_bundle_selection = (
                self._last_bundle_result[0] if len(self._last_bundle_result) == 1 else None
            )
            page.validate_button.setEnabled(True)
        elif isinstance(value, AtlasConversionResult):
            self.status.setText(f"Atlas published: {value.destination}")
            target = request.target_version if isinstance(request, AtlasConversionJob) else ""
            self._show_conversion_success(value.destination, f"→ {target} · {value.destination}")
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
        self._populate_asset_explorer(inspection)
        page.tree.clear()
        self._tree_item_kinds.clear()
        self._tree_bundle_ids.clear()
        detected = sorted(
            {version for bundle in inspection.manifest.bundles for version in bundle.versions}
        )
        page.source_version.setText(", ".join(detected) if detected else "Unavailable")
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
            self._tree_item_kinds[id(item)] = "bundle"
            self._tree_bundle_ids[id(item)] = bundle.bundle_id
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
        page.mapping_scroll.setVisible(True)
        self._render_mapping_choices(inspection)
        page.format.clear()
        page.format.addItem("ZIP", PackageContainer.ZIP.value)
        page.format.addItem("Folder", PackageContainer.FOLDER.value)
        self._refresh_target_candidates(Tool.BUNDLE)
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
        page.source_version.setText(skeleton.version)
        page.source_format.setText(self._source[Tool.SKELETON].suffix.lstrip(".").upper())
        self.inspector_details.setText(
            f"Format: {self._source[Tool.SKELETON].suffix.lstrip('.').upper()}\n"
            f"Bones: {len(skeleton.bones)}\nSlots: {len(skeleton.slots)}\n"
            f"Skins: {len(skeleton.skins)}\nAnimations: {len(skeleton.animations)}\n"
            f"Features: {', '.join(features)}"
        )
        page.target.blockSignals(True)
        page.target.clear()
        previous_target = self._selected_targets.get(Tool.SKELETON)
        page.target.addItem(skeleton.version)
        page.target.setItemData(0, skeleton.version, Qt.ItemDataRole.UserRole)
        page.target.setItemData(0, "Same-version serialization", Qt.ItemDataRole.ToolTipRole)
        for capability in self._skeleton_capabilities:
            qualification = capability.qualification
            qualified = qualification.qualified
            reason = (
                "Qualified"
                if qualified
                else "; ".join(qualification.missing_evidence)
                or "Registered route requires experimental authorization"
            )
            page.target.addItem(capability.target_version)
            index = page.target.count() - 1
            page.target.setItemData(index, capability.target_version, Qt.ItemDataRole.UserRole)
            page.target.setItemData(
                index,
                f"{'Qualified' if qualified else 'Experimental or unavailable'}: {reason}",
                Qt.ItemDataRole.ToolTipRole,
            )
        candidate_versions = [page.target.itemText(i) for i in range(page.target.count())]
        previous_target = self._selected_targets.get(Tool.SKELETON)
        selected_target = (
            previous_target if previous_target in candidate_versions else skeleton.version
        )
        page.target.setCurrentText(selected_target)
        self._selected_targets[Tool.SKELETON] = selected_target
        page.target.blockSignals(False)
        self._selected_targets[Tool.SKELETON] = selected_target
        self.status.setText(f"Inspected skeleton · Spine {skeleton.version}")
        self._refresh_skeleton_formats()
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
        page.source_version.setText(detected or "Unavailable · atlas has no patch metadata")
        if detected in self.services.atlas_source_versions():
            page.version_policy.setCurrentText(detected)
            page.version_policy.setEnabled(False)
            page.version_policy.setVisible(False)
            page.source_patch_label.setVisible(False)
        else:
            page.version_policy.setEnabled(True)
            page.version_policy.setVisible(True)
            page.source_patch_label.setVisible(True)
        self.inspector_title.setText(
            f"Atlas · source version detected from associated skeleton: {detected}"
            if detected is not None
            else "Atlas · source version evidence unavailable"
        )
        self.inspector_details.setText(
            f"Pages: {len(atlas.pages)}\nRegions: {len(atlas.regions)}\n"
            + (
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
        page.target.blockSignals(False)
        self._refresh_target_candidates(Tool.ATLAS)
        self.status.setText(
            "Atlas parsed; source version detected from associated skeleton"
            if detected is not None
            else "Atlas parsed; choose a source version only when converting"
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
            self._refresh_target_candidates(Tool.BUNDLE)
            item = selected[0]
            label = item.text(0)
            bundle = next(
                (item for item in self._inspection.manifest.bundles if item.bundle_id == label),
                None,
            )
            if bundle:
                page.source_version.setText(
                    ", ".join(bundle.versions) if bundle.versions else "Unavailable"
                )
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
