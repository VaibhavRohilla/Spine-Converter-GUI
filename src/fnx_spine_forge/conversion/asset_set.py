"""Transactional conversion of a B1-resolved skeleton, atlas, and texture set."""

from __future__ import annotations

import posixpath
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path, PurePosixPath, PureWindowsPath

from ..inspection import InspectionService
from ..json_types import JSONDocument, JSONObject, decode_json_object, encode_json
from ..progress import Stage
from ..source import AssetSource
from .atlas import AtlasConverter
from .models import (
    ConversionResult,
    ConversionStatus,
    SourceRiskPolicy,
)
from .planner import ConversionPlanner
from .qualification import (
    QualificationResult,
    QualificationService,
    SourceFeature,
    inspect_features,
)
from .registry import KNOWN_EXPORT_ISSUE_PATCHES
from .skeleton import SkeletonConverter


@dataclass(frozen=True, slots=True)
class AssetSetResult:
    """Outputs are populated only after every skeleton, atlas, and dependency check passes."""

    source_version: str | None
    target_version: str
    route: tuple[str, ...]
    skeleton_path: str | None
    atlas_paths: tuple[str, ...]
    outputs: Mapping[str, bytes] | None
    status: ConversionStatus
    diagnostics: tuple[str, ...] = ()
    details: JSONObject | None = None
    qualification: QualificationResult | None = None


class AssetSetValidationError(ValueError):
    def __init__(self, message: str, asset: str, feature: str, codes: tuple[str, ...]):
        super().__init__(message)
        self.asset = asset
        self.feature = feature
        self.codes = codes


@dataclass(frozen=True, slots=True)
class RouteFailure:
    source: str
    target: str
    asset: str
    feature: str
    reason: tuple[str, ...]
    diagnostic_codes: tuple[str, ...] = ()

    def to_json(self) -> JSONObject:
        return {
            "source": self.source,
            "target": self.target,
            "asset": self.asset,
            "feature": self.feature,
            "reason": self.reason,
            "diagnostic_codes": self.diagnostic_codes,
        }


@dataclass(frozen=True, slots=True)
class RouteSuccess:
    skeleton: bytes
    atlases: dict[str, bytes]
    hops: tuple[JSONObject, ...]


class AssetSetConverter:
    """Convert one inspected B1 bundle entirely in memory, preserving texture bytes."""

    def __init__(
        self,
        planner: ConversionPlanner | None = None,
        inspection: InspectionService | None = None,
        *,
        experimental_structural: bool = False,
        stage_callback: Callable[[Stage], None] | None = None,
    ) -> None:
        self.stage_callback = stage_callback
        self.experimental_structural = experimental_structural
        self.planner = planner or ConversionPlanner()
        self.inspection = inspection or InspectionService()
        self._skeletons = SkeletonConverter(self.planner, experimental_structural=True)
        self._atlases = AtlasConverter(experimental_structural=True)

    def convert(
        self,
        origin: str | Path,
        skeleton_path: str,
        target_version: str,
        *,
        source_risk_policy: SourceRiskPolicy = SourceRiskPolicy.REJECT_KNOWN_ISSUES,
    ) -> AssetSetResult:
        manifest = self.inspection.inspect(str(origin))
        bundle = next((item for item in manifest.bundles if item.bundle_id == skeleton_path), None)
        related_paths: set[str] = set()
        if bundle is not None:
            related_paths.update((bundle.bundle_id, *bundle.atlases, *bundle.texture_pages))
        related_failure = any(
            diagnostic.severity.value in {"error", "blocker"}
            and (diagnostic.path is None or diagnostic.path in related_paths)
            for diagnostic in manifest.diagnostics
        )
        if bundle is None or bundle.validation_state != "valid" or related_failure:
            return AssetSetResult(
                None,
                target_version,
                (),
                skeleton_path,
                (),
                None,
                ConversionStatus.REJECTED,
                ("B1 did not resolve a valid logical asset bundle",),
                {"diagnostics": tuple(d.code for d in manifest.diagnostics)},
            )
        if len(bundle.skeletons) != 1 or not bundle.atlases:
            return AssetSetResult(
                None,
                target_version,
                (),
                skeleton_path,
                bundle.atlases,
                None,
                ConversionStatus.REJECTED,
                ("Asset bundle must resolve exactly one JSON skeleton and at least one atlas",),
            )
        try:
            with AssetSource(origin, self.inspection.config.source_limits) as source:
                skeleton = source.read(skeleton_path)
                atlas_data = {name: source.read(name) for name in bundle.atlases}
                texture_data = {name: source.read(name) for name in bundle.texture_pages}
        except (OSError, ValueError, KeyError) as exc:
            return AssetSetResult(
                None,
                target_version,
                (),
                skeleton_path,
                bundle.atlases,
                None,
                ConversionStatus.REJECTED,
                (f"Unable to stage asset bundle: {exc}",),
            )
        try:
            source_version = self._skeletons.read(skeleton).version
        except (ValueError, UnicodeError) as exc:
            return AssetSetResult(
                None,
                target_version,
                (),
                skeleton_path,
                bundle.atlases,
                None,
                ConversionStatus.REJECTED,
                (str(exc),),
            )
        plan = self.planner.structural_plan(source_version, target_version)
        route = plan.route
        if not plan.executable and len(route) < 3:
            return AssetSetResult(
                source_version,
                target_version,
                route,
                skeleton_path,
                bundle.atlases,
                None,
                ConversionStatus.REJECTED,
                plan.diagnostics,
            )

        try:
            self._validate_stage(
                {skeleton_path: skeleton, **atlas_data, **texture_data}, skeleton_path
            )
        except (ValueError, UnicodeError) as exc:
            failed_asset = (
                exc.asset if isinstance(exc, AssetSetValidationError) else skeleton_path
            )
            diagnostic_codes = (
                exc.codes if isinstance(exc, AssetSetValidationError) else ()
            )
            failed_feature = (
                exc.feature if isinstance(exc, AssetSetValidationError) else "source"
            )
            return AssetSetResult(
                source_version,
                target_version,
                route,
                skeleton_path,
                bundle.atlases,
                None,
                ConversionStatus.REJECTED,
                (str(exc),),
                {
                    "failed_stage": "source",
                    "asset": failed_asset,
                    "feature": failed_feature,
                    "diagnostic_codes": diagnostic_codes,
                    "reason": str(exc),
                },
            )

        if (
            source_version in KNOWN_EXPORT_ISSUE_PATCHES
            and source_risk_policy is SourceRiskPolicy.REJECT_KNOWN_ISSUES
        ):
            rejected = self._skeletons.convert(
                skeleton, target_version, source_risk_policy=source_risk_policy
            )
            return AssetSetResult(
                source_version,
                target_version,
                route,
                skeleton_path,
                bundle.atlases,
                None,
                ConversionStatus.REJECTED,
                rejected.diagnostics,
                {"diagnostic_codes": rejected.diagnostic_codes, "provenance": rejected.provenance},
            )

        canonical = self._skeletons.read(skeleton, migration_target=target_version)
        features = inspect_features(canonical.semantic, canonical.document) | {SourceFeature.ATLAS}
        unqualified: QualificationResult | None = None
        failures: list[RouteFailure] = []
        for candidate in self.planner.candidate_routes(source_version, target_version):
            q = QualificationService().evaluate(
                source_version,
                target_version,
                candidate,
                features,
                experimental_structural=self.experimental_structural,
            )
            if not q.qualified and not self.experimental_structural:
                if unqualified is None:
                    unqualified = q
                continue
            attempted = self._execute_route(
                skeleton, atlas_data, texture_data, skeleton_path, candidate, source_risk_policy
            )
            if isinstance(attempted, RouteFailure):
                failures.append(attempted)
                continue
            current_skeleton, current_atlases, hop_results = (
                attempted.skeleton,
                attempted.atlases,
                attempted.hops,
            )
            outputs = {skeleton_path: current_skeleton, **current_atlases, **texture_data}
            return AssetSetResult(
                source_version,
                target_version,
                candidate,
                skeleton_path,
                bundle.atlases,
                outputs,
                ConversionStatus.STRUCTURALLY_VERIFIED,
                details={
                    "per_hop": tuple(hop_results),
                    "rejected_routes": tuple(failure.to_json() for failure in failures),
                    "source_risk_warnings": (
                        ("SOURCE_EXPORT_KNOWN_BUG",)
                        if source_version in KNOWN_EXPORT_ISSUE_PATCHES
                        and source_risk_policy is SourceRiskPolicy.ALLOW_WITH_DIAGNOSTIC
                        else ()
                    ),
                    "texture_sha256": {
                        name: sha256(data).hexdigest() for name, data in texture_data.items()
                    },
                    "textures_unchanged": True,
                    "structural_verification": "every_hop_and_asset_set",
                    "experimental_structural": self.experimental_structural,
                },
                qualification=q,
            )
        if unqualified is not None and not failures:
            return AssetSetResult(
                source_version,
                target_version,
                unqualified.selected_path,
                skeleton_path,
                bundle.atlases,
                None,
                ConversionStatus.REJECTED,
                unqualified.missing_evidence,
                {
                    "experimental_structural": False,
                    "diagnostic_codes": tuple(unqualified.diagnostic_codes),
                },
                qualification=unqualified,
            )
        failed = (
            failures[0]
            if failures
            else RouteFailure(
                source_version, target_version, skeleton_path, "route", plan.diagnostics
            )
        )
        return AssetSetResult(
            source_version,
            target_version,
            route,
            skeleton_path,
            bundle.atlases,
            None,
            ConversionStatus.REJECTED,
            failed.reason,
            {"failed_hop": failed.to_json()},
        )

    def _execute_route(
        self,
        skeleton: bytes,
        atlases: dict[str, bytes],
        textures: dict[str, bytes],
        skeleton_path: str,
        route: tuple[str, ...],
        source_risk_policy: SourceRiskPolicy,
    ) -> RouteSuccess | RouteFailure:
        current_skeleton, current_atlases = skeleton, atlases
        hop_results: list[JSONObject] = []
        for left, right in zip(route, route[1:]):
            if self.stage_callback is not None:
                self.stage_callback(Stage.CONVERTING_SKELETON)
            result = self._convert_hop(current_skeleton, left, right, source_risk_policy)
            if result.output is None or result.status is ConversionStatus.REJECTED:
                return RouteFailure(
                    left,
                    right,
                    skeleton_path,
                    result.unsupported_features[0]
                    if result.unsupported_features
                    else "skeleton_migration",
                    result.diagnostics,
                    result.diagnostic_codes,
                )
            try:
                if self.stage_callback is not None:
                    self.stage_callback(Stage.CONVERTING_ATLAS)
                next_atlases = {
                    name: self._atlases.convert(data, right, source_version=left)
                    for name, data in current_atlases.items()
                }
                portable_skeleton = self._portable_asset_paths(
                    result.output, skeleton_path, tuple(textures)
                )
                self._validate_stage(
                    {skeleton_path: portable_skeleton, **next_atlases, **textures}, skeleton_path
                )
            except (ValueError, UnicodeError, OSError) as exc:
                asset = (
                    exc.asset
                    if isinstance(exc, AssetSetValidationError)
                    else next(iter(current_atlases), skeleton_path)
                )
                feature = (
                    exc.feature
                    if isinstance(exc, AssetSetValidationError)
                    else "atlas_or_cross_file_reference"
                )
                codes = exc.codes if isinstance(exc, AssetSetValidationError) else ()
                return RouteFailure(left, right, asset, feature, (str(exc),), codes)
            current_skeleton, current_atlases = portable_skeleton, next_atlases
            hop_evidence: JSONObject = {
                "source": left,
                "target": right,
                "skeleton": "validated",
                "atlases": len(next_atlases),
                "texture_pages": len(textures),
                "statistics": result.statistics,
                "unsupported_features": result.unsupported_features,
                "qualification": result.qualification.to_json() if result.qualification else None,
            }
            hop_results.append(hop_evidence)
        return RouteSuccess(current_skeleton, current_atlases, tuple(hop_results))

    @staticmethod
    def _portable_asset_paths(
        skeleton: bytes, skeleton_path: str, texture_paths: tuple[str, ...]
    ) -> bytes:
        """Replace machine-local Spine folders with paths inside the resolved bundle."""
        document = decode_json_object(skeleton, "converted skeleton")
        metadata_value = document.get("skeleton")
        if not isinstance(metadata_value, dict):
            raise AssetSetValidationError(
                "Converted skeleton metadata must be an object",
                skeleton_path,
                "skeleton_metadata",
                (),
            )
        metadata: JSONDocument = metadata_value
        texture_directories = tuple(
            str(PurePosixPath(path).parent) for path in texture_paths
        )
        shared_texture_directory = (
            posixpath.commonpath(texture_directories) if texture_directories else "."
        )
        if not shared_texture_directory:
            shared_texture_directory = "."
        skeleton_directory = str(PurePosixPath(skeleton_path).parent)
        relative_texture_directory = posixpath.relpath(
            shared_texture_directory, skeleton_directory
        )
        if relative_texture_directory == ".":
            relative_texture_directory = ""
        elif not relative_texture_directory.endswith("/"):
            relative_texture_directory += "/"

        for field, replacement in (("images", relative_texture_directory), ("audio", "")):
            value = metadata.get(field)
            if isinstance(value, str) and (
                PurePosixPath(value).is_absolute() or PureWindowsPath(value).is_absolute()
            ):
                metadata[field] = replacement
        return encode_json(document)

    def _convert_hop(
        self,
        source: bytes,
        source_version: str,
        target_version: str,
        source_risk_policy: SourceRiskPolicy,
    ) -> ConversionResult:
        """Execute exactly one registered edge, independent of longer planner paths."""
        return self._skeletons.convert(
            source, target_version, source_risk_policy=source_risk_policy
        )

    def _validate_stage(self, files: Mapping[str, bytes], skeleton_path: str) -> None:
        """Re-run B1 dependency resolution over an isolated staged directory."""
        import tempfile

        try:
            skeleton_version = self._skeletons.read(files[skeleton_path]).version
        except (KeyError, ValueError, UnicodeError) as exc:
            raise AssetSetValidationError(
                f"Staged skeleton could not be read: {exc}",
                skeleton_path,
                "skeleton_semantics",
                (),
            ) from exc
        for atlas_path, payload in files.items():
            if atlas_path.endswith(".atlas"):
                try:
                    self._atlases.read(payload).geometry(skeleton_version)
                except (ValueError, UnicodeError) as exc:
                    raise AssetSetValidationError(
                        f"Staged atlas schema does not match skeleton Spine "
                        f"{skeleton_version!r}: {exc}",
                        atlas_path,
                        "atlas_schema_version_mismatch",
                        (),
                    ) from exc

        with tempfile.TemporaryDirectory(prefix="fnx-spine-stage-") as directory:
            root = Path(directory)
            for name, data in files.items():
                target = root.joinpath(*Path(name).parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
            # Overrides are source-wide; each validation stage contains one selected bundle.
            inspection = InspectionService(
                version_registry=self.inspection.versions,
                config=self.inspection.config,
                atlas_overrides={
                    k: v for k, v in self.inspection.atlas_overrides.items() if k in files
                },
                texture_overrides={
                    k: v for k, v in self.inspection.texture_overrides.items() if k[0] in files
                },
            )
            report = inspection.inspect(str(root))
            staged = next(
                (item for item in report.bundles if item.bundle_id == skeleton_path), None
            )
            if staged is None or staged.validation_state != "valid":
                relevant = tuple(
                    diagnostic
                    for diagnostic in report.diagnostics
                    if diagnostic.path == skeleton_path
                    or diagnostic.severity.value in {"error", "blocker"}
                )
                reasons = tuple(f"{item.code}: {item.message}" for item in relevant)
                failed = relevant[0] if relevant else None
                asset = failed.path if failed is not None and failed.path else skeleton_path
                feature = (
                    "skeleton_semantics" if asset == skeleton_path else "atlas_or_texture_reference"
                )
                raise AssetSetValidationError(
                    "Staged skeleton/atlas/texture references failed B1 validation: "
                    + ("; ".join(reasons) or "bundle unresolved"),
                    asset,
                    feature,
                    tuple(item.code for item in relevant),
                )
