import csv
import json
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.models import Friendship
from expenses.forms import CommentForm, ExpenseFilterForm, ExpenseForm
from expenses.models import (
    ActivityLog,
    Comment,
    Expense,
    ExpenseParticipant,
    Group,
    Notification,
)
from expenses.services.activity import log_activity, notify_user
from expenses.services.splitting import SplitValidationError, calculate_splits

User = get_user_model()


def _user_accessible_expenses_qs(user):
    user_group_ids = list(Group.objects.filter(members=user).values_list('id', flat=True))
    return (
        Expense.objects.filter(
            Q(paid_by=user) | Q(created_by=user) | Q(participants__user=user) | Q(group_id__in=user_group_ids)
        )
        .distinct()
        .select_related('paid_by', 'paid_by__profile', 'created_by', 'group')
        .prefetch_related('participants__user__profile')
    )


def _apply_expense_filters(qs, form):
    if not form.is_valid():
        return qs
    cd = form.cleaned_data
    if cd.get('q'):
        q = cd['q'].strip()
        qs = qs.filter(Q(title__icontains=q) | Q(description__icontains=q))
    if cd.get('category'):
        qs = qs.filter(category=cd['category'])
    if cd.get('group'):
        qs = qs.filter(group=cd['group'])
    if cd.get('paid_by'):
        qs = qs.filter(paid_by=cd['paid_by'])
    if cd.get('date_from'):
        qs = qs.filter(date__gte=cd['date_from'])
    if cd.get('date_to'):
        qs = qs.filter(date__lte=cd['date_to'])
    if cd.get('min_amount') is not None:
        qs = qs.filter(amount__gte=cd['min_amount'])
    if cd.get('max_amount') is not None:
        qs = qs.filter(amount__lte=cd['max_amount'])
    return qs


def _build_eligible_users_payload(user, extra_users=None):
    """
    Build user pool & group-to-members mapping for the Expense & Recurring forms.
    """
    friends = list(Friendship.get_friends_qs(user))
    user_groups = list(Group.objects.filter(members=user).prefetch_related('memberships__user__profile'))

    all_users_map = {user.id: user}
    for f in friends:
        all_users_map[f.id] = f
    if extra_users:
        for eu in extra_users:
            all_users_map[eu.id] = eu

    direct_ids = [user.id] + [f.id for f in friends]
    if extra_users:
        for eu in extra_users:
            if eu.id not in direct_ids:
                direct_ids.append(eu.id)

    group_members_map = {'': direct_ids}
    for grp in user_groups:
        m_ids = []
        for membership in grp.memberships.all():
            u = membership.user
            all_users_map[u.id] = u
            m_ids.append(u.id)
        group_members_map[str(grp.id)] = m_ids

    users_list = sorted(
        all_users_map.values(),
        key=lambda u: (0 if u.id == user.id else 1, u.profile.display_name.lower()),
    )
    users_meta = [
        {
            'id': u.id,
            'username': u.username,
            'display_name': u.profile.display_name,
            'initials': u.profile.initials,
        }
        for u in users_list
    ]
    return users_list, users_meta, group_members_map


@login_required
def expense_list_view(request):
    user_groups = Group.objects.filter(members=request.user)
    friends = Friendship.get_friends_qs(request.user)
    filter_users = User.objects.filter(
        Q(pk=request.user.id) | Q(id__in=friends.values_list('id', flat=True)) | Q(expense_groups__in=user_groups)
    ).distinct().order_by('first_name', 'username')

    filter_form = ExpenseFilterForm(
        request.GET or None,
        group_queryset=user_groups,
        user_queryset=filter_users,
    )
    qs = _apply_expense_filters(_user_accessible_expenses_qs(request.user), filter_form)

    return render(
        request,
        'expenses/expense_list.html',
        {
            'expenses': qs,
            'filter_form': filter_form,
            'has_filters': any(request.GET.get(k) for k in ('q', 'category', 'group', 'paid_by', 'date_from', 'date_to', 'min_amount', 'max_amount')),
        },
    )


@login_required
def expense_export_csv_view(request):
    user_groups = Group.objects.filter(members=request.user)
    friends = Friendship.get_friends_qs(request.user)
    filter_users = User.objects.filter(
        Q(pk=request.user.id) | Q(id__in=friends.values_list('id', flat=True)) | Q(expense_groups__in=user_groups)
    ).distinct()
    filter_form = ExpenseFilterForm(
        request.GET or None,
        group_queryset=user_groups,
        user_queryset=filter_users,
    )
    qs = _apply_expense_filters(_user_accessible_expenses_qs(request.user), filter_form)

    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = 'attachment; filename="splitmate_expenses.csv"'
    writer = csv.writer(response)
    writer.writerow(['Date', 'Title', 'Category', 'Amount', 'Paid By', 'Group', 'Split Type', 'Your Share', 'Description'])
    for exp in qs:
        my_part = next((p for p in exp.participants.all() if p.user_id == request.user.id), None)
        writer.writerow([
            exp.date.isoformat(),
            exp.title,
            exp.get_category_display(),
            f'{exp.amount:.2f}',
            exp.paid_by.username,
            exp.group.name if exp.group else 'Direct',
            exp.get_split_type_display(),
            f'{my_part.owed_amount:.2f}' if my_part else '0.00',
            exp.description,
        ])
    return response


def _save_expense_from_request(request, form, eligible_users_map, instance=None):
    """Validate participants + split calculations and save Expense atomically."""
    is_edit = instance is not None
    cleaned = form.cleaned_data
    group = cleaned.get('group')
    paid_by = cleaned.get('paid_by')
    amount = cleaned.get('amount')
    split_type = cleaned.get('split_type')

    if group:
        if not group.is_member(request.user):
            raise SplitValidationError('You are not a member of the selected group.')
        allowed_ids = set(group.memberships.values_list('user_id', flat=True))
    else:
        allowed_ids = set(eligible_users_map.keys())

    if paid_by.id not in allowed_ids:
        raise SplitValidationError('Selected payer is not eligible for this expense.')

    raw_participant_ids = request.POST.getlist('participant_ids')
    participants_data = []
    seen = set()
    for pid_str in raw_participant_ids:
        try:
            pid = int(pid_str)
        except ValueError:
            continue
        if pid in seen:
            continue
        seen.add(pid)
        if pid not in allowed_ids or pid not in eligible_users_map:
            raise SplitValidationError('One or more selected participants are not eligible for this group/expense.')
        raw_val = request.POST.get(f'split_value_{pid}', '').strip()
        participants_data.append({
            'user': eligible_users_map[pid],
            'value': raw_val if raw_val != '' else None,
        })

    splits = calculate_splits(amount, split_type, participants_data)

    with transaction.atomic():
        expense = form.save(commit=False)
        if not is_edit:
            expense.created_by = request.user
        if is_edit and form.cleaned_data.get('remove_receipt') and not request.FILES.get('receipt'):
            if expense.receipt:
                expense.receipt.delete(save=False)
            expense.receipt = None
        expense.save()

        if is_edit:
            expense.participants.all().delete()

        ExpenseParticipant.objects.bulk_create([
            ExpenseParticipant(
                expense=expense,
                user=s['user'],
                owed_amount=s['owed_amount'],
                split_value=s['split_value'],
            )
            for s in splits
        ])

        actor_name = request.user.profile.display_name
        action_type = ActivityLog.ActionType.EXPENSE_UPDATED if is_edit else ActivityLog.ActionType.EXPENSE_ADDED
        desc = (
            f'{actor_name} updated expense "{expense.title}" ({expense.amount:.2f})'
            if is_edit
            else f'{actor_name} added expense "{expense.title}" ({expense.amount:.2f})'
        )
        log_activity(
            actor=request.user,
            group=expense.group,
            expense=expense,
            action_type=action_type,
            description=desc,
            link=f'/expenses/{expense.pk}/',
        )

        notif_type = Notification.Type.EXPENSE_UPDATED if is_edit else Notification.Type.EXPENSE_ADDED
        notif_title = 'Expense updated' if is_edit else 'New expense added'
        recipients = {s['user'].id: s['user'] for s in splits}
        recipients[expense.paid_by_id] = expense.paid_by
        for recipient in recipients.values():
            notify_user(
                recipient=recipient,
                actor=request.user,
                notification_type=notif_type,
                title=notif_title,
                message=f'{actor_name} {"updated" if is_edit else "added"} "{expense.title}" ({expense.amount:.2f}).',
                link=f'/expenses/{expense.pk}/',
            )

    return expense


@login_required
def expense_create_view(request):
    initial = {}
    preselect_group_id = request.GET.get('group')
    preselect_friend_id = request.GET.get('friend')
    extra_users = []

    if preselect_group_id and preselect_group_id.isdigit():
        grp = Group.objects.filter(pk=int(preselect_group_id), members=request.user).first()
        if grp:
            initial['group'] = grp.id

    preselected_participants = None
    if preselect_friend_id and preselect_friend_id.isdigit():
        fr = User.objects.filter(pk=int(preselect_friend_id)).select_related('profile').first()
        if fr and fr.id != request.user.id:
            extra_users.append(fr)
            preselected_participants = {request.user.id, fr.id}

    users_list, users_meta, group_members_map = _build_eligible_users_payload(request.user, extra_users=extra_users)
    eligible_users_map = {u.id: u for u in users_list}
    user_groups = Group.objects.filter(members=request.user)
    payer_qs = User.objects.filter(id__in=eligible_users_map.keys()).select_related('profile')

    split_error = None
    selected_participant_ids = set(preselected_participants) if preselected_participants else set()
    entered_split_values = {}

    if not selected_participant_ids:
        if initial.get('group'):
            selected_participant_ids = set(group_members_map.get(str(initial['group']), [request.user.id]))
        else:
            selected_participant_ids = {request.user.id}

    if request.method == 'POST':
        form = ExpenseForm(
            request.POST,
            request.FILES,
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
            try:
                expense = _save_expense_from_request(request, form, eligible_users_map)
                messages.success(request, f'Expense "{expense.title}" saved.')
                if expense.group_id:
                    return redirect('expenses:group_detail', group_id=expense.group_id)
                return redirect('expenses:expense_detail', expense_id=expense.pk)
            except SplitValidationError as exc:
                split_error = str(exc)
    else:
        form = ExpenseForm(
            user=request.user,
            initial=initial,
            group_queryset=user_groups,
            payer_queryset=payer_qs,
        )

    return render(
        request,
        'expenses/expense_form.html',
        {
            'form': form,
            'is_edit': False,
            'users_meta_json': json.dumps(users_meta),
            'group_members_json': json.dumps(group_members_map),
            'selected_ids_json': json.dumps(list(selected_participant_ids)),
            'entered_values_json': json.dumps(entered_split_values),
            'split_error': split_error,
        },
    )


@login_required
def expense_edit_view(request, expense_id):
    expense = get_object_or_404(
        Expense.objects.select_related('group', 'paid_by').prefetch_related('participants__user__profile'),
        pk=expense_id,
    )
    if not expense.can_user_modify(request.user):
        raise PermissionDenied('You do not have permission to edit this expense.')

    extra_users = [p.user for p in expense.participants.all()] + [expense.paid_by]
    users_list, users_meta, group_members_map = _build_eligible_users_payload(request.user, extra_users=extra_users)
    eligible_users_map = {u.id: u for u in users_list}
    user_groups = Group.objects.filter(members=request.user)
    payer_qs = User.objects.filter(id__in=eligible_users_map.keys()).select_related('profile')

    split_error = None
    if request.method == 'POST':
        form = ExpenseForm(
            request.POST,
            request.FILES,
            instance=expense,
            user=request.user,
            group_queryset=user_groups,
            payer_queryset=payer_qs,
        )
        selected_participant_ids = [int(pid) for pid in request.POST.getlist('participant_ids') if pid.isdigit()]
        entered_split_values = {
            str(uid): request.POST.get(f'split_value_{uid}', '').strip()
            for uid in eligible_users_map
            if request.POST.get(f'split_value_{uid}', '').strip()
        }
        if form.is_valid():
            try:
                updated = _save_expense_from_request(request, form, eligible_users_map, instance=expense)
                messages.success(request, f'Expense "{updated.title}" updated.')
                return redirect('expenses:expense_detail', expense_id=updated.pk)
            except SplitValidationError as exc:
                split_error = str(exc)
    else:
        form = ExpenseForm(
            instance=expense,
            user=request.user,
            group_queryset=user_groups,
            payer_queryset=payer_qs,
        )
        selected_participant_ids = [p.user_id for p in expense.participants.all()]
        entered_split_values = {
            str(p.user_id): (
                f'{p.split_value.normalize():f}' if p.split_value is not None else f'{p.owed_amount:.2f}'
            )
            for p in expense.participants.all()
        }

    return render(
        request,
        'expenses/expense_form.html',
        {
            'form': form,
            'expense': expense,
            'is_edit': True,
            'users_meta_json': json.dumps(users_meta),
            'group_members_json': json.dumps(group_members_map),
            'selected_ids_json': json.dumps(selected_participant_ids),
            'entered_values_json': json.dumps(entered_split_values),
            'split_error': split_error,
        },
    )


@login_required
def expense_detail_view(request, expense_id):
    expense = get_object_or_404(
        Expense.objects.select_related('paid_by', 'paid_by__profile', 'created_by', 'group')
        .prefetch_related('participants__user__profile', 'comments__author__profile'),
        pk=expense_id,
    )
    if not expense.can_user_view(request.user):
        raise PermissionDenied('You do not have permission to view this expense.')

    participants = list(expense.participants.all())
    owes_breakdown = []
    for p in participants:
        if p.user_id != expense.paid_by_id and p.owed_amount > Decimal('0.00'):
            owes_breakdown.append({
                'from_user': p.user,
                'to_user': expense.paid_by,
                'amount': p.owed_amount,
            })

    comment_form = CommentForm()
    return render(
        request,
        'expenses/expense_detail.html',
        {
            'expense': expense,
            'participants': participants,
            'owes_breakdown': owes_breakdown,
            'comments': expense.comments.all(),
            'comment_form': comment_form,
            'can_modify': expense.can_user_modify(request.user),
        },
    )


@login_required
@require_POST
def expense_delete_view(request, expense_id):
    expense = get_object_or_404(Expense, pk=expense_id)
    if not expense.can_user_modify(request.user):
        raise PermissionDenied('You do not have permission to delete this expense.')

    title = expense.title
    group = expense.group
    expense.delete()
    log_activity(
        actor=request.user,
        group=group,
        action_type=ActivityLog.ActionType.EXPENSE_DELETED,
        description=f'{request.user.profile.display_name} deleted expense "{title}"',
        link=f'/groups/{group.pk}/' if group else '/expenses/',
    )
    messages.success(request, f'Expense "{title}" deleted.')
    if group:
        return redirect('expenses:group_detail', group_id=group.pk)
    return redirect('expenses:expense_list')


@login_required
@require_POST
def expense_add_comment_view(request, expense_id):
    expense = get_object_or_404(Expense, pk=expense_id)
    if not expense.can_user_view(request.user):
        raise PermissionDenied('You do not have permission to comment on this expense.')

    form = CommentForm(request.POST)
    if form.is_valid():
        comment = form.save(commit=False)
        comment.expense = expense
        comment.author = request.user
        comment.save()

        recipients = {p.user_id: p.user for p in expense.participants.select_related('user')}
        recipients[expense.paid_by_id] = expense.paid_by
        for recipient in recipients.values():
            notify_user(
                recipient=recipient,
                actor=request.user,
                notification_type=Notification.Type.COMMENT,
                title='New expense comment',
                message=f'{request.user.profile.display_name} commented on "{expense.title}".',
                link=f'/expenses/{expense.pk}/',
            )
        messages.success(request, 'Comment posted.')
    else:
        messages.error(request, 'Please enter a valid comment.')

    return redirect('expenses:expense_detail', expense_id=expense.pk)


@login_required
@require_POST
def comment_delete_view(request, comment_id):
    comment = get_object_or_404(Comment, pk=comment_id)
    expense = comment.expense
    if comment.author_id != request.user.id and not expense.can_user_modify(request.user):
        raise PermissionDenied('You cannot delete this comment.')
    comment.delete()
    messages.info(request, 'Comment removed.')
    return redirect('expenses:expense_detail', expense_id=expense.pk)
