from collections import defaultdict
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db.models import Q

from expenses.models import Expense, Group, Settlement

User = get_user_model()
ZERO = Decimal('0.00')


def get_group_member_nets(group: Group) -> dict[int, Decimal]:
    """
    Compute each member's net balance inside a group.
    Positive => user is owed money by the group.
    Negative => user owes money to the group.
    """
    nets: dict[int, Decimal] = defaultdict(lambda: ZERO)
    for member_id in group.memberships.values_list('user_id', flat=True):
        nets[member_id] = ZERO

    expenses = group.expenses.select_related('paid_by').prefetch_related('participants')
    for expense in expenses:
        nets[expense.paid_by_id] += expense.amount
        for participant in expense.participants.all():
            nets[participant.user_id] -= participant.owed_amount

    for settlement in group.settlements.all():
        nets[settlement.payer_id] += settlement.amount
        nets[settlement.receiver_id] -= settlement.amount

    return dict(nets)


def simplify_debts(nets: dict[int, Decimal]) -> list[dict]:
    """
    Greedy min-cash-flow debt simplification algorithm.
    Takes {user_id: net_balance} and returns minimal transfers:
    [{'from_user_id': int, 'to_user_id': int, 'amount': Decimal}, ...]
    """
    creditors = sorted(
        [(uid, amt) for uid, amt in nets.items() if amt > ZERO],
        key=lambda x: (-x[1], x[0]),
    )
    debtors = sorted(
        [(uid, -amt) for uid, amt in nets.items() if amt < ZERO],
        key=lambda x: (-x[1], x[0]),
    )

    transfers = []
    c_idx = 0
    d_idx = 0

    while d_idx < len(debtors) and c_idx < len(creditors):
        debtor_id, debt_amt = debtors[d_idx]
        creditor_id, credit_amt = creditors[c_idx]

        transfer_amt = min(debt_amt, credit_amt)
        if transfer_amt > ZERO:
            transfers.append({
                'from_user_id': debtor_id,
                'to_user_id': creditor_id,
                'amount': transfer_amt,
            })

        debt_left = debt_amt - transfer_amt
        credit_left = credit_amt - transfer_amt

        if debt_left == ZERO:
            d_idx += 1
        else:
            debtors[d_idx] = (debtor_id, debt_left)

        if credit_left == ZERO:
            c_idx += 1
        else:
            creditors[c_idx] = (creditor_id, credit_left)

    return transfers


def get_group_simplified_transfers(group: Group) -> list[dict]:
    """Return simplified transfers enriched with User objects."""
    nets = get_group_member_nets(group)
    raw_transfers = simplify_debts(nets)
    if not raw_transfers:
        return []

    user_ids = {t['from_user_id'] for t in raw_transfers} | {t['to_user_id'] for t in raw_transfers}
    users_map = {u.id: u for u in User.objects.filter(id__in=user_ids).select_related('profile')}

    return [
        {
            'from_user': users_map[t['from_user_id']],
            'to_user': users_map[t['to_user_id']],
            'amount': t['amount'],
        }
        for t in raw_transfers
        if t['from_user_id'] in users_map and t['to_user_id'] in users_map
    ]


def get_direct_pairwise_balances(user) -> dict[int, Decimal]:
    """
    Compute pairwise balances from non-group (direct) expenses & settlements.
    Positive => other_user owes `user`.
    Negative => `user` owes other_user.
    """
    balances: dict[int, Decimal] = defaultdict(lambda: ZERO)

    direct_expenses = (
        Expense.objects.filter(group__isnull=True)
        .filter(Q(paid_by=user) | Q(participants__user=user))
        .distinct()
        .prefetch_related('participants')
    )
    for expense in direct_expenses:
        if expense.paid_by_id == user.id:
            for p in expense.participants.all():
                if p.user_id != user.id:
                    balances[p.user_id] += p.owed_amount
        else:
            for p in expense.participants.all():
                if p.user_id == user.id:
                    balances[expense.paid_by_id] -= p.owed_amount

    direct_settlements = Settlement.objects.filter(group__isnull=True).filter(
        Q(payer=user) | Q(receiver=user)
    )
    for settlement in direct_settlements:
        if settlement.payer_id == user.id:
            balances[settlement.receiver_id] += settlement.amount
        else:
            balances[settlement.payer_id] -= settlement.amount

    return {uid: amt for uid, amt in balances.items() if amt != ZERO}


def get_overall_pairwise_balances(user) -> dict[int, Decimal]:
    """
    Compute pairwise balances between `user` and all other users across ALL
    expenses (direct + group) and ALL settlements (direct + group).
    Useful for displaying individual friend balances.
    """
    balances: dict[int, Decimal] = defaultdict(lambda: ZERO)

    expenses = (
        Expense.objects.filter(Q(paid_by=user) | Q(participants__user=user))
        .distinct()
        .prefetch_related('participants')
    )
    for expense in expenses:
        if expense.paid_by_id == user.id:
            for p in expense.participants.all():
                if p.user_id != user.id:
                    balances[p.user_id] += p.owed_amount
        else:
            for p in expense.participants.all():
                if p.user_id == user.id:
                    balances[expense.paid_by_id] -= p.owed_amount

    settlements = Settlement.objects.filter(Q(payer=user) | Q(receiver=user))
    for settlement in settlements:
        if settlement.payer_id == user.id:
            balances[settlement.receiver_id] += settlement.amount
        else:
            balances[settlement.payer_id] -= settlement.amount

    return {uid: amt for uid, amt in balances.items() if amt != ZERO}


def get_pair_balance_breakdown(user, other_user) -> dict:
    """Detailed balance breakdown between `user` and `other_user` (direct + per shared group)."""
    direct_balance = get_direct_pairwise_balances(user).get(other_user.id, ZERO)

    shared_groups = Group.objects.filter(members=user).filter(members=other_user).distinct()
    group_items = []
    group_pairwise_sum = ZERO

    for grp in shared_groups:
        grp_pair = ZERO
        for exp in grp.expenses.filter(
            Q(paid_by=user, participants__user=other_user) | Q(paid_by=other_user, participants__user=user)
        ).distinct().prefetch_related('participants'):
            if exp.paid_by_id == user.id:
                for p in exp.participants.all():
                    if p.user_id == other_user.id:
                        grp_pair += p.owed_amount
            else:
                for p in exp.participants.all():
                    if p.user_id == user.id:
                        grp_pair -= p.owed_amount

        for stl in grp.settlements.filter(
            Q(payer=user, receiver=other_user) | Q(payer=other_user, receiver=user)
        ):
            if stl.payer_id == user.id:
                grp_pair += stl.amount
            else:
                grp_pair -= stl.amount

        if grp_pair != ZERO:
            group_items.append({'group': grp, 'balance': grp_pair})
            group_pairwise_sum += grp_pair

    return {
        'direct_balance': direct_balance,
        'group_items': group_items,
        'total_balance': direct_balance + group_pairwise_sum,
    }


def get_user_dashboard_balances(user) -> dict:
    """
    Compute consistent dashboard totals:
    - you_are_owed: total positive direct balances + total positive group net balances
    - you_owe: total negative direct balances + total negative group net balances
    - total_balance: you_are_owed - you_owe
    - group_summaries: list of {'group': Group, 'net_balance': Decimal}
    - direct_balances: dict[int, Decimal]
    """
    direct_balances = get_direct_pairwise_balances(user)
    you_are_owed = sum((amt for amt in direct_balances.values() if amt > ZERO), ZERO)
    you_owe = sum((-amt for amt in direct_balances.values() if amt < ZERO), ZERO)

    user_groups = Group.objects.filter(members=user).prefetch_related('memberships').distinct()
    group_summaries = []
    for grp in user_groups:
        nets = get_group_member_nets(grp)
        user_net = nets.get(user.id, ZERO)
        if user_net > ZERO:
            you_are_owed += user_net
        elif user_net < ZERO:
            you_owe += -user_net
        group_summaries.append({
            'group': grp,
            'net_balance': user_net,
            'member_count': grp.memberships.count(),
        })

    return {
        'you_are_owed': you_are_owed,
        'you_owe': you_owe,
        'total_balance': you_are_owed - you_owe,
        'group_summaries': group_summaries,
        'direct_balances': direct_balances,
    }
