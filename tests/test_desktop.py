"""Qt integration tests for actual desktop converter interactions."""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path
from threading import Event
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QComboBox

from fnx_spine_forge.binary import BinaryCodecRegistry
from fnx_spine_forge.bundle_models import SkeletonFormat
from fnx_spine_forge.conversion.registry import EXACT_ROUTE_PAIRS
from fnx_spine_forge.desktop.contracts import (
    JobState,
    SkeletonConversionJob,
    SkeletonInspectionJob,
    Tool,
)
from fnx_spine_forge.desktop.jobs import JobController
from fnx_spine_forge.desktop.services import DesktopServices, PublishedConversion
from fnx_spine_forge.desktop.window import MainWindow
from fnx_spine_forge.json_types import encode_json
from fnx_spine_forge.parsers import parse_atlas


@pytest.fixture(scope="module")
def application() -> QApplication:
    instance = QApplication.instance()
    return instance if instance is not None else QApplication([])


def _wait(window: MainWindow, app: QApplication) -> None:
    from time import monotonic, sleep

    deadline = monotonic() + 10
    while window.jobs.active_count and monotonic() < deadline:
        app.processEvents()
        sleep(0.001)
    app.processEvents()
    assert window.jobs.active_count == 0


def test_bundle_ui_converts_real_fixture_and_reinspects(
    application: QApplication, tmp_path: Path
) -> None:
    window = MainWindow()
    window.show()
    source = Path("tests/fixtures/spine38").resolve()
    window.navigation.setCurrentRow(list(Tool).index(Tool.BUNDLE))
    window._load_source(Tool.BUNDLE, str(source))
    _wait(window, application)
    page = window.tool_pages[Tool.BUNDLE]
    assert window._inspection is not None
    ready = next(
        bundle
        for bundle in window._inspection.manifest.bundles
        if window._inspection.states[bundle.bundle_id].value == "READY"
    )
    item = next(
        page.tree.topLevelItem(i)
        for i in range(page.tree.topLevelItemCount())
        if page.tree.topLevelItem(i).text(0) == ready.bundle_id
    )
    item.setSelected(True)
    page.target.setCurrentText("3.8.99")
    output = tmp_path / "gui-bundle.zip"
    window._outputs[Tool.BUNDLE] = output
    page.destination.setText(str(output))
    page.experimental.setChecked(True)
    page.source_risk.setChecked(True)
    window._convert(Tool.BUNDLE)
    _wait(window, application)
    assert output.is_file()
    checked = window.services.inspect_bundle(output)
    assert checked.manifest.assets and checked.manifest.bundles
    assert ready.bundle_id in {b.bundle_id for b in checked.manifest.bundles}
    assert source.exists()
    window.close()


def test_bundle_ui_resolves_ambiguous_texture_with_validated_mapping(
    application: QApplication, tmp_path: Path
) -> None:
    source = tmp_path / "ambiguous-bundle"
    (source / "atlases").mkdir(parents=True)
    (source / "a").mkdir()
    (source / "b").mkdir()
    (source / "hero.json").write_text(
        '{"skeleton":{"spine":"3.8.75"},"bones":[{"name":"root"}],'
        '"slots":[],"skins":{},"animations":{}}',
        encoding="utf-8",
    )
    (source / "atlases" / "hero.atlas").write_text(
        "texture.png\nsize: 4,4\nformat: RGBA8888\nregion\n  xy: 0,0\n  size: 4,4\n",
        encoding="utf-8",
    )
    png = Path("tests/fixtures/spine38/golden_ingot.png").read_bytes()
    (source / "a" / "texture.png").write_bytes(png)
    (source / "b" / "texture.png").write_bytes(png)
    window = MainWindow()
    page = window.tool_pages[Tool.BUNDLE]
    window._load_source(Tool.BUNDLE, str(source))
    _wait(window, application)
    assert window._inspection is not None
    assert any(d.code == "AMBIGUOUS_TEXTURE" for d in window._inspection.manifest.diagnostics)
    assert not page.convert_button.isEnabled()
    choice = page.mapping_controls.findChild(QComboBox)
    assert choice is not None and choice.count() == 3
    choice.setCurrentIndex(1)
    _wait(window, application)
    assert window._inspection is not None
    assert not any(d.code == "AMBIGUOUS_TEXTURE" for d in window._inspection.manifest.diagnostics)
    assert window._inspection.states["hero.json"] is not None
    window.close()


def test_bundle_ui_reports_missing_texture_separately(
    application: QApplication, tmp_path: Path
) -> None:
    source = tmp_path / "missing-texture"
    source.mkdir()
    (source / "hero.json").write_text(
        '{"skeleton":{"spine":"3.8.75"},"bones":[{"name":"root"}],'
        '"slots":[],"skins":{},"animations":{}}',
        encoding="utf-8",
    )
    (source / "hero.atlas").write_text(
        "texture.png\nsize: 4,4\nformat: RGBA8888\nregion\n  xy: 0,0\n  size: 4,4\n",
        encoding="utf-8",
    )
    window = MainWindow()
    page = window.tool_pages[Tool.BUNDLE]
    window._load_source(Tool.BUNDLE, str(source))
    _wait(window, application)
    assert window._inspection is not None
    assert any(d.code == "MISSING_TEXTURE" for d in window._inspection.manifest.diagnostics)
    assert not any(d.code == "AMBIGUOUS_TEXTURE" for d in window._inspection.manifest.diagnostics)
    assert not page.convert_button.isEnabled()
    assert page.mapping_controls.layout().count() == 0
    window.close()


def test_bundle_ui_resolves_competing_atlases_from_backend_candidates(
    application: QApplication, tmp_path: Path
) -> None:
    source = tmp_path / "ambiguous-atlas"
    source.mkdir()
    (source / "hero.json").write_text(
        '{"skeleton":{"spine":"3.8.75"},"bones":[{"name":"root"}],'
        '"slots":[],"skins":{"default":{"body":{"type":"region",'
        '"path":"body"}}},"animations":{}}',
        encoding="utf-8",
    )
    for name in ("one", "two"):
        (source / f"{name}.atlas").write_text(
            f"{name}.png\nsize: 4,4\nformat: RGBA8888\nbody\n  xy: 0,0\n  size: 4,4\n",
            encoding="utf-8",
        )
        (source / f"{name}.png").write_bytes(
            Path("tests/fixtures/spine38/golden_ingot.png").read_bytes()
        )
    window = MainWindow()
    page = window.tool_pages[Tool.BUNDLE]
    window._load_source(Tool.BUNDLE, str(source))
    _wait(window, application)
    assert window._inspection is not None
    ambiguous = next(
        d for d in window._inspection.manifest.diagnostics if d.code == "AMBIGUOUS_ATLAS"
    )
    candidates = ambiguous.context["atlases"]
    assert isinstance(candidates, (list, tuple)) and len(candidates) == 2
    choice = page.mapping_controls.findChild(QComboBox)
    assert choice is not None
    assert {choice.itemData(i) for i in range(1, choice.count())} == set(candidates)
    assert not page.convert_button.isEnabled()
    choice.setCurrentIndex(1)
    _wait(window, application)
    assert window._inspection is not None
    assert not any(d.code == "AMBIGUOUS_ATLAS" for d in window._inspection.manifest.diagnostics)
    assert window._bundle_mappings.atlases["hero.json"] == candidates[0]
    window.close()


def test_bundle_ui_converts_zip_input(application: QApplication, tmp_path: Path) -> None:
    source = Path("tests/fixtures/spine38")
    archive = tmp_path / "source.zip"
    with ZipFile(archive, "w", ZIP_DEFLATED) as bundle_archive:
        for path in source.rglob("*"):
            if path.is_file():
                bundle_archive.write(path, path.relative_to(source))
    window = MainWindow()
    window.navigation.setCurrentRow(list(Tool).index(Tool.BUNDLE))
    window._load_source(Tool.BUNDLE, str(archive))
    _wait(window, application)
    assert window._inspection is not None
    assert any(
        window._inspection.states[bundle.bundle_id].value == "READY"
        for bundle in window._inspection.manifest.bundles
    )
    page = window.tool_pages[Tool.BUNDLE]
    page.target.setCurrentText("3.8.99")
    page.experimental.setChecked(True)
    page.source_risk.setChecked(True)
    output = tmp_path / "zip-conversion.zip"
    window._outputs[Tool.BUNDLE] = output
    page.destination.setText(str(output))
    window._refresh_controls(Tool.BUNDLE)
    window._convert(Tool.BUNDLE)
    _wait(window, application)
    assert output.is_file()
    assert window.services.inspect_bundle(output).manifest.bundles
    assert archive.is_file()
    window.close()


def test_cancel_at_atomic_publication_does_not_publish(
    application: QApplication, tmp_path: Path
) -> None:
    entered = Event()
    release = Event()

    class PausedServices(DesktopServices):
        def convert_skeleton_format(
            self,
            source: Path,
            target: str,
            output: Path,
            output_format: SkeletonFormat,
            *,
            experimental: bool = False,
            allow_source_risk: bool = False,
            before_publish: Callable[[], None] | None = None,
        ) -> PublishedConversion:
            def wait_then_checkpoint() -> None:
                entered.set()
                release.wait()
                if before_publish is not None:
                    before_publish()

            return super().convert_skeleton_format(
                source,
                target,
                output,
                output_format,
                experimental=experimental,
                allow_source_risk=allow_source_risk,
                before_publish=wait_then_checkpoint,
            )

    window = MainWindow(PausedServices())
    page = window.tool_pages[Tool.SKELETON]
    source = Path("tests/fixtures/binary/official42/powerup-ess.json").resolve()
    window._load_source(Tool.SKELETON, str(source))
    _wait(window, application)
    page.target.setCurrentText("4.2.22")
    page.format.setCurrentText("binary")
    output = tmp_path / "cancelled.skel"
    window._outputs[Tool.SKELETON] = output
    page.destination.setText(str(output))
    window._refresh_controls(Tool.SKELETON)
    assert page.convert_button.isEnabled()
    page.convert_button.click()
    assert entered.wait(5)
    page.cancel_button.click()
    release.set()
    _wait(window, application)
    assert not output.exists()
    assert "CANCELLED" in window.problems.toPlainText()
    window.close()


def test_close_during_conversion_is_nonblocking_and_finishes_safely(
    application: QApplication, tmp_path: Path
) -> None:
    entered = Event()
    release = Event()

    class PausedServices(DesktopServices):
        def convert_skeleton_format(
            self,
            source: Path,
            target: str,
            output: Path,
            output_format: SkeletonFormat,
            *,
            experimental: bool = False,
            allow_source_risk: bool = False,
            before_publish: Callable[[], None] | None = None,
        ) -> PublishedConversion:
            def wait_then_checkpoint() -> None:
                entered.set()
                release.wait()
                if before_publish is not None:
                    before_publish()

            return super().convert_skeleton_format(
                source,
                target,
                output,
                output_format,
                experimental=experimental,
                allow_source_risk=allow_source_risk,
                before_publish=wait_then_checkpoint,
            )

    window = MainWindow(PausedServices())
    page = window.tool_pages[Tool.SKELETON]
    source = Path("tests/fixtures/binary/official42/powerup-ess.json").resolve()
    window._load_source(Tool.SKELETON, str(source))
    _wait(window, application)
    page.target.setCurrentText("4.2.22")
    page.format.setCurrentText("binary")
    output = tmp_path / "close-race.skel"
    window._outputs[Tool.SKELETON] = output
    window._refresh_controls(Tool.SKELETON)
    assert page.convert_button.isEnabled()
    page.convert_button.click()
    assert entered.wait(5)
    event_processed = Event()
    QTimer.singleShot(0, event_processed.set)
    window.close()
    application.processEvents()
    assert event_processed.is_set()
    assert window.jobs.active_count == 1
    release.set()
    _wait(window, application)
    assert not output.exists()
    assert window.jobs.active_count == 0


def test_skeleton_ui_converts_authentic_powerup_binary(
    application: QApplication, tmp_path: Path
) -> None:
    window = MainWindow()
    window.show()
    page = window.tool_pages[Tool.SKELETON]
    source = Path("tests/fixtures/binary/official42/powerup-ess.skel").resolve()
    window._load_source(Tool.SKELETON, str(source))
    _wait(window, application)
    assert window._skeleton is not None and window._skeleton.version == "4.2.22"
    page.target.setCurrentText("4.2.22")
    page.format.setCurrentText("json")
    output = tmp_path / "powerup-gui.json"
    window._outputs[Tool.SKELETON] = output
    page.destination.setText(str(output))
    window._convert(Tool.SKELETON)
    _wait(window, application)
    assert output.is_file() and window.services.inspect_skeleton(output).version == "4.2.22"
    window.close()


def test_skeleton_ui_publishes_real_qualified_binary(
    application: QApplication, tmp_path: Path
) -> None:
    window = MainWindow()
    window.show()
    page = window.tool_pages[Tool.SKELETON]
    source = Path("tests/fixtures/binary/official42/powerup-ess.json").resolve()
    window._load_source(Tool.SKELETON, str(source))
    _wait(window, application)
    assert window._skeleton is not None and window._skeleton.version == "4.2.22"
    page.target.setCurrentText("4.2.22")
    page.format.setCurrentText("binary")
    output = tmp_path / "powerup-gui.skel"
    window._outputs[Tool.SKELETON] = output
    page.destination.setText(str(output))
    window._convert(Tool.SKELETON)
    _wait(window, application)
    assert BinaryCodecRegistry().probe(output.read_bytes()) == "4.2.22"
    decoded = BinaryCodecRegistry().codec("4.2.22").decode(output.read_bytes())
    assert window.services.skeletons.read(encode_json(decoded)).version == "4.2.22"
    window.close()


def test_skeleton_ui_rejects_existing_destination(
    application: QApplication, tmp_path: Path
) -> None:
    window = MainWindow()
    page = window.tool_pages[Tool.SKELETON]
    source = Path("tests/fixtures/binary/official42/powerup-ess.json").resolve()
    window._load_source(Tool.SKELETON, str(source))
    _wait(window, application)
    page.target.setCurrentText("4.2.22")
    page.format.setCurrentText("json")
    output = tmp_path / "existing.json"
    output.write_text("preserved", encoding="utf-8")
    window._outputs[Tool.SKELETON] = output
    window._convert(Tool.SKELETON)
    _wait(window, application)
    assert output.read_text(encoding="utf-8") == "preserved"
    window.close()


def test_atlas_ui_converts_exact_supported_fixture_route(
    application: QApplication, tmp_path: Path
) -> None:
    window = MainWindow()
    window.show()
    page = window.tool_pages[Tool.ATLAS]
    source = Path("tests/fixtures/spine38/golden_ingot.atlas").resolve()
    window._load_source(Tool.ATLAS, str(source))
    _wait(window, application)
    assert window._atlas is not None
    page.version_policy.setCurrentText("3.8.75")
    assert window._atlas_version == "3.8.75"
    target = "4.2.43"
    assert ("3.8.75", target) in EXACT_ROUTE_PAIRS
    page.target.setCurrentText(target)
    output = tmp_path / "atlas-gui.atlas"
    window._outputs[Tool.ATLAS] = output
    page.destination.setText(str(output))
    page.experimental.setChecked(True)
    window._convert(Tool.ATLAS)
    _wait(window, application)
    assert output.is_file()
    reparsed = parse_atlas(output.read_bytes())
    assert reparsed.pages and reparsed.regions
    assert source.exists()
    window.close()


def test_unqualified_atlas_route_is_not_selectable(application: QApplication) -> None:
    window = MainWindow()
    page = window.tool_pages[Tool.ATLAS]
    source = Path("tests/fixtures/spine38/golden_ingot.atlas").resolve()
    window._load_source(Tool.ATLAS, str(source))
    _wait(window, application)
    assert page.target.findText("3.8.75") < 0
    assert not window.services.atlas_capability("3.8.75", "3.8.75").qualification.qualified
    window.close()


def test_window_shutdown_stops_job_submission(application: QApplication) -> None:
    window = MainWindow()
    window.jobs.stop_accepting()
    with pytest.raises(RuntimeError, match="shutting down"):
        window.jobs.submit(SkeletonInspectionJob(__import__("uuid").uuid4(), Path("missing.json")))
    window.close()


def test_repeated_close_is_nonblocking_and_does_not_destroy_worker(
    application: QApplication, tmp_path: Path
) -> None:
    entered = Event()
    release = Event()

    class PausedServices(DesktopServices):
        def convert_skeleton_format(
            self,
            source: Path,
            target: str,
            output: Path,
            output_format: SkeletonFormat,
            *,
            experimental: bool = False,
            allow_source_risk: bool = False,
            before_publish: Callable[[], None] | None = None,
        ) -> PublishedConversion:
            def checkpoint() -> None:
                entered.set()
                release.wait()
                if before_publish is not None:
                    before_publish()

            return super().convert_skeleton_format(
                source,
                target,
                output,
                output_format,
                experimental=experimental,
                allow_source_risk=allow_source_risk,
                before_publish=checkpoint,
            )

    window = MainWindow(PausedServices())
    source = Path("tests/fixtures/binary/official42/powerup-ess.json").resolve()
    window._load_source(Tool.SKELETON, str(source))
    _wait(window, application)
    page = window.tool_pages[Tool.SKELETON]
    page.target.setCurrentText("4.2.22")
    page.format.setCurrentText("json")
    output = tmp_path / "repeated-close.json"
    window._outputs[Tool.SKELETON] = output
    page.destination.setText(str(output))
    window._refresh_controls(Tool.SKELETON)
    page.convert_button.click()
    assert entered.wait(5)
    window.close()
    window.close()
    assert window.jobs.active_count == 1
    with pytest.raises(RuntimeError, match="shutting down"):
        window.jobs.submit(SkeletonInspectionJob(uuid4(), source))
    release.set()
    _wait(window, application)
    assert not output.exists()
    assert window.jobs.active_count == 0


def test_cancellation_before_dispatch_has_one_cancelled_terminal(
    application: QApplication, tmp_path: Path
) -> None:
    entered = Event()
    release = Event()

    class BlockedServices(DesktopServices):
        def inspect_skeleton(self, source: Path):
            if source.name == "missing-second.json":
                return DesktopServices().inspect_skeleton(
                    Path("tests/fixtures/binary/official42/powerup-ess.json").resolve()
                )
            entered.set()
            release.wait()
            return super().inspect_skeleton(source)

    controller = JobController(BlockedServices())
    controller._pool.setMaxThreadCount(1)
    first = SkeletonInspectionJob(uuid4(), Path("missing-first.json"))
    second = SkeletonInspectionJob(uuid4(), Path("missing-second.json"))
    controller.submit(first)
    assert entered.wait(5)
    controller.submit(second)
    controller.cancel(second.job_id)
    release.set()
    from time import monotonic, sleep

    deadline = monotonic() + 10
    while controller.active_count and monotonic() < deadline:
        application.processEvents()
        sleep(0.001)
    application.processEvents()
    assert controller.active_count == 0
    states = {job.request.job_id: job.state for job in controller.history}
    assert states[first.job_id] is JobState.FAILED
    assert states[second.job_id] is JobState.CANCELLED


def test_cancellation_after_successful_publication_remains_succeeded(
    application: QApplication, tmp_path: Path
) -> None:
    entered = Event()
    release = Event()

    class PublicationBarrierServices(DesktopServices):
        def convert_skeleton_format(
            self,
            source: Path,
            target: str,
            output: Path,
            output_format: SkeletonFormat,
            *,
            experimental: bool = False,
            allow_source_risk: bool = False,
            before_publish: Callable[[], None] | None = None,
        ) -> PublishedConversion:
            result = super().convert_skeleton_format(
                source,
                target,
                output,
                output_format,
                experimental=experimental,
                allow_source_risk=allow_source_risk,
                before_publish=before_publish,
            )
            entered.set()
            release.wait()
            return result

    controller = JobController(PublicationBarrierServices())
    output = tmp_path / "published-before-cancel.json"
    request = SkeletonConversionJob(
        uuid4(),
        Path("tests/fixtures/binary/official42/powerup-ess.json").resolve(),
        output,
        "4.2.22",
        SkeletonFormat.JSON,
        False,
        False,
    )
    controller.submit(request)
    assert entered.wait(5)
    assert output.is_file()
    controller.cancel(request.job_id)
    release.set()
    from time import monotonic, sleep

    deadline = monotonic() + 10
    while controller.active_count and monotonic() < deadline:
        application.processEvents()
        sleep(0.001)
    application.processEvents()
    assert controller.active_count == 0
    assert [job.state for job in controller.history].count(JobState.SUCCEEDED) == 1
    assert not any(job.state in {JobState.CANCELLED, JobState.FAILED} for job in controller.history)


def test_cancellation_during_interruptible_inspection_is_observed(
    application: QApplication, tmp_path: Path
) -> None:
    entered = Event()
    release = Event()

    class InterruptibleServices(DesktopServices):
        def inspect_skeleton(self, source: Path):
            entered.set()
            release.wait()
            return DesktopServices().inspect_skeleton(
                Path("tests/fixtures/binary/official42/powerup-ess.json").resolve()
            )

    controller = JobController(InterruptibleServices())
    job = SkeletonInspectionJob(uuid4(), Path("missing.json"))
    controller.submit(job)
    assert entered.wait(5)
    controller.cancel(job.job_id)
    release.set()
    _drain_controller(controller, application)
    assert controller.history[-1].state is JobState.CANCELLED


def _drain_controller(controller: JobController, application: QApplication) -> None:
    from time import monotonic, sleep

    deadline = monotonic() + 10
    while controller.active_count and monotonic() < deadline:
        application.processEvents()
        sleep(0.001)
    application.processEvents()
    assert controller.active_count == 0


def test_two_jobs_cannot_claim_same_normalized_destination(
    application: QApplication, tmp_path: Path
) -> None:
    entered = Event()
    release = Event()

    class PublicationBarrierServices(DesktopServices):
        def convert_skeleton_format(
            self,
            source: Path,
            target: str,
            output: Path,
            output_format: SkeletonFormat,
            *,
            experimental: bool = False,
            allow_source_risk: bool = False,
            before_publish: Callable[[], None] | None = None,
        ) -> PublishedConversion:
            entered.set()
            release.wait()
            return super().convert_skeleton_format(
                source,
                target,
                output,
                output_format,
                experimental=experimental,
                allow_source_risk=allow_source_risk,
                before_publish=before_publish,
            )

    controller = JobController(PublicationBarrierServices())
    source = Path("tests/fixtures/binary/official42/powerup-ess.json").resolve()
    output = tmp_path / "same.json"
    first = SkeletonConversionJob(
        uuid4(), source, output, "4.2.22", SkeletonFormat.JSON, False, False
    )
    second = SkeletonConversionJob(
        uuid4(),
        source,
        output.parent / "." / output.name,
        "4.2.22",
        SkeletonFormat.JSON,
        False,
        False,
    )
    controller.submit(first)
    assert entered.wait(5)
    with pytest.raises(ValueError, match="owns this output"):
        controller.submit(second)
    release.set()
    from time import monotonic, sleep

    deadline = monotonic() + 10
    while controller.active_count and monotonic() < deadline:
        application.processEvents()
        sleep(0.001)
    application.processEvents()
    assert controller.active_count == 0
    assert output.is_file()


def test_stale_inspection_cannot_replace_new_source_selection(
    application: QApplication, tmp_path: Path
) -> None:
    old_entered = Event()
    release_old = Event()

    class OrderedServices(DesktopServices):
        def inspect_skeleton(self, source: Path):
            if source.name == "slow.json":
                old_entered.set()
                release_old.wait()
            return super().inspect_skeleton(source)

    slow = tmp_path / "slow.json"
    slow.write_text(
        Path("tests/fixtures/binary/official42/powerup-ess.json").read_text(), encoding="utf-8"
    )
    fast = tmp_path / "fast.json"
    fast.write_text(
        Path("tests/fixtures/binary/official42/powerup-ess.json").read_text(), encoding="utf-8"
    )
    window = MainWindow(OrderedServices())
    window._load_source(Tool.SKELETON, str(slow))
    assert old_entered.wait(5)
    release_old.set()
    window._load_source(Tool.SKELETON, str(fast))
    _wait(window, application)
    assert window._source[Tool.SKELETON] == fast
    assert window._skeleton is not None
    assert window._source[Tool.SKELETON] == fast
    assert window._skeleton is not None and window.tool_pages[
        Tool.SKELETON
    ].intake.hint.text().endswith(str(fast))
    window.close()
