import csv
import json
from datetime import date
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q, Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.models import Friendship
from expenses.forms import BudgetForm, RecurringExpenseForm, SettlementForm
from expenses.models import (
    ActivityLog,
    Budget,
    ExpenseCategory,
    ExpenseParticipant,
    Group,
    Notification,
    RecurringExpense,
    Settlement,
)
from expenses.services.activity import log_activity, notify_user
from expenses.services.balances import get_direct_pairwise_balances, get_group_simplified_transfers
from expenses.services.recurring import process_due_recurring_expenses
from expenses.services.splitting import SplitValidationError, calculate_splits
from expenses.views_expenses import _build_eligible_users_payload

User = get_user_model()


@login_required
def settlement_list_view(request):
    user = request.user
    user_groups = Group.objects.filter(members=user)
    settlements = (
        Settlement.objects.filter(Q(payer=user) | Q(receiver=user) | Q(group__in=user_groups))
        .distinct()
        .select_related('payer', 'payer__profile', 'receiver', 'receiver__profile', 'group')
    )

    # Suggested settlements from groups and direct balances
    suggestions = []
    for grp in user_groups:
        for t in get_group_simplified_transfers(grp):
            if t['from_user'].id == user.id or t['to_user'].id == user.id:
                suggestions.append({
                    'from_user': t['from_user'],
                    'to_user': t['to_user'],
                    'amount': t['amount'],
                    'group': grp,
                })

    direct_balances = get_direct_pairwise_balances(user)
    if direct_balances:
        other_users = {u.id: u for u in User.objects.filter(id__in=direct_balances.keys()).select_related('profile')}
        for uid, amt in direct_balances.items():
            other = other_users.get(uid)
            if not other:
                continue
            if amt < Decimal('0.00'):
                suggestions.append({
                    'from_user': user,
                    'to_user': other,
                    'amount': -amt,
                    'group': None,
                })
            elif amt > Decimal('0.00'):
                suggestions.append({
                    'from_user': other,
                    'to_user': user,
                    'amount': amt,
                    'group': None,
                })

    return render(
        request,
        'expenses/settlement_list.html',
        {
            'settlements': settlements,
            'suggestions': suggestions,
        },
    )


@login_required
def settlement_create_view(request):
    user = request.user
    user_groups = Group.objects.filter(members=user)
    friends = Friendship.get_friends_qs(user)

    extra_ids = set()
    for param in ('payer', 'receiver', 'friend'):
        val = request.GET.get(param)
        if val and val.isdigit():
            extra_ids.add(int(val))

    eligible_users = User.objects.filter(
        Q(pk=user.id)
        | Q(id__in=friends.values_list('id', flat=True))
        | Q(expense_groups__in=user_groups)
        | Q(id__in=extra_ids)
    ).distinct().select_related('profile').order_by('first_name', 'username')

    initial = {}
    if request.GET.get('group') and request.GET.get('group').isdigit():
        grp = user_groups.filter(pk=int(request.GET['group'])).first()
        if grp:
            initial['group'] = grp.id
    if request.GET.get('payer') and request.GET.get('payer').isdigit():
        initial['payer'] = int(request.GET['payer'])
    if request.GET.get('receiver') and request.GET.get('receiver').isdigit():
        initial['receiver'] = int(request.GET['receiver'])
    if request.GET.get('friend') and request.GET.get('friend').isdigit():
        fid = int(request.GET['friend'])
        # Default: user pays friend if user owes friend, else friend pays user
        direct_bal = get_direct_pairwise_balances(user).get(fid, Decimal('0.00'))
        if direct_bal > Decimal('0.00'):
            initial.setdefault('payer', fid)
            initial.setdefault('receiver', user.id)
            initial.setdefault('amount', direct_bal)
        else:
            initial.setdefault('payer', user.id)
            initial.setdefault('receiver', fid)
            if direct_bal < Decimal('0.00'):
                initial.setdefault('amount', -direct_bal)
    if request.GET.get('amount'):
        initial['amount'] = request.GET['amount']

    if 'payer' not in initial:
        initial['payer'] = user.id

    if request.method == 'POST':
        form = SettlementForm(
            request.POST,
            user_queryset=eligible_users,
            group_queryset=user_groups,
        )
        if form.is_valid():
            grp = form.cleaned_data.get('group')
            payer = form.cleaned_data['payer']
            receiver = form.cleaned_data['receiver']
            if grp:
                if not grp.is_member(user):
                    raise PermissionDenied('You are not a member of the selected group.')
                if not grp.is_member(payer) or not grp.is_member(receiver):
                    form.add_error(None, 'Both payer and receiver must be members of the selected group.')
            elif payer.id != user.id and receiver.id != user.id:
                form.add_error(None, 'For direct settlements, you must be either the payer or the receiver.')

            if not form.errors:
                with transaction.atomic():
                    settlement = form.save(commit=False)
                    settlement.created_by = user
                    settlement.save()

                    payer_name = settlement.payer.profile.display_name
                    receiver_name = settlement.receiver.profile.display_name
                    log_activity(
                        actor=user,
                        target_user=settlement.receiver if settlement.payer_id == user.id else settlement.payer,
                        group=settlement.group,
                        settlement=settlement,
                        action_type=ActivityLog.ActionType.SETTLEMENT_ADDED,
                        description=f'{payer_name} settled {settlement.amount:.2f} with {receiver_name}',
                        link=f'/groups/{settlement.group_id}/' if settlement.group_id else '/settlements/',
                    )
                    other = settlement.receiver if settlement.payer_id == user.id else settlement.payer
                    notify_user(
                        recipient=other,
                        actor=user,
                        notification_type=Notification.Type.SETTLEMENT,
                        title='Payment settlement recorded',
                        message=f'{payer_name} recorded a {settlement.amount:.2f} settlement with {receiver_name}.',
                        link=f'/groups/{settlement.group_id}/' if settlement.group_id else '/settlements/',
                    )
                messages.success(request, 'Settlement recorded and balances updated.')
                if settlement.group_id:
                    return redirect('expenses:group_detail', group_id=settlement.group_id)
                return redirect('expenses:settlement_list')
    else:
        form = SettlementForm(
            initial=initial,
            user_queryset=eligible_users,
            group_queryset=user_groups,
        )

    return render(request, 'expenses/settlement_form.html', {'form': form})


@login_required
@require_POST
def settlement_delete_view(request, settlement_id):
    settlement = get_object_or_404(Settlement, pk=settlement_id)
    allowed = (
        settlement.created_by_id == request.user.id
        or settlement.payer_id == request.user.id
        or settlement.receiver_id == request.user.id
        or (settlement.group_id and settlement.group.is_admin(request.user))
    )
    if not allowed:
        raise PermissionDenied('You do not have permission to delete this settlement.')

    group_id = settlement.group_id
    settlement.delete()
    messages.info(request, 'Settlement record removed.')
    if group_id:
        return redirect('expenses:group_detail', group_id=group_id)
    return redirect('expenses:settlement_list')


def _parse_month_param(raw_month: str | None) -> date:
    today = timezone.localdate()
    if raw_month:
        try:
            y, m = raw_month.split('-')
            return date(int(y), int(m), 1)
        except Exception:
            pass
    return date(today.year, today.month, 1)


@login_required
def budget_list_view(request):
    selected_month = _parse_month_param(request.GET.get('month'))
    if selected_month.month == 12:
        next_month = date(selected_month.year + 1, 1, 1)
    else:
        next_month = date(selected_month.year, selected_month.month + 1, 1)

    if request.method == 'POST':
        form = BudgetForm(request.POST)
        if form.is_valid():
            target_month = form.cleaned_data['month_input']
            category = form.cleaned_data['category']
            amount = form.cleaned_data['amount']
            Budget.objects.update_or_create(
                user=request.user,
                month=target_month,
                category=category,
                defaults={'amount': amount},
            )
            messages.success(request, 'Monthly budget saved.')
            return redirect(f'/budgets/?month={target_month:%Y-%m}')
    else:
        form = BudgetForm(initial={'month_input': f'{selected_month:%Y-%m}'})

    budgets = Budget.objects.filter(user=request.user, month=selected_month)
    month_participations = ExpenseParticipant.objects.filter(
        user=request.user,
        expense__date__gte=selected_month,
        expense__date__lt=next_month,
    )
    total_month_spent = month_participations.aggregate(total=Sum('owed_amount'))['total'] or Decimal('0.00')
    cat_spent_rows = (
        month_participations.values('expense__category')
        .annotate(total=Sum('owed_amount'))
    )
    cat_spent_map = {row['expense__category']: row['total'] or Decimal('0.00') for row in cat_spent_rows}

    budget_cards = []
    for b in budgets:
        spent = total_month_spent if b.category == Budget.CATEGORY_ALL else cat_spent_map.get(b.category, Decimal('0.00'))
        remaining = b.amount - spent
        raw_pct = round(float(spent / b.amount * 100), 1) if b.amount > 0 else 0.0
        bar_pct = min(int(raw_pct), 100)
        budget_cards.append({
            'budget': b,
            'spent': spent,
            'remaining': remaining,
            'raw_pct': raw_pct,
            'bar_pct': bar_pct,
            'is_over': spent > b.amount,
        })

    return render(
        request,
        'expenses/budget_list.html',
        {
            'form': form,
            'selected_month': selected_month,
            'selected_month_str': f'{selected_month:%Y-%m}',
            'total_month_spent': total_month_spent,
            'budget_cards': budget_cards,
        },
    )


@login_required
@require_POST
def budget_delete_view(request, budget_id):
    budget = get_object_or_404(Budget, pk=budget_id, user=request.user)
    month_str = f'{budget.month:%Y-%m}'
    budget.delete()
    messages.info(request, 'Budget deleted.')
    return redirect(f'/budgets/?month={month_str}')


@login_required
def recurring_list_view(request):
    process_due_recurring_expenses(user=request.user)
    user_groups = Group.objects.filter(members=request.user)
    rules = (
        RecurringExpense.objects.filter(Q(created_by=request.user) | Q(group__in=user_groups))
        .distinct()
        .select_related('paid_by', 'paid_by__profile', 'group', 'created_by')
    )
    return render(request, 'expenses/recurring_list.html', {'rules': rules})


@login_required
def recurring_create_view(request):
    users_list, users_meta, group_members_map = _build_eligible_users_payload(request.user)
    eligible_users_map = {u.id: u for u in users_list}
    user_groups = Group.objects.filter(members=request.user)
    payer_qs = User.objects.filter(id__in=eligible_users_map.keys()).select_related('profile')

    split_error = None
    selected_participant_ids = {request.user.id}
    entered_split_values = {}

    if request.method == 'POST':
        form = RecurringExpenseForm(
            request.POST,
            user=request.user,
            group_queryset=user_groups,
            payer_queryset=payer_qs,
        )
        selected_participant_ids = {int(pid) for pid in request.POST.getlist('participant_ids') if pid.isdigit()}
        for uid in eligible_users_map:
            val = request.POST.get(f'split_value_{uid}', '').strip()
            if val:
                entered_split_values[str(uid)] = val

        if form.is_valid():
            grp = form.cleaned_data.get('group')
            paid_by = form.cleaned_data['paid_by']
            amount = form.cleaned_data['amount']
            split_type = form.cleaned_data['split_type']

            allowed_ids = (
                set(grp.memberships.values_list('user_id', flat=True))
                if grp
                else set(eligible_users_map.keys())
            )
            participants_data = []
            participants_config = []
            try:
                if grp and not grp.is_member(request.user):
                    raise SplitValidationError('You are not a member of the selected group.')
                if paid_by.id not in allowed_ids:
                    raise SplitValidationError('Selected payer is not eligible.')
                for pid_str in request.POST.getlist('participant_ids'):
                    if not pid_str.isdigit():
                        continue
                    pid = int(pid_str)
                    if pid not in allowed_ids:
                        raise SplitValidationError('Selected participant is not eligible.')
                    raw_val = request.POST.get(f'split_value_{pid}', '').strip()
                    participants_data.append({
                        'user': eligible_users_map[pid],
                        'value': raw_val if raw_val != '' else None,
                    })
                    participants_config.append({
                        'user_id': pid,
                        'split_value': raw_val if raw_val != '' else None,
                    })

                calculate_splits(amount, split_type, participants_data)

                rule = form.save(commit=False)
                rule.created_by = request.user
                rule.next_run_date = rule.start_date
                rule.participants_config = participants_config
                rule.save()

                generated = process_due_recurring_expenses(user=request.user)
                if generated:
                    messages.success(request, f'Recurring rule saved and {generated} due expense(s) logged.')
                else:
                    messages.success(request, 'Recurring expense schedule created.')
                return redirect('expenses:recurring_list')
            except SplitValidationError as exc:
                split_error = str(exc)
    else:
        form = RecurringExpenseForm(
            user=request.user,
            group_queryset=user_groups,
            payer_queryset=payer_qs,
        )

    return render(
        request,
        'expenses/recurring_form.html',
        {
            'form': form,
            'users_meta_json': json.dumps(users_meta),
            'group_members_json': json.dumps(group_members_map),
            'selected_ids_json': json.dumps(list(selected_participant_ids)),
            'entered_values_json': json.dumps(entered_split_values),
            'split_error': split_error,
        },
    )


@login_required
@require_POST
def recurring_toggle_view(request, rule_id):
    rule = get_object_or_404(RecurringExpense, pk=rule_id, created_by=request.user)
    rule.is_active = not rule.is_active
    rule.save(update_fields=['is_active'])
    messages.info(request, f'Recurring expense "{rule.title}" {"resumed" if rule.is_active else "paused"}.')
    return redirect('expenses:recurring_list')


@login_required
@require_POST
def recurring_delete_view(request, rule_id):
    rule = get_object_or_404(RecurringExpense, pk=rule_id, created_by=request.user)
    title = rule.title
    rule.delete()
    messages.info(request, f'Recurring rule "{title}" deleted.')
    return redirect('expenses:recurring_list')


@login_required
def monthly_report_csv_view(request):
    selected_month = _parse_month_param(request.GET.get('month'))
    if selected_month.month == 12:
        next_month = date(selected_month.year + 1, 1, 1)
    else:
        next_month = date(selected_month.year, selected_month.month + 1, 1)

    participations = (
        ExpenseParticipant.objects.filter(
            user=request.user,
            expense__date__gte=selected_month,
            expense__date__lt=next_month,
        )
        .select_related('expense', 'expense__paid_by', 'expense__group')
        .order_by('expense__date', 'expense__id')
    )

    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = f'attachment; filename="splitmate_report_{selected_month:%Y_%m}.csv"'
    writer = csv.writer(response)
    writer.writerow(['Monthly Expense Report', f'{selected_month:%B %Y}', 'User', request.user.username])
    writer.writerow([])
    writer.writerow(['Date', 'Title', 'Category', 'Group', 'Paid By', 'Total Bill', 'Your Share'])

    total_share = Decimal('0.00')
    cat_totals = {}
    for p in participations:
        exp = p.expense
        total_share += p.owed_amount
        cat_label = exp.get_category_display()
        cat_totals[cat_label] = cat_totals.get(cat_label, Decimal('0.00')) + p.owed_amount
        writer.writerow([
            exp.date.isoformat(),
            exp.title,
            cat_label,
            exp.group.name if exp.group else 'Direct',
            exp.paid_by.username,
            f'{exp.amount:.2f}',
            f'{p.owed_amount:.2f}',
        ])

    writer.writerow([])
    writer.writerow(['Total Monthly Share', f'{total_share:.2f}'])
    writer.writerow([])
    writer.writerow(['Category Summary', 'Amount'])
    for cat_name, amt in sorted(cat_totals.items(), key=lambda x: -x[1]):
        writer.writerow([cat_name, f'{amt:.2f}'])

    return response
