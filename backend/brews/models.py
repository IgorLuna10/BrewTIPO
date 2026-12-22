"""Django ORM models storing Pydantic-validated v2 JSON records."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from django.conf import settings
from django.db import models

from schema import new_ulid

if TYPE_CHECKING:
    from django.db.models.manager import RelatedManager


class Brew(models.Model):
    """Primary pour-over brew session holding v2 setup, state graph, phases, and tasting."""

    if TYPE_CHECKING:
        owner_id: int | None
        media_assets: RelatedManager[MediaAsset]
        prompts: RelatedManager[ObjectPrompt]
        jobs: RelatedManager[AnalysisJob]

    id = models.CharField(primary_key=True, max_length=26, default=new_ulid, editable=False)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="brews",
    )
    label = models.CharField(max_length=200)
    created_at = models.DateTimeField()
    setup: Any = models.JSONField()
    detected_equipment: Any = models.JSONField(default=list)
    brew_note: Any = models.JSONField(null=True, blank=True)
    pour_map: Any = models.JSONField(null=True, blank=True)
    method_facts: Any = models.JSONField(null=True, blank=True)
    model_provenance: Any = models.JSONField(default=list)
    needs_manual_prompts = models.BooleanField(default=False)
    graph: Any = models.JSONField(default=dict)
    phases: Any = models.JSONField(default=list)
    sensory: Any = models.JSONField(null=True, blank=True)
    video_meta: Any = models.JSONField(null=True, blank=True)
    analysis_meta: Any = models.JSONField(null=True, blank=True)
    dataset_use = models.BooleanField(default=False)
    consented_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=32, default="created")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.label} ({self.id})"


class MediaAsset(models.Model):
    """Stored media file associated with a brew under ``media/brews/<brew_id>/``."""

    KIND_CHOICES = [
        ("raw_video", "Raw Video"),
        ("bed_photo", "Spent Bed Photo"),
        ("overlay_video", "Overlay Video"),
        ("pour_map_png", "Post-Video Pour Map PNG"),
        ("masks_rle", "COCO RLE Masks JSON"),
        ("telemetry_csv", "Scale OCR Telemetry CSV"),
    ]

    if TYPE_CHECKING:
        brew_id: str

    brew = models.ForeignKey(Brew, on_delete=models.CASCADE, related_name="media_assets")
    kind = models.CharField(max_length=24, choices=KIND_CHOICES)
    relative_path = models.CharField(max_length=512)
    content_type = models.CharField(max_length=128)
    size_bytes = models.BigIntegerField(default=0)
    sha256 = models.CharField(max_length=64, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["brew", "kind"], name="unique_media_kind_per_brew")
        ]

    def __str__(self) -> str:
        return f"{self.brew_id}:{self.kind}"


class ObjectPrompt(models.Model):
    """User-clicked point prompts initializing SAM 2.1 tracks on any frame."""

    if TYPE_CHECKING:
        brew_id: str

    brew = models.ForeignKey(Brew, on_delete=models.CASCADE, related_name="prompts")
    label = models.CharField(max_length=64)
    frame = models.IntegerField(default=0)
    points = models.JSONField(default=list)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["frame", "id"]

    def __str__(self) -> str:
        return f"{self.brew_id}:{self.label}@{self.frame}"


class AnalysisJob(models.Model):
    """Background analysis job executed by Django-Q2."""

    STATUS_CHOICES = [
        ("queued", "Queued"),
        ("running", "Running"),
        ("succeeded", "Succeeded"),
        ("failed", "Failed"),
    ]

    if TYPE_CHECKING:
        brew_id: str

    id = models.CharField(primary_key=True, max_length=26, default=new_ulid, editable=False)
    brew = models.ForeignKey(Brew, on_delete=models.CASCADE, related_name="jobs")
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default="queued")
    progress = models.FloatField(default=0.0)
    stage = models.CharField(max_length=64, default="queued")
    error = models.TextField(null=True, blank=True)
    config = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"Job {self.id} ({self.status})"


class ExportRecord(models.Model):
    """Provenance-verified export snapshot into ``BrewDataset/<brew_id>/``."""

    if TYPE_CHECKING:
        brew_id: str

    brew = models.OneToOneField(Brew, on_delete=models.CASCADE, related_name="export_record")
    export_dir = models.CharField(max_length=512)
    files = models.JSONField(default=list)
    exported_at = models.DateTimeField()

    def __str__(self) -> str:
        return f"Export {self.brew_id} -> {self.export_dir}"


class GearProfile(models.Model):
    """Per-user saved My Gear equipment profile (stored in DB, never in public MEDIA_ROOT)."""

    if TYPE_CHECKING:
        owner_id: int

    owner = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="gear_profile",
    )
    profile: Any = models.JSONField(default=dict)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        return f"GearProfile ({self.owner_id})"


class UserAccount(models.Model):
    """Enforces one unique normalized email per account and tracks email verification state."""

    if TYPE_CHECKING:
        user_id: int

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="account",
    )
    normalized_email = models.EmailField(max_length=254, unique=True)
    email_verified = models.BooleanField(default=False)
    email_verified_at = models.DateTimeField(null=True, blank=True)
    verification_token_hash = models.CharField(
        max_length=64,
        blank=True,
        default="",
        db_index=True,
    )
    verification_sent_at = models.DateTimeField(null=True, blank=True)
    verification_expires_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        status = "verified" if self.email_verified else "unverified"
        return f"{self.normalized_email} ({status})"


class AuthSessionToken(models.Model):
    """Per-user opaque bearer session token (stored hashed) for mobile & cross-site auth."""

    if TYPE_CHECKING:
        id: int
        user_id: int

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="auth_tokens",
    )
    token_hash = models.CharField(max_length=64, unique=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField(db_index=True)
    last_used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"AuthSessionToken({self.user_id}, expires={self.expires_at.isoformat()})"
