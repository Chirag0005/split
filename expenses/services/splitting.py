from decimal import Decimal, ROUND_HALF_UP


class SplitValidationError(ValueError):
    """Raised when expense split inputs fail backend validation."""


CENT = Decimal('0.01')


def quantize_money(value) -> Decimal:
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def _distribute_by_weights(total_cents: int, weights: list[Decimal]) -> list[int]:
    """
    Distribute integer cents proportionally to positive Decimal weights using
    Hamilton's largest-remainder method so the sum always equals total_cents.
    """
    total_weight = sum(weights)
    if total_weight <= Decimal('0'):
        raise SplitValidationError('Total weights must be greater than zero.')

    exact_shares = [(Decimal(total_cents) * w) / total_weight for w in weights]
    floors = [int(share // 1) for share in exact_shares]
    remainders = [(share - Decimal(floor), idx) for idx, (share, floor) in enumerate(zip(exact_shares, floors))]

    remaining_cents = total_cents - sum(floors)
    # Sort descending by remainder, tie-break deterministically by index
    remainders.sort(key=lambda item: (-item[0], item[1]))
    for i in range(remaining_cents):
        _, target_idx = remainders[i]
        floors[target_idx] += 1

    return floors


def calculate_splits(total_amount: Decimal, split_type: str, participants_data: list[dict]) -> list[dict]:
    """
    Validate and compute exact Decimal(0.01) owed_amount for each participant.

    participants_data: list of {'user': User, 'value': Optional[Decimal]}
    Returns list of {'user': User, 'owed_amount': Decimal, 'split_value': Optional[Decimal]}.
    """
    if not participants_data:
        raise SplitValidationError('Select at least one participant for the expense.')

    seen_ids = set()
    for item in participants_data:
        uid = item['user'].id
        if uid in seen_ids:
            raise SplitValidationError('Duplicate participants are not allowed.')
        seen_ids.add(uid)

    try:
        total = quantize_money(total_amount)
    except Exception as exc:
        raise SplitValidationError('Invalid total amount.') from exc

    if total <= Decimal('0.00'):
        raise SplitValidationError('Expense amount must be greater than zero.')

    total_cents = int((total * 100).to_integral_value(rounding=ROUND_HALF_UP))
    count = len(participants_data)

    if split_type == 'equal':
        base_cents, remainder = divmod(total_cents, count)
        results = []
        for idx, item in enumerate(participants_data):
            cents = base_cents + (1 if idx < remainder else 0)
            results.append({
                'user': item['user'],
                'owed_amount': (Decimal(cents) / Decimal(100)).quantize(CENT),
                'split_value': None,
            })
        return results

    if split_type == 'exact':
        parsed_values = []
        for item in participants_data:
            raw = item.get('value')
            if raw is None or raw == '':
                raise SplitValidationError(f"Enter an exact amount for {item['user'].username}.")
            try:
                val = quantize_money(raw)
            except Exception as exc:
                raise SplitValidationError(f"Invalid exact amount for {item['user'].username}.") from exc
            if val < Decimal('0.00'):
                raise SplitValidationError('Exact amounts cannot be negative.')
            parsed_values.append(val)

        total_entered = sum(parsed_values)
        if total_entered != total:
            diff = total - total_entered
            raise SplitValidationError(
                f'Exact split amounts total {total_entered:.2f}, which must equal {total:.2f} (difference: {diff:+.2f}).'
            )

        return [
            {
                'user': item['user'],
                'owed_amount': val,
                'split_value': val,
            }
            for item, val in zip(participants_data, parsed_values)
        ]

    if split_type == 'percentage':
        percentages = []
        for item in participants_data:
            raw = item.get('value')
            if raw is None or raw == '':
                raise SplitValidationError(f"Enter a percentage for {item['user'].username}.")
            try:
                pct = Decimal(str(raw)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
            except Exception as exc:
                raise SplitValidationError(f"Invalid percentage for {item['user'].username}.") from exc
            if pct < Decimal('0.00') or pct > Decimal('100.00'):
                raise SplitValidationError('Percentages must be between 0 and 100.')
            percentages.append(pct)

        pct_sum = sum(percentages)
        if pct_sum != Decimal('100.00'):
            raise SplitValidationError(
                f'Percentages must add up to 100.00% (currently {pct_sum:.2f}%).'
            )

        cents_list = _distribute_by_weights(total_cents, percentages)
        return [
            {
                'user': item['user'],
                'owed_amount': (Decimal(cents) / Decimal(100)).quantize(CENT),
                'split_value': pct,
            }
            for item, pct, cents in zip(participants_data, percentages, cents_list)
        ]

    if split_type == 'shares':
        shares = []
        for item in participants_data:
            raw = item.get('value')
            if raw is None or raw == '':
                raise SplitValidationError(f"Enter shares for {item['user'].username}.")
            try:
                sh = Decimal(str(raw))
            except Exception as exc:
                raise SplitValidationError(f"Invalid share value for {item['user'].username}.") from exc
            if sh < Decimal('0'):
                raise SplitValidationError('Shares cannot be negative.')
            shares.append(sh)

        if sum(shares) <= Decimal('0'):
            raise SplitValidationError('Total shares must be greater than zero.')

        cents_list = _distribute_by_weights(total_cents, shares)
        return [
            {
                'user': item['user'],
                'owed_amount': (Decimal(cents) / Decimal(100)).quantize(CENT),
                'split_value': sh.quantize(Decimal('0.0001'), rounding=ROUND_HALF_UP),
            }
            for item, sh, cents in zip(participants_data, shares, cents_list)
        ]

    raise SplitValidationError(f'Unsupported split type: {split_type}')
