from django.contrib.auth.mixins import UserPassesTestMixin


class RoleRequiredMixin(UserPassesTestMixin):
    """Set `allowed_roles` (iterable of Role values). Superusers always pass."""
    allowed_roles = ()

    def test_func(self):
        u = self.request.user
        return u.is_authenticated and (u.is_superuser or u.role in self.allowed_roles)
