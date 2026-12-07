from django.urls import path

from . import views_dashboard, views_expenses, views_finance, views_groups

app_name = 'expenses'

urlpatterns = [
    path('', views_dashboard.dashboard_view, name='dashboard'),
    path('activity/', views_dashboard.activity_feed_view, name='activity'),
    path('notifications/', views_dashboard.notifications_list_view, name='notifications'),
    path('notifications/read-all/', views_dashboard.mark_all_notifications_read_view, name='notifications_read_all'),
    path('notifications/<int:notification_id>/read/', views_dashboard.mark_notification_read_view, name='notification_read'),

    # Groups
    path('groups/', views_groups.group_list_view, name='group_list'),
    path('groups/create/', views_groups.group_create_view, name='group_create'),
    path('groups/<int:group_id>/', views_groups.group_detail_view, name='group_detail'),
    path('groups/<int:group_id>/edit/', views_groups.group_edit_view, name='group_edit'),
    path('groups/<int:group_id>/delete/', views_groups.group_delete_view, name='group_delete'),
    path('groups/<int:group_id>/members/add/', views_groups.group_add_member_view, name='group_add_member'),
    path('groups/<int:group_id>/members/<int:user_id>/remove/', views_groups.group_remove_member_view, name='group_remove_member'),
    path('groups/<int:group_id>/export/', views_groups.group_export_csv_view, name='group_export_csv'),

    # Expenses
    path('expenses/', views_expenses.expense_list_view, name='expense_list'),
    path('expenses/add/', views_expenses.expense_create_view, name='expense_create'),
    path('expenses/export/', views_expenses.expense_export_csv_view, name='expense_export_csv'),
    path('expenses/<int:expense_id>/', views_expenses.expense_detail_view, name='expense_detail'),
    path('expenses/<int:expense_id>/edit/', views_expenses.expense_edit_view, name='expense_edit'),
    path('expenses/<int:expense_id>/delete/', views_expenses.expense_delete_view, name='expense_delete'),
    path('expenses/<int:expense_id>/comment/', views_expenses.expense_add_comment_view, name='expense_add_comment'),
    path('comments/<int:comment_id>/delete/', views_expenses.comment_delete_view, name='comment_delete'),

    # Settlements
    path('settlements/', views_finance.settlement_list_view, name='settlement_list'),
    path('settlements/add/', views_finance.settlement_create_view, name='settlement_create'),
    path('settlements/<int:settlement_id>/delete/', views_finance.settlement_delete_view, name='settlement_delete'),

    # Budgets
    path('budgets/', views_finance.budget_list_view, name='budget_list'),
    path('budgets/<int:budget_id>/delete/', views_finance.budget_delete_view, name='budget_delete'),

    # Recurring Expenses
    path('recurring/', views_finance.recurring_list_view, name='recurring_list'),
    path('recurring/add/', views_finance.recurring_create_view, name='recurring_create'),
    path('recurring/<int:rule_id>/toggle/', views_finance.recurring_toggle_view, name='recurring_toggle'),
    path('recurring/<int:rule_id>/delete/', views_finance.recurring_delete_view, name='recurring_delete'),

    # Reports
    path('reports/monthly-export/', views_finance.monthly_report_csv_view, name='monthly_report_csv'),
]
