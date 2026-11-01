"""Typed desktop job contracts and terminal records."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import UUID

from ..bundle_models import (
    BundleInspection,
    BundleResult,
    DependencyMappings,
    PackageContainer,
    SkeletonFormat,
)
from ..conversion.atlas import CanonicalAtlas
from ..conversion.models import CanonicalSkeleton
from ..progress import ProgressEvent

if TYPE_CHECKING:
    from .services import ConversionCapability


class Tool(StrEnum):
    BUNDLE = "Bundle Converter"
    SKELETON = "Skeleton Converter"
    ATLAS = "Atlas Converter"


class JobState(StrEnum):
    QUEUED = "Queued"
    RUNNING = "Running"
    CANCELLATION_REQUESTED = "Cancellation requested"
    CANCELLED = "Cancelled"
    SUCCEEDED = "Succeeded"
    FAILED = "Failed"


@dataclass(frozen=True, slots=True)
class BundleInspectionJob:
    job_id: UUID
    source: Path
    mappings: DependencyMappings
    output_validation: bool = False


@dataclass(frozen=True, slots=True)
class SkeletonInspectionJob:
    job_id: UUID
    source: Path
    output_validation: bool = False


@dataclass(frozen=True, slots=True)
class AtlasInspectionJob:
    job_id: UUID
    source: Path
    output_validation: bool = False


@dataclass(frozen=True, slots=True)
class BundleConversionJob:
    job_id: UUID
    source: Path
    destination: Path
    target_version: str
    bundle_ids: tuple[str, ...]
    mappings: DependencyMappings
    container: PackageContainer
    skeleton_format: SkeletonFormat
    experimental_authorized: bool
    source_risk_authorized: bool


@dataclass(frozen=True, slots=True)
class SkeletonConversionJob:
    job_id: UUID
    source: Path
    destination: Path
    target_version: str
    output_format: SkeletonFormat
    experimental_authorized: bool
    source_risk_authorized: bool


@dataclass(frozen=True, slots=True)
class AtlasConversionJob:
    job_id: UUID
    source: Path
    destination: Path
    source_version: str
    target_version: str
    experimental_authorized: bool


JobRequest = (
    BundleInspectionJob
    | SkeletonInspectionJob
    | AtlasInspectionJob
    | BundleConversionJob
    | SkeletonConversionJob
    | AtlasConversionJob
)


@dataclass(frozen=True, slots=True)
class BundleInspectionResult:
    job_id: UUID
    inspection: BundleInspection


@dataclass(frozen=True, slots=True)
class SkeletonInspectionResult:
    job_id: UUID
    skeleton: CanonicalSkeleton
    capabilities: tuple[ConversionCapability, ...] = ()


@dataclass(frozen=True, slots=True)
class AtlasInspectionResult:
    job_id: UUID
    atlas: CanonicalAtlas


@dataclass(frozen=True, slots=True)
class BundleConversionResult:
    job_id: UUID
    destination: Path
    bundle: BundleResult
    published: bool


@dataclass(frozen=True, slots=True)
class SkeletonConversionResult:
    job_id: UUID
    destination: Path
    source_version: str
    target_version: str
    output_format: SkeletonFormat
    published: bool


@dataclass(frozen=True, slots=True)
class AtlasConversionResult:
    job_id: UUID
    destination: Path
    source_version: str
    target_version: str
    published: bool


JobValue = (
    BundleInspectionResult
    | SkeletonInspectionResult
    | AtlasInspectionResult
    | BundleConversionResult
    | SkeletonConversionResult
    | AtlasConversionResult
)


@dataclass(frozen=True, slots=True)
class JobResult:
    job_id: UUID
    value: JobValue


@dataclass(frozen=True, slots=True)
class JobFailure:
    job_id: UUID
    message: str
    code: str = "CONVERSION_FAILED"
    cancelled: bool = False
    published: bool = False


@dataclass(frozen=True, slots=True)
class ActiveJob:
    request: JobRequest
    state: JobState
    failure: JobFailure | None = None


@dataclass(frozen=True, slots=True)
class JobProgress:
    job_id: UUID
    event: ProgressEvent
