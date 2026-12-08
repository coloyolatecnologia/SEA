from django.core.management.base import BaseCommand, CommandError
from django.db import connection


class Command(BaseCommand):
    help = "Verify the configured PostgreSQL connection with SELECT 1."

    def handle(self, *args, **options):
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
                result = cursor.fetchone()
        except Exception as exc:
            raise CommandError(f"Database connection failed: {exc}") from exc

        if result != (1,):
            raise CommandError(f"Unexpected database response: {result!r}")

        self.stdout.write(
            self.style.SUCCESS(
                f"Database connection OK ({connection.vendor})."
            )
        )
