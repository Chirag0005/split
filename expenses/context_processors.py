from accounts.models import FriendRequest
from expenses.models import Notification


def global_ui_context(request):
    """Provide global navigation counters and currency symbol for authenticated users."""
    if not request.user.is_authenticated:
        return {
            'unread_notifications_count': 0,
            'pending_friend_requests_count': 0,
            'currency_symbol': '₹',
        }

    unread_notifications_count = Notification.objects.filter(
        recipient=request.user,
        is_read=False,
    ).count()
    pending_friend_requests_count = FriendRequest.objects.filter(
        to_user=request.user,
        status=FriendRequest.Status.PENDING,
    ).count()
    recent_notifications = list(
        Notification.objects.filter(recipient=request.user).select_related('actor', 'actor__profile')[:6]
    )
    profile = getattr(request.user, 'profile', None)
    currency_symbol = profile.currency_symbol if profile else '₹'

    return {
        'unread_notifications_count': unread_notifications_count,
        'pending_friend_requests_count': pending_friend_requests_count,
        'recent_notifications': recent_notifications,
        'currency_symbol': currency_symbol,
    }
