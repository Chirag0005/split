from decimal import Decimal

from django.contrib import messages
from django.contrib.auth import get_user_model, login, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import (
    LoginView,
    LogoutView,
    PasswordResetCompleteView,
    PasswordResetConfirmView,
    PasswordResetDoneView,
    PasswordResetView,
)
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.views.decorators.http import require_POST

from accounts.forms import (
    LoginForm,
    ProfileUpdateForm,
    RegisterForm,
    StyledPasswordChangeForm,
    UserUpdateForm,
)
from accounts.models import FriendRequest, Friendship, Profile
from expenses.models import ActivityLog, Expense, Notification, Settlement
from expenses.services.activity import log_activity, notify_user
from expenses.services.balances import get_overall_pairwise_balances, get_pair_balance_breakdown

User = get_user_model()


def register_view(request):
    if request.user.is_authenticated:
        return redirect('expenses:dashboard')

    if request.method == 'POST':
        form = RegisterForm(request.POST)
        if form.is_valid():
            user = form.save()
            Profile.objects.get_or_create(user=user)
            login(request, user, backend='accounts.backends.EmailOrUsernameModelBackend')
            messages.success(request, f'Welcome to SplitMate, {user.profile.display_name}!')
            return redirect('expenses:dashboard')
    else:
        form = RegisterForm()

    return render(request, 'accounts/register.html', {'form': form})


class SplitMateLoginView(LoginView):
    template_name = 'accounts/login.html'
    authentication_form = LoginForm
    redirect_authenticated_user = True

    def form_valid(self, form):
        remember = form.cleaned_data.get('remember_me', True)
        if not remember:
            self.request.session.set_expiry(0)
        else:
            self.request.session.set_expiry(60 * 60 * 24 * 14)
        messages.success(self.request, 'Signed in successfully.')
        return super().form_valid(form)


class SplitMateLogoutView(LogoutView):
    next_page = reverse_lazy('accounts:login')


class SplitMatePasswordResetView(PasswordResetView):
    template_name = 'accounts/password_reset.html'
    email_template_name = 'accounts/password_reset_email.html'
    subject_template_name = 'accounts/password_reset_subject.txt'
    success_url = reverse_lazy('accounts:password_reset_done')


class SplitMatePasswordResetDoneView(PasswordResetDoneView):
    template_name = 'accounts/password_reset_done.html'


class SplitMatePasswordResetConfirmView(PasswordResetConfirmView):
    template_name = 'accounts/password_reset_confirm.html'
    success_url = reverse_lazy('accounts:password_reset_complete')


class SplitMatePasswordResetCompleteView(PasswordResetCompleteView):
    template_name = 'accounts/password_reset_complete.html'


@login_required
def profile_view(request):
    profile, _ = Profile.objects.get_or_create(user=request.user)
    user_form = UserUpdateForm(instance=request.user)
    profile_form = ProfileUpdateForm(instance=profile)
    password_form = StyledPasswordChangeForm(user=request.user)

    if request.method == 'POST':
        action = request.POST.get('action', 'update_profile')
        if action == 'update_profile':
            user_form = UserUpdateForm(request.POST, instance=request.user)
            profile_form = ProfileUpdateForm(request.POST, request.FILES, instance=profile)
            if user_form.is_valid() and profile_form.is_valid():
                user_form.save()
                updated_profile = profile_form.save(commit=False)
                if profile_form.cleaned_data.get('remove_avatar') and not request.FILES.get('avatar'):
                    if updated_profile.avatar:
                        updated_profile.avatar.delete(save=False)
                    updated_profile.avatar = None
                updated_profile.save()
                messages.success(request, 'Your profile has been updated.')
                return redirect('accounts:profile')
        elif action == 'change_password':
            password_form = StyledPasswordChangeForm(user=request.user, data=request.POST)
            if password_form.is_valid():
                user = password_form.save()
                update_session_auth_hash(request, user)
                messages.success(request, 'Your password has been changed securely.')
                return redirect('accounts:profile')

    return render(
        request,
        'accounts/profile.html',
        {
            'user_form': user_form,
            'profile_form': profile_form,
            'password_form': password_form,
        },
    )


def _search_users_for_friend(current_user, query: str):
    """Search non-friend/all registered users matching username or email."""
    q = query.strip()
    if not q:
        return []

    matches = (
        User.objects.filter(
            Q(username__icontains=q)
            | Q(email__icontains=q)
            | Q(first_name__icontains=q)
            | Q(last_name__icontains=q)
        )
        .exclude(pk=current_user.id)
        .select_related('profile')
        .order_by('first_name', 'username')[:12]
    )

    friend_ids = set(Friendship.get_friends_qs(current_user).values_list('id', flat=True))
    sent_pending_ids = set(
        FriendRequest.objects.filter(
            from_user=current_user, status=FriendRequest.Status.PENDING
        ).values_list('to_user_id', flat=True)
    )
    received_pending = {
        fr.from_user_id: fr.id
        for fr in FriendRequest.objects.filter(to_user=current_user, status=FriendRequest.Status.PENDING)
    }

    results = []
    for u in matches:
        if u.id in friend_ids:
            relation = 'friends'
            req_id = None
        elif u.id in sent_pending_ids:
            relation = 'sent'
            req_id = None
        elif u.id in received_pending:
            relation = 'received'
            req_id = received_pending[u.id]
        else:
            relation = 'none'
            req_id = None
        results.append({'user': u, 'relation': relation, 'request_id': req_id})
    return results


@login_required
def friends_list_view(request):
    query = request.GET.get('q', '').strip()
    friends = list(Friendship.get_friends_qs(request.user))
    balances = get_overall_pairwise_balances(request.user)

    friend_rows = []
    for friend in friends:
        bal = balances.get(friend.id, Decimal('0.00'))
        friend_rows.append({'friend': friend, 'balance': bal})

    incoming_requests = (
        FriendRequest.objects.filter(to_user=request.user, status=FriendRequest.Status.PENDING)
        .select_related('from_user', 'from_user__profile')
    )
    outgoing_requests = (
        FriendRequest.objects.filter(from_user=request.user, status=FriendRequest.Status.PENDING)
        .select_related('to_user', 'to_user__profile')
    )
    search_results = _search_users_for_friend(request.user, query) if query else []

    context = {
        'friend_rows': friend_rows,
        'incoming_requests': incoming_requests,
        'outgoing_requests': outgoing_requests,
        'search_query': query,
        'search_results': search_results,
    }
    if request.headers.get('HX-Request') and request.GET.get('search_only'):
        return render(request, 'accounts/partials/friend_search_results.html', context)
    return render(request, 'accounts/friends.html', context)


@login_required
@require_POST
def send_friend_request_view(request, user_id):
    target = get_object_or_404(User, pk=user_id)
    if target.id == request.user.id:
        messages.error(request, 'You cannot send a friend request to yourself.')
        return redirect('accounts:friends')

    if Friendship.are_friends(request.user, target):
        messages.info(request, f'You are already friends with {target.profile.display_name}.')
        return redirect('accounts:friends')

    # If target already sent us a pending request, accept it automatically
    reverse_req = FriendRequest.objects.filter(
        from_user=target, to_user=request.user, status=FriendRequest.Status.PENDING
    ).first()
    if reverse_req:
        with transaction.atomic():
            reverse_req.status = FriendRequest.Status.ACCEPTED
            reverse_req.save(update_fields=['status', 'updated_at'])
            Friendship.add_friendship(request.user, target)
            notify_user(
                recipient=target,
                actor=request.user,
                notification_type=Notification.Type.FRIEND_ACCEPTED,
                title='Friend request accepted',
                message=f'{request.user.profile.display_name} accepted your friend request.',
                link=f'/accounts/friends/{request.user.id}/',
            )
            log_activity(
                actor=request.user,
                target_user=target,
                action_type=ActivityLog.ActionType.FRIEND_ADDED,
                description=f'{request.user.profile.display_name} and {target.profile.display_name} became friends',
                link=f'/accounts/friends/{target.id}/',
            )
        messages.success(request, f'You are now friends with {target.profile.display_name}!')
        return redirect('accounts:friends')

    existing = FriendRequest.objects.filter(
        from_user=request.user, to_user=target, status=FriendRequest.Status.PENDING
    ).first()
    if existing:
        messages.info(request, f'Friend request already sent to {target.profile.display_name}.')
        return redirect('accounts:friends')

    FriendRequest.objects.create(from_user=request.user, to_user=target)
    notify_user(
        recipient=target,
        actor=request.user,
        notification_type=Notification.Type.FRIEND_REQUEST,
        title='New friend request',
        message=f'{request.user.profile.display_name} sent you a friend request.',
        link='/accounts/friends/',
    )
    messages.success(request, f'Friend request sent to {target.profile.display_name}.')
    return redirect('accounts:friends')


@login_required
@require_POST
def respond_friend_request_view(request, request_id, decision):
    fr = get_object_or_404(
        FriendRequest,
        pk=request_id,
        to_user=request.user,
        status=FriendRequest.Status.PENDING,
    )
    if decision == 'accept':
        with transaction.atomic():
            fr.status = FriendRequest.Status.ACCEPTED
            fr.save(update_fields=['status', 'updated_at'])
            Friendship.add_friendship(fr.from_user, fr.to_user)
            notify_user(
                recipient=fr.from_user,
                actor=request.user,
                notification_type=Notification.Type.FRIEND_ACCEPTED,
                title='Friend request accepted',
                message=f'{request.user.profile.display_name} accepted your friend request.',
                link=f'/accounts/friends/{request.user.id}/',
            )
            log_activity(
                actor=request.user,
                target_user=fr.from_user,
                action_type=ActivityLog.ActionType.FRIEND_ADDED,
                description=f'{request.user.profile.display_name} and {fr.from_user.profile.display_name} became friends',
                link=f'/accounts/friends/{fr.from_user.id}/',
            )
        messages.success(request, f'{fr.from_user.profile.display_name} added to your friends.')
    elif decision == 'reject':
        fr.status = FriendRequest.Status.REJECTED
        fr.save(update_fields=['status', 'updated_at'])
        messages.info(request, 'Friend request declined.')
    return redirect('accounts:friends')


@login_required
@require_POST
def cancel_friend_request_view(request, request_id):
    fr = get_object_or_404(
        FriendRequest,
        pk=request_id,
        from_user=request.user,
        status=FriendRequest.Status.PENDING,
    )
    fr.delete()
    messages.info(request, 'Friend request cancelled.')
    return redirect('accounts:friends')


@login_required
@require_POST
def remove_friend_view(request, user_id):
    friend = get_object_or_404(User, pk=user_id)
    if not Friendship.are_friends(request.user, friend):
        messages.error(request, 'This user is not in your friends list.')
        return redirect('accounts:friends')

    Friendship.remove_friendship(request.user, friend)
    messages.info(request, f'Removed {friend.profile.display_name} from your friends.')
    return redirect('accounts:friends')


@login_required
def friend_detail_view(request, user_id):
    friend = get_object_or_404(User.objects.select_related('profile'), pk=user_id)
    if friend.id == request.user.id:
        return redirect('accounts:profile')

    is_friend = Friendship.are_friends(request.user, friend)
    breakdown = get_pair_balance_breakdown(request.user, friend)

    shared_expenses = (
        Expense.objects.filter(
            Q(paid_by=request.user, participants__user=friend)
            | Q(paid_by=friend, participants__user=request.user)
        )
        .distinct()
        .select_related('paid_by', 'paid_by__profile', 'group')
        .prefetch_related('participants')
        .order_by('-date', '-created_at')
    )

    shared_settlements = (
        Settlement.objects.filter(
            Q(payer=request.user, receiver=friend) | Q(payer=friend, receiver=request.user)
        )
        .select_related('payer', 'payer__profile', 'receiver', 'receiver__profile', 'group')
        .order_by('-payment_date', '-created_at')
    )

    # Combine into chronological timeline
    timeline = []
    for exp in shared_expenses:
        user_part = next((p for p in exp.participants.all() if p.user_id == request.user.id), None)
        friend_part = next((p for p in exp.participants.all() if p.user_id == friend.id), None)
        if exp.paid_by_id == request.user.id:
            impact = friend_part.owed_amount if friend_part else Decimal('0.00')
        else:
            impact = -(user_part.owed_amount if user_part else Decimal('0.00'))
        timeline.append({
            'kind': 'expense',
            'date': exp.date,
            'created_at': exp.created_at,
            'obj': exp,
            'impact': impact,
        })

    for stl in shared_settlements:
        impact = stl.amount if stl.payer_id == request.user.id else -stl.amount
        timeline.append({
            'kind': 'settlement',
            'date': stl.payment_date,
            'created_at': stl.created_at,
            'obj': stl,
            'impact': impact,
        })

    timeline.sort(key=lambda item: (item['date'], item['created_at']), reverse=True)

    return render(
        request,
        'accounts/friend_detail.html',
        {
            'friend': friend,
            'is_friend': is_friend,
            'breakdown': breakdown,
            'timeline': timeline,
        },
    )
