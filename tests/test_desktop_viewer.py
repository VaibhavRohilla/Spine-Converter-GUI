"""Real Qt WebEngine acceptance for the desktop B4 host."""

from __future__ import annotations

import base64
import json
import os
import shutil
import signal
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from zipfile import ZipFile

import pytest
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication, QFileDialog, QInputDialog

from fnx_spine_forge.bundle_models import DependencyMappings
from fnx_spine_forge.desktop.contracts import Tool
from fnx_spine_forge.desktop.viewer_page import (
    AssetSelection,
    SpineViewerPage,
    _matches_disposal,
    _publish_capture_pair,
)
from fnx_spine_forge.desktop.window import MainWindow
from fnx_spine_forge.viewer.protocol import Command
from fnx_spine_forge.viewer.service import BinarySelection


def test_capture_pair_rejects_existing_sidecar_without_leaving_partial_png(
    tmp_path: Path,
) -> None:
    image = tmp_path / "frame.png"
    sidecar = tmp_path / "frame.capture.json"
    sidecar.write_text("preserve", encoding="utf-8")

    with pytest.raises(FileExistsError):
        _publish_capture_pair(image, sidecar, b"png", b"metadata")

    assert not image.exists()
    assert sidecar.read_text(encoding="utf-8") == "preserve"


def test_capture_pair_publishes_both_files_exclusively(tmp_path: Path) -> None:
    image = tmp_path / "frame.png"
    sidecar = tmp_path / "frame.capture.json"

    _publish_capture_pair(image, sidecar, b"png", b"metadata")

    assert image.read_bytes() == b"png"
    assert sidecar.read_bytes() == b"metadata"
    with pytest.raises(FileExistsError):
        _publish_capture_pair(image, sidecar, b"replacement", b"replacement")
    assert image.read_bytes() == b"png"
    assert sidecar.read_bytes() == b"metadata"


def test_disposal_ack_requires_matching_request_and_session() -> None:
    reply = {"requestId": "dispose-1", "sessionId": "session-1", "success": True}

    assert _matches_disposal(reply, "dispose-1", "session-1")
    assert not _matches_disposal(reply, "capture-1", "session-1")
    assert not _matches_disposal(reply, "dispose-1", "session-2")
    assert not _matches_disposal(reply, None, "session-1")


@pytest.mark.parametrize("container", ("folder", "json", "zip"))
def test_open_asset_uses_b1_to_discover_skeleton_without_filename_entry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, container: str
) -> None:
    app = QApplication.instance() or QApplication([])
    fixture = Path("viewer/fixtures/4.2")
    folder = tmp_path / "export"
    folder.mkdir()
    for name in ("spineboy-pro.json", "spineboy.atlas", "spineboy.png"):
        shutil.copyfile(fixture / name, folder / name)
    if container == "folder":
        selected = folder
        expected_source: Path = folder
    elif container == "json":
        selected = folder / "spineboy-pro.json"
        expected_source = folder
    else:
        selected = tmp_path / "export.zip"
        with ZipFile(selected, "w") as archive:
            for path in folder.iterdir():
                archive.write(path, path.name)
        expected_source = selected

    page = SpineViewerPage()
    prepared: list[tuple[object, str]] = []
    monkeypatch.setattr(
        page,
        "load_selection",
        lambda source, bundle_id, binary=None, mappings=None: prepared.append(
            (source, bundle_id, binary, mappings)
        ),
    )
    monkeypatch.setattr(
        QInputDialog,
        "getItem",
        lambda _parent, _title, _label, items, _index, _editable: (items[0], True),
    )
    page.open_asset(selected)

    assert prepared == [(expected_source, "spineboy-pro.json", None, DependencyMappings())]
    assert page.source.text().endswith("spineboy-pro.json") or container == "zip"
    page.shutdown()
    app.processEvents()


def test_open_approved_binary_discovers_version_and_atlas_automatically(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = QApplication.instance() or QApplication([])
    page = SpineViewerPage()
    binary_path = Path("viewer/fixtures/4.2/spineboy-pro.skel").resolve()
    prepared: list[tuple[object, str, BinarySelection | None, DependencyMappings | None]] = []
    monkeypatch.setattr(
        page,
        "load_selection",
        lambda source, bundle_id, binary=None, mappings=None: prepared.append(
            (source, bundle_id, binary, mappings)
        ),
    )

    page.open_asset(binary_path)

    assert prepared == [
        (
            binary_path.parent,
            "spineboy-pro.skel",
            BinarySelection("4.2.22", "spineboy.atlas"),
            DependencyMappings(),
        )
    ]
    page.shutdown()
    app.processEvents()


def test_open_unapproved_binary_is_rejected_before_discovery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = QApplication.instance() or QApplication([])
    page = SpineViewerPage()
    binary_path = tmp_path / "unknown.skel"
    binary_path.write_bytes(b"not an approved skeleton")
    prepared: list[object] = []
    monkeypatch.setattr(page, "load_selection", lambda *values: prepared.append(values))

    page.open_asset(binary_path)

    assert not prepared
    assert "UNTRUSTED_BINARY_DISABLED" in page.status.text()
    page.shutdown()
    app.processEvents()


@pytest.mark.skipif(
    os.environ.get("FNX_RUN_QT_WEBENGINE") != "1",
    reason="requires a graphical Qt WebEngine session",
)
def test_desktop_host_loads_official_runtime_plays_and_captures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = QApplication.instance() or QApplication([])
    page = SpineViewerPage()
    page.resize(1280, 800)
    page.show()
    page.load_selection(Path("viewer/fixtures/4.2"), "spineboy-pro.json")
    loop = QEventLoop()
    timer = QTimer()
    timer.setInterval(50)

    def check_ready() -> None:
        if page._ready or page.status.text().startswith("VIEWER_"):
            loop.quit()

    timer.timeout.connect(check_ready)
    timer.start()
    QTimer.singleShot(45_000, loop.quit)
    loop.exec()
    timer.stop()
    assert page._ready, page.status.text()
    assert "official 4.2@4.2.43" in page.runtime.text()
    assert page.animations.count() > 0
    assert page.skins.count() > 1

    replies: list[tuple[object, str | None]] = []
    page._command(
        Command.SET_ANIMATION,
        {"name": "walk", "mix": 0},
        lambda result, error: replies.append((result, error)),
    )
    wait_for_reply(app, page, replies)
    assert replies[-1][1] is None
    page._command(Command.PLAY, {}, lambda result, error: replies.append((result, error)))
    wait_for_reply(app, page, replies, len(replies) + 1)
    assert replies[-1][1] is None
    page._command(Command.PAUSE, {}, lambda result, error: replies.append((result, error)))
    wait_for_reply(app, page, replies, len(replies) + 1)
    assert replies[-1][1] is None

    page._command(Command.CAPTURE_FRAME, {}, lambda result, error: replies.append((result, error)))
    wait_for_reply(app, page, replies, len(replies) + 1)
    capture, error = replies[-1]
    assert error is None
    assert isinstance(capture, dict)
    data_url = capture.get("png")
    assert isinstance(data_url, str) and data_url.startswith("data:image/png;base64,")
    png = base64.b64decode(data_url.partition(",")[2], validate=True)
    assert png.startswith(b"\x89PNG\r\n\x1a\n")
    assert len(png) > 1000

    image_path = tmp_path / "frame.png"
    sidecar = tmp_path / "frame.capture.json"
    sidecar.write_text("preserve", encoding="utf-8")

    def choose_existing_pair(*_args: object) -> tuple[str, str]:
        return str(image_path), "PNG image (*.png)"

    monkeypatch.setattr(QFileDialog, "getSaveFileName", choose_existing_pair)
    page._save_capture(capture, None)
    assert not image_path.exists()
    assert sidecar.read_text(encoding="utf-8") == "preserve"
    assert "FRAME_CAPTURE_FAILED" in page.status.text()

    released = QEventLoop()
    page.shutdownFinished.connect(released.quit)
    page.shutdown()
    QTimer.singleShot(5_000, released.quit)
    released.exec()
    app.processEvents()


@pytest.mark.parametrize("family", ("3.8", "4.0", "4.1", "4.3"))
@pytest.mark.skipif(
    os.environ.get("FNX_RUN_QT_WEBENGINE") != "1",
    reason="requires a graphical Qt WebEngine session",
)
def test_desktop_host_selects_each_additional_official_runtime(family: str) -> None:
    app = QApplication.instance() or QApplication([])
    page = SpineViewerPage()
    page.resize(1100, 700)
    page.show()
    started = time.monotonic()
    page.load_selection(Path("viewer/fixtures") / family, "spineboy-pro.json")
    wait_for_ready(app, page)
    assert f"official {family}@" in page.runtime.text(), page.runtime.text()
    assert page.animations.count() > 0
    assert page._session_id is not None
    if family == "4.1":
        assert "official 4.1@4.1.56" in page.runtime.text()
        replies: list[tuple[object, str | None]] = []
        page._command(
            Command.SET_ANIMATION,
            {"name": "walk", "mix": 0},
            lambda result, error: replies.append((result, error)),
        )
        wait_for_reply(app, page, replies)
        assert replies[-1][1] is None
        initial: list[tuple[object, str | None]] = []
        page._command(
            Command.CAPTURE_POSE,
            {},
            lambda result, error: initial.append((result, error)),
        )
        wait_for_reply(app, page, initial)
        page._command(
            Command.PLAY,
            {},
            lambda result, error: replies.append((result, error)),
        )
        wait_for_reply(app, page, replies, 2)
        advanced: list[tuple[object, str | None]] = []
        QTimer.singleShot(
            200,
            lambda: page._command(
                Command.CAPTURE_POSE,
                {},
                lambda result, error: advanced.append((result, error)),
            ),
        )
        wait_for_reply(app, page, advanced)
        assert advanced[-1][1] is None
        assert advanced[-1][0] != initial[-1][0]
        capture: list[tuple[object, str | None]] = []
        page._command(
            Command.CAPTURE_FRAME,
            {},
            lambda result, error: capture.append((result, error)),
        )
        wait_for_reply(app, page, capture)
        result, error = capture[-1]
        assert error is None and isinstance(result, dict)
        data_url = result.get("png")
        assert isinstance(data_url, str) and data_url.startswith("data:image/png;base64,")
        assert time.monotonic() - started < 45
    shutdown_page(app, page)


@pytest.mark.parametrize("image_format", ("JPEG", "WEBP"))
@pytest.mark.skipif(
    os.environ.get("FNX_RUN_QT_WEBENGINE") != "1",
    reason="requires a graphical Qt WebEngine session",
)
def test_webengine_renders_signature_detected_texture_formats(
    tmp_path: Path, image_format: str
) -> None:
    from io import BytesIO

    from PIL import Image

    fixture = Path("viewer/fixtures/4.2")
    for name in ("spineboy-pro.json", "spineboy.atlas", "spineboy.png"):
        shutil.copyfile(fixture / name, tmp_path / name)
    encoded = BytesIO()
    with Image.open(tmp_path / "spineboy.png") as image:
        image.convert("RGB").save(encoded, format=image_format)
    (tmp_path / "spineboy.png").write_bytes(encoded.getvalue())

    app = QApplication.instance() or QApplication([])
    page = SpineViewerPage()
    page.resize(1280, 800)
    page.show()
    page.load_selection(tmp_path, "spineboy-pro.json")
    wait_for_ready(app, page)
    assert page.animations.count() > 0
    assert page.inspector.toPlainText()

    replies: list[tuple[object, str | None]] = []
    page._command(Command.CAPTURE_FRAME, {}, lambda result, error: replies.append((result, error)))
    wait_for_reply(app, page, replies)
    capture, error = replies[-1]
    assert error is None
    assert isinstance(capture, dict)
    encoded_capture = capture.get("png")
    assert isinstance(encoded_capture, str)
    assert encoded_capture.startswith("data:image/png;base64,")
    assert len(base64.b64decode(encoded_capture.partition(",")[2], validate=True)) > 1000
    shutdown_page(app, page)


@pytest.mark.skipif(
    os.environ.get("FNX_RUN_QT_WEBENGINE") != "1",
    reason="requires a graphical Qt WebEngine session",
)
def test_rapid_reload_cancels_capture_and_disposes_exact_session() -> None:
    app = QApplication.instance() or QApplication([])
    page = SpineViewerPage()
    page.resize(1100, 700)
    page.show()
    page.load_selection(Path("viewer/fixtures/4.2"), "spineboy-pro.json")
    wait_for_ready(app, page)
    replies: list[tuple[object, str | None]] = []

    page._command(
        Command.CAPTURE_FRAME,
        {},
        lambda result, error: replies.append((result, error)),
    )
    assert page._waiting is not None
    page.load_selection(Path("viewer/fixtures/3.8"), "spineboy-pro.json")
    wait_for_ready(app, page)

    assert "official 3.8@" in page.runtime.text()
    assert page._server is not None
    assert page._disposing_server is None
    assert replies == [(None, "Viewer session replaced")]
    shutdown_page(app, page)


@pytest.mark.skipif(
    os.environ.get("FNX_RUN_QT_WEBENGINE") != "1",
    reason="requires a graphical Qt WebEngine session",
)
def test_renderer_process_termination_recovers_on_fresh_viewer_session() -> None:
    app = QApplication.instance() or QApplication([])
    page = SpineViewerPage()
    page.resize(1100, 700)
    page.show()
    page.load_selection(Path("viewer/fixtures/4.2"), "spineboy-pro.json")
    wait_for_ready(app, page)
    previous_session = page._session_id
    deadline = time.monotonic() + 10
    renderers: list[int] = []
    while time.monotonic() < deadline and not renderers:
        renderers = _qt_renderer_processes(os.getpid())
        if not renderers:
            app.processEvents()
            time.sleep(0.1)
    assert renderers, "Qt WebEngine renderer child process was not found"
    os.kill(renderers[0], signal.SIGKILL)
    wait_for_status(app, page, "WEBENGINE_RENDERER_TERMINATED")
    assert not page._ready

    page.load_selection(Path("viewer/fixtures/4.2"), "spineboy-pro.json")
    wait_for_ready(app, page)
    assert page._session_id is not None and page._session_id != previous_session
    assert "official 4.2@4.2.43" in page.runtime.text()
    shutdown_page(app, page)


@pytest.mark.skipif(
    os.environ.get("FNX_RUN_QT_WEBENGINE") != "1",
    reason="requires a graphical Qt WebEngine session",
)
def test_desktop_comparison_uses_two_official_runtime_sessions() -> None:
    app = QApplication.instance() or QApplication([])
    page = SpineViewerPage()
    page.resize(1440, 900)
    page.show()
    page.load_comparison(
        (
            AssetSelection(Path("viewer/fixtures/3.8"), "spineboy-pro.json"),
            AssetSelection(Path("viewer/fixtures/4.2"), "spineboy-pro.json"),
        )
    )
    state: list[str] = []
    decoded: object = []
    loop = QEventLoop()
    timer = QTimer()
    timer.setInterval(100)
    timer.timeout.connect(
        lambda: read_js(
            page,
            "JSON.stringify(Array.from(document.querySelectorAll('iframe')).map(frame=>"
            "frame.contentWindow?.fnxViewer?.info() ?? null))",
            state,
        )
    )
    timer.start()
    QTimer.singleShot(60_000, loop.quit)
    while True:
        QTimer.singleShot(100, loop.quit)
        loop.exec()
        if state:
            try:
                decoded = json.loads(state[-1])
            except json.JSONDecodeError:
                decoded = []
            if (
                isinstance(decoded, list)
                and len(decoded) == 2
                and all(isinstance(item, dict) and item.get("state") == "READY" for item in decoded)
            ):
                break
        if page._server is None:
            break
    timer.stop()
    assert len(decoded) == 2
    assert decoded[0]["family"] == "3.8"
    assert decoded[1]["family"] == "4.2"
    layout: list[str] = []
    read_js(
        page,
        "JSON.stringify(Array.from(document.querySelectorAll('#sessions iframe'))"
        ".map(frame=>{const r=frame.getBoundingClientRect();return "
        "{x:r.x,y:r.y,w:r.width,h:r.height}}))",
        layout,
    )
    wait_for_value(
        app,
        page,
        layout,
        lambda value: (
            isinstance(json.loads(value), list)
            and len(json.loads(value)) == 2
            and json.loads(value)[0]["w"] > 0
            and json.loads(value)[1]["x"] > json.loads(value)[0]["x"]
            and abs(json.loads(value)[1]["y"] - json.loads(value)[0]["y"]) < 2
        ),
    )

    ready: list[str] = []
    read_js(page, "document.querySelector('#comparison button')?.textContent ?? ''", ready)
    wait_for_value(app, page, ready, lambda value: value == "Find shared animations")
    output: list[str] = []
    read_js(
        page,
        "(() => { document.querySelector('#comparison button')?.click(); return 'clicked'; })()",
        output,
    )
    wait_for_value(app, page, output, lambda value: value == "clicked")
    animations: list[str] = []
    timer.start()
    timer.timeout.connect(
        lambda: read_js(
            page,
            "JSON.stringify({count:document.querySelector("
            "'#comparison select[aria-label=\"Shared animation\"]')?.options.length ?? 0})",
            animations,
        )
    )
    wait_for_value(
        app, page, animations, lambda value: '"count":' in value and '"count":0' not in value
    )
    timer.stop()
    result: list[str] = []
    read_js(
        page,
        "(() => { const b=[...document.querySelectorAll('#comparison button')]"
        ".find(x=>x.textContent==='Capture pair and difference'); "
        "b?.click(); return 'capturing'; })()",
        result,
    )
    wait_for_value(app, page, result, lambda value: value == "capturing")
    comparison: list[str] = []
    timer.start()
    timer.timeout.connect(
        lambda: read_js(
            page,
            "document.querySelector('#comparison pre')?.textContent ?? ''",
            comparison,
        )
    )
    wait_for_value(
        app,
        page,
        comparison,
        lambda value: "FRAMES_CAPTURED_NOT_VISUALLY_VERIFIED" in value,
        timeout_ms=30_000,
    )
    timer.stop()
    assert "meanAbsoluteError" in comparison[-1]
    shutdown_page(app, page)


def test_desktop_admission_reports_missing_textures_and_rejects_unapproved_binary(
    tmp_path: Path,
) -> None:
    app = QApplication.instance() or QApplication([])
    page = SpineViewerPage()
    incomplete = tmp_path / "incomplete"
    incomplete.mkdir()
    (incomplete / "golden_ingot.json").write_bytes(
        Path("tests/fixtures/spine38/golden_ingot.json").read_bytes()
    )
    (incomplete / "golden_ingot.atlas").write_bytes(
        Path("tests/fixtures/spine38/golden_ingot.atlas").read_bytes()
    )
    page.load_selection(incomplete, "golden_ingot.json")
    wait_for_status(app, page, "Texture page “golden_ingot.png” is missing")

    unapproved = tmp_path / "unapproved"
    unapproved.mkdir()
    (unapproved / "generated.skel").write_bytes(b"FNX generated binary")
    page.load_selection(unapproved, "generated.skel")
    wait_for_status(app, page, "The asset could not be admitted")
    assert page._server is None
    shutdown_page(app, page)


@pytest.mark.skipif(
    os.environ.get("FNX_RUN_QT_WEBENGINE") != "1",
    reason="requires a graphical Qt WebEngine session",
)
def test_bundle_converter_published_archive_hands_off_to_real_viewer(
    tmp_path: Path,
) -> None:
    app = QApplication.instance() or QApplication([])
    window = MainWindow()
    window.show()
    source = Path("tests/fixtures/spine38").resolve()
    window.navigation.setCurrentRow(list(Tool).index(Tool.BUNDLE))
    window._load_source(Tool.BUNDLE, str(source))
    wait_for_jobs(app, window)
    assert window._inspection is not None
    selected = next(
        bundle
        for bundle in window._inspection.manifest.bundles
        if window._inspection.states[bundle.bundle_id].value == "READY"
    )
    page = window.tool_pages[Tool.BUNDLE]
    item = next(
        page.tree.topLevelItem(index)
        for index in range(page.tree.topLevelItemCount())
        if page.tree.topLevelItem(index).text(0) == selected.bundle_id
    )
    item.setSelected(True)
    page.target.setCurrentText("3.8.99")
    page.experimental.setChecked(True)
    page.source_risk.setChecked(True)
    output = tmp_path / "viewer-bundle.zip"
    window._outputs[Tool.BUNDLE] = output
    page.destination.setText(str(output))
    window._convert(Tool.BUNDLE)
    wait_for_jobs(app, window)
    assert output.is_file() and page.open_viewer_button.isEnabled()
    page.open_viewer_button.click()
    wait_for_ready(app, window.viewer_page)
    assert window.viewer_page._ready
    shutdown_window(app, window)


@pytest.mark.skipif(
    os.environ.get("FNX_RUN_QT_WEBENGINE") != "1",
    reason="requires a graphical Qt WebEngine session",
)
def test_atlas_converter_handoff_loads_selected_compatible_skeleton(
    tmp_path: Path,
) -> None:
    app = QApplication.instance() or QApplication([])
    output_folder = tmp_path / "published-atlas-set"
    output_folder.mkdir()
    fixture = Path("tests/fixtures/spine38")
    (output_folder / "golden_ingot.json").write_bytes((fixture / "golden_ingot.json").read_bytes())
    (output_folder / "golden_ingot.png").write_bytes((fixture / "golden_ingot.png").read_bytes())
    window = MainWindow()
    window.show()
    window.navigation.setCurrentRow(list(Tool).index(Tool.ATLAS))
    window._load_source(Tool.ATLAS, str((fixture / "golden_ingot.atlas").resolve()))
    wait_for_jobs(app, window)
    atlas_page = window.tool_pages[Tool.ATLAS]
    atlas_page.version_policy.setCurrentText("3.8.75")
    atlas_page.target.setCurrentText("4.2.43")
    atlas_page.experimental.setChecked(True)
    atlas_output = output_folder / "golden_ingot.atlas"
    window._outputs[Tool.ATLAS] = atlas_output
    atlas_page.destination.setText(str(atlas_output))
    window._convert(Tool.ATLAS)
    wait_for_jobs(app, window)
    assert atlas_output.is_file() and atlas_page.open_viewer_button.isEnabled()

    skeleton_output = output_folder / "golden_ingot_42.json"
    window.services.convert_skeleton(
        output_folder / "golden_ingot.json",
        "4.2.43",
        skeleton_output,
        experimental=True,
        allow_source_risk=True,
    )
    original_dialog = QFileDialog.getOpenFileName
    QFileDialog.getOpenFileName = lambda *args, **kwargs: (
        str(skeleton_output),
        "Spine skeletons (*.json *.skel)",
    )
    try:
        atlas_page.open_viewer_button.click()
    finally:
        QFileDialog.getOpenFileName = original_dialog
    wait_for_ready(app, window.viewer_page)
    assert window.viewer_page._ready
    assert "official 4.2@" in window.viewer_page.runtime.text()
    shutdown_window(app, window)


def wait_for_status(app: QApplication, page: SpineViewerPage, expected: str) -> None:
    loop = QEventLoop()
    timer = QTimer()
    timer.setInterval(25)
    timer.timeout.connect(lambda: loop.quit() if expected in page.status.text() else None)
    timer.start()
    QTimer.singleShot(10_000, loop.quit)
    loop.exec()
    timer.stop()
    assert expected in page.status.text(), page.status.text()
    app.processEvents()


def wait_for_ready(app: QApplication, page: SpineViewerPage) -> None:
    loop = QEventLoop()
    timer = QTimer()
    timer.setInterval(50)
    timer.timeout.connect(
        lambda: loop.quit() if page._ready or page.status.text().startswith("VIEWER_") else None
    )
    timer.start()
    QTimer.singleShot(45_000, loop.quit)
    loop.exec()
    timer.stop()
    assert page._ready, page.status.text()
    app.processEvents()


def wait_for_reply(
    app: QApplication,
    page: SpineViewerPage,
    replies: list[tuple[object, str | None]],
    expected: int = 1,
) -> None:
    loop = QEventLoop()
    timer = QTimer()
    timer.setInterval(25)
    timer.timeout.connect(lambda: loop.quit() if len(replies) >= expected else None)
    timer.start()
    QTimer.singleShot(15_000, loop.quit)
    loop.exec()
    timer.stop()
    assert len(replies) >= expected, (
        f"pending={page._waiting!r}; status={page.status.text()}; "
        f"diagnostics={page.diagnostics.toPlainText()}"
    )
    app.processEvents()


def read_js(page: SpineViewerPage, script: str, values: list[str]) -> None:
    page.page.runJavaScript(
        script, lambda value: values.append(value) if isinstance(value, str) else None
    )


def _qt_renderer_processes(parent_pid: int) -> list[int]:
    result = subprocess.run(
        ["ps", "-axo", "pid=,ppid=,command="],
        check=True,
        capture_output=True,
        text=True,
    )
    rows: dict[int, tuple[int, str]] = {}
    for line in result.stdout.splitlines():
        parts = line.strip().split(maxsplit=2)
        if len(parts) == 3:
            rows[int(parts[0])] = (int(parts[1]), parts[2])
    descendants = {parent_pid}
    changed = True
    while changed:
        changed = False
        for pid, (parent, _command) in rows.items():
            if parent in descendants and pid not in descendants:
                descendants.add(pid)
                changed = True
    return [
        pid
        for pid in descendants
        if pid in rows
        and "QtWebEngineProcess" in rows[pid][1]
        and "--type=renderer" in rows[pid][1]
    ]


def wait_for_value(
    app: QApplication,
    page: SpineViewerPage,
    values: list[str],
    predicate: Callable[[str], bool],
    timeout_ms: int = 15_000,
) -> None:
    loop = QEventLoop()
    timer = QTimer()
    timer.setInterval(50)
    timer.timeout.connect(lambda: loop.quit() if values and predicate(values[-1]) else None)
    timer.start()
    QTimer.singleShot(timeout_ms, loop.quit)
    loop.exec()
    timer.stop()
    assert values and predicate(values[-1])
    app.processEvents()


def shutdown_page(app: QApplication, page: SpineViewerPage) -> None:
    loop = QEventLoop()
    page.shutdownFinished.connect(loop.quit)
    page.shutdown()
    QTimer.singleShot(5_000, loop.quit)
    loop.exec()
    app.processEvents()


def wait_for_jobs(app: QApplication, window: MainWindow) -> None:
    loop = QEventLoop()
    timer = QTimer()
    timer.setInterval(20)
    timer.timeout.connect(lambda: loop.quit() if window.jobs.active_count == 0 else None)
    timer.start()
    QTimer.singleShot(20_000, loop.quit)
    loop.exec()
    timer.stop()
    app.processEvents()
    assert window.jobs.active_count == 0


def shutdown_window(app: QApplication, window: MainWindow) -> None:
    if window.viewer_page._shutdown_complete:
        window.close()
        return
    loop = QEventLoop()
    window.viewer_page.shutdownFinished.connect(loop.quit)
    window.close()
    QTimer.singleShot(7_000, loop.quit)
    loop.exec()
    app.processEvents()
    assert window.viewer_page._shutdown_complete
