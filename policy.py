import os
import re
from dataclasses import dataclass
from decimal import Decimal

from parser import NUMBER, PaymentIntent


@dataclass(frozen=True)
class Decision:
    status: str
    reason: str


@dataclass(frozen=True)
class Policy:
    per_tx: Decimal = Decimal('100')
    daily: Decimal = Decimal('250')
    threshold: Decimal = Decimal('20')
    recipients: frozenset[str] = frozenset()
    assets: frozenset[str] = frozenset({'XLM', 'USDC'})

    @classmethod
    def load(cls) -> 'Policy':
        def limit(name: str, default: str) -> Decimal:
            value = os.getenv(name, default)
            if not re.fullmatch(NUMBER, value):
                raise ValueError(f'Invalid policy setting: {name}')
            return Decimal(value)

        def items(name: str, default: str) -> frozenset[str]:
            raw = os.getenv(name, default).strip()
            values = frozenset(item.strip() for item in raw.split(',') if item.strip())
            if raw and not values:
                raise ValueError(f'Invalid policy setting: {name}')
            return values

        return cls(limit('PER_TX_LIMIT', '100'), limit('DAILY_LIMIT', '250'),
                   limit('APPROVAL_THRESHOLD', '20'), items('RECIPIENT_ALLOWLIST', ''),
                   items('ASSET_ALLOWLIST', 'XLM,USDC'))

    def check(self, intent: PaymentIntent, destination: str, spent: Decimal,
              approved: bool = False) -> Decision:
        amount = intent.amount
        if not amount.is_finite() or amount <= 0 or amount.as_tuple().exponent < -7:
            return Decision('rejected', 'Invalid amount.')
        if intent.asset not in self.assets or intent.asset not in {'XLM', 'USDC'}:
            return Decision('rejected', 'Asset not allowed.')
        if self.recipients and destination not in self.recipients:
            return Decision('rejected', 'Destination not on recipient allowlist.')
        if amount > self.per_tx:
            return Decision('rejected', f'Per-transaction limit: {self.per_tx}.')
        if spent + amount > self.daily:
            return Decision('rejected', f'Daily limit: {self.daily}; already reserved or spent: {spent}.')
        if amount > self.threshold and not approved:
            return Decision('approval', 'Above approval threshold. Confirm or run again with --yes.')
        return Decision('allowed', 'Policy checks passed.')
