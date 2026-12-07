from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from accounts.models import FriendRequest, Friendship

User = get_user_model()


class AuthenticationAndFriendsTests(TestCase):
    def setUp(self):
        self.alice = User.objects.create_user(
            username='alice', email='alice@example.com', password='StrongPass@123', first_name='Alice', last_name='Roy'
        )
        self.bob = User.objects.create_user(
            username='bob', email='bob@example.com', password='StrongPass@123', first_name='Bob', last_name='Sen'
        )

    def test_user_registration_and_login_with_email(self):
        resp = self.client.post(
            reverse('accounts:register'),
            {
                'username': 'charlie',
                'first_name': 'Charlie',
                'last_name': 'Das',
                'email': 'charlie@example.com',
                'password1': 'ComplexPass@99',
                'password2': 'ComplexPass@99',
            },
        )
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(User.objects.filter(username='charlie').exists())

        self.client.logout()
        # Login using email address
        login_resp = self.client.post(
            reverse('accounts:login'),
            {'username': 'charlie@example.com', 'password': 'ComplexPass@99'},
        )
        self.assertEqual(login_resp.status_code, 302)
        self.assertIn('_auth_user_id', self.client.session)

    def test_profile_update_and_password_change(self):
        self.client.force_login(self.alice)
        resp = self.client.post(
            reverse('accounts:profile'),
            {
                'action': 'update_profile',
                'username': 'alice',
                'first_name': 'Alice',
                'last_name': 'Updated',
                'email': 'alice@example.com',
                'currency_symbol': '₹',
                'bio': 'alice@upi',
            },
        )
        self.assertEqual(resp.status_code, 302)
        self.alice.refresh_from_db()
        self.assertEqual(self.alice.last_name, 'Updated')
        self.assertEqual(self.alice.profile.bio, 'alice@upi')

        pw_resp = self.client.post(
            reverse('accounts:profile'),
            {
                'action': 'change_password',
                'old_password': 'StrongPass@123',
                'new_password1': 'NewStrongPass@456',
                'new_password2': 'NewStrongPass@456',
            },
        )
        self.assertEqual(pw_resp.status_code, 302)
        self.alice.refresh_from_db()
        self.assertTrue(self.alice.check_password('NewStrongPass@456'))

    def test_friend_request_send_accept_reject_and_remove(self):
        self.client.force_login(self.alice)
        # Search for Bob
        search_resp = self.client.get(reverse('accounts:friends'), {'q': 'bob'})
        self.assertContains(search_resp, 'bob')

        # Send request
        send_resp = self.client.post(reverse('accounts:send_friend_request', args=[self.bob.id]))
        self.assertEqual(send_resp.status_code, 302)
        fr = FriendRequest.objects.get(from_user=self.alice, to_user=self.bob, status=FriendRequest.Status.PENDING)

        # Bob accepts
        self.client.force_login(self.bob)
        acc_resp = self.client.post(reverse('accounts:respond_friend_request', args=[fr.id, 'accept']))
        self.assertEqual(acc_resp.status_code, 302)
        self.assertTrue(Friendship.are_friends(self.alice, self.bob))
        self.assertEqual(Friendship.objects.count(), 1)

        # Remove friendship
        rem_resp = self.client.post(reverse('accounts:remove_friend', args=[self.alice.id]))
        self.assertEqual(rem_resp.status_code, 302)
        self.assertFalse(Friendship.are_friends(self.alice, self.bob))

    def test_friend_request_reject(self):
        self.client.force_login(self.alice)
        self.client.post(reverse('accounts:send_friend_request', args=[self.bob.id]))
        fr = FriendRequest.objects.get(from_user=self.alice, to_user=self.bob)

        self.client.force_login(self.bob)
        self.client.post(reverse('accounts:respond_friend_request', args=[fr.id, 'reject']))
        fr.refresh_from_db()
        self.assertEqual(fr.status, FriendRequest.Status.REJECTED)
        self.assertFalse(Friendship.are_friends(self.alice, self.bob))
