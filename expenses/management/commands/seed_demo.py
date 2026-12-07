from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from accounts.models import FriendRequest, Friendship, Profile
from expenses.models import (
    ActivityLog,
    Budget,
    Comment,
    Expense,
    ExpenseCategory,
    ExpenseParticipant,
    Group,
    GroupMembership,
    Notification,
    RecurringExpense,
    Settlement,
    SplitType,
)
from expenses.services.activity import log_activity, notify_user
from expenses.services.splitting import calculate_splits

User = get_user_model()


class Command(BaseCommand):
    help = 'Seed realistic demo users, friends, groups, expenses, settlements, and budgets for SplitMate.'

    def handle(self, *args, **options):
        with transaction.atomic():
            if User.objects.filter(username='chirag').exists() and Group.objects.filter(name='Goa Trip').exists():
                self.stdout.write(self.style.WARNING('Demo data already exists. Skipping duplicate seed.'))
                return

            demo_specs = [
                ('chirag', 'Chirag', 'Verma', 'chirag@splitmate.demo', 'chirag@upi'),
                ('rahul', 'Rahul', 'Sharma', 'rahul@splitmate.demo', 'rahul@upi'),
                ('aman', 'Aman', 'Patel', 'aman@splitmate.demo', 'aman@upi'),
                ('priya', 'Priya', 'Nair', 'priya@splitmate.demo', 'priya@upi'),
            ]

            users = {}
            for uname, first, last, email, bio in demo_specs:
                user, created = User.objects.get_or_create(
                    username=uname,
                    defaults={'first_name': first, 'last_name': last, 'email': email},
                )
                if created:
                    user.set_password('DemoUser@123')
                    user.save()
                profile, _ = Profile.objects.get_or_create(user=user)
                profile.bio = bio
                profile.currency_symbol = '₹'
                profile.save()
                users[uname] = user

            chirag = users['chirag']
            rahul = users['rahul']
            aman = users['aman']
            priya = users['priya']

            # Friendships
            for u1, u2 in [(chirag, rahul), (chirag, aman), (chirag, priya), (rahul, aman), (rahul, priya)]:
                Friendship.add_friendship(u1, u2)

            # Pending request for Chirag? Let's make Aman & Priya pending so notifications/requests are visible
            FriendRequest.objects.get_or_create(
                from_user=priya,
                to_user=aman,
                status=FriendRequest.Status.PENDING,
            )

            # Groups
            goa = Group.objects.create(
                name='Goa Trip',
                description='Beach villa, scooters, dinners, and flights for our weekend getaway.',
                group_type=Group.GroupType.TRIP,
                created_by=chirag,
            )
            GroupMembership.objects.create(group=goa, user=chirag, role=GroupMembership.Role.ADMIN)
            GroupMembership.objects.create(group=goa, user=rahul, role=GroupMembership.Role.MEMBER)
            GroupMembership.objects.create(group=goa, user=aman, role=GroupMembership.Role.MEMBER)

            flat = Group.objects.create(
                name='Flatmates',
                description='Monthly apartment rent, utilities, and groceries.',
                group_type=Group.GroupType.HOME,
                created_by=rahul,
            )
            GroupMembership.objects.create(group=flat, user=rahul, role=GroupMembership.Role.ADMIN)
            GroupMembership.objects.create(group=flat, user=chirag, role=GroupMembership.Role.MEMBER)
            GroupMembership.objects.create(group=flat, user=priya, role=GroupMembership.Role.MEMBER)

            today = timezone.localdate()

            def create_expense(title, amount, category, dt, paid_by, group, split_type, p_data, desc=''):
                splits = calculate_splits(Decimal(amount), split_type, p_data)
                exp = Expense.objects.create(
                    title=title,
                    amount=Decimal(amount),
                    category=category,
                    date=dt,
                    paid_by=paid_by,
                    created_by=paid_by,
                    group=group,
                    split_type=split_type,
                    description=desc,
                )
                ExpenseParticipant.objects.bulk_create([
                    ExpenseParticipant(
                        expense=exp,
                        user=s['user'],
                        owed_amount=s['owed_amount'],
                        split_value=s['split_value'],
                    )
                    for s in splits
                ])
                log_activity(
                    actor=paid_by,
                    group=group,
                    expense=exp,
                    action_type=ActivityLog.ActionType.EXPENSE_ADDED,
                    description=f'{paid_by.profile.display_name} added "{title}" ({Decimal(amount):.2f})',
                    link=f'/expenses/{exp.pk}/',
                )
                return exp

            # 1. Equal split example matching spec
            exp1 = create_expense(
                title='Seafood Dinner at Thalassa',
                amount='1200.00',
                category=ExpenseCategory.FOOD_DRINKS,
                dt=today - timedelta(days=5),
                paid_by=chirag,
                group=goa,
                split_type=SplitType.EQUAL,
                p_data=[{'user': rahul}, {'user': aman}, {'user': chirag}],
                desc='Group dinner by the beach',
            )
            Comment.objects.create(expense=exp1, author=rahul, body='Best seafood platter of the trip!')

            # 2. Shares split in Goa Trip
            create_expense(
                title='Scooter Rentals & Fuel',
                amount='1800.00',
                category=ExpenseCategory.TRANSPORTATION,
                dt=today - timedelta(days=4),
                paid_by=aman,
                group=goa,
                split_type=SplitType.SHARES,
                p_data=[
                    {'user': chirag, 'value': '1'},
                    {'user': rahul, 'value': '2'},
                    {'user': aman, 'value': '1'},
                ],
                desc='Rahul took 2 bikes for friends',
            )

            # 3. Percentage split in Flatmates
            create_expense(
                title='Apartment Rent',
                amount='24000.00',
                category=ExpenseCategory.RENT,
                dt=today - timedelta(days=10),
                paid_by=rahul,
                group=flat,
                split_type=SplitType.PERCENTAGE,
                p_data=[
                    {'user': rahul, 'value': '40'},
                    {'user': chirag, 'value': '35'},
                    {'user': priya, 'value': '25'},
                ],
                desc='Master bedroom 40%, balcony room 35%, studio 25%',
            )

            # 4. Exact split in Flatmates
            create_expense(
                title='Weekly Groceries & Supplies',
                amount='1450.00',
                category=ExpenseCategory.GROCERIES,
                dt=today - timedelta(days=2),
                paid_by=priya,
                group=flat,
                split_type=SplitType.EXACT,
                p_data=[
                    {'user': priya, 'value': '550.00'},
                    {'user': chirag, 'value': '450.00'},
                    {'user': rahul, 'value': '450.00'},
                ],
            )

            # 5. Direct (non-group) expense between Chirag and Priya
            create_expense(
                title='IMAX Movie Tickets',
                amount='900.00',
                category=ExpenseCategory.ENTERTAINMENT,
                dt=today - timedelta(days=35),
                paid_by=chirag,
                group=None,
                split_type=SplitType.EQUAL,
                p_data=[{'user': chirag}, {'user': priya}],
            )

            # Settlement in Flatmates
            stl = Settlement.objects.create(
                payer=chirag,
                receiver=rahul,
                amount=Decimal('5000.00'),
                group=flat,
                payment_method=Settlement.PaymentMethod.UPI,
                notes='Partial rent transfer via UPI',
                payment_date=today - timedelta(days=3),
                created_by=chirag,
            )
            log_activity(
                actor=chirag,
                target_user=rahul,
                group=flat,
                settlement=stl,
                action_type=ActivityLog.ActionType.SETTLEMENT_ADDED,
                description='Chirag Verma settled 5000.00 with Rahul Sharma',
                link=f'/groups/{flat.pk}/',
            )

            # Budgets for Chirag
            month_start = date(today.year, today.month, 1)
            Budget.objects.create(user=chirag, month=month_start, category=Budget.CATEGORY_ALL, amount=Decimal('18000.00'))
            Budget.objects.create(user=chirag, month=month_start, category=ExpenseCategory.FOOD_DRINKS, amount=Decimal('4000.00'))

            # Recurring Expense
            RecurringExpense.objects.create(
                title='Fiber Internet Bill',
                amount=Decimal('1200.00'),
                description='High-speed Wi-Fi split equally among flatmates',
                category=ExpenseCategory.UTILITIES,
                frequency=RecurringExpense.Frequency.MONTHLY,
                start_date=month_start,
                next_run_date=today + timedelta(days=20),
                paid_by=chirag,
                created_by=chirag,
                group=flat,
                split_type=SplitType.EQUAL,
                participants_config=[
                    {'user_id': rahul.id, 'split_value': None},
                    {'user_id': chirag.id, 'split_value': None},
                    {'user_id': priya.id, 'split_value': None},
                ],
            )

            notify_user(
                recipient=chirag,
                actor=rahul,
                notification_type=Notification.Type.EXPENSE_ADDED,
                title='Welcome to SplitMate Demo',
                message='Sample groups, split expenses, budgets, and settlements are ready to explore.',
                link='/',
            )

        self.stdout.write(self.style.SUCCESS('Demo dataset seeded! Login with chirag / DemoUser@123 (or rahul, aman, priya).'))
