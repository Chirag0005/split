from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone

from accounts.validators import validate_image_file


class ExpenseCategory(models.TextChoices):
    FOOD_DRINKS = 'food_drinks', 'Food & Drinks'
    GROCERIES = 'groceries', 'Groceries'
    RENT = 'rent', 'Rent'
    TRANSPORTATION = 'transportation', 'Transportation'
    SHOPPING = 'shopping', 'Shopping'
    ENTERTAINMENT = 'entertainment', 'Entertainment'
    TRAVEL = 'travel', 'Travel'
    UTILITIES = 'utilities', 'Utilities'
    MEDICAL = 'medical', 'Medical'
    OTHER = 'other', 'Other'


CATEGORY_META = {
    ExpenseCategory.FOOD_DRINKS: {'icon': 'utensils', 'color': '#F97316', 'bg': 'bg-orange-50 text-orange-600 border-orange-200'},
    ExpenseCategory.GROCERIES: {'icon': 'shopping-cart', 'color': '#10B981', 'bg': 'bg-emerald-50 text-emerald-600 border-emerald-200'},
    ExpenseCategory.RENT: {'icon': 'home', 'color': '#6366F1', 'bg': 'bg-indigo-50 text-indigo-600 border-indigo-200'},
    ExpenseCategory.TRANSPORTATION: {'icon': 'car', 'color': '#0EA5E9', 'bg': 'bg-sky-50 text-sky-600 border-sky-200'},
    ExpenseCategory.SHOPPING: {'icon': 'shopping-bag', 'color': '#EC4899', 'bg': 'bg-pink-50 text-pink-600 border-pink-200'},
    ExpenseCategory.ENTERTAINMENT: {'icon': 'film', 'color': '#8B5CF6', 'bg': 'bg-violet-50 text-violet-600 border-violet-200'},
    ExpenseCategory.TRAVEL: {'icon': 'plane', 'color': '#14B8A6', 'bg': 'bg-teal-50 text-teal-600 border-teal-200'},
    ExpenseCategory.UTILITIES: {'icon': 'zap', 'color': '#EAB308', 'bg': 'bg-amber-50 text-amber-600 border-amber-200'},
    ExpenseCategory.MEDICAL: {'icon': 'heart-pulse', 'color': '#EF4444', 'bg': 'bg-rose-50 text-rose-600 border-rose-200'},
    ExpenseCategory.OTHER: {'icon': 'receipt', 'color': '#64748B', 'bg': 'bg-slate-100 text-slate-600 border-slate-200'},
}


class SplitType(models.TextChoices):
    EQUAL = 'equal', 'Equally'
    EXACT = 'exact', 'Exact Amounts'
    PERCENTAGE = 'percentage', 'Percentages'
    SHARES = 'shares', 'Shares'


class Group(models.Model):
    """Shared expense group (e.g. Flatmates, Goa Trip, Office Lunch)."""

    class GroupType(models.TextChoices):
        TRIP = 'trip', 'Trip'
        HOME = 'home', 'Home & Flatmates'
        FRIENDS = 'friends', 'Friends'
        OFFICE = 'office', 'Office'
        COUPLE = 'couple', 'Couple'
        FAMILY = 'family', 'Family'
        OTHER = 'other', 'Other'

    name = models.CharField(max_length=100)
    description = models.TextField(blank=True)
    group_type = models.CharField(max_length=20, choices=GroupType.choices, default=GroupType.FRIENDS)
    image = models.ImageField(
        upload_to='groups/%Y/%m/',
        blank=True,
        null=True,
        validators=[validate_image_file],
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='created_groups',
    )
    members = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        through='GroupMembership',
        related_name='expense_groups',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated_at', '-created_at']

    def __str__(self):
        return self.name

    def is_member(self, user):
        return self.memberships.filter(user=user).exists()

    def is_admin(self, user):
        return self.created_by_id == user.id or self.memberships.filter(
            user=user, role=GroupMembership.Role.ADMIN
        ).exists()


class GroupMembership(models.Model):
    """Membership linking users to groups with role information."""

    class Role(models.TextChoices):
        ADMIN = 'admin', 'Admin'
        MEMBER = 'member', 'Member'

    group = models.ForeignKey(Group, on_delete=models.CASCADE, related_name='memberships')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='group_memberships')
    role = models.CharField(max_length=16, choices=Role.choices, default=Role.MEMBER)
    joined_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['group', 'user'], name='unique_group_membership'),
        ]
        ordering = ['role', 'joined_at']

    def __str__(self):
        return f'{self.user.username} in {self.group.name} ({self.role})'


class RecurringExpense(models.Model):
    """Template for automatically recurring shared expenses."""

    class Frequency(models.TextChoices):
        DAILY = 'daily', 'Daily'
        WEEKLY = 'weekly', 'Weekly'
        MONTHLY = 'monthly', 'Monthly'
        YEARLY = 'yearly', 'Yearly'

    title = models.CharField(max_length=140)
    amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal('0.01'))],
    )
    description = models.TextField(blank=True)
    category = models.CharField(max_length=24, choices=ExpenseCategory.choices, default=ExpenseCategory.OTHER)
    frequency = models.CharField(max_length=16, choices=Frequency.choices, default=Frequency.MONTHLY)
    start_date = models.DateField(default=timezone.localdate)
    next_run_date = models.DateField(db_index=True)
    end_date = models.DateField(blank=True, null=True)
    paid_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='recurring_paid_expenses',
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='created_recurring_expenses',
    )
    group = models.ForeignKey(
        Group,
        on_delete=models.CASCADE,
        related_name='recurring_expenses',
        blank=True,
        null=True,
    )
    split_type = models.CharField(max_length=16, choices=SplitType.choices, default=SplitType.EQUAL)
    participants_config = models.JSONField(default=list)
    is_active = models.BooleanField(default=True, db_index=True)
    last_run_at = models.DateTimeField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.title} ({self.get_frequency_display()})'


class Expense(models.Model):
    """Core shared expense record."""

    title = models.CharField(max_length=140)
    amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal('0.01'))],
    )
    description = models.TextField(blank=True)
    category = models.CharField(max_length=24, choices=ExpenseCategory.choices, default=ExpenseCategory.OTHER, db_index=True)
    date = models.DateField(default=timezone.localdate, db_index=True)
    paid_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='paid_expenses',
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='created_expenses',
    )
    group = models.ForeignKey(
        Group,
        on_delete=models.CASCADE,
        related_name='expenses',
        blank=True,
        null=True,
    )
    split_type = models.CharField(max_length=16, choices=SplitType.choices, default=SplitType.EQUAL)
    receipt = models.ImageField(
        upload_to='receipts/%Y/%m/',
        blank=True,
        null=True,
        validators=[validate_image_file],
    )
    recurring_source = models.ForeignKey(
        RecurringExpense,
        on_delete=models.SET_NULL,
        related_name='generated_expenses',
        blank=True,
        null=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-date', '-created_at']
        indexes = [
            models.Index(fields=['group', 'date']),
            models.Index(fields=['paid_by', 'date']),
        ]

    def __str__(self):
        return f'{self.title} ({self.amount})'

    @property
    def category_meta(self):
        return CATEGORY_META.get(self.category, CATEGORY_META[ExpenseCategory.OTHER])

    def can_user_view(self, user):
        if self.group_id:
            return self.group.is_member(user)
        return (
            self.paid_by_id == user.id
            or self.created_by_id == user.id
            or self.participants.filter(user=user).exists()
        )

    def can_user_modify(self, user):
        if self.created_by_id == user.id or self.paid_by_id == user.id:
            return True
        if self.group_id and self.group.is_admin(user):
            return True
        return False


class ExpenseParticipant(models.Model):
    """Per-user split allocation for an expense."""

    expense = models.ForeignKey(Expense, on_delete=models.CASCADE, related_name='participants')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='expense_participations')
    owed_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal('0.00'))],
    )
    split_value = models.DecimalField(max_digits=12, decimal_places=4, blank=True, null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['expense', 'user'], name='unique_expense_participant'),
        ]
        ordering = ['id']

    def __str__(self):
        return f'{self.user.username} owes {self.owed_amount} on {self.expense.title}'


class Settlement(models.Model):
    """Recorded debt settlement payment between two users."""

    class PaymentMethod(models.TextChoices):
        CASH = 'cash', 'Cash'
        UPI = 'upi', 'UPI'
        BANK_TRANSFER = 'bank_transfer', 'Bank Transfer'
        OTHER = 'other', 'Other'

    payer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='settlements_made',
    )
    receiver = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='settlements_received',
    )
    amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal('0.01'))],
    )
    group = models.ForeignKey(
        Group,
        on_delete=models.CASCADE,
        related_name='settlements',
        blank=True,
        null=True,
    )
    payment_method = models.CharField(max_length=20, choices=PaymentMethod.choices, default=PaymentMethod.UPI)
    notes = models.CharField(max_length=255, blank=True)
    payment_date = models.DateField(default=timezone.localdate, db_index=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='recorded_settlements',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-payment_date', '-created_at']
        constraints = [
            models.CheckConstraint(condition=~Q(payer=models.F('receiver')), name='no_self_settlement'),
            models.CheckConstraint(condition=Q(amount__gt=Decimal('0.00')), name='positive_settlement_amount'),
        ]

    def __str__(self):
        return f'{self.payer.username} -> {self.receiver.username}: {self.amount}'


class Comment(models.Model):
    """Discussion comment on a specific expense."""

    expense = models.ForeignKey(Expense, on_delete=models.CASCADE, related_name='comments')
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='expense_comments')
    body = models.TextField(max_length=1000)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['created_at']

    def __str__(self):
        return f'Comment by {self.author.username} on {self.expense.title}'


class Notification(models.Model):
    """In-app notification for user events."""

    class Type(models.TextChoices):
        FRIEND_REQUEST = 'friend_request', 'Friend Request'
        FRIEND_ACCEPTED = 'friend_accepted', 'Friend Accepted'
        GROUP_INVITE = 'group_invite', 'Group Invitation'
        EXPENSE_ADDED = 'expense_added', 'Expense Added'
        EXPENSE_UPDATED = 'expense_updated', 'Expense Updated'
        SETTLEMENT = 'settlement', 'Settlement Recorded'
        COMMENT = 'comment', 'New Comment'

    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='notifications',
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name='triggered_notifications',
        blank=True,
        null=True,
    )
    notification_type = models.CharField(max_length=24, choices=Type.choices)
    title = models.CharField(max_length=120)
    message = models.CharField(max_length=255)
    link = models.CharField(max_length=255, blank=True)
    is_read = models.BooleanField(default=False, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['recipient', 'is_read', '-created_at']),
        ]

    def __str__(self):
        return f'{self.recipient.username}: {self.title}'


class Budget(models.Model):
    """Monthly personal spending budget overall or by category."""

    CATEGORY_ALL = 'all'
    BUDGET_CATEGORY_CHOICES = [(CATEGORY_ALL, 'All Categories')] + list(ExpenseCategory.choices)

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='budgets')
    month = models.DateField(help_text='First day of the target month')
    category = models.CharField(max_length=24, choices=BUDGET_CATEGORY_CHOICES, default=CATEGORY_ALL)
    amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(Decimal('0.01'))],
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['user', 'month', 'category'], name='unique_user_month_category_budget'),
        ]
        ordering = ['-month', 'category']

    def __str__(self):
        return f'{self.user.username} {self.month:%Y-%m} ({self.category}): {self.amount}'


class ActivityLog(models.Model):
    """Audit/activity feed item visible to relevant users and group members."""

    class ActionType(models.TextChoices):
        EXPENSE_ADDED = 'expense_added', 'Expense Added'
        EXPENSE_UPDATED = 'expense_updated', 'Expense Updated'
        EXPENSE_DELETED = 'expense_deleted', 'Expense Deleted'
        SETTLEMENT_ADDED = 'settlement_added', 'Settlement Recorded'
        GROUP_CREATED = 'group_created', 'Group Created'
        MEMBER_JOINED = 'member_joined', 'Member Joined'
        MEMBER_REMOVED = 'member_removed', 'Member Removed'
        FRIEND_ADDED = 'friend_added', 'Friend Connected'

    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='activities_performed',
    )
    target_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name='activities_targeted',
        blank=True,
        null=True,
    )
    group = models.ForeignKey(
        Group,
        on_delete=models.CASCADE,
        related_name='activities',
        blank=True,
        null=True,
    )
    expense = models.ForeignKey(
        Expense,
        on_delete=models.SET_NULL,
        related_name='activities',
        blank=True,
        null=True,
    )
    settlement = models.ForeignKey(
        Settlement,
        on_delete=models.SET_NULL,
        related_name='activities',
        blank=True,
        null=True,
    )
    action_type = models.CharField(max_length=24, choices=ActionType.choices)
    description = models.CharField(max_length=255)
    link = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return self.description
