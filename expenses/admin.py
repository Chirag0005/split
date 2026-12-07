from django.contrib import admin

from .models import (
    ActivityLog,
    Budget,
    Comment,
    Expense,
    ExpenseParticipant,
    Group,
    GroupMembership,
    Notification,
    RecurringExpense,
    Settlement,
)


class GroupMembershipInline(admin.TabularInline):
    model = GroupMembership
    extra = 0


@admin.register(Group)
class GroupAdmin(admin.ModelAdmin):
    list_display = ('name', 'group_type', 'created_by', 'created_at')
    list_filter = ('group_type',)
    search_fields = ('name', 'description')
    inlines = [GroupMembershipInline]


class ExpenseParticipantInline(admin.TabularInline):
    model = ExpenseParticipant
    extra = 0


@admin.register(Expense)
class ExpenseAdmin(admin.ModelAdmin):
    list_display = ('title', 'amount', 'category', 'split_type', 'paid_by', 'group', 'date')
    list_filter = ('category', 'split_type', 'date')
    search_fields = ('title', 'description', 'paid_by__username')
    inlines = [ExpenseParticipantInline]


@admin.register(Settlement)
class SettlementAdmin(admin.ModelAdmin):
    list_display = ('payer', 'receiver', 'amount', 'payment_method', 'group', 'payment_date')
    list_filter = ('payment_method', 'payment_date')


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ('recipient', 'notification_type', 'title', 'is_read', 'created_at')
    list_filter = ('notification_type', 'is_read')


@admin.register(Comment)
class CommentAdmin(admin.ModelAdmin):
    list_display = ('expense', 'author', 'created_at')


@admin.register(Budget)
class BudgetAdmin(admin.ModelAdmin):
    list_display = ('user', 'month', 'category', 'amount')
    list_filter = ('category', 'month')


@admin.register(RecurringExpense)
class RecurringExpenseAdmin(admin.ModelAdmin):
    list_display = ('title', 'amount', 'frequency', 'next_run_date', 'is_active', 'paid_by', 'group')
    list_filter = ('frequency', 'is_active')


@admin.register(ActivityLog)
class ActivityLogAdmin(admin.ModelAdmin):
    list_display = ('actor', 'action_type', 'description', 'group', 'created_at')
    list_filter = ('action_type',)
