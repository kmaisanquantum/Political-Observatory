"""Create or update an account from the command line.

`ensure_superuser` only ever creates the env-defined account and never touches an
existing one. Operators need the opposite too: set a role, and reset a password
for a username that already exists (for example after a first deploy created
`admin` and the owner wants to log in as themselves).
"""
from django.core.management.base import BaseCommand, CommandError

from apps.accounts.models import Role, User


class Command(BaseCommand):
    help = "Create an account, or update an existing one, with an explicit role and optional password."

    def add_arguments(self, parser):
        parser.add_argument("--username", required=True)
        parser.add_argument("--email", default="")
        parser.add_argument("--password", default="", help="Ignored for an existing user unless --reset-password.")
        parser.add_argument("--role", default=Role.PUBLIC, choices=[r.value for r in Role])
        parser.add_argument("--organisation", default="")
        parser.add_argument("--reset-password", action="store_true",
                            help="Set the password even when the account already exists.")
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, **options):
        username = options["username"].strip()
        role = options["role"]
        password = options["password"]
        if not username:
            raise CommandError("--username must not be empty.")

        user = User.objects.filter(username=username).first()
        created = user is None
        if created:
            if not password:
                raise CommandError("--password is required when creating a new account.")
            user = User(username=username)
            user.set_password(password)
        elif options["reset_password"]:
            if not password:
                raise CommandError("--reset-password needs --password.")
            user.set_password(password)

        user.role = role
        if options["email"]:
            user.email = options["email"]
        if options["organisation"]:
            user.organisation = options["organisation"]
        # User.save() keeps is_staff in sync with the role and grants superuser
        # for SUPER_ADMIN, so the role is the only thing to set here.
        user.is_superuser = role == Role.SUPER_ADMIN

        if options["dry_run"]:
            self.stdout.write(f"[dry-run] would {'create' if created else 'update'} '{username}' as {role}.")
            return

        user.save()
        action = "Created" if created else "Updated"
        self.stdout.write(self.style.SUCCESS(f"{action} '{username}' with role {role}."))
        if not created and not options["reset_password"]:
            self.stdout.write("Password left unchanged (pass --reset-password to replace it).")
