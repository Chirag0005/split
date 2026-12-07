from expenses.models import ActivityLog, Notification


def notify_user(recipient, actor, notification_type, title, message, link=''):
    """Create an in-app notification unless recipient == actor."""
    if not recipient or (actor and recipient.id == actor.id):
        return None
    return Notification.objects.create(
        recipient=recipient,
        actor=actor,
        notification_type=notification_type,
        title=title,
        message=message[:255],
        link=link,
    )


def log_activity(actor, action_type, description, target_user=None, group=None, expense=None, settlement=None, link=''):
    """Record an entry in the activity feed."""
    return ActivityLog.objects.create(
        actor=actor,
        target_user=target_user,
        group=group,
        expense=expense,
        settlement=settlement,
        action_type=action_type,
        description=description[:255],
        link=link,
    )
