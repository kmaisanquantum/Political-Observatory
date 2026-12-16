from django.contrib.auth.models import AbstractUser
from django.db import models


class Role(models.TextChoices):
    SUPER_ADMIN = "super_admin", "Super Administrator"
    ADMIN = "admin", "Administrator"
    ANALYST = "analyst", "Political Analyst"
    RESEARCHER = "researcher", "Researcher"
    DATA_EDITOR = "data_editor", "Data Editor"
    JOURNALIST = "journalist", "Journalist / Media Researcher"
    PUBLIC = "public", "Public User"
    PREMIUM = "premium", "Premium Subscriber"


# Capability groups used across the app (single place to change policy).
ADMIN_ROLES = {Role.SUPER_ADMIN, Role.ADMIN}
EDITOR_ROLES = ADMIN_ROLES | {Role.DATA_EDITOR, Role.ANALYST}
ANALYST_NOTE_ROLES = ADMIN_ROLES | {Role.ANALYST, Role.RESEARCHER}
VERIFIER_ROLES = ADMIN_ROLES | {Role.ANALYST}
ANALYST_ROLES = ADMIN_ROLES | {Role.ANALYST, Role.RESEARCHER}
PREMIUM_ROLES = ANALYST_NOTE_ROLES | {Role.DATA_EDITOR, Role.JOURNALIST, Role.PREMIUM}


class User(AbstractUser):
    role = models.CharField(max_length=20, choices=Role.choices, default=Role.PUBLIC)
    organisation = models.CharField(max_length=200, blank=True)

    def has_role(self, *roles):
        return self.is_superuser or self.role in roles

    @property
    def can_edit_records(self):
        return self.is_superuser or self.role in EDITOR_ROLES

    @property
    def can_verify(self):
        return self.is_superuser or self.role in VERIFIER_ROLES

    @property
    def can_view_analyst_notes(self):
        return self.is_superuser or self.role in ANALYST_NOTE_ROLES

    @property
    def can_administer(self):
        return self.is_superuser or self.role in ADMIN_ROLES

    def save(self, *args, **kwargs):
        # Roles with admin-site access need is_staff; keep it in sync with role.
        if self.role in ADMIN_ROLES | {Role.DATA_EDITOR, Role.ANALYST}:
            self.is_staff = True
        elif not self.is_superuser:
            self.is_staff = False
        if self.role == Role.SUPER_ADMIN:
            self.is_superuser = True
        super().save(*args, **kwargs)
