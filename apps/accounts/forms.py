from django.contrib.auth.forms import UserCreationForm
from .models import Role, User


class SignupForm(UserCreationForm):
    """Self-registration always creates a Public User; elevated roles are admin-assigned."""
    class Meta:
        model = User
        fields = ("username", "email")

    def save(self, commit=True):
        user = super().save(commit=False)
        user.role = Role.PUBLIC
        if commit:
            user.save()
        return user
