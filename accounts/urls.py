from django.urls import path

from . import views

app_name = 'accounts'

urlpatterns = [
    path('register/', views.register_view, name='register'),
    path('login/', views.SplitMateLoginView.as_view(), name='login'),
    path('logout/', views.SplitMateLogoutView.as_view(), name='logout'),
    path('password-reset/', views.SplitMatePasswordResetView.as_view(), name='password_reset'),
    path('password-reset/done/', views.SplitMatePasswordResetDoneView.as_view(), name='password_reset_done'),
    path(
        'reset/<uidb64>/<token>/',
        views.SplitMatePasswordResetConfirmView.as_view(),
        name='password_reset_confirm',
    ),
    path('reset/done/', views.SplitMatePasswordResetCompleteView.as_view(), name='password_reset_complete'),
    path('profile/', views.profile_view, name='profile'),
    path('friends/', views.friends_list_view, name='friends'),
    path('friends/request/<int:user_id>/', views.send_friend_request_view, name='send_friend_request'),
    path(
        'friends/requests/<int:request_id>/<str:decision>/',
        views.respond_friend_request_view,
        name='respond_friend_request',
    ),
    path(
        'friends/requests/<int:request_id>/cancel/',
        views.cancel_friend_request_view,
        name='cancel_friend_request',
    ),
    path('friends/<int:user_id>/', views.friend_detail_view, name='friend_detail'),
    path('friends/<int:user_id>/remove/', views.remove_friend_view, name='remove_friend'),
]
