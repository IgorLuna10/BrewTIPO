"""Root URL routing for BrewTIPO."""

from django.contrib import admin
from django.urls import path

from brews.api import api

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/", api.urls),
]
