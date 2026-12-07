from django.conf import settings
from django.db import models, transaction
from django.db.models import Q

from .validators import validate_image_file


class Profile(models.Model):
    """Extended profile details for each user."""

    CURRENCY_CHOICES = [
        ('₹', 'INR (₹)'),
        ('$', 'USD ($)'),
        ('€', 'EUR (€)'),
        ('£', 'GBP (£)'),
    ]

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='profile')
    avatar = models.ImageField(
        upload_to='avatars/%Y/%m/',
        blank=True,
        null=True,
        validators=[validate_image_file],
    )
    bio = models.CharField(max_length=160, blank=True)
    currency_symbol = models.CharField(max_length=4, choices=CURRENCY_CHOICES, default='₹')
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f'{self.user.username} Profile'

    @property
    def display_name(self):
        full = self.user.get_full_name().strip()
        return full if full else self.user.username

    @property
    def initials(self):
        parts = self.display_name.split()
        if len(parts) >= 2:
            return (parts[0][0] + parts[1][0]).upper()
        return self.display_name[:2].upper()


class FriendRequest(models.Model):
    """Pending or resolved friend invitation between two users."""

    class Status(models.TextChoices):
        PENDING = 'pending', 'Pending'
        ACCEPTED = 'accepted', 'Accepted'
        REJECTED = 'rejected', 'Rejected'

    from_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='sent_friend_requests',
    )
    to_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='received_friend_requests',
    )
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['to_user', 'status']),
            models.Index(fields=['from_user', 'status']),
        ]

    def __str__(self):
        return f'{self.from_user.username} -> {self.to_user.username} ({self.status})'


class Friendship(models.Model):
    """Canonical undirected friendship stored with user1_id < user2_id to prevent duplicates."""

    user1 = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='friendships_as_user1',
    )
    user2 = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='friendships_as_user2',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['user1', 'user2'], name='unique_friendship_pair'),
            models.CheckConstraint(condition=~Q(user1=models.F('user2')), name='no_self_friendship'),
        ]
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.user1.username} & {self.user2.username}'

    @staticmethod
    def _ordered_pair(u1, u2):
        return (u1, u2) if u1.id < u2.id else (u2, u1)

    @classmethod
    def are_friends(cls, u1, u2):
        if not u1 or not u2 or u1.id == u2.id:
            return False
        a, b = cls._ordered_pair(u1, u2)
        return cls.objects.filter(user1=a, user2=b).exists()

    @classmethod
    def add_friendship(cls, u1, u2):
        if u1.id == u2.id:
            raise ValueError('Cannot friend yourself.')
        a, b = cls._ordered_pair(u1, u2)
        with transaction.atomic():
            friendship, _ = cls.objects.get_or_create(user1=a, user2=b)
        return friendship

    @classmethod
    def remove_friendship(cls, u1, u2):
        a, b = cls._ordered_pair(u1, u2)
        return cls.objects.filter(user1=a, user2=b).delete()

    @classmethod
    def get_friends_qs(cls, user):
        from django.contrib.auth import get_user_model

        User = get_user_model()
        friend_ids_1 = cls.objects.filter(user1=user).values_list('user2_id', flat=True)
        friend_ids_2 = cls.objects.filter(user2=user).values_list('user1_id', flat=True)
        return (
            User.objects.filter(Q(id__in=friend_ids_1) | Q(id__in=friend_ids_2))
            .select_related('profile')
            .order_by('first_name', 'username')
        )
