from django.contrib.auth import login
from django.contrib.auth.views import LoginView
from django.urls import reverse_lazy
from django.views.generic import CreateView

from apps.core.middleware import check_rate_limit, rate_limited_response

from .forms import SignupForm


class RateLimitedLoginView(LoginView):
    """Standard login, throttled per IP to slow credential stuffing."""

    def post(self, request, *args, **kwargs):
        if check_rate_limit(request, "login"):
            return rate_limited_response()
        return super().post(request, *args, **kwargs)


class SignupView(CreateView):
    form_class = SignupForm
    template_name = "registration/signup.html"
    success_url = reverse_lazy("dashboard")

    def post(self, request, *args, **kwargs):
        if check_rate_limit(request, "signup"):
            return rate_limited_response()
        return super().post(request, *args, **kwargs)

    def form_valid(self, form):
        response = super().form_valid(form)
        login(self.request, self.object)
        return response
