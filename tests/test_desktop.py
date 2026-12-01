"""Qt integration tests for actual desktop converter interactions."""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from pathlib import Path
from threading import Event
from uuid import UUID, uuid4
from zipfile import ZIP_DEFLATED, ZipFile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QEventLoop, Qt, QTimer
from PySide6.QtWidgets import QApplication, QComboBox, QFileDialog, QListWidgetItem
from test_rc1_qualification import subset

from fnx_spine_forge.binary import BinaryCodecRegistry
from fnx_spine_forge.bundle_models import PackageContainer, SkeletonFormat
from fnx_spine_forge.conversion.planner import ConversionPlanner
from fnx_spine_forge.conversion.registry import EXACT_ROUTE_PAIRS
from fnx_spine_forge.desktop.contracts import (
    JobState,
    SkeletonConversionJob,
    SkeletonInspectionJob,
    Tool,
)
from fnx_spine_forge.desktop.jobs import MAX_CONCURRENT_JOBS, JobController
from fnx_spine_forge.desktop.services import DesktopServices, PublishedConversion
from fnx_spine_forge.desktop.window import (
    MainWindow,
    _bundle_output_dialog_options,
    _bundle_output_path,
    _folder_asset_path,
    _folder_output_path,
)
from fnx_spine_forge.json_types import encode_json
from fnx_spine_forge.models import FileType
from fnx_spine_forge.parsers import parse_atlas


@pytest.fixture(scope="module")
def application() -> QApplication:
    instance = QApplication.instance()
    return instance if instance is not None else QApplication([])


def _wait(window: MainWindow, app: QApplication) -> None:
    if window.jobs.active_count:
        loop = QEventLoop()
        timer = QTimer()
        timer.setSingleShot(True)
        timer.timeout.connect(loop.quit)

        def cleaned(_job_id: UUID) -> None:
            if window.jobs.active_count == 0:
                loop.quit()

        window.jobs.cleaned.connect(cleaned)
        if window.jobs.active_count:
            timer.start(10_000)
            loop.exec()
        window.jobs.cleaned.disconnect(cleaned)
    app.processEvents()
    assert window.jobs.active_count == 0


def test_folder_asset_path_resolves_relative_manifest_member(tmp_path: Path) -> None:
    source = tmp_path / "bundle"
    image = source / "nested" / "MafiaLogo.png"
    image.parent.mkdir(parents=True)
    image.write_bytes(b"image")
    assert _folder_asset_path(source, "nested/MafiaLogo.png") == image.resolve()
    with pytest.raises(ValueError, match="escapes"):
        _folder_asset_path(source, "../outside.png")


def test_bundle_output_path_adds_zip_extension_only_for_zip() -> None:
    assert _bundle_output_path("/tmp/converted", PackageContainer.ZIP) == Path(
        "/tmp/converted.zip"
    )
    assert _bundle_output_path("/tmp/converted.ZIP", PackageContainer.ZIP) == Path(
        "/tmp/converted.ZIP"
    )
    assert _bundle_output_path("/tmp/converted", PackageContainer.FOLDER) == Path(
        "/tmp/converted"
    )
    assert _bundle_output_path("/tmp/converted.zip", PackageContainer.FOLDER) == Path(
        "/tmp/converted"
    )


def test_folder_output_path_uses_parent_and_validates_one_new_name(tmp_path: Path) -> None:
    assert _folder_output_path(tmp_path, "converted") == tmp_path / "converted"
    with pytest.raises(ValueError, match="valid folder name"):
        _folder_output_path(tmp_path, "../converted")
    with pytest.raises(ValueError, match="valid folder name"):
        _folder_output_path(tmp_path, "CON")


def test_bundle_output_picker_uses_consistent_save_dialog_without_overwrite() -> None:
    options = _bundle_output_dialog_options()
    assert options & QFileDialog.Option.DontUseNativeDialog
    assert options & QFileDialog.Option.DontConfirmOverwrite


def test_bundle_multi_file_open_loads_parent_folder_and_stays_in_bundle(
    application: QApplication, tmp_path: Path
) -> None:
    source = tmp_path / "assets"
    source.mkdir()
    skeleton = source / "hero.json"
    atlas = source / "hero.atlas"
    texture = source / "hero.png"
    skeleton.write_text(
        json.dumps(
            {
                "skeleton": {"spine": "3.8.99"},
                "bones": [{"name": "root"}],
                "slots": [],
                "skins": [],
                "animations": {},
            }
        ),
        encoding="utf-8",
    )
    atlas.write_text(
        "hero.png\nformat: RGBA8888\nregion\n  xy: 0,0\n  size: 1,1\n",
        encoding="utf-8",
    )
    texture.write_bytes(Path("tests/fixtures/spine38/golden_ingot.png").read_bytes())
    window = MainWindow()
    window._open_bundle_selection((skeleton, atlas, texture))
    assert window._source[Tool.BUNDLE] == source
    assert window.navigation.currentRow() == list(Tool).index(Tool.BUNDLE)
    window.close()


def test_bundle_asset_activation_does_not_navigate_to_dedicated_converter(
    application: QApplication,
) -> None:
    window = MainWindow()
    window.navigation.setCurrentRow(list(Tool).index(Tool.BUNDLE))
    atlas = Path("tests/fixtures/spine38/golden_ingot.atlas").resolve()
    item = QListWidgetItem("golden_ingot.atlas")
    window._asset_paths[id(item)] = atlas
    window._asset_kinds[id(item)] = FileType.ATLAS
    window._item_callback(Tool.BUNDLE)(item)
    assert window.navigation.currentRow() == list(Tool).index(Tool.BUNDLE)
    window.close()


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


def test_bundle_convert_requires_both_route_and_source_risk_authorizations(
    application: QApplication, tmp_path: Path
) -> None:
    window = MainWindow()
    source = Path("tests/fixtures/spine38").resolve()
    window._load_source(Tool.BUNDLE, str(source))
    _wait(window, application)
    page = window.tool_pages[Tool.BUNDLE]
    assert window._inspection is not None
    bundle_id = next(
        bundle.bundle_id
        for bundle in window._inspection.manifest.bundles
        if window._inspection.states[bundle.bundle_id].value == "READY"
    )
    item = next(
        page.tree.topLevelItem(index)
        for index in range(page.tree.topLevelItemCount())
        if page.tree.topLevelItem(index).text(0) == bundle_id
    )
    item.setSelected(True)
    page.target.setCurrentText("4.2.43")
    output = tmp_path / "authorized-bundle.zip"
    window._outputs[Tool.BUNDLE] = output
    page.destination.setText(str(output))
    window._refresh_controls(Tool.BUNDLE)
    assert not page.convert_button.isEnabled()
    page.experimental.setChecked(True)
    assert not page.convert_button.isEnabled()
    page.source_risk.setChecked(True)
    assert page.convert_button.isEnabled()
    assert not page.validate_button.isEnabled()
    assert page.validate_button.text() == "Validate output"
    window.close()


def test_bundle_asset_explorer_resolves_atlas_against_selected_folder(
    application: QApplication,
) -> None:
    window = MainWindow()
    source = Path("tests/fixtures/spine38").resolve()
    window._load_source(Tool.BUNDLE, str(source))
    _wait(window, application)
    page = window.tool_pages[Tool.BUNDLE]
    atlas_item = next(
        page.asset_list.item(index)
        for index in range(page.asset_list.count())
        if page.asset_list.item(index).text().find("golden_ingot.atlas") >= 0
    )
    atlas_path = window._asset_paths[id(atlas_item)]
    assert atlas_path == source / "golden_ingot.atlas"
    assert atlas_path.is_file()

    page.asset_list.setCurrentItem(atlas_item)
    _wait(window, application)

    assert window._source[Tool.ATLAS] == atlas_path
    assert window._atlas is not None
    assert window.tool_pages[Tool.BUNDLE].preview_pixmap is not None
    window.close()


def test_bundle_mapping_reinspection_passes_same_override_to_conversion(
    application: QApplication, tmp_path: Path
) -> None:
    source = tmp_path / "mapped-atlas-bundle"
    source.mkdir()
    skeleton = subset()
    skeleton["slots"] = [{"name": "body", "bone": "root", "attachment": "body"}]
    skeleton["skins"] = [
        {
            "name": "default",
            "attachments": {"body": {"body": {"type": "region", "path": "body"}}},
        }
    ]
    (source / "hero.json").write_text(json.dumps(skeleton), encoding="utf-8")
    image = Path("tests/fixtures/spine38/golden_ingot.png").read_bytes()
    for name in ("first", "second"):
        (source / f"{name}.atlas").write_text(
            f"{name}.png\nformat: RGBA8888\nbody\n  xy: 0,0\n  size: 4,4\n",
            encoding="utf-8",
        )
        (source / f"{name}.png").write_bytes(image)
    window = MainWindow()
    page = window.tool_pages[Tool.BUNDLE]
    window._load_source(Tool.BUNDLE, str(source))
    _wait(window, application)
    assert window._inspection is not None
    diagnostic = next(
        row for row in window._inspection.manifest.diagnostics if row.code == "AMBIGUOUS_ATLAS"
    )
    candidates_value = diagnostic.context["atlases"]
    assert isinstance(candidates_value, (list, tuple))
    choice = page.mapping_controls.findChild(QComboBox)
    assert choice is not None
    assert {choice.itemData(i) for i in range(1, choice.count())} == set(candidates_value)
    choice.setCurrentIndex(1)
    _wait(window, application)
    selected = choice.currentData()
    assert window._bundle_mappings.atlases["hero.json"] == selected
    assert window._inspection is not None
    assert window._inspection.states["hero.json"].value == "READY"
    assert "AMBIGUOUS_TEXTURE" not in window.problems.toPlainText()
    target = "4.2.43"
    plan = ConversionPlanner().plan("3.8.99", target)
    assert plan.qualification is not None and not plan.qualification.qualified
    page.experimental.setChecked(True)
    page.target.setCurrentText(target)
    output = tmp_path / "mapped-atlas.zip"
    window._outputs[Tool.BUNDLE] = output
    page.destination.setText(str(output))
    window._refresh_controls(Tool.BUNDLE)
    assert page.convert_button.isEnabled()
    page.convert_button.click()
    _wait(window, application)
    assert window.status.text() == f"Bundle published: {output}"
    assert output.is_file()
    assert window.services.inspect_bundle(output).manifest.bundles
    window.close()


def test_bundle_ui_resolves_ambiguous_texture_with_validated_mapping(
    application: QApplication, tmp_path: Path
) -> None:
    source = tmp_path / "ambiguous-bundle"
    (source / "atlases").mkdir(parents=True)
    (source / "a").mkdir()
    (source / "b").mkdir()
    skeleton = {
        "skeleton": {"spine": "3.8.75"},
        "bones": [{"name": "root"}],
        "slots": [{"name": "body", "bone": "root", "attachment": "body"}],
        "skins": [
            {
                "name": "default",
                "attachments": {"body": {"body": {"type": "region", "path": "body"}}},
            }
        ],
        "animations": {},
    }
    (source / "hero.json").write_text(json.dumps(skeleton), encoding="utf-8")
    (source / "atlases" / "hero.atlas").write_text(
        "texture.png\nformat: RGBA8888\nbody\n  xy: 0,0\n  size: 4,4\n",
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
    texture_diagnostic = next(
        item for item in window._inspection.manifest.diagnostics if item.code == "AMBIGUOUS_TEXTURE"
    )
    mapping_key = (
        texture_diagnostic.path or "",
        str(texture_diagnostic.context["referenced_page"]),
    )
    assert not page.convert_button.isEnabled()
    choice = page.mapping_controls.findChild(QComboBox)
    assert choice is not None and choice.count() == 3
    candidates = tuple(choice.itemData(index) for index in range(1, choice.count()))
    assert len(candidates) == 2
    choice.setCurrentIndex(1)
    _wait(window, application)
    assert window._inspection is not None
    assert not any(d.code == "AMBIGUOUS_TEXTURE" for d in window._inspection.manifest.diagnostics)
    assert window._inspection.states["hero.json"] is not None
    selected = choice.currentData()
    assert window._bundle_mappings.textures[mapping_key] == selected
    assert window._inspection.states["hero.json"].value == "READY"
    assert "AMBIGUOUS_ATLAS" not in window.problems.toPlainText()
    page.target.setCurrentText("3.8.99")
    page.experimental.setChecked(True)
    page.source_risk.setChecked(True)
    output = tmp_path / "resolved-texture.zip"
    window._outputs[Tool.BUNDLE] = output
    page.destination.setText(str(output))
    window._refresh_controls(Tool.BUNDLE)
    assert page.convert_button.isEnabled()
    page.convert_button.click()
    _wait(window, application)
    assert window.status.text() == "Bundle published: " + str(output), window.problems.toPlainText()
    assert output.is_file()
    assert window.services.inspect_bundle(output).manifest.bundles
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
    window.close()


def test_bundle_ui_reports_missing_atlas_separately(
    application: QApplication, tmp_path: Path
) -> None:
    source = tmp_path / "missing-atlas"
    source.mkdir()
    (source / "hero.json").write_text(
        '{"skeleton":{"spine":"3.8.75"},"bones":[{"name":"root"}],'
        '"slots":[],"skins":{},"animations":{}}',
        encoding="utf-8",
    )
    window = MainWindow()
    page = window.tool_pages[Tool.BUNDLE]
    window._load_source(Tool.BUNDLE, str(source))
    _wait(window, application)
    assert window._inspection is not None
    codes = {diagnostic.code for diagnostic in window._inspection.manifest.diagnostics}
    assert not codes.intersection({"AMBIGUOUS_ATLAS", "AMBIGUOUS_TEXTURE"})
    assert "AMBIGUOUS_ATLAS" not in codes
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
    assert window._atlas_version == "3.8.75"
    target = "4.2.43"
    assert ("3.8.75", target) in EXACT_ROUTE_PAIRS
    page.target.setCurrentText(target)
    assert page.target.currentText() == target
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


def test_skeleton_target_is_independent_and_survives_refresh_and_worker_completion(
    application: QApplication, tmp_path: Path
) -> None:
    window = MainWindow()
    page = window.tool_pages[Tool.SKELETON]
    source = Path("tests/fixtures/spine38/golden_ingot.json").resolve()
    if not source.exists():
        source = Path("tests/fixtures/binary/official42/powerup-ess.json").resolve()
    window._load_source(Tool.SKELETON, str(source))
    _wait(window, application)
    assert window._skeleton is not None
    detected = window._skeleton.version
    assert detected == "3.8.75"
    assert "4.2.43" in {capability.target_version for capability in window._skeleton_capabilities}
    assert page.target.currentText() == detected
    assert page.target.findText("4.2.43") >= 0
    page.target.setCurrentText("4.2.43")
    assert window._selected_target(Tool.SKELETON) == "4.2.43"
    assert window._skeleton.version == detected
    window._refresh_controls(Tool.SKELETON)
    assert page.target.currentText() == "4.2.43"

    # A separate worker completion must not mutate this converter's destination.
    atlas_source = Path("tests/fixtures/spine38/golden_ingot.atlas").resolve()
    window._load_source(Tool.ATLAS, str(atlas_source))
    _wait(window, application)
    assert window._selected_target(Tool.SKELETON) == "4.2.43"

    output = tmp_path / "selected-target.json"
    window._outputs[Tool.SKELETON] = output
    page.destination.setText(str(output))
    page.experimental.setChecked(True)
    page.source_risk.setChecked(True)
    page.format.addItem(SkeletonFormat.JSON.value)
    page.format.setCurrentText(SkeletonFormat.JSON.value)
    window._convert(Tool.SKELETON)
    _wait(window, application)
    converted = window.services.inspect_skeleton(output)
    assert converted.version == "4.2.43"
    assert window._skeleton.version == detected
    window.close()


def test_target_version_accepts_native_keyboard_selection_and_preserves_blocked_choice(
    application: QApplication,
) -> None:
    window = MainWindow()
    page = window.tool_pages[Tool.SKELETON]
    source = Path("tests/fixtures/spine38/golden_ingot.json").resolve()
    window._load_source(Tool.SKELETON, str(source))
    _wait(window, application)

    target_index = page.target.findText("4.2.43")
    assert target_index >= 0
    page.target.setFocus()
    page.target.setCurrentIndex(target_index)
    application.processEvents()
    assert window._selected_target(Tool.SKELETON) == "4.2.43"
    window._refresh_controls(Tool.SKELETON)
    assert page.target.currentText() == "4.2.43"

    page.target.setCurrentIndex(page.target.findText("3.8.75"))
    application.processEvents()
    assert window._selected_target(Tool.SKELETON) == "3.8.75"
    window.close()


def test_source_replacement_resets_target_and_requalifies(
    application: QApplication, tmp_path: Path
) -> None:
    window = MainWindow()
    page = window.tool_pages[Tool.SKELETON]
    source = Path("tests/fixtures/spine38/golden_ingot.json").resolve()
    replacement = tmp_path / "replacement.json"
    replacement.write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
    window._load_source(Tool.SKELETON, str(source))
    _wait(window, application)
    page.target.setCurrentText("4.2.43")
    page.experimental.setChecked(True)
    window._load_source(Tool.SKELETON, str(replacement))
    assert window._selected_target(Tool.SKELETON) == ""
    assert not page.experimental.isChecked()
    _wait(window, application)
    assert window._skeleton is not None and window._skeleton.version == "3.8.75"
    assert window._selected_target(Tool.SKELETON) == "3.8.75"
    window.close()


def test_standalone_atlas_inspection_keeps_targets_unavailable_without_source_evidence(
    application: QApplication, tmp_path: Path
) -> None:
    window = MainWindow()
    page = window.tool_pages[Tool.ATLAS]
    source = tmp_path / "standalone.atlas"
    source.write_bytes(Path("tests/fixtures/spine38/golden_ingot.atlas").read_bytes())
    window._load_source(Tool.ATLAS, str(source))
    _wait(window, application)
    assert window._atlas is not None
    assert window._atlas_version is None
    assert page.target.count() > 0
    assert page.target.currentText() == ""
    unavailable = next(i for i in range(page.target.count()) if page.target.itemText(i) == "4.2.43")
    assert "evidence required" in page.target.itemData(unavailable, Qt.ItemDataRole.ToolTipRole)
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


def test_unqualified_atlas_target_requires_explicit_authorization(
    application: QApplication, tmp_path: Path
) -> None:
    window = MainWindow()
    page = window.tool_pages[Tool.ATLAS]
    source = Path("tests/fixtures/spine38/golden_ingot.atlas").resolve()
    window._load_source(Tool.ATLAS, str(source))
    _wait(window, application)
    page.version_policy.setCurrentText("3.8.75")
    unqualified_target = next(
        target
        for target in window.services.atlas_targets("3.8.75")
        if not window.services.atlas_capability("3.8.75", target).qualification.qualified
    )
    page.target.setCurrentText(unqualified_target)
    output = tmp_path / "explicit-experimental.atlas"
    window._outputs[Tool.ATLAS] = output
    page.destination.setText(str(output))
    window._refresh_controls(Tool.ATLAS)
    assert page.target.currentText() == unqualified_target
    assert not page.convert_button.isEnabled()
    page.experimental.setChecked(True)
    assert page.convert_button.isEnabled()
    window.close()


def test_window_shutdown_stops_job_submission(application: QApplication) -> None:
    window = MainWindow()
    window.jobs.stop_accepting()
    with pytest.raises(RuntimeError, match="shutting down"):
        window.jobs.submit(SkeletonInspectionJob(__import__("uuid").uuid4(), Path("missing.json")))
    window.close()


def test_failed_reinspection_cannot_reuse_old_source_qualification(
    application: QApplication, tmp_path: Path
) -> None:
    window = MainWindow()
    page = window.tool_pages[Tool.SKELETON]
    valid = Path("tests/fixtures/binary/official42/powerup-ess.json").resolve()
    window._load_source(Tool.SKELETON, str(valid))
    _wait(window, application)
    page.experimental.setChecked(True)
    output = tmp_path / "stale-qualified.json"
    window._outputs[Tool.SKELETON] = output
    page.destination.setText(str(output))
    window._refresh_controls(Tool.SKELETON)
    assert page.convert_button.isEnabled()

    invalid = tmp_path / "invalid.json"
    invalid.write_text("{}", encoding="utf-8")
    window._load_source(Tool.SKELETON, str(invalid))
    assert window._skeleton is None
    assert not page.convert_button.isEnabled()
    _wait(window, application)
    assert window._skeleton is None
    assert not page.convert_button.isEnabled()
    assert not output.exists()
    window.close()


def test_failed_job_diagnostics_are_retained_in_terminal_history(
    application: QApplication,
) -> None:
    controller = JobController()
    request = SkeletonInspectionJob(uuid4(), Path("missing-skeleton.json"))
    controller.submit(request)
    _drain_controller(controller, application)
    assert len(controller.history) == 1
    terminal = controller.history[0]
    assert terminal.state is JobState.FAILED
    assert terminal.failure is not None
    assert terminal.failure.message
    assert terminal.failure.cancelled is False


def test_output_validation_failure_remains_visible_and_typed(
    application: QApplication, tmp_path: Path
) -> None:
    invalid_output = tmp_path / "invalid-output.json"
    invalid_output.write_text("{}", encoding="utf-8")
    window = MainWindow()
    window._outputs[Tool.SKELETON] = invalid_output
    window._validate(Tool.SKELETON)
    _wait(window, application)
    assert "OUTPUT_VALIDATION_FAILED" in window.problems.toPlainText()
    terminal = window.jobs.history[-1]
    assert terminal.state is JobState.FAILED
    assert terminal.failure is not None
    assert "Skeleton" in terminal.failure.message or "skeleton" in terminal.failure.message
    window.close()


def test_conversion_backend_exception_is_visible_and_never_publishes(
    application: QApplication, tmp_path: Path
) -> None:
    class FailingServices(DesktopServices):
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
            raise RuntimeError("controlled backend conversion failure")

    window = MainWindow(FailingServices())
    source = Path("tests/fixtures/binary/official42/powerup-ess.json").resolve()
    window._load_source(Tool.SKELETON, str(source))
    _wait(window, application)
    output = tmp_path / "backend-failure.json"
    page = window.tool_pages[Tool.SKELETON]
    window._outputs[Tool.SKELETON] = output
    page.destination.setText(str(output))
    window._refresh_controls(Tool.SKELETON)
    page.convert_button.click()
    _wait(window, application)
    assert not output.exists()
    assert "controlled backend conversion failure" in window.problems.toPlainText()
    failure = window.jobs.history[-1].failure
    assert failure is not None and failure.message == "controlled backend conversion failure"
    window.close()


def test_job_submission_capacity_is_bounded(application: QApplication) -> None:
    entered = Event()
    release = Event()

    class CapacityServices(DesktopServices):
        def inspect_skeleton(self, source: Path):
            entered.set()
            release.wait()
            return DesktopServices().inspect_skeleton(
                Path("tests/fixtures/binary/official42/powerup-ess.json").resolve()
            )

    controller = JobController(CapacityServices())
    requests = tuple(
        SkeletonInspectionJob(uuid4(), Path(f"queued-{index}.json"))
        for index in range(MAX_CONCURRENT_JOBS)
    )
    for request in requests:
        controller.submit(request)
    assert entered.wait(5)
    with pytest.raises(RuntimeError, match="capacity is full"):
        controller.submit(SkeletonInspectionJob(uuid4(), Path("overflow.json")))
    release.set()
    _drain_controller(controller, application)
    assert len(controller.history) == MAX_CONCURRENT_JOBS
    assert all(job.state is JobState.SUCCEEDED for job in controller.history)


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


def test_close_finishes_after_stale_inspection_workers_are_cleaned(
    application: QApplication, tmp_path: Path
) -> None:
    entered = Event()
    release = Event()

    class HeldInspectionServices(DesktopServices):
        def inspect_skeleton(self, source: Path):
            entered.set()
            release.wait()
            return DesktopServices().inspect_skeleton(
                Path("tests/fixtures/binary/official42/powerup-ess.json").resolve()
            )

    source_a = tmp_path / "source-a.json"
    source_b = tmp_path / "source-b.json"
    fixture = Path("tests/fixtures/binary/official42/powerup-ess.json").read_text()
    source_a.write_text(fixture, encoding="utf-8")
    source_b.write_text(fixture, encoding="utf-8")
    window = MainWindow(HeldInspectionServices())
    window.show()
    window._load_source(Tool.SKELETON, str(source_a))
    assert entered.wait(5)
    window._load_source(Tool.SKELETON, str(source_b))
    window.close()
    assert window.jobs.active_count == 2
    release.set()
    _wait(window, application)
    assert window.jobs.active_count == 0
    assert not window.isVisible()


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
    _drain_controller(controller, application)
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
    _drain_controller(controller, application)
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
    if controller.active_count:
        loop = QEventLoop()
        timer = QTimer()
        timer.setSingleShot(True)
        timer.timeout.connect(loop.quit)

        def cleaned(_job_id: UUID) -> None:
            if controller.active_count == 0:
                loop.quit()

        controller.cleaned.connect(cleaned)
        if controller.active_count:
            timer.start(10_000)
            loop.exec()
        controller.cleaned.disconnect(cleaned)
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
    _drain_controller(controller, application)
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
