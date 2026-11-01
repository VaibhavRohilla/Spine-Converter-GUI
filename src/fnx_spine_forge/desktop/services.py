"""Typed desktop composition over the qualified B1–B3 conversion services.

This module intentionally owns no discovery, migration, qualification or publishing
rules. It exposes the existing backend capabilities in records suitable for Qt UI.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from ..atomic_io import write_bytes_exclusive
from ..binary import BinaryCodecRegistry
from ..bundle import BundleService
from ..bundle_models import (
    BundleInspection,
    BundleRequest,
    BundleResult,
    DependencyMappings,
    PackageContainer,
    SkeletonFormat,
)
from ..conversion.atlas import AtlasConverter, CanonicalAtlas
from ..conversion.models import CanonicalSkeleton, SourceRiskPolicy
from ..conversion.qualification import QualificationResult, inspect_features
from ..conversion.registry import EXACT_ROUTE_PAIRS, SUPPORTED_PATCH_VERSIONS
from ..conversion.skeleton import SkeletonConverter
from ..json_types import encode_json
from ..progress import CancellationToken, ProgressEvent


@dataclass(frozen=True, slots=True)
class ConversionCapability:
    source_version: str
    target_version: str
    qualification: QualificationResult
    experimental_required: bool


@dataclass(frozen=True, slots=True)
class PublishedConversion:
    output: Path
    source_version: str
    target_version: str
    diagnostic_messages: tuple[str, ...]


class DesktopServices:
    """Composition root for desktop jobs; capability answers come from B2/B3."""

    def __init__(self, bundles: BundleService | None = None) -> None:
        self.bundles = bundles or BundleService()
        self.skeletons = SkeletonConverter()
        self.atlases = AtlasConverter()

    def inspect_bundle(
        self, source: str | Path, mappings: DependencyMappings | None = None
    ) -> BundleInspection:
        return self.bundles.inspect_source(source, mappings)

    def convert_bundle(
        self,
        request: BundleRequest,
        *,
        progress: Callable[[ProgressEvent], None] | None = None,
        cancellation: CancellationToken | None = None,
    ) -> BundleResult:
        return self.bundles.convert_bundle(
            request, progress=progress, cancellation=cancellation
        )

    def inspect_skeleton(self, source: Path) -> CanonicalSkeleton:
        return self.skeletons.read(source)

    def skeleton_capabilities(self, source: CanonicalSkeleton) -> tuple[ConversionCapability, ...]:
        capabilities: list[ConversionCapability] = []
        for target in sorted(SUPPORTED_PATCH_VERSIONS):
            if target == source.version:
                continue
            features = inspect_features(source.semantic, source.document)
            result = self.skeletons.planner.plan(
                source.version, target, source_features=features
            )
            qualification = result.qualification
            if qualification is not None:
                capabilities.append(
                    ConversionCapability(
                        source.version,
                        target,
                        qualification,
                        not qualification.qualified,
                    )
                )
        return tuple(capabilities)

    def convert_skeleton(
        self,
        source: Path,
        target: str,
        output: Path,
        *,
        experimental: bool = False,
        allow_source_risk: bool = False,
        before_publish: Callable[[], None] | None = None,
    ) -> PublishedConversion:
        converter = SkeletonConverter(experimental_structural=experimental)
        result = converter.convert(
            source,
            target,
            source_risk_policy=(
                SourceRiskPolicy.ALLOW_WITH_DIAGNOSTIC
                if allow_source_risk
                else SourceRiskPolicy.REJECT_KNOWN_ISSUES
            ),
        )
        if result.output is None:
            raise ValueError("; ".join(result.diagnostics) or "Skeleton conversion was rejected")
        write_bytes_exclusive(output, result.output, before_publish=before_publish)
        return PublishedConversion(
            output,
            result.source_version or "unknown",
            result.target_version,
            result.diagnostics,
        )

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
        """Convert and publish bytes matching the selected, validated format."""
        registry = BinaryCodecRegistry()
        if source.suffix.lower() == ".skel":
            source_bytes = source.read_bytes()
            source_version = registry.probe(source_bytes)
            document = registry.codec(
                source_version, experimental=experimental
            ).decode(source_bytes)
            canonical = self.skeletons.read(encode_json(document))
        else:
            canonical = self.skeletons.read(source)
        if target == canonical.version:
            converted = canonical.document
            diagnostics: tuple[str, ...] = ()
            source_version = canonical.version
        else:
            result = SkeletonConverter(experimental_structural=experimental).convert(
                encode_json(canonical.document), target,
                source_risk_policy=(
                    SourceRiskPolicy.ALLOW_WITH_DIAGNOSTIC
                    if allow_source_risk else SourceRiskPolicy.REJECT_KNOWN_ISSUES
                ),
            )
            if result.output is None:
                raise ValueError("; ".join(result.diagnostics) or "Skeleton conversion rejected")
            converted = self.skeletons.read(result.output).document
            diagnostics = result.diagnostics
            source_version = result.source_version or canonical.version
        if output_format is SkeletonFormat.JSON:
            if output.suffix.lower() != ".json":
                raise ValueError("JSON output destination must have a .json extension")
            payload = encode_json(converted)
            self.skeletons.read(payload)
        elif output_format is SkeletonFormat.BINARY:
            if output.suffix.lower() != ".skel":
                raise ValueError("Binary output destination must have a .skel extension")
            encoder = registry.codec(target, experimental=experimental)
            if not encoder.capability.encode:
                raise ValueError(f"No binary writer is available for Spine {target}")
            payload = encoder.encode(converted)
            self.skeletons.read(encode_json(encoder.decode(payload)))
        else:
            raise ValueError("Unsupported skeleton output format")
        if output_format is SkeletonFormat.JSON:
            self.skeletons.read(payload)
        else:
            decoded = registry.codec(target, experimental=experimental).decode(payload)
            self.skeletons.read(encode_json(decoded))
        write_bytes_exclusive(output, payload, before_publish=before_publish)
        return PublishedConversion(output, source_version, target, diagnostics)

    def inspect_atlas(self, source: Path) -> CanonicalAtlas:
        return self.atlases.read(source)

    def atlas_capability(self, source_version: str, target_version: str) -> ConversionCapability:
        qualification = self.atlases.qualification(source_version, target_version)
        return ConversionCapability(
            source_version,
            target_version,
            qualification,
            not qualification.qualified,
        )

    @staticmethod
    def atlas_source_versions() -> tuple[str, ...]:
        return tuple(sorted({source for source, _ in EXACT_ROUTE_PAIRS}))

    @staticmethod
    def atlas_targets(source_version: str) -> tuple[str, ...]:
        return tuple(
            sorted(target for source, target in EXACT_ROUTE_PAIRS if source == source_version)
        )

    def convert_atlas(
        self,
        source: Path,
        target: str,
        output: Path,
        *,
        source_version: str,
        experimental: bool = False,
        before_publish: Callable[[], None] | None = None,
    ) -> PublishedConversion:
        converter = AtlasConverter(experimental_structural=experimental)
        payload = converter.convert(source, target, source_version=source_version)
        self.atlases.read(payload)
        write_bytes_exclusive(output, payload, before_publish=before_publish)
        return PublishedConversion(output, source_version, target, ())

    def skeleton_output_formats(
        self, source: CanonicalSkeleton, target: str, *, experimental: bool = False
    ) -> tuple[SkeletonFormat, ...]:
        """Return output formats admitted by the exact source/target capabilities."""
        from ..binary import BinaryCodecRegistry
        from ..conversion.planner import ConversionPlanner

        if target == source.version:
            formats = [SkeletonFormat.JSON]
            capability = next(
                (item for item in BinaryCodecRegistry().capabilities()
                 if item.version == target and item.encode and item.semantically_qualified),
                None,
            )
            if capability is not None:
                formats.append(SkeletonFormat.BINARY)
            return tuple(formats)
        plan = ConversionPlanner().structural_plan(source.version, target)
        if not plan.executable or plan.qualification is None:
            return ()
        formats = [SkeletonFormat.JSON]
        try:
            if BinaryCodecRegistry().codec(
                target, experimental=experimental
            ).capability.encode:
                formats.append(SkeletonFormat.BINARY)
        except ValueError:
            pass
        return tuple(formats)

    @staticmethod
    def bundle_request(
        source: str | Path,
        target: str,
        output: Path,
        *,
        bundle_ids: tuple[str, ...],
        experimental: bool,
        container: PackageContainer,
        skeleton_format: SkeletonFormat,
        allow_source_risk: bool,
    ) -> BundleRequest:
        return BundleRequest(
            source=source,
            target=target,
            output=output,
            bundle_ids=bundle_ids,
            experimental_structural=experimental,
            container=container,
            skeleton_format=skeleton_format,
            source_risk_policy=(
                SourceRiskPolicy.ALLOW_WITH_DIAGNOSTIC
                if allow_source_risk
                else SourceRiskPolicy.REJECT_KNOWN_ISSUES
            ),
        )


def atlas_route_exists(source: str, target: str) -> bool:
    """Expose exact route existence without embedding route lists in widgets."""
    return (source, target) in EXACT_ROUTE_PAIRS
