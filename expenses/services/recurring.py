import calendar
from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from expenses.models import ActivityLog, Expense, ExpenseParticipant, Notification, RecurringExpense
from expenses.services.activity import log_activity, notify_user
from expenses.services.splitting import calculate_splits

User = get_user_model()


def advance_date(current_date: date, frequency: str) -> date:
    """Compute next occurrence date for daily, weekly, monthly, or yearly schedules."""
    if frequency == RecurringExpense.Frequency.DAILY:
        return current_date + timedelta(days=1)
    if frequency == RecurringExpense.Frequency.WEEKLY:
        return current_date + timedelta(weeks=1)
    if frequency == RecurringExpense.Frequency.MONTHLY:
        month = current_date.month + 1
        year = current_date.year
        if month > 12:
            month = 1
            year += 1
        day = min(current_date.day, calendar.monthrange(year, month)[1])
        return date(year, month, day)
    if frequency == RecurringExpense.Frequency.YEARLY:
        year = current_date.year + 1
        day = min(current_date.day, calendar.monthrange(year, current_date.month)[1])
        return date(year, current_date.month, day)
    return current_date + timedelta(days=30)


def process_due_recurring_expenses(as_of_date: date | None = None, user=None) -> int:
    """
    Materialize any active RecurringExpense records whose next_run_date <= as_of_date.
    Idempotent inside atomic transaction with select_for_update where supported.
    Returns count of generated expenses.
    """
    today = as_of_date or timezone.localdate()
    qs = RecurringExpense.objects.filter(is_active=True, next_run_date__lte=today).select_related(
        'paid_by', 'created_by', 'group'
    )
    if user is not None:
        qs = qs.filter(created_by=user)

    created_count = 0
    for rec in qs:
        with transaction.atomic():
            locked = RecurringExpense.objects.select_for_update().get(pk=rec.pk)
            if not locked.is_active or locked.next_run_date > today:
                continue

            # Build participants list
            user_ids = [item['user_id'] for item in locked.participants_config]
            users_by_id = {u.id: u for u in User.objects.filter(id__in=user_ids)}
            participants_data = []
            for item in locked.participants_config:
                u = users_by_id.get(item['user_id'])
                if u:
                    val = item.get('split_value')
                    participants_data.append({
                        'user': u,
                        'value': Decimal(str(val)) if val is not None else None,
                    })

            if not participants_data:
                locked.is_active = False
                locked.save(update_fields=['is_active'])
                continue

            while locked.is_active and locked.next_run_date <= today:
                if locked.end_date and locked.next_run_date > locked.end_date:
                    locked.is_active = False
                    break

                splits = calculate_splits(locked.amount, locked.split_type, participants_data)
                expense = Expense.objects.create(
                    title=locked.title,
                    amount=locked.amount,
                    description=locked.description,
                    category=locked.category,
                    date=locked.next_run_date,
                    paid_by=locked.paid_by,
                    created_by=locked.created_by,
                    group=locked.group,
                    split_type=locked.split_type,
                    recurring_source=locked,
                )
                ExpenseParticipant.objects.bulk_create([
                    ExpenseParticipant(
                        expense=expense,
                        user=s['user'],
                        owed_amount=s['owed_amount'],
                        split_value=s['split_value'],
                    )
                    for s in splits
                ])

                actor_name = locked.paid_by.profile.display_name if hasattr(locked.paid_by, 'profile') else locked.paid_by.username
                log_activity(
                    actor=locked.created_by,
                    action_type=ActivityLog.ActionType.EXPENSE_ADDED,
                    description=f'{actor_name} added recurring expense "{expense.title}"',
                    group=locked.group,
                    expense=expense,
                    link=f'/expenses/{expense.pk}/',
                )
                for s in splits:
                    notify_user(
                        recipient=s['user'],
                        actor=locked.created_by,
                        notification_type=Notification.Type.EXPENSE_ADDED,
                        title='Recurring expense added',
                        message=f'"{expense.title}" ({expense.amount}) was automatically logged.',
                        link=f'/expenses/{expense.pk}/',
                    )

                created_count += 1
                locked.last_run_at = timezone.now()
                next_date = advance_date(locked.next_run_date, locked.frequency)
                if locked.end_date and next_date > locked.end_date:
                    locked.is_active = False
                locked.next_run_date = next_date

            locked.save()

    return created_count
