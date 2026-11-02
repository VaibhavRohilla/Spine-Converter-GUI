"""Opt-in packaged GUI acceptance runner used only with ``--qa-e2e``."""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import shutil
import sys
import time
import traceback
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import TypedDict
from unittest.mock import patch

from PIL import Image
from PySide6.QtCore import QEventLoop, Qt, QTimer
from PySide6.QtWidgets import QApplication, QFileDialog, QInputDialog

from ..binary import BinaryCodecRegistry
from ..desktop.contracts import Tool
from ..desktop.viewer_page import AssetSelection
from ..desktop.window import MainWindow
from ..json_types import (
    JSONDocument,
    decode_json_array,
    decode_json_object,
    encode_json,
    is_document,
)
from ..parsers import parse_atlas
from ..viewer.protocol import Command


class Check(TypedDict):
    name: str
    status: str
    detail: str


class AcceptanceReport(TypedDict):
    schema: str
    executable: str
    cwd: str
    fixture_root: str
    checks: list[Check]
    measurements: dict[str, object]
    failure: str | None


@dataclass(frozen=True)
class Arguments:
    fixtures: str
    output: str


_ACTIVE_WINDOW: MainWindow | None = None
_MAX_MAIN_RSS_BYTES = 1_500_000_000
_MAX_PROCESS_TREE_RSS_BYTES = 3_000_000_000


class _PathAction(argparse.Action):
    def __call__(
        self,
        parser: argparse.ArgumentParser,
        namespace: argparse.Namespace,
        values: str | Sequence[object] | None,
        option_string: str | None = None,
    ) -> None:
        del parser, option_string
        if not isinstance(values, str):
            raise argparse.ArgumentError(self, "path argument must be a string")
        setattr(namespace, self.dest, values)


def _wait_until(predicate: Callable[[], bool], timeout_ms: int, description: str) -> None:
    loop = QEventLoop()
    poll = QTimer()
    poll.setInterval(20)
    poll.timeout.connect(lambda: loop.quit() if predicate() else None)
    deadline = QTimer()
    deadline.setSingleShot(True)
    deadline.timeout.connect(loop.quit)
    poll.start()
    deadline.start(timeout_ms)
    if not predicate():
        loop.exec()
    poll.stop()
    deadline.stop()
    if not predicate():
        raise TimeoutError(f"Timed out waiting for {description}")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _png_info(data_url: str) -> tuple[bytes, int, int]:
    prefix = "data:image/png;base64,"
    if not data_url.startswith(prefix):
        raise ValueError("B4 capture did not return a PNG data URL")
    content = base64.b64decode(data_url[len(prefix) :], validate=True)
    if not content.startswith(b"\x89PNG\r\n\x1a\n") or len(content) < 24:
        raise ValueError("B4 capture returned an invalid PNG")
    width = int.from_bytes(content[16:20], "big")
    height = int.from_bytes(content[20:24], "big")
    if width < 64 or height < 64 or len(content) < 1000:
        raise ValueError(
            f"B4 capture is unexpectedly small: {width}×{height}, {len(content)} bytes"
        )
    return content, width, height


def _viewer_command(window: MainWindow, command: Command, payload: JSONDocument) -> JSONDocument:
    result: list[tuple[JSONDocument | None, str | None]] = []
    window.viewer_page._command(
        command, payload, lambda value, error: result.append((value, error))
    )
    _wait_until(lambda: bool(result), 15_000, f"viewer command {command}")
    value, error = result[0]
    if error is not None or value is None:
        raise RuntimeError(f"viewer command {command} failed: {error}")
    return value


def _read_javascript(window: MainWindow, script: str) -> object:
    values: list[object] = []
    window.viewer_page.page.runJavaScript(script, values.append)
    _wait_until(lambda: bool(values), 5_000, "Qt JavaScript result")
    return values[-1]


def _two_ready_sessions(value: str) -> bool:
    try:
        sessions = _decode_object_array(value, "comparison sessions")
    except ValueError:
        return False
    if len(sessions) != 2:
        return False
    for session in sessions:
        info = session.get("info")
        if not is_document(info) or info.get("state") != "READY":
            return False
    return True


def _decode_object_array(value: str, context: str) -> list[JSONDocument]:
    rows = decode_json_array(value, context)
    documents: list[JSONDocument] = []
    for row in rows:
        if not is_document(row):
            raise ValueError(f"{context} contains a non-object row")
        documents.append(row)
    return documents


def _one_viewer_session_active(window: MainWindow) -> bool:
    server = window.viewer_page._server
    return server is not None and len(server.manager.sessions) == 1


def _wait_javascript(
    window: MainWindow,
    script: str,
    predicate: Callable[[object], bool],
    description: str,
    timeout_ms: int = 60_000,
) -> object:
    values: list[object] = []
    timer = QTimer()
    timer.setInterval(100)
    timer.timeout.connect(lambda: window.viewer_page.page.runJavaScript(script, values.append))
    timer.start()
    try:
        _wait_until(lambda: bool(values) and predicate(values[-1]), timeout_ms, description)
        return values[-1]
    finally:
        timer.stop()


def _accept(args: Arguments, report_path: Path) -> AcceptanceReport:
    global _ACTIVE_WINDOW
    budgets: dict[str, object] = {
        "main_rss_bytes": _MAX_MAIN_RSS_BYTES,
        "process_tree_rss_bytes": _MAX_PROCESS_TREE_RSS_BYTES,
        "active_workers_after_close": 0,
        "callbacks_after_close": 0,
        "local_server_after_close": False,
        "sessions_after_close": 0,
    }
    executable = Path(sys.executable).resolve()
    fixture_root = Path(args.fixtures).resolve()
    output = Path(args.output).resolve()
    report: AcceptanceReport = {
        "schema": "fnx-spine-forge-packaged-acceptance/v1",
        "executable": str(executable),
        "cwd": str(Path.cwd()),
        "fixture_root": str(fixture_root),
        "checks": [],
        "measurements": {"acceptance_budgets": budgets},
        "failure": None,
    }
    _write_report(report_path, report)

    def record(name: str, detail: str, status: str = "PASS") -> None:
        report["checks"].append({"name": name, "status": status, "detail": detail})
        _write_report(report_path, report)

    if not fixture_root.is_dir() or not output.is_dir():
        raise ValueError("fixture and output directories must exist")
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("FNX Spine Forge")
    app.setOrganizationName("FNX")
    window = MainWindow()
    _ACTIVE_WINDOW = window
    window.resize(1440, 900)
    window.show()
    app.processEvents()
    record(
        "packaged_qapplication_mainwindow",
        f"created {type(window).__name__}; executable={executable}",
    )

    source_dir = fixture_root / "converters" / "spine38"
    source_hashes = {path.name: _sha256(path) for path in source_dir.iterdir() if path.is_file()}
    bundle_page = window.tool_pages[Tool.BUNDLE]
    bundle_page.intake.dropped.emit(str(source_dir))
    _wait_until(
        lambda: window.jobs.active_count == 0 and window._inspection is not None,
        30_000,
        "bundle inspection",
    )
    inspection = window._inspection
    if inspection is None:
        raise RuntimeError("bundle inspection did not produce a result")
    eligible = [
        bundle
        for bundle in inspection.manifest.bundles
        if inspection.states[bundle.bundle_id].value == "READY"
    ]
    if not eligible:
        raise RuntimeError("authentic Spine 3.8 fixture has no eligible bundle")
    target = bundle_page.tree.findItems(eligible[0].bundle_id, Qt.MatchFlag.MatchExactly)
    if not target:
        raise RuntimeError("inspected eligible bundle was not represented by the UI")
    target[0].setSelected(True)
    if bundle_page.target.findText("3.8.99") >= 0:
        bundle_page.target.setCurrentText("3.8.99")
    else:
        bundle_page.target.setCurrentIndex(0)
    bundle_out = output / "packaged-bundle.zip"
    window._outputs[Tool.BUNDLE] = bundle_out
    bundle_page.destination.setText(str(bundle_out))
    bundle_page.experimental.setChecked(True)
    bundle_page.source_risk.setChecked(True)
    window._refresh_controls(Tool.BUNDLE)
    if not bundle_page.convert_button.isEnabled():
        raise RuntimeError(f"bundle target did not qualify: {window.problems.toPlainText()}")
    bundle_page.convert_button.click()
    _wait_until(
        lambda: window.jobs.active_count == 0 and bundle_out.exists(), 60_000, "bundle publication"
    )
    bundle_check = window.services.inspect_bundle(bundle_out)
    if not bundle_check.manifest.assets or eligible[0].bundle_id not in {
        b.bundle_id for b in bundle_check.manifest.bundles
    }:
        raise RuntimeError("published bundle failed backend reinspection")
    if source_hashes != {
        path.name: _sha256(path) for path in source_dir.iterdir() if path.is_file()
    }:
        raise RuntimeError("bundle workflow modified source fixture files")
    record(
        "bundle_gui_inspect_qualify_convert_reinspect",
        f"{bundle_out}; assets={len(bundle_check.manifest.assets)}; source immutable",
    )

    missing = output / "missing-dependency"
    missing.mkdir(exist_ok=True)
    for filename in ("golden_ingot.json", "golden_ingot.atlas"):
        (missing / filename).write_bytes((source_dir / filename).read_bytes())
    window._load_source(Tool.BUNDLE, str(missing))
    _wait_until(
        lambda: window.jobs.active_count == 0 and window._inspection is not None,
        30_000,
        "missing dependency inspection",
    )
    missing_state = (
        window._inspection.states.get("golden_ingot.json") if window._inspection else None
    )
    if missing_state is None or missing_state.value == "READY":
        raise RuntimeError("missing texture dependency was not rejected")
    record("bundle_missing_dependency_rejected", f"state={missing_state.value}")

    skeleton_page = window.tool_pages[Tool.SKELETON]
    skeleton_source = fixture_root / "official42" / "powerup-ess.json"
    window._load_source(Tool.SKELETON, str(skeleton_source))
    _wait_until(
        lambda: window.jobs.active_count == 0 and window._skeleton is not None,
        30_000,
        "skeleton inspection",
    )
    if window._skeleton is None or window._skeleton.version != "4.2.22":
        raise RuntimeError("authentic Powerup fixture did not inspect as Spine 4.2.22")
    skeleton_page.target.setCurrentText("4.2.22")
    skeleton_page.format.setCurrentText("binary")
    skeleton_out = output / "packaged-skeleton.skel"
    window._outputs[Tool.SKELETON] = skeleton_out
    skeleton_page.destination.setText(str(skeleton_out))
    window._refresh_controls(Tool.SKELETON)
    if not skeleton_page.convert_button.isEnabled():
        raise RuntimeError(
            f"qualified skeleton conversion was disabled: {window.problems.toPlainText()}"
        )
    skeleton_page.convert_button.click()
    _wait_until(
        lambda: window.jobs.active_count == 0 and skeleton_out.exists(),
        60_000,
        "skeleton conversion",
    )
    binary_version = BinaryCodecRegistry().probe(skeleton_out.read_bytes())
    binary_document = decode_json_object(
        encode_json(BinaryCodecRegistry().codec(binary_version).decode(skeleton_out.read_bytes())),
        "validated generated Spine binary",
    )
    binary_header = binary_document.get("skeleton")
    if not isinstance(binary_header, dict):
        raise RuntimeError("converted binary omitted its skeleton header")
    binary_export = binary_header.get("spine")
    if not isinstance(binary_export, str):
        raise RuntimeError("converted binary omitted its export version")
    if binary_version != "4.2.22" or binary_export != "4.2.22":
        raise RuntimeError("converted binary failed independent Spine 4.2.22 decode validation")
    record(
        "skeleton_gui_json_to_binary",
        f"{skeleton_out}; independent codec probe/decode={binary_version}",
    )
    report["checks"].append(
        {
            "name": "converted_binary_viewer_admission",
            "status": "BOUNDARY",
            "detail": (
                "Generated binary is not admitted by B4 unless its digest is independently "
                "in the approved-binary registry."
            ),
        }
    )
    skeleton_page.format.setCurrentText("json")
    json_out = output / "packaged-skeleton.json"
    window._outputs[Tool.SKELETON] = json_out
    skeleton_page.destination.setText(str(json_out))
    window._refresh_controls(Tool.SKELETON)
    skeleton_page.convert_button.click()
    _wait_until(
        lambda: window.jobs.active_count == 0 and json_out.exists(),
        60_000,
        "skeleton binary to JSON conversion",
    )
    converted_document = decode_json_object(json_out.read_bytes(), "converted Powerup JSON")
    converted_header = converted_document.get("skeleton")
    if not isinstance(converted_header, dict):
        raise RuntimeError("converted JSON omitted its skeleton header")
    converted_export = converted_header.get("spine")
    if not isinstance(converted_export, str):
        raise RuntimeError("converted JSON omitted its export version")
    if converted_export != "4.2.22":
        raise RuntimeError("reopened 4.2.22 binary did not produce qualified JSON")
    record("skeleton_gui_binary_to_json", f"{json_out}; export=4.2.22")

    atlas_page = window.tool_pages[Tool.ATLAS]
    atlas_source = source_dir / "golden_ingot.atlas"
    window._load_source(Tool.ATLAS, str(atlas_source))
    _wait_until(
        lambda: window.jobs.active_count == 0 and window._atlas is not None,
        30_000,
        "atlas inspection",
    )
    atlas_page.version_policy.setCurrentText("3.8.75")
    atlas_page.target.setCurrentText("4.2.43")
    atlas_page.experimental.setChecked(True)
    atlas_out = output / "packaged-atlas.atlas"
    window._outputs[Tool.ATLAS] = atlas_out
    atlas_page.destination.setText(str(atlas_out))
    window._refresh_controls(Tool.ATLAS)
    if not atlas_page.convert_button.isEnabled():
        raise RuntimeError(f"qualified atlas UI route unavailable: {window.problems.toPlainText()}")
    atlas_page.convert_button.click()
    _wait_until(
        lambda: window.jobs.active_count == 0 and atlas_out.exists(),
        60_000,
        "atlas conversion",
    )
    parsed = parse_atlas(atlas_out.read_bytes())
    if not parsed.pages or not parsed.regions:
        raise RuntimeError("converted atlas did not reparse with pages and regions")
    record(
        "atlas_gui_convert_reparse",
        f"{atlas_out}; pages={len(parsed.pages)}; regions={len(parsed.regions)}",
    )

    viewer = window.viewer_page
    viewer_page = window.pages.indexOf(viewer)
    window.navigation.setCurrentRow(len(Tool))
    window.pages.setCurrentIndex(viewer_page)
    viewer_source = fixture_root / "viewer38"
    with patch.object(
        QInputDialog, "getItem", return_value=("spineboy-pro.json · JSON", True)
    ):
        viewer.open_asset(viewer_source)
    _wait_until(
        lambda: viewer._ready or viewer.status.text().startswith("VIEWER_"),
        60_000,
        "B4 runtime READY",
    )
    if not viewer._ready:
        raise RuntimeError(
            "B4 viewer failed admission/runtime: "
            f"{viewer.status.text()} {viewer.diagnostics.toPlainText()}"
        )
    record(
        "viewer_folder_discovery_and_version_selection",
        f"{viewer.source.text()} · {viewer.runtime.text()}",
    )
    record("viewer_official_runtime_ready", viewer.runtime.text())
    if viewer.animations.count() == 0:
        raise RuntimeError("runtime READY reported no selectable animations")
    viewer.animations.setCurrentIndex(0)
    _wait_until(lambda: viewer._animation_pending is None, 15_000, "animation selection")
    initial = _viewer_command(window, Command.CAPTURE_POSE, {})
    viewer.play.click()
    _wait_until(lambda: "PLAYING" in viewer.status.text(), 5_000, "play command")
    advanced_rows: list[JSONDocument] = []
    pose_error: list[str] = []
    pose_loop = QEventLoop()
    pose_poll = QTimer()
    pose_poll.setInterval(100)

    def request_pose() -> None:
        if viewer._waiting is not None:
            return

        def completed(value: JSONDocument | None, error: str | None) -> None:
            if error is not None:
                pose_error.append(error)
            elif value is not None:
                advanced_rows.append(value)
                if value != initial:
                    pose_loop.quit()

        viewer._command(Command.CAPTURE_POSE, {}, completed)

    pose_poll.timeout.connect(request_pose)
    pose_deadline = QTimer()
    pose_deadline.setSingleShot(True)
    pose_deadline.timeout.connect(pose_loop.quit)
    pose_poll.start()
    pose_deadline.start(10_000)
    pose_loop.exec()
    pose_poll.stop()
    pose_deadline.stop()
    if not advanced_rows or advanced_rows[-1] == initial:
        detail = pose_error[-1] if pose_error else "pose remained unchanged"
        raise TimeoutError(f"Animation pose did not advance: {detail}")
    advanced = advanced_rows[-1]
    if initial == advanced:
        raise RuntimeError("animation pose did not advance while playing")
    viewer.pause.click()
    _wait_until(lambda: "PAUSED" in viewer.status.text(), 5_000, "pause command")
    viewer.resume.click()
    _wait_until(lambda: "PLAYING" in viewer.status.text(), 5_000, "resume command")
    viewer.zoom_in.click()
    viewer.pan_right.click()
    capture_result = _viewer_command(window, Command.CAPTURE_FRAME, {})
    data_url = capture_result.get("png")
    if not isinstance(data_url, str):
        raise RuntimeError("B4 capture omitted PNG data")
    png, width, height = _png_info(data_url)
    capture_path = output / "viewer-frame.png"
    capture_metadata: JSONDocument = {
        key: value for key, value in capture_result.items() if key != "png"
    }
    metadata_path = output / "viewer-frame.capture.json"

    def capture_dialog(*_args: object) -> tuple[str, str]:
        return str(capture_path), "PNG image (*.png)"

    with patch.object(
        QFileDialog,
        "getSaveFileName",
        new=capture_dialog,
        autospec=False,
    ):
        viewer._save_capture(capture_result, None)
    if not capture_path.is_file() or not metadata_path.is_file():
        raise RuntimeError("GUI capture save did not publish PNG and metadata sidecar")
    saved_metadata = decode_json_object(metadata_path.read_bytes(), "capture sidecar")
    if saved_metadata.get("sha256") != capture_result.get("sha256"):
        raise RuntimeError("capture metadata checksum differs from B4 result")
    screenshot_path = output / "native-window.png"
    if not window.grab().save(str(screenshot_path)):
        raise RuntimeError("could not save native application screenshot")
    record(
        "viewer_playback_capture_and_screenshot",
        f"{width}x{height}; bytes={len(png)}; metadata={len(capture_metadata)} fields; "
        f"sha256={hashlib.sha256(png).hexdigest()}; screenshot={screenshot_path}",
    )

    viewer_hashes = {
        path.name: _sha256(path) for path in viewer_source.iterdir() if path.is_file()
    }
    for image_format in ("JPEG", "WEBP"):
        image_source = output / f"viewer-{image_format.lower()}"
        shutil.copytree(viewer_source, image_source)
        image_path = image_source / "spineboy.png"
        with Image.open(image_path) as image:
            image.convert("RGB").save(image_path, format=image_format)
        viewer.load_selection(image_source, "spineboy-pro.json")
        _wait_until(
            lambda: viewer._ready or viewer.status.text().startswith("VIEWER_"),
            60_000,
            f"packaged {image_format} WebEngine render",
        )
        if not viewer._ready:
            raise RuntimeError(
                f"packaged {image_format} texture failed: "
                f"{viewer.status.text()} {viewer.diagnostics.toPlainText()}"
            )
        record(f"packaged_{image_format.lower()}_webengine_render", viewer.runtime.text())
        if {
            path.name: _sha256(path) for path in viewer_source.iterdir() if path.is_file()
        } != viewer_hashes:
            raise RuntimeError("Packaged texture acceptance changed source fixture bytes")

    prior_session = viewer._session_id
    viewer.load_selection(fixture_root / "viewer42", "spineboy-pro.json")
    _wait_until(
        lambda: viewer._ready or viewer.status.text().startswith("VIEWER_"), 60_000, "viewer reopen"
    )
    if not viewer._ready:
        raise RuntimeError("viewer replacement did not reopen")
    if viewer._session_id == prior_session:
        raise RuntimeError("viewer replacement reused the prior B4 session identity")
    record("viewer_replacement_and_reopen", viewer.runtime.text())
    viewer.load_selection(fixture_root / "viewer43", "spineboy-pro.json")
    _wait_until(
        lambda: viewer._ready or viewer.status.text().startswith("VIEWER_"),
        60_000,
        "Spine 4.3 runtime READY",
    )
    if not viewer._ready or "official 4.3@" not in viewer.runtime.text():
        raise RuntimeError(
            f"Spine 4.3 packaged runtime did not reach READY: {viewer.runtime.text()}"
        )
    record("viewer_spine_4_3_runtime_ready", viewer.runtime.text())

    compare_started = time.monotonic()
    viewer.load_comparison(
        (
            AssetSelection(fixture_root / "viewer38", "spineboy-pro.json"),
            AssetSelection(fixture_root / "viewer42", "spineboy-pro.json"),
        )
    )
    comparison_frames = _wait_javascript(
        window,
        "JSON.stringify(Array.from(document.querySelectorAll('#sessions iframe')).map(f=>"
        "({sessionId:f.contentWindow?.fnxViewer?.sessionId ?? null,"
        "info:f.contentWindow?.fnxViewer?.info() ?? null})))",
        lambda value: isinstance(value, str) and _two_ready_sessions(value),
        "two independent comparison sessions READY",
    )
    if not isinstance(comparison_frames, str):
        raise RuntimeError("comparison session state was not JSON")
    ready_sessions = _decode_object_array(comparison_frames, "comparison session state")
    left_info = ready_sessions[0].get("info") if ready_sessions else None
    right_info = ready_sessions[1].get("info") if len(ready_sessions) > 1 else None
    if (
        len(ready_sessions) != 2
        or not is_document(left_info)
        or not is_document(right_info)
        or left_info.get("family") != "3.8"
        or right_info.get("family") != "4.2"
        or ready_sessions[0].get("sessionId") == ready_sessions[1].get("sessionId")
    ):
        raise RuntimeError(
            f"comparison did not create independent expected runtimes: {ready_sessions}"
        )
    _wait_javascript(
        window,
        "document.querySelector('#comparison button')?.disabled === false",
        lambda value: value is True,
        "shared animation control enabled",
    )
    _read_javascript(
        window,
        "(() => {document.querySelector('#comparison button')?.click();return true})()",
    )
    _wait_javascript(
        window,
        "document.querySelector('#comparison [aria-label=\"Shared animation\"]')"
        "?.options.length ?? 0",
        lambda value: isinstance(value, (int, float))
        and not isinstance(value, bool)
        and value > 0,
        "shared animation selection",
    )
    _read_javascript(
        window,
        "(() => {const s=document.querySelector('#comparison [aria-label=\"Shared animation\"]');"
        "s.selectedIndex=0;s.dispatchEvent(new Event('change',{bubbles:true}));return true})()",
    )
    _read_javascript(
        window,
        "(() => {const b=[...document.querySelectorAll('#comparison button')].find(x=>"
        "x.textContent==='Capture pair and difference');b?.click();return true})()",
    )
    difference_text = _wait_javascript(
        window,
        "document.querySelector('#comparison pre')?.textContent ?? ''",
        lambda value: isinstance(value, str) and "FRAMES_CAPTURED_NOT_VISUALLY_VERIFIED" in value,
        "paired frame capture and pixel difference",
        30_000,
    )
    if not isinstance(difference_text, str):
        raise RuntimeError("comparison difference result was not text")
    difference = decode_json_object(difference_text, "comparison result")
    metrics = difference.get("metrics")
    if (
        difference.get("status") != "FRAMES_CAPTURED_NOT_VISUALLY_VERIFIED"
        or not is_document(metrics)
        or not isinstance(metrics.get("meanAbsoluteError"), (int, float))
        or not isinstance(metrics.get("changedPixels"), int)
    ):
        raise RuntimeError(f"comparison metadata was incomplete: {difference}")

    _read_javascript(
        window,
        "(() => {const frames=Array.from(document.querySelectorAll('#sessions iframe'));"
        "Promise.all(frames.map(f=>f.contentWindow.fnxViewer.captureFrame())).then(c=>"
        "window.__fnxQaPairCaptures=c);return true})()",
    )
    captures_value = _wait_javascript(
        window,
        "window.__fnxQaPairCaptures ? JSON.stringify(window.__fnxQaPairCaptures) : ''",
        lambda value: isinstance(value, str) and value.startswith("[{") and len(value) > 1000,
        "paired comparison capture metadata",
        30_000,
    )
    if not isinstance(captures_value, str):
        raise RuntimeError("paired capture did not return serialized metadata")
    captures = _decode_object_array(captures_value, "paired captures")
    if len(captures) != 2:
        raise RuntimeError("paired comparison capture returned the wrong frame count")
    for index, capture in enumerate(captures):
        data_url = capture.get("png")
        digest = capture.get("sha256")
        if not isinstance(data_url, str) or not isinstance(digest, str):
            raise RuntimeError("paired capture omitted its image or digest")
        png, width, height = _png_info(data_url)
        if hashlib.sha256(png).hexdigest() != digest:
            raise RuntimeError("paired capture digest does not match its PNG")
        (output / f"comparison-{index}-frame.png").write_bytes(png)
        metadata: JSONDocument = {key: value for key, value in capture.items() if key != "png"}
        metadata["sha256"] = digest
        (output / f"comparison-{index}-frame.capture.json").write_text(
            json.dumps(metadata, indent=2, sort_keys=True), encoding="utf-8"
        )
        if width < 64 or height < 64:
            raise RuntimeError("comparison frame dimensions are below the capture budget")
    (output / "comparison-difference.json").write_text(difference_text, encoding="utf-8")
    record(
        "packaged_two_session_comparison_and_paired_capture",
        f"runtimes=3.8/4.2; duration={difference.get('leftDuration')}/"
        f"{difference.get('rightDuration')}; "
        f"difference={metrics}; elapsed_seconds={time.monotonic() - compare_started:.3f}",
    )

    right_session_id = ready_sessions[1].get("sessionId")
    failure_state = _read_javascript(
        window,
        "(() => {const f=document.querySelectorAll('#sessions iframe');"
        "f[0].contentWindow.fnxViewer.dispose();return JSON.stringify({"
        "left:f[0].contentWindow.fnxViewer.state,right:f[1].contentWindow.fnxViewer.state,"
        "rightSession:f[1].contentWindow.fnxViewer.sessionId,"
        "rightFamily:f[1].contentWindow.fnxViewer.info().family})})()",
    )
    if not isinstance(failure_state, str):
        raise RuntimeError("controlled one-side comparison failure returned no state")
    failed_comparison = decode_json_object(failure_state, "controlled comparison failure")
    if (
        failed_comparison.get("left") != "DISPOSED"
        or failed_comparison.get("right") not in {"READY", "PAUSED"}
        or failed_comparison.get("rightSession") != right_session_id
        or failed_comparison.get("rightFamily") != "4.2"
    ):
        raise RuntimeError(f"left-side failure corrupted the right session: {failed_comparison}")
    _read_javascript(
        window,
        "(() => {const f=document.querySelectorAll('#sessions iframe')[1];"
        "f.contentWindow.fnxViewer.captureFrame().then("
        "c=>window.__fnxQaRightCapture=c);return true})()",
    )
    right_capture = _wait_javascript(
        window,
        "window.__fnxQaRightCapture?.sha256 ?? ''",
        lambda value: isinstance(value, str) and len(value) == 64,
        "right session capture after left failure",
        15_000,
    )
    if not isinstance(right_capture, str):
        raise RuntimeError("right-side session stopped capturing after left-side failure")
    record(
        "packaged_comparison_left_failure_preserves_right_session",
        f"left={failed_comparison['left']}; right={failed_comparison['right']}; "
        f"session={right_session_id}; capture_sha256={right_capture}",
    )
    viewer.load_selection(fixture_root / "viewer42", "spineboy-pro.json")
    _wait_until(lambda: viewer._ready, 60_000, "viewer recovery after comparison failure")
    if not _one_viewer_session_active(window):
        raise RuntimeError("comparison sessions were not disposed before viewer recovery")
    record("comparison_sessions_disposed_before_recovery", "one fresh session active")

    process_tree_rss, child_process_count = _process_tree_metrics(os.getpid())
    main_rss = _rss_bytes(os.getpid())
    active_sessions_before_shutdown = (
        len(viewer._server.manager.sessions) if viewer._server is not None else 0
    )
    report["measurements"].update(
        {
            "main_rss_bytes_before_shutdown": main_rss,
            "process_tree_rss_bytes_before_shutdown": process_tree_rss,
            "child_processes_before_shutdown": child_process_count,
            "active_sessions_before_shutdown": active_sessions_before_shutdown,
            "active_jobs_before_shutdown": window.jobs.active_count,
            "viewer_callbacks_before_shutdown": int(viewer._waiting is not None)
            + len(viewer._command_queue),
            "viewer_server_owned_before_shutdown": viewer._server is not None,
        }
    )
    if (
        main_rss is None
        or main_rss > _MAX_MAIN_RSS_BYTES
        or process_tree_rss is None
        or process_tree_rss > _MAX_PROCESS_TREE_RSS_BYTES
    ):
        raise RuntimeError("packaged stability memory usage exceeded its predeclared budget")

    shutdown_complete: list[bool] = []
    viewer.shutdownFinished.connect(lambda: shutdown_complete.append(True))
    window.close()
    _wait_until(lambda: not window.isVisible(), 20_000, "application shutdown")
    _wait_until(lambda: bool(shutdown_complete), 20_000, "viewer shutdown completion")
    report["measurements"] = {
        "main_rss_bytes_before_exit": _rss_bytes(os.getpid()),
        "active_viewer_session_after_shutdown": viewer._session_id,
        "outstanding_callbacks_after_shutdown": (
            int(viewer._waiting is not None) + len(viewer._command_queue)
        ),
        "active_workers_after_shutdown": window.jobs.active_count
        + viewer._pool.activeThreadCount(),
        "local_server_owned_after_shutdown": viewer._server is not None,
        "webengine_children_rss_bytes_after_shutdown": _process_tree_metrics(os.getpid())[0],
        "webengine_child_processes_after_shutdown": _process_tree_metrics(os.getpid())[1],
        "active_sessions_after_shutdown": 0 if viewer._server is None else "owned",
        "tracked_webgl_resources": "not exposed by current production bridge",
        "budgets": budgets,
    }
    if viewer._waiting is not None or viewer._command_queue or window.jobs.active_count:
        raise RuntimeError("active callbacks or conversion workers remained after app shutdown")
    if viewer._server is not None or viewer._disposing_server is not None:
        raise RuntimeError("viewer server ownership remained after application shutdown")
    if viewer._pool.activeThreadCount() != 0:
        raise RuntimeError("viewer preparation worker remained after application shutdown")
    _write_report(report_path, report)
    record(
        "application_shutdown",
        f"active_jobs={window.jobs.active_count}; "
        f"viewer_workers={viewer._pool.activeThreadCount()}",
    )
    _ACTIVE_WINDOW = None
    return report


def _rss_bytes(pid: int) -> int | None:
    try:
        import subprocess

        result = subprocess.run(
            ["ps", "-o", "rss=", "-p", str(pid)], check=True, capture_output=True, text=True
        )
        return int(result.stdout.strip()) * 1024
    except (OSError, ValueError):
        return None


def _process_tree_metrics(pid: int) -> tuple[int | None, int]:
    try:
        import subprocess

        result = subprocess.run(
            ["ps", "-axo", "pid=,ppid=,rss="], check=True, capture_output=True, text=True
        )
        rows = {
            int(parts[0]): (int(parts[1]), int(parts[2]))
            for line in result.stdout.splitlines()
            if len(parts := line.split()) == 3
        }
        children = {pid}
        changed = True
        while changed:
            changed = False
            for child, (parent, _rss) in rows.items():
                if parent in children and child not in children:
                    children.add(child)
                    changed = True
        return (
            sum(rows[child][1] * 1024 for child in children if child in rows),
            len(children) - 1,
        )
    except (OSError, ValueError):
        return None, 0


def _write_report(path: Path, report: AcceptanceReport) -> None:
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")
    temporary.replace(path)


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="FNX Spine Forge packaged acceptance",
        allow_abbrev=False,
        exit_on_error=True,
    )
    parser.add_argument("--qa-e2e", action="store_true", required=True)
    parser.add_argument("--fixtures", required=True, action=_PathAction)
    parser.add_argument("--output", required=True, action=_PathAction)
    parsed = parser.parse_args(sys.argv[1:], namespace=SimpleNamespace())
    fixture_value: object = getattr(parsed, "fixtures", None)
    output_value: object = getattr(parsed, "output", None)
    if not isinstance(fixture_value, str) or not isinstance(output_value, str):
        parser.error("--fixtures and --output must be paths")
    args = Arguments(
        fixture_value,
        output_value,
    )
    report_path = Path(args.output).resolve() / "acceptance.json"
    try:
        report = _accept(args, report_path)
    except Exception as error:
        active_window = _ACTIVE_WINDOW
        if active_window is not None:
            shutdown: list[bool] = []
            active_window.viewer_page.shutdownFinished.connect(lambda: shutdown.append(True))
            active_window.close()
            try:
                _wait_until(
                    lambda: bool(shutdown),
                    20_000,
                    "viewer cleanup after acceptance failure",
                )
            except TimeoutError:
                pass
        existing: AcceptanceReport | None = None
        if report_path.exists():
            try:
                decoded: object = json.loads(report_path.read_text(encoding="utf-8"))
                if isinstance(decoded, dict) and isinstance(decoded.get("checks"), list):
                    existing = {
                        "schema": "fnx-spine-forge-packaged-acceptance/v1",
                        "executable": str(Path(sys.executable).resolve()),
                        "cwd": str(Path.cwd()),
                        "fixture_root": str(Path(args.fixtures).resolve()),
                        "checks": decoded["checks"],
                        "measurements": decoded.get("measurements", {}),
                        "failure": None,
                    }
            except (OSError, ValueError, TypeError):
                existing = None
        report = {
            "schema": "fnx-spine-forge-packaged-acceptance/v1",
            "executable": str(Path(sys.executable).resolve()),
            "cwd": str(Path.cwd()),
            "fixture_root": str(Path(args.fixtures).resolve()),
            "checks": existing["checks"] if existing is not None else [],
            "measurements": existing["measurements"] if existing is not None else {},
            "failure": f"{type(error).__name__}: {error}\n{traceback.format_exc()}",
        }
    report_path.parent.mkdir(parents=True, exist_ok=True)
    _write_report(report_path, report)
    print(json.dumps(report, indent=2, sort_keys=True))
    return (
        0
        if report["failure"] is None
        and all(row["status"] == "PASS" for row in report["checks"] if row["status"] != "BOUNDARY")
        else 1
    )


if __name__ == "__main__":
    raise SystemExit(main())
