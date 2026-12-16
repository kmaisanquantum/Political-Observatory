from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from .models import User


@admin.register(User)
class PngpoUserAdmin(UserAdmin):
    list_display = ("username", "email", "role", "is_active")
    list_filter = ("role", "is_active")
    fieldsets = UserAdmin.fieldsets + (("PNGPO", {"fields": ("role", "organisation")}),)
    add_fieldsets = UserAdmin.add_fieldsets + (("PNGPO", {"fields": ("role", "organisation")}),)

    def _only_admins(self, request):
        return request.user.is_authenticated and request.user.can_administer

    has_view_permission = has_add_permission = _only_admins
    has_change_permission = has_delete_permission = lambda self, request, obj=None: self._only_admins(request)
