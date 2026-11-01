"""Qt thread-pool owner for typed conversion jobs and worker lifetimes."""

from __future__ import annotations

from pathlib import Path
from threading import Event, Lock
from typing import assert_never
from uuid import UUID

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal, Slot

from ..bundle_models import BundleRequest
from ..conversion.models import SourceRiskPolicy
from ..progress import CancellationToken, ProgressEvent, Stage
from .contracts import (
    ActiveJob,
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
    JobValue,
    SkeletonConversionJob,
    SkeletonConversionResult,
    SkeletonInspectionJob,
    SkeletonInspectionResult,
)
from .services import DesktopServices

MAX_CONCURRENT_JOBS = 12
MAX_WORKER_THREADS = 3
TERMINAL_HISTORY_LIMIT = 40


class _Signals(QObject):
    started = Signal(UUID)
    progress = Signal(JobProgress)
    finished = Signal(JobResult)
    failed = Signal(JobFailure)
    completed = Signal(UUID)


class _Worker(QRunnable):
    def __init__(self, request: JobRequest, services: DesktopServices) -> None:
        super().__init__()
        self.request = request
        self.services = services
        self.signals = _Signals()
        self.cancelled = Event()
        self.token = CancellationToken()

    def cancel(self) -> None:
        self.cancelled.set()
        self.token.cancel()

    def _checkpoint(self) -> None:
        if self.cancelled.is_set():
            raise InterruptedError("Cancellation completed before atomic publication")

    @Slot()
    def run(self) -> None:
        request = self.request
        token = self.token
        self.signals.started.emit(request.job_id)
        result: JobValue
        published_output = False
        try:
            self._progress(request.job_id, ProgressEvent(Stage.VALIDATING))
            match request:
                case BundleInspectionJob(job_id, source, mappings, output_validation):
                    if token.cancelled:
                        raise InterruptedError("Cancelled before inspection began")
                    inspection = self.services.inspect_bundle(source, mappings)
                    if output_validation and (
                        not inspection.manifest.assets or not inspection.manifest.bundles
                    ):
                        raise ValueError("Output package contains no valid logical bundles")
                    if token.cancelled:
                        raise InterruptedError("Cancelled after bundle inspection")
                    result = BundleInspectionResult(job_id, inspection)
                case SkeletonInspectionJob(job_id, source, output_validation):
                    if token.cancelled:
                        raise InterruptedError("Cancelled before inspection began")
                    if source.suffix.lower() == ".skel":
                        from ..binary import BinaryCodecRegistry
                        from ..json_types import encode_json

                        binary = source.read_bytes()
                        version = BinaryCodecRegistry().probe(binary)
                        document = (
                            BinaryCodecRegistry().codec(version, experimental=True).decode(binary)
                        )
                        skeleton = self.services.skeletons.read(encode_json(document))
                    else:
                        skeleton = self.services.inspect_skeleton(source)
                    if token.cancelled:
                        raise InterruptedError("Cancelled after skeleton inspection")
                    capabilities = self.services.skeleton_capabilities(skeleton)
                    if token.cancelled:
                        raise InterruptedError("Cancelled after skeleton qualification")
                    result = SkeletonInspectionResult(job_id, skeleton, capabilities)
                case AtlasInspectionJob(job_id, source, output_validation):
                    if token.cancelled:
                        raise InterruptedError("Cancelled before inspection began")
                    atlas = self.services.inspect_atlas(source)
                    if token.cancelled:
                        raise InterruptedError("Cancelled after atlas inspection")
                    result = AtlasInspectionResult(job_id, atlas)
                case BundleConversionJob(
                    job_id,
                    source,
                    destination,
                    target,
                    bundle_ids,
                    mappings,
                    container,
                    skeleton_format,
                    experimental,
                    source_risk,
                ):
                    if token.cancelled:
                        raise InterruptedError("Cancelled before conversion began")
                    bundle_request = BundleRequest(
                        source,
                        target,
                        destination,
                        bundle_ids,
                        experimental_structural=experimental,
                        source_risk_policy=(
                            SourceRiskPolicy.ALLOW_WITH_DIAGNOSTIC
                            if source_risk
                            else SourceRiskPolicy.REJECT_KNOWN_ISSUES
                        ),
                        mappings=mappings,
                        container=container,
                        skeleton_format=skeleton_format,
                    )
                    bundle = self.services.convert_bundle(
                        bundle_request,
                        progress=lambda event: self._progress(job_id, event),
                        cancellation=token,
                    )
                    if bundle.status.value == "cancelled":
                        raise InterruptedError("Cancelled before bundle publication")
                    if bundle.status.value != "completed" or not bundle.published:
                        diagnostic = bundle.report.diagnostic
                        message = diagnostic.message if diagnostic else "Bundle conversion failed"
                        raise ValueError(message)
                    published_output = True
                    result = BundleConversionResult(job_id, destination, bundle, True)
                case SkeletonConversionJob(
                    job_id,
                    source,
                    destination,
                    target,
                    output_format,
                    experimental,
                    source_risk,
                ):
                    if token.cancelled:
                        raise InterruptedError("Cancelled before conversion began")
                    self._progress(job_id, ProgressEvent(Stage.CONVERTING_SKELETON))
                    published = self.services.convert_skeleton_format(
                        source,
                        target,
                        destination,
                        output_format,
                        experimental=experimental,
                        allow_source_risk=source_risk,
                        before_publish=self._checkpoint,
                    )
                    published_output = True
                    result = SkeletonConversionResult(
                        job_id,
                        destination,
                        published.source_version,
                        published.target_version,
                        output_format,
                        True,
                    )
                case AtlasConversionJob(
                    job_id,
                    source,
                    destination,
                    source_version,
                    target,
                    experimental,
                ):
                    if token.cancelled:
                        raise InterruptedError("Cancelled before conversion began")
                    self._progress(job_id, ProgressEvent(Stage.CONVERTING_ATLAS))
                    published = self.services.convert_atlas(
                        source,
                        target,
                        destination,
                        source_version=source_version,
                        experimental=experimental,
                        before_publish=self._checkpoint,
                    )
                    published_output = True
                    result = AtlasConversionResult(
                        job_id, destination, source_version, target, True
                    )
                case _ as unreachable:
                    assert_never(unreachable)
        except Exception as exc:
            cancelled = isinstance(exc, InterruptedError) and self.cancelled.is_set()
            self.signals.failed.emit(
                JobFailure(
                    request.job_id,
                    str(exc),
                    "CANCELLED" if cancelled else "CONVERSION_FAILED",
                    cancelled,
                    published_output,
                )
            )
        else:
            self.signals.finished.emit(JobResult(request.job_id, result))
        finally:
            self.signals.completed.emit(request.job_id)

    def _progress(self, job_id: UUID, event: ProgressEvent) -> None:
        self.signals.progress.emit(JobProgress(job_id, event))


def request_destination(request: JobRequest) -> Path | None:
    match request:
        case BundleConversionJob(destination=destination):
            return destination
        case SkeletonConversionJob(destination=destination):
            return destination
        case AtlasConversionJob(destination=destination):
            return destination
        case _:
            return None


class JobController(QObject):
    """Own active jobs, bounded terminal history and normalized destinations."""

    finished = Signal(JobResult)
    failed = Signal(JobFailure)
    progress = Signal(JobProgress)
    state_changed = Signal(UUID, JobState)
    cleaned = Signal(UUID)

    def __init__(
        self, services: DesktopServices | None = None, parent: QObject | None = None
    ) -> None:
        super().__init__(parent)
        self.services = services or DesktopServices()
        self._workers: dict[UUID, _Worker] = {}
        self._jobs: dict[UUID, ActiveJob] = {}
        self._history: list[ActiveJob] = []
        self._destinations: set[Path] = set()
        self._lock = Lock()
        self._accepting = True
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(MAX_WORKER_THREADS)

    @property
    def jobs(self) -> dict[UUID, ActiveJob]:
        with self._lock:
            return dict(self._jobs)

    @property
    def history(self) -> tuple[ActiveJob, ...]:
        with self._lock:
            return tuple(self._history)

    @property
    def active_count(self) -> int:
        with self._lock:
            return len(self._workers)

    @property
    def accepting(self) -> bool:
        with self._lock:
            return self._accepting

    def submit(self, request: JobRequest) -> UUID:
        destination = request_destination(request)
        with self._lock:
            if not self._accepting:
                raise RuntimeError("Desktop application is shutting down")
            if len(self._workers) >= MAX_CONCURRENT_JOBS:
                raise RuntimeError("Desktop job capacity is full; wait for a job to finish")
            if request.job_id in self._workers or request.job_id in self._jobs:
                raise ValueError(f"Job ID {request.job_id} is already active")
            if destination is not None:
                normalized = destination.resolve(strict=False)
                if normalized in self._destinations:
                    raise ValueError("Another active job owns this output destination")
                self._destinations.add(normalized)
            worker = _Worker(request, self.services)
            self._workers[request.job_id] = worker
            self._jobs[request.job_id] = ActiveJob(request, JobState.QUEUED)
        worker.signals.started.connect(self._started)
        worker.signals.progress.connect(self.progress)
        worker.signals.finished.connect(self._finished)
        worker.signals.failed.connect(self._failed)
        worker.signals.completed.connect(self._completed)
        self._pool.start(worker)
        return request.job_id

    def cancel(self, job_id: UUID) -> None:
        with self._lock:
            worker = self._workers.get(job_id)
            job = self._jobs.get(job_id)
            if worker is None or job is None:
                return
            if job.state in {JobState.CANCELLED, JobState.FAILED, JobState.SUCCEEDED}:
                return
            worker.cancel()
            self._jobs[job_id] = ActiveJob(job.request, JobState.CANCELLATION_REQUESTED)
        self.state_changed.emit(job_id, JobState.CANCELLATION_REQUESTED)

    def cancel_all(self) -> None:
        with self._lock:
            job_ids = tuple(self._workers)
        for job_id in job_ids:
            self.cancel(job_id)

    def stop_accepting(self) -> None:
        with self._lock:
            self._accepting = False

    @Slot(UUID)
    def _started(self, job_id: UUID) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return
            state = (
                JobState.CANCELLATION_REQUESTED
                if job.state is JobState.CANCELLATION_REQUESTED
                else JobState.RUNNING
            )
            self._jobs[job_id] = ActiveJob(job.request, state)
        self.state_changed.emit(job_id, state)

    @Slot(JobResult)
    def _finished(self, result: JobResult) -> None:
        self._terminal(result.job_id, JobState.SUCCEEDED)
        self.finished.emit(result)

    @Slot(JobFailure)
    def _failed(self, failure: JobFailure) -> None:
        state = JobState.CANCELLED if failure.cancelled else JobState.FAILED
        self._terminal(failure.job_id, state, failure)
        self.failed.emit(failure)

    def _terminal(self, job_id: UUID, state: JobState, failure: JobFailure | None = None) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is not None and job.state not in {
                JobState.CANCELLED,
                JobState.FAILED,
                JobState.SUCCEEDED,
            }:
                terminal = ActiveJob(job.request, state, failure)
                self._jobs[job_id] = terminal
                self._history.append(terminal)
                del self._history[:-TERMINAL_HISTORY_LIMIT]
        self.state_changed.emit(job_id, state)

    @Slot(UUID)
    def _completed(self, job_id: UUID) -> None:
        with self._lock:
            self._workers.pop(job_id, None)
            job = self._jobs.pop(job_id, None)
            destination = request_destination(job.request) if job is not None else None
            if destination is not None:
                self._destinations.discard(destination.resolve(strict=False))
        self.cleaned.emit(job_id)
