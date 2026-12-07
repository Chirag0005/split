import json
from datetime import date, timedelta
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Q, Sum
from django.db.models.functions import TruncMonth
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.models import Friendship
from expenses.models import (
    CATEGORY_META,
    ActivityLog,
    Budget,
    Expense,
    ExpenseCategory,
    ExpenseParticipant,
    Group,
    Notification,
    Settlement,
)
from expenses.services.balances import get_overall_pairwise_balances, get_user_dashboard_balances
from expenses.services.recurring import process_due_recurring_expenses


def _month_start(d: date) -> date:
    return date(d.year, d.month, 1)


def _subtract_months(d: date, months: int) -> date:
    year = d.year
    month = d.month - months
    while month <= 0:
        month += 12
        year -= 1
    return date(year, month, 1)


@login_required
def dashboard_view(request):
    # Materialize any due recurring expenses for this user/their groups
    process_due_recurring_expenses(user=request.user)

    user = request.user
    balance_data = get_user_dashboard_balances(user)
    overall_friend_balances = get_overall_pairwise_balances(user)

    friends = list(Friendship.get_friends_qs(user))
    friend_cards = [
        {'friend': f, 'balance': overall_friend_balances.get(f.id, Decimal('0.00'))}
        for f in friends
    ]

    user_groups = list(Group.objects.filter(members=user).values_list('id', flat=True))
    recent_expenses = (
        Expense.objects.filter(
            Q(paid_by=user) | Q(participants__user=user) | Q(group_id__in=user_groups)
        )
        .distinct()
        .select_related('paid_by', 'paid_by__profile', 'group')
        .prefetch_related('participants')[:6]
    )

    recent_activities = (
        ActivityLog.objects.filter(
            Q(actor=user)
            | Q(target_user=user)
            | Q(group_id__in=user_groups)
            | Q(expense__participants__user=user)
            | Q(expense__paid_by=user)
        )
        .distinct()
        .select_related('actor', 'actor__profile', 'group')[:8]
    )

    # User's personal share of expenses
    today = timezone.localdate()
    current_month_start = _month_start(today)
    total_expenses_share = (
        ExpenseParticipant.objects.filter(user=user).aggregate(total=Sum('owed_amount'))['total']
        or Decimal('0.00')
    )
    month_expenses_share = (
        ExpenseParticipant.objects.filter(user=user, expense__date__gte=current_month_start).aggregate(
            total=Sum('owed_amount')
        )['total']
        or Decimal('0.00')
    )

    # Monthly spending chart (last 6 months)
    six_months_ago = _subtract_months(current_month_start, 5)
    monthly_qs = (
        ExpenseParticipant.objects.filter(user=user, expense__date__gte=six_months_ago)
        .annotate(month=TruncMonth('expense__date'))
        .values('month')
        .annotate(total=Sum('owed_amount'))
        .order_by('month')
    )
    monthly_map = {row['month'].strftime('%Y-%m'): float(row['total'] or 0) for row in monthly_qs if row['month']}
    monthly_labels = []
    monthly_values = []
    for offset in range(5, -1, -1):
        m_date = _subtract_months(current_month_start, offset)
        key = m_date.strftime('%Y-%m')
        monthly_labels.append(m_date.strftime('%b %Y'))
        monthly_values.append(monthly_map.get(key, 0.0))

    # Category breakdown chart
    category_qs = (
        ExpenseParticipant.objects.filter(user=user)
        .values('expense__category')
        .annotate(total=Sum('owed_amount'))
        .order_by('-total')
    )
    cat_choices = dict(ExpenseCategory.choices)
    cat_labels = []
    cat_values = []
    cat_colors = []
    for row in category_qs:
        code = row['expense__category']
        val = float(row['total'] or 0)
        if val > 0:
            cat_labels.append(cat_choices.get(code, code))
            cat_values.append(val)
            cat_colors.append(CATEGORY_META.get(code, CATEGORY_META[ExpenseCategory.OTHER])['color'])

    # Overall monthly budget widget if configured
    overall_budget = Budget.objects.filter(
        user=user, month=current_month_start, category=Budget.CATEGORY_ALL
    ).first()
    budget_summary = None
    if overall_budget:
        pct = min(
            int((month_expenses_share / overall_budget.amount) * 100) if overall_budget.amount > 0 else 0,
            100,
        )
        raw_pct = round(float(month_expenses_share / overall_budget.amount * 100), 1) if overall_budget.amount > 0 else 0
        budget_summary = {
            'budget': overall_budget,
            'spent': month_expenses_share,
            'remaining': overall_budget.amount - month_expenses_share,
            'bar_pct': pct,
            'raw_pct': raw_pct,
            'over': month_expenses_share > overall_budget.amount,
        }

    # Recent settlements
    recent_settlements = (
        Settlement.objects.filter(Q(payer=user) | Q(receiver=user))
        .select_related('payer', 'payer__profile', 'receiver', 'receiver__profile', 'group')[:4]
    )

    return render(
        request,
        'expenses/dashboard.html',
        {
            'total_balance': balance_data['total_balance'],
            'you_owe': balance_data['you_owe'],
            'you_are_owed': balance_data['you_are_owed'],
            'total_expenses_share': total_expenses_share,
            'month_expenses_share': month_expenses_share,
            'group_summaries': balance_data['group_summaries'][:5],
            'friend_cards': friend_cards[:6],
            'recent_expenses': recent_expenses,
            'recent_activities': recent_activities,
            'recent_settlements': recent_settlements,
            'budget_summary': budget_summary,
            'monthly_labels_json': json.dumps(monthly_labels),
            'monthly_values_json': json.dumps(monthly_values),
            'cat_labels_json': json.dumps(cat_labels),
            'cat_values_json': json.dumps(cat_values),
            'cat_colors_json': json.dumps(cat_colors),
            'friends_count': len(friends),
            'groups_count': len(user_groups),
        },
    )


@login_required
def activity_feed_view(request):
    user = request.user
    user_groups = list(Group.objects.filter(members=user).values_list('id', flat=True))
    activities = (
        ActivityLog.objects.filter(
            Q(actor=user)
            | Q(target_user=user)
            | Q(group_id__in=user_groups)
            | Q(expense__participants__user=user)
            | Q(expense__paid_by=user)
        )
        .distinct()
        .select_related('actor', 'actor__profile', 'group', 'target_user')[:60]
    )
    return render(request, 'expenses/activity.html', {'activities': activities})


@login_required
def notifications_list_view(request):
    notifications = Notification.objects.filter(recipient=request.user).select_related('actor', 'actor__profile')[:50]
    return render(request, 'expenses/notifications.html', {'notifications': notifications})


@login_required
@require_POST
def mark_notification_read_view(request, notification_id):
    notif = get_object_or_404(Notification, pk=notification_id, recipient=request.user)
    if not notif.is_read:
        notif.is_read = True
        notif.save(update_fields=['is_read'])
    next_url = request.POST.get('next') or notif.link or '/notifications/'
    if request.headers.get('HX-Request') and not request.POST.get('redirect'):
        return HttpResponse(status=204)
    return redirect(next_url)


@login_required
@require_POST
def mark_all_notifications_read_view(request):
    Notification.objects.filter(recipient=request.user, is_read=False).update(is_read=True)
    messages.success(request, 'All notifications marked as read.')
    return redirect('expenses:notifications')
