from dataclasses import asdict, dataclass

import audit
import stellar_client as stellar
from parser import PaymentIntent, parse, sensitive
from policy import Policy


@dataclass(frozen=True)
class Review:
    instruction: str
    intent: PaymentIntent
    destination: str


def process(text: str, *, preview: bool = False, approved: bool = False,
            review: Review | None = None) -> tuple[dict, Review | None]:
    if review:
        text = review.instruction
    entry = {'instruction': '[redacted]' if sensitive(text) else text[:512],
             'intent': None, 'policy': 'not evaluated', 'tx_hash': None}
    try:
        intent = review.intent if review else parse(text)
        entry['intent'] = dict(asdict(intent), amount=format(intent.amount, 'f'))
        destination = stellar.resolve(intent.recipient)
        entry['destination'] = destination
        if review and destination != review.destination:
            raise ValueError('Contact changed. Preview again.')
        policy = Policy.load()
    except (ValueError, OSError, AttributeError) as error:
        reason = str(error) if type(error) is ValueError else 'Check contacts.json and payment settings.'
        with audit.locked() as stream:
            return audit.append(stream, dict(entry, status='rejected', reason=reason)), None

    with audit.locked() as stream:
        def record(status: str, reason: str) -> dict:
            return audit.append(stream, dict(entry, status=status, reason=reason))

        decision = policy.check(intent, destination, audit.spent_today(stream), approved)
        entry['policy'] = decision.status
        if decision.status == 'rejected':
            return record('rejected', decision.reason), None
        if intent.asset != 'XLM':
            return record('rejected', 'USDC parsing only. Execution supports XLM.'), None
        if preview:
            return record('preview', decision.reason), Review(text, intent, destination)
        if decision.status != 'allowed':
            return record('approval', decision.reason), None
        try:
            entry['tx_hash'], submit = stellar.prepare(intent, destination)
        except Exception:
            return record('failed', 'Not submitted. Check SDK, init, wallet and Horizon connectivity.'), None
        record('pending', 'Signed; reserving daily budget before submission.')
        try:
            result = submit()
            if result.get('hash') != entry['tx_hash'] or not result.get('successful'):
                raise ValueError('Unconfirmed')
        except Exception:
            return record('unknown', 'Submission unconfirmed. Check hash before retrying.'), None
        return record('submitted', 'Confirmed on Stellar testnet.'), None
