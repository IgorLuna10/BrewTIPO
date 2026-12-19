"""Django admin registrations for BrewTIPO models."""

from django.contrib import admin

from .models import (
    AnalysisJob,
    AuthSessionToken,
    Brew,
    ExportRecord,
    GearProfile,
    MediaAsset,
    ObjectPrompt,
    UserAccount,
)


@admin.register(Brew)
class BrewAdmin(admin.ModelAdmin):
    list_display = ("id", "owner", "label", "status", "dataset_use", "created_at")
    search_fields = ("id", "label", "owner__username")
    list_filter = ("status", "dataset_use")


@admin.register(MediaAsset)
class MediaAssetAdmin(admin.ModelAdmin):
    list_display = ("brew", "kind", "size_bytes", "created_at")
    list_filter = ("kind",)


@admin.register(ObjectPrompt)
class ObjectPromptAdmin(admin.ModelAdmin):
    list_display = ("brew", "label", "frame", "created_at")


@admin.register(AnalysisJob)
class AnalysisJobAdmin(admin.ModelAdmin):
    list_display = ("id", "brew", "status", "progress", "stage", "updated_at")
    list_filter = ("status",)


@admin.register(ExportRecord)
class ExportRecordAdmin(admin.ModelAdmin):
    list_display = ("brew", "export_dir", "exported_at")


@admin.register(GearProfile)
class GearProfileAdmin(admin.ModelAdmin):
    list_display = ("owner", "updated_at")
    search_fields = ("owner__username",)


@admin.register(UserAccount)
class UserAccountAdmin(admin.ModelAdmin):
    list_display = ("normalized_email", "user", "email_verified", "email_verified_at", "created_at")
    search_fields = ("normalized_email", "user__username")
    list_filter = ("email_verified",)


@admin.register(AuthSessionToken)
class AuthSessionTokenAdmin(admin.ModelAdmin):
    list_display = ("user", "created_at", "last_used_at", "expires_at")
    search_fields = ("user__username", "user__email")
