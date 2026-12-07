import csv
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q, Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.models import Friendship
from expenses.forms import GroupForm
from expenses.models import (
    ActivityLog,
    Group,
    GroupMembership,
    Notification,
)
from expenses.services.activity import log_activity, notify_user
from expenses.services.balances import get_group_member_nets, get_group_simplified_transfers

User = get_user_model()


def _get_group_for_member_or_403(group_id, user):
    group = get_object_or_404(Group, pk=group_id)
    if not group.is_member(user):
        raise PermissionDenied('You do not have access to this group.')
    return group


@login_required
def group_list_view(request):
    groups = (
        Group.objects.filter(members=request.user)
        .select_related('created_by', 'created_by__profile')
        .prefetch_related('memberships__user__profile')
        .distinct()
    )
    group_cards = []
    for grp in groups:
        nets = get_group_member_nets(grp)
        total_spent = grp.expenses.aggregate(total=Sum('amount'))['total'] or Decimal('0.00')
        group_cards.append({
            'group': grp,
            'net_balance': nets.get(request.user.id, Decimal('0.00')),
            'total_spent': total_spent,
            'member_count': grp.memberships.count(),
            'is_admin': grp.is_admin(request.user),
        })
    return render(request, 'expenses/group_list.html', {'group_cards': group_cards})


@login_required
def group_create_view(request):
    friends = Friendship.get_friends_qs(request.user)
    if request.method == 'POST':
        form = GroupForm(request.POST, request.FILES)
        selected_friend_ids = request.POST.getlist('friend_ids')
        if form.is_valid():
            with transaction.atomic():
                group = form.save(commit=False)
                group.created_by = request.user
                group.save()
                GroupMembership.objects.create(
                    group=group,
                    user=request.user,
                    role=GroupMembership.Role.ADMIN,
                )
                valid_friends = friends.filter(id__in=selected_friend_ids)
                for friend in valid_friends:
                    GroupMembership.objects.get_or_create(
                        group=group,
                        user=friend,
                        defaults={'role': GroupMembership.Role.MEMBER},
                    )
                    notify_user(
                        recipient=friend,
                        actor=request.user,
                        notification_type=Notification.Type.GROUP_INVITE,
                        title='Added to group',
                        message=f'{request.user.profile.display_name} added you to "{group.name}".',
                        link=f'/groups/{group.pk}/',
                    )
                log_activity(
                    actor=request.user,
                    group=group,
                    action_type=ActivityLog.ActionType.GROUP_CREATED,
                    description=f'{request.user.profile.display_name} created group "{group.name}"',
                    link=f'/groups/{group.pk}/',
                )
            messages.success(request, f'Group "{group.name}" created!')
            return redirect('expenses:group_detail', group_id=group.pk)
    else:
        form = GroupForm()

    return render(
        request,
        'expenses/group_form.html',
        {'form': form, 'friends': friends, 'is_edit': False},
    )


@login_required
def group_detail_view(request, group_id):
    group = _get_group_for_member_or_403(group_id, request.user)
    memberships = list(group.memberships.select_related('user', 'user__profile'))
    member_user_ids = {m.user_id for m in memberships}

    nets = get_group_member_nets(group)
    simplified_transfers = get_group_simplified_transfers(group)

    member_rows = [
        {
            'membership': m,
            'user': m.user,
            'net_balance': nets.get(m.user_id, Decimal('0.00')),
        }
        for m in memberships
    ]

    expenses_qs = (
        group.expenses.select_related('paid_by', 'paid_by__profile')
        .prefetch_related('participants__user__profile')
        .order_by('-date', '-created_at')
    )
    q = request.GET.get('q', '').strip()
    if q:
        expenses_qs = expenses_qs.filter(Q(title__icontains=q) | Q(description__icontains=q))

    settlements = group.settlements.select_related(
        'payer', 'payer__profile', 'receiver', 'receiver__profile'
    ).order_by('-payment_date', '-created_at')[:15]

    activities = group.activities.select_related('actor', 'actor__profile')[:15]

    total_group_spend = group.expenses.aggregate(total=Sum('amount'))['total'] or Decimal('0.00')
    my_net_balance = nets.get(request.user.id, Decimal('0.00'))

    addable_friends = Friendship.get_friends_qs(request.user).exclude(id__in=member_user_ids)

    return render(
        request,
        'expenses/group_detail.html',
        {
            'group': group,
            'is_admin': group.is_admin(request.user),
            'member_rows': member_rows,
            'simplified_transfers': simplified_transfers,
            'expenses': expenses_qs,
            'settlements': settlements,
            'activities': activities,
            'total_group_spend': total_group_spend,
            'my_net_balance': my_net_balance,
            'addable_friends': addable_friends,
            'search_q': q,
        },
    )


@login_required
def group_edit_view(request, group_id):
    group = _get_group_for_member_or_403(group_id, request.user)
    if not group.is_admin(request.user):
        raise PermissionDenied('Only group admins can edit group details.')

    if request.method == 'POST':
        form = GroupForm(request.POST, request.FILES, instance=group)
        if form.is_valid():
            updated = form.save(commit=False)
            if form.cleaned_data.get('remove_image') and not request.FILES.get('image'):
                if updated.image:
                    updated.image.delete(save=False)
                updated.image = None
            updated.save()
            messages.success(request, 'Group details updated.')
            return redirect('expenses:group_detail', group_id=group.pk)
    else:
        form = GroupForm(instance=group)

    return render(
        request,
        'expenses/group_form.html',
        {'form': form, 'group': group, 'is_edit': True},
    )


@login_required
@require_POST
def group_delete_view(request, group_id):
    group = _get_group_for_member_or_403(group_id, request.user)
    if not group.is_admin(request.user):
        raise PermissionDenied('Only group admins can delete this group.')

    name = group.name
    group.delete()
    messages.success(request, f'Group "{name}" has been deleted.')
    return redirect('expenses:group_list')


@login_required
@require_POST
def group_add_member_view(request, group_id):
    group = _get_group_for_member_or_403(group_id, request.user)
    if not group.is_admin(request.user):
        raise PermissionDenied('Only group admins can add members.')

    friend_id = request.POST.get('friend_id')
    invite_identifier = request.POST.get('invite_identifier', '').strip()

    target_user = None
    if friend_id:
        target_user = get_object_or_404(User, pk=friend_id)
    elif invite_identifier:
        target_user = User.objects.filter(
            Q(username__iexact=invite_identifier) | Q(email__iexact=invite_identifier)
        ).first()
        if not target_user:
            messages.error(request, f'No registered SplitMate user found matching "{invite_identifier}".')
            return redirect('expenses:group_detail', group_id=group.pk)
    else:
        messages.error(request, 'Select a friend or enter a username/email to invite.')
        return redirect('expenses:group_detail', group_id=group.pk)

    if group.is_member(target_user):
        messages.info(request, f'{target_user.profile.display_name} is already a member of this group.')
        return redirect('expenses:group_detail', group_id=group.pk)

    with transaction.atomic():
        GroupMembership.objects.create(group=group, user=target_user, role=GroupMembership.Role.MEMBER)
        notify_user(
            recipient=target_user,
            actor=request.user,
            notification_type=Notification.Type.GROUP_INVITE,
            title='Joined group',
            message=f'{request.user.profile.display_name} added you to "{group.name}".',
            link=f'/groups/{group.pk}/',
        )
        log_activity(
            actor=request.user,
            target_user=target_user,
            group=group,
            action_type=ActivityLog.ActionType.MEMBER_JOINED,
            description=f'{target_user.profile.display_name} joined "{group.name}"',
            link=f'/groups/{group.pk}/',
        )

    messages.success(request, f'{target_user.profile.display_name} added to {group.name}.')
    return redirect('expenses:group_detail', group_id=group.pk)


@login_required
@require_POST
def group_remove_member_view(request, group_id, user_id):
    group = _get_group_for_member_or_403(group_id, request.user)
    target = get_object_or_404(User, pk=user_id)

    is_self = target.id == request.user.id
    if not is_self and not group.is_admin(request.user):
        raise PermissionDenied('Only group admins can remove other members.')

    if target.id == group.created_by_id:
        messages.error(request, 'The group creator cannot be removed. Delete the group instead if needed.')
        return redirect('expenses:group_detail', group_id=group.pk)

    nets = get_group_member_nets(group)
    member_net = nets.get(target.id, Decimal('0.00'))
    if member_net != Decimal('0.00'):
        messages.error(
            request,
            f'Cannot remove {target.profile.display_name} while they have an unsettled group balance ({member_net:+.2f}).',
        )
        return redirect('expenses:group_detail', group_id=group.pk)

    GroupMembership.objects.filter(group=group, user=target).delete()
    log_activity(
        actor=request.user,
        target_user=target,
        group=group,
        action_type=ActivityLog.ActionType.MEMBER_REMOVED,
        description=f'{target.profile.display_name} left "{group.name}"' if is_self else f'{target.profile.display_name} was removed from "{group.name}"',
        link=f'/groups/{group.pk}/',
    )
    if is_self:
        messages.info(request, f'You have left "{group.name}".')
        return redirect('expenses:group_list')

    messages.success(request, f'{target.profile.display_name} removed from "{group.name}".')
    return redirect('expenses:group_detail', group_id=group.pk)


@login_required
def group_export_csv_view(request, group_id):
    group = _get_group_for_member_or_403(group_id, request.user)
    expenses = (
        group.expenses.select_related('paid_by')
        .prefetch_related('participants__user')
        .order_by('-date', '-created_at')
    )

    response = HttpResponse(content_type='text/csv')
    safe_name = ''.join(ch if ch.isalnum() or ch in ('-', '_') else '_' for ch in group.name)
    response['Content-Disposition'] = f'attachment; filename="splitmate_{safe_name}_expenses.csv"'

    writer = csv.writer(response)
    writer.writerow(['Date', 'Title', 'Category', 'Amount', 'Paid By', 'Split Type', 'Participants Breakdown', 'Notes'])
    for exp in expenses:
        parts = '; '.join(f'{p.user.username}: {p.owed_amount}' for p in exp.participants.all())
        writer.writerow([
            exp.date.isoformat(),
            exp.title,
            exp.get_category_display(),
            f'{exp.amount:.2f}',
            exp.paid_by.username,
            exp.get_split_type_display(),
            parts,
            exp.description,
        ])
    return response
