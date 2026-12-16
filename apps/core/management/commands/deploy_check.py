"""Fail fast on the configuration mistakes that break a Coolify deployment.

Run as the pre-deployment command (`python manage.py deploy_check`) so the
problem appears in the deployment log instead of as a 400 or a failed health
check after the container is live.
"""
import os
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connections
from django.db.utils import OperationalError


class Command(BaseCommand):
    help = "Check deployment settings (hosts, CSRF, proxy, database, writable media)."

    def add_arguments(self, parser):
        parser.add_argument("--quiet", action="store_true", help="Only report problems")

    def handle(self, *args, **options):
        problems = []
        notes = []

        if settings.DEBUG:
            problems.append("DJANGO_DEBUG is on. Set DJANGO_DEBUG=0 for a public deployment.")
        if not settings.SECRET_KEY or settings.SECRET_KEY.startswith("dev-only-insecure-key"):
            problems.append("DJANGO_SECRET_KEY is missing or the development key. Set a random value.")
        elif len(settings.SECRET_KEY) < 40:
            problems.append("DJANGO_SECRET_KEY is shorter than 40 characters. Use `openssl rand -base64 48`.")

        if "*" in settings.ALLOWED_HOSTS:
            problems.append("DJANGO_ALLOWED_HOSTS contains '*'. List the real domains instead.")
        if not settings.ALLOWED_HOSTS:
            problems.append("ALLOWED_HOSTS is empty; every request would be rejected.")

        if not settings.DEBUG and not settings.CSRF_TRUSTED_ORIGINS:
            problems.append(
                "CSRF_TRUSTED_ORIGINS is empty. Set DJANGO_CSRF_TRUSTED_ORIGINS=https://your-domain "
                "(Coolify's COOLIFY_URL is read automatically, so this means it is unset too).")
        for origin in settings.CSRF_TRUSTED_ORIGINS:
            if not origin.startswith(("https://", "http://")):
                problems.append(f"CSRF origin '{origin}' needs a scheme, e.g. https://{origin}.")

        if settings.SECURE_PROXY_SSL_HEADER != ("HTTP_X_FORWARDED_PROTO", "https"):
            problems.append("SECURE_PROXY_SSL_HEADER is not set to X-Forwarded-Proto=https; "
                            "Django will not know Traefik terminated TLS.")

        if settings.SITE_URL.startswith("http://") and not settings.DEBUG:
            notes.append(f"PNGPO_SITE_URL is {settings.SITE_URL}; public links will use http.")

        try:
            connections["default"].ensure_connection()
            notes.append(f"Database reachable ({connections['default'].vendor}).")
        except OperationalError as exc:
            problems.append(f"Database unreachable: {exc}. Check POSTGRES_HOST/POSTGRES_PASSWORD "
                            "and that the db service is healthy.")

        for label, path in (("PRIVATE_MEDIA_ROOT", settings.PRIVATE_MEDIA_ROOT),
                            ("MEDIA_ROOT", settings.MEDIA_ROOT)):
            try:
                Path(path).mkdir(parents=True, exist_ok=True)
                probe = Path(path) / ".deploy_check"
                probe.write_text("ok", encoding="utf-8")
                probe.unlink()
            except OSError as exc:
                problems.append(f"{label} ({path}) is not writable: {exc}. Fix the volume ownership "
                                "or mount point.")

        if not Path(settings.STATIC_ROOT).is_dir():
            problems.append(f"STATIC_ROOT ({settings.STATIC_ROOT}) does not exist; collectstatic did not run.")

        for note in notes:
            if not options["quiet"]:
                self.stdout.write(f"  ok: {note}")
        if problems:
            raise CommandError("Deployment configuration problems:\n- " + "\n- ".join(problems))
        self.stdout.write(self.style.SUCCESS(
            f"Deployment checks passed. Hosts: {', '.join(settings.ALLOWED_HOSTS)}; "
            f"CSRF: {', '.join(settings.CSRF_TRUSTED_ORIGINS) or 'none'}; DEBUG={settings.DEBUG}."))
