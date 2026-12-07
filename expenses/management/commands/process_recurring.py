from django.core.management.base import BaseCommand

from expenses.services.recurring import process_due_recurring_expenses


class Command(BaseCommand):
    help = 'Process all due recurring expenses up to today.'

    def handle(self, *args, **options):
        count = process_due_recurring_expenses()
        self.stdout.write(self.style.SUCCESS(f'Processed recurring expenses. Created {count} expense(s).'))
