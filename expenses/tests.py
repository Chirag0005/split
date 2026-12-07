from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import Friendship
from expenses.models import (
    Budget,
    Expense,
    ExpenseCategory,
    ExpenseParticipant,
    Group,
    GroupMembership,
    RecurringExpense,
    Settlement,
    SplitType,
)
from expenses.services.balances import (
    get_group_member_nets,
    get_group_simplified_transfers,
    get_user_dashboard_balances,
    simplify_debts,
)
from expenses.services.recurring import process_due_recurring_expenses
from expenses.services.splitting import SplitValidationError, calculate_splits

User = get_user_model()


class SplittingEngineTests(TestCase):
    def setUp(self):
        self.u1 = User.objects.create_user(username='rahul', password='Password@123')
        self.u2 = User.objects.create_user(username='aman', password='Password@123')
        self.u3 = User.objects.create_user(username='chirag', password='Password@123')

    def test_equal_split_exact_and_rounding(self):
        # 1200 / 3 = 400 each
        res = calculate_splits(Decimal('1200.00'), SplitType.EQUAL, [{'user': self.u1}, {'user': self.u2}, {'user': self.u3}])
        self.assertEqual([r['owed_amount'] for r in res], [Decimal('400.00'), Decimal('400.00'), Decimal('400.00')])

        # 100 / 3 = 33.34 + 33.33 + 33.33 = 100.00
        res_odd = calculate_splits(Decimal('100.00'), SplitType.EQUAL, [{'user': self.u1}, {'user': self.u2}, {'user': self.u3}])
        amounts = [r['owed_amount'] for r in res_odd]
        self.assertEqual(sum(amounts), Decimal('100.00'))
        self.assertEqual(amounts, [Decimal('33.34'), Decimal('33.33'), Decimal('33.33')])

    def test_exact_split_validation(self):
        res = calculate_splits(
            Decimal('500.00'),
            SplitType.EXACT,
            [
                {'user': self.u1, 'value': '200.00'},
                {'user': self.u2, 'value': '175.50'},
                {'user': self.u3, 'value': '124.50'},
            ],
        )
        self.assertEqual(sum(r['owed_amount'] for r in res), Decimal('500.00'))

        with self.assertRaises(SplitValidationError):
            calculate_splits(
                Decimal('500.00'),
                SplitType.EXACT,
                [{'user': self.u1, 'value': '200.00'}, {'user': self.u2, 'value': '200.00'}],
            )

    def test_percentage_split_with_rounding(self):
        res = calculate_splits(
            Decimal('100.01'),
            SplitType.PERCENTAGE,
            [
                {'user': self.u1, 'value': '33.33'},
                {'user': self.u2, 'value': '33.33'},
                {'user': self.u3, 'value': '33.34'},
            ],
        )
        self.assertEqual(sum(r['owed_amount'] for r in res), Decimal('100.01'))

        with self.assertRaises(SplitValidationError):
            calculate_splits(
                Decimal('100.00'),
                SplitType.PERCENTAGE,
                [{'user': self.u1, 'value': '50'}, {'user': self.u2, 'value': '40'}],
            )

    def test_shares_split_with_rounding(self):
        res = calculate_splits(
            Decimal('1000.00'),
            SplitType.SHARES,
            [
                {'user': self.u1, 'value': '2'},
                {'user': self.u2, 'value': '1'},
                {'user': self.u3, 'value': '1'},
            ],
        )
        self.assertEqual([r['owed_amount'] for r in res], [Decimal('500.00'), Decimal('250.00'), Decimal('250.00')])

        # Non-terminating share division 100 / 3 shares -> sums strictly to 100.00
        res2 = calculate_splits(
            Decimal('100.00'),
            SplitType.SHARES,
            [{'user': self.u1, 'value': '1'}, {'user': self.u2, 'value': '2'}],
        )
        self.assertEqual(sum(r['owed_amount'] for r in res2), Decimal('100.00'))


class BalanceSimplificationAndSettlementTests(TestCase):
    def setUp(self):
        self.rahul = User.objects.create_user(username='rahul', password='Password@123', first_name='Rahul')
        self.aman = User.objects.create_user(username='aman', password='Password@123', first_name='Aman')
        self.chirag = User.objects.create_user(username='chirag', password='Password@123', first_name='Chirag')
        self.outsider = User.objects.create_user(username='outsider', password='Password@123', first_name='Outsider')

        self.group = Group.objects.create(name='Goa Trip', created_by=self.chirag)
        GroupMembership.objects.create(group=self.group, user=self.chirag, role=GroupMembership.Role.ADMIN)
        GroupMembership.objects.create(group=self.group, user=self.rahul, role=GroupMembership.Role.MEMBER)
        GroupMembership.objects.create(group=self.group, user=self.aman, role=GroupMembership.Role.MEMBER)

    def test_dinner_scenario_and_settlement(self):
        # Chirag pays 1200 for dinner split equally among Rahul, Aman, Chirag
        self.client.force_login(self.chirag)
        resp = self.client.post(
            reverse('expenses:expense_create'),
            {
                'title': 'Dinner',
                'amount': '1200.00',
                'category': ExpenseCategory.FOOD_DRINKS,
                'date': timezone.localdate().isoformat(),
                'group': self.group.id,
                'paid_by': self.chirag.id,
                'split_type': SplitType.EQUAL,
                'participant_ids': [str(self.rahul.id), str(self.aman.id), str(self.chirag.id)],
            },
        )
        self.assertEqual(resp.status_code, 302)

        nets = get_group_member_nets(self.group)
        self.assertEqual(nets[self.chirag.id], Decimal('800.00'))
        self.assertEqual(nets[self.rahul.id], Decimal('-400.00'))
        self.assertEqual(nets[self.aman.id], Decimal('-400.00'))

        transfers = get_group_simplified_transfers(self.group)
        self.assertEqual(len(transfers), 2)
        self.assertEqual(sum(t['amount'] for t in transfers), Decimal('800.00'))

        # Rahul settles 400 with Chirag
        self.client.force_login(self.rahul)
        stl_resp = self.client.post(
            reverse('expenses:settlement_create'),
            {
                'payer': self.rahul.id,
                'receiver': self.chirag.id,
                'amount': '400.00',
                'group': self.group.id,
                'payment_method': Settlement.PaymentMethod.UPI,
                'payment_date': timezone.localdate().isoformat(),
            },
        )
        self.assertEqual(stl_resp.status_code, 302)

        nets_after = get_group_member_nets(self.group)
        self.assertEqual(nets_after[self.rahul.id], Decimal('0.00'))
        self.assertEqual(nets_after[self.chirag.id], Decimal('400.00'))
        self.assertEqual(nets_after[self.aman.id], Decimal('-400.00'))

        # Dashboard check for Chirag
        dash = get_user_dashboard_balances(self.chirag)
        self.assertEqual(dash['you_are_owed'], Decimal('400.00'))
        self.assertEqual(dash['you_owe'], Decimal('0.00'))
        self.assertEqual(dash['total_balance'], Decimal('400.00'))

    def test_debt_simplification_minimizes_transactions(self):
        # A owes B 100, B owes C 100 -> simplified: A pays C 100 (1 transaction instead of 2)
        nets = {
            1: Decimal('-100.00'),
            2: Decimal('0.00'),
            3: Decimal('100.00'),
        }
        transfers = simplify_debts(nets)
        self.assertEqual(len(transfers), 1)
        self.assertEqual(transfers[0], {'from_user_id': 1, 'to_user_id': 3, 'amount': Decimal('100.00')})

    def test_group_permissions_and_unauthorized_access(self):
        # Outsider cannot view group
        self.client.force_login(self.outsider)
        self.assertEqual(self.client.get(reverse('expenses:group_detail', args=[self.group.id])).status_code, 403)

        # Non-admin member Rahul cannot edit or delete group
        self.client.force_login(self.rahul)
        self.assertEqual(self.client.get(reverse('expenses:group_edit', args=[self.group.id])).status_code, 403)
        self.assertEqual(self.client.post(reverse('expenses:group_delete', args=[self.group.id])).status_code, 403)

        # Create expense by Chirag; outsider cannot view/edit/delete; Rahul (non-payer, non-creator, non-admin) cannot edit/delete
        exp = Expense.objects.create(
            title='Hotel',
            amount=Decimal('900.00'),
            category=ExpenseCategory.TRAVEL,
            paid_by=self.chirag,
            created_by=self.chirag,
            group=self.group,
            split_type=SplitType.EQUAL,
        )
        ExpenseParticipant.objects.create(expense=exp, user=self.chirag, owed_amount=Decimal('450.00'))
        ExpenseParticipant.objects.create(expense=exp, user=self.rahul, owed_amount=Decimal('450.00'))

        self.client.force_login(self.outsider)
        self.assertEqual(self.client.get(reverse('expenses:expense_detail', args=[exp.id])).status_code, 403)
        self.assertEqual(self.client.post(reverse('expenses:expense_delete', args=[exp.id])).status_code, 403)

        self.client.force_login(self.rahul)
        self.assertEqual(self.client.get(reverse('expenses:expense_detail', args=[exp.id])).status_code, 200)
        self.assertEqual(self.client.get(reverse('expenses:expense_edit', args=[exp.id])).status_code, 403)
        self.assertEqual(self.client.post(reverse('expenses:expense_delete', args=[exp.id])).status_code, 403)

    def test_expense_edit_and_delete_updates_balances(self):
        Friendship.add_friendship(self.chirag, self.rahul)
        self.client.force_login(self.chirag)
        self.client.post(
            reverse('expenses:expense_create'),
            {
                'title': 'Coffee',
                'amount': '200.00',
                'category': ExpenseCategory.FOOD_DRINKS,
                'date': timezone.localdate().isoformat(),
                'paid_by': self.chirag.id,
                'split_type': SplitType.EQUAL,
                'participant_ids': [str(self.chirag.id), str(self.rahul.id)],
            },
        )
        exp = Expense.objects.get(title='Coffee')
        self.assertEqual(get_user_dashboard_balances(self.chirag)['you_are_owed'], Decimal('100.00'))

        # Edit amount to 400.00
        self.client.post(
            reverse('expenses:expense_edit', args=[exp.id]),
            {
                'title': 'Coffee & Snacks',
                'amount': '400.00',
                'category': ExpenseCategory.FOOD_DRINKS,
                'date': timezone.localdate().isoformat(),
                'paid_by': self.chirag.id,
                'split_type': SplitType.EQUAL,
                'participant_ids': [str(self.chirag.id), str(self.rahul.id)],
            },
        )
        self.assertEqual(get_user_dashboard_balances(self.chirag)['you_are_owed'], Decimal('200.00'))

        # Delete expense
        self.client.post(reverse('expenses:expense_delete', args=[exp.id]))
        self.assertEqual(get_user_dashboard_balances(self.chirag)['you_are_owed'], Decimal('0.00'))

    def test_recurring_budget_and_csv_exports(self):
        today = timezone.localdate()
        RecurringExpense.objects.create(
            title='Wi-Fi Bill',
            amount=Decimal('900.00'),
            category=ExpenseCategory.UTILITIES,
            frequency=RecurringExpense.Frequency.MONTHLY,
            start_date=today,
            next_run_date=today,
            paid_by=self.chirag,
            created_by=self.chirag,
            group=self.group,
            split_type=SplitType.EQUAL,
            participants_config=[
                {'user_id': self.chirag.id, 'split_value': None},
                {'user_id': self.rahul.id, 'split_value': None},
                {'user_id': self.aman.id, 'split_value': None},
            ],
        )
        created = process_due_recurring_expenses(as_of_date=today, user=self.chirag)
        self.assertEqual(created, 1)
        self.assertTrue(Expense.objects.filter(title='Wi-Fi Bill').exists())

        self.client.force_login(self.chirag)
        Budget.objects.create(
            user=self.chirag,
            month=date(today.year, today.month, 1),
            category=Budget.CATEGORY_ALL,
            amount=Decimal('5000.00'),
        )
        budget_resp = self.client.get(reverse('expenses:budget_list'))
        self.assertEqual(budget_resp.status_code, 200)
        self.assertContains(budget_resp, '300.00')

        csv_resp = self.client.get(reverse('expenses:monthly_report_csv'))
        self.assertEqual(csv_resp.status_code, 200)
        self.assertIn('Wi-Fi Bill', csv_resp.content.decode())
