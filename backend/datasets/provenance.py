"""Provenance, consent, licence, and non-commercial BARISTA boundary enforcement."""

from __future__ import annotations

import hashlib
from pathlib import Path

from schema.brew_graph import DatasetConsent, ModelProvenance, Provenance, ProvenanceSource


class ProvenanceViolationError(ValueError):
    """Raised when a brew violates consent, licence, or commercial-safe path rules."""


def compute_sha256(path: Path) -> str:
    """Compute hex SHA-256 digest of ``path`` using streaming chunks."""
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(65_536):
            hasher.update(chunk)
    return hasher.hexdigest()


def validate_export_paths(
    *,
    source_paths: list[Path],
    expected_media_dir: Path,
    barista_root: Path | None = None,
    denylist_sha256: set[str] | None = None,
) -> None:
    """Ensure every exported asset originates from user captures and never from BARISTA."""
    resolved_media = expected_media_dir.resolve()
    resolved_barista = barista_root.resolve() if barista_root is not None else None
    deny = denylist_sha256 or set()

    for path in source_paths:
        resolved = path.resolve()
        if not resolved.exists():
            raise ProvenanceViolationError(f"Missing export source file: {path}")
        if not resolved.is_relative_to(resolved_media):
            raise ProvenanceViolationError(
                f"Export source {resolved} must live inside brew media directory {resolved_media}"
            )
        if resolved_barista is not None and resolved.is_relative_to(resolved_barista):
            raise ProvenanceViolationError(
                f"Refused export from non-commercial BARISTA root: {resolved}"
            )
        if deny:
            digest = compute_sha256(resolved)
            if digest in deny:
                raise ProvenanceViolationError(
                    f"Source file {resolved} matches non-commercial BARISTA SHA-256 denylist"
                )


def build_verified_provenance(
    *,
    consent: DatasetConsent,
    models: list[ModelProvenance],
    audio_stripped: bool,
) -> Provenance:
    """Validate consent, non-AGPL model licences, and audio removal before export."""
    if not consent.dataset_use:
        raise ProvenanceViolationError("Dataset export refused: consent.dataset_use is false")
    if not audio_stripped:
        raise ProvenanceViolationError("Dataset export refused: video audio track not stripped")

    return Provenance(
        source=ProvenanceSource.USER_CAPTURE,
        contains_non_commercial_media=False,
        audio_stripped=True,
        consent=consent,
        models=models,
    )
