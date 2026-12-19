"""Strong password validation rules for BrewTIPO accounts."""

from __future__ import annotations

import re
from typing import Any

from django.core.exceptions import ValidationError

_UPPER_RE = re.compile(r"[A-Z]")
_LOWER_RE = re.compile(r"[a-z]")
_DIGIT_RE = re.compile(r"\d")
_SPECIAL_RE = re.compile(r"[^A-Za-z0-9\s]")

MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 128


class StrongPasswordValidator:
    """Enforce length and character-class requirements on every account password."""

    def __init__(
        self,
        min_length: int = MIN_PASSWORD_LENGTH,
        max_length: int = MAX_PASSWORD_LENGTH,
    ) -> None:
        self.min_length = min_length
        self.max_length = max_length

    def validate(self, password: str, user: Any | None = None) -> None:
        del user
        errors: list[Any] = []

        if len(password) < self.min_length:
            errors.append(
                ValidationError(
                    f"Password must be at least {self.min_length} characters long.",
                    code="password_too_short",
                )
            )
        if len(password) > self.max_length:
            errors.append(
                ValidationError(
                    f"Password must be at most {self.max_length} characters long.",
                    code="password_too_long",
                )
            )
        if not _UPPER_RE.search(password):
            errors.append(
                ValidationError(
                    "Password must include at least one uppercase letter (A-Z).",
                    code="password_no_upper",
                )
            )
        if not _LOWER_RE.search(password):
            errors.append(
                ValidationError(
                    "Password must include at least one lowercase letter (a-z).",
                    code="password_no_lower",
                )
            )
        if not _DIGIT_RE.search(password):
            errors.append(
                ValidationError(
                    "Password must include at least one number (0-9).",
                    code="password_no_digit",
                )
            )
        if not _SPECIAL_RE.search(password):
            errors.append(
                ValidationError(
                    "Password must include at least one special character (e.g. !@#$%^&*).",
                    code="password_no_special",
                )
            )

        if errors:
            raise ValidationError(errors)

    def get_help_text(self) -> str:
        return (
            f"Your password must be {self.min_length}-{self.max_length} characters long "
            "and include uppercase, lowercase, a number, and a special character."
        )
