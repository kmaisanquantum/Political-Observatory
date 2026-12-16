"""Create the first superuser from environment variables, idempotently.

Driven by DJANGO_SUPERUSER_USERNAME / DJANGO_SUPERUSER_EMAIL /
DJANGO_SUPERUSER_PASSWORD. Safe to run on every container start: it does
nothing if the user already exists, and never resets a password.
"""
import os

from django.core.management.base import BaseCommand, CommandError

from apps.accounts.models import Role, User


class Command(BaseCommand):
    help = "Create the superuser defined by DJANGO_SUPERUSER_* environment variables if missing."

    def add_arguments(self, parser):
        parser.add_argument("--username", default=os.environ.get("DJANGO_SUPERUSER_USERNAME", ""))
        parser.add_argument("--email", default=os.environ.get("DJANGO_SUPERUSER_EMAIL", ""))
        parser.add_argument("--password", default=os.environ.get("DJANGO_SUPERUSER_PASSWORD", ""))

    def handle(self, *args, **options):
        username = (options["username"] or "").strip()
        email = (options["email"] or "").strip()
        password = options["password"] or ""
        if not username:
            self.stdout.write("DJANGO_SUPERUSER_USERNAME not set; nothing to do.")
            return
        if User.objects.filter(username=username).exists():
            self.stdout.write(f"Superuser '{username}' already exists; leaving it untouched.")
            return
        if not password:
            raise CommandError("DJANGO_SUPERUSER_PASSWORD is required to create the superuser.")
        user = User(username=username, email=email, role=Role.SUPER_ADMIN, is_staff=True, is_superuser=True)
        user.set_password(password)
        user.save()
        self.stdout.write(self.style.SUCCESS(f"Created superuser '{username}'."))
