"""Reusable Qt widgets shared by the converter pages."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal, Slot
from PySide6.QtGui import QDragEnterEvent, QDropEvent, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QToolButton,
    QTreeWidget,
    QVBoxLayout,
    QWidget,
)

from .contracts import Tool


class IntakePanel(QFrame):
    """Drop target and file/folder entry point for one converter."""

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
    """Common converter page controls and asset preview layout."""

    def __init__(self, tool: Tool, atlas_source_versions: tuple[str, ...] = ()) -> None:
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
            for version in atlas_source_versions:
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
