import json
import os
import re
from dataclasses import dataclass
from decimal import Decimal
from urllib.request import Request, urlopen

SEED = re.compile(r'S[A-Z2-7]{55}', re.I)
NAME = r'[a-zA-Z0-9_.-]{1,64}'
NUMBER = r'[0-9]{1,12}(?:\.[0-9]{1,7})?'
TOKEN = r'[a-zA-Z0-9]{1,12}'
TAIL = r'(?:\s+(?:for|memo)\s+(.+))?'


@dataclass(frozen=True)
class PaymentIntent:
    recipient: str
    amount: Decimal
    asset: str
    memo: str = ''


def sensitive(text: str) -> bool:
    key = os.getenv('LLM_API_KEY')
    return bool(SEED.search(text) or (key and key in text))


def _model(text: str, key: str) -> dict:
    base = os.getenv('LLM_BASE_URL', 'https://api.openai.com/v1').rstrip('/')
    prompt = ('Extract exactly one payment as JSON with string fields recipient, amount, '
              'asset, memo. Copy names or addresses literally, use decimal notation, '
              'use empty string for missing memo. Return {} if ambiguous or incomplete.')
    payload = {'model': os.getenv('LLM_MODEL', 'gpt-4o-mini'), 'temperature': 0,
               'messages': [{'role': 'system', 'content': prompt},
                            {'role': 'user', 'content': text}]}
    try:
        request = Request(base + '/chat/completions', json.dumps(payload).encode(),
                          {'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json'})
        with urlopen(request, timeout=15) as response:
            content = json.loads(response.read(65536))['choices'][0]['message']['content']
        return json.loads(content, parse_float=str, parse_int=str)
    except Exception:
        raise ValueError('LLM request failed or returned invalid JSON.') from None


def parse(text: str) -> PaymentIntent:
    text = text.strip()
    if sensitive(text) or not text.isprintable() or len(text) > 512:
        raise ValueError('Use a short, single-line instruction without secrets.')
    key = os.getenv('LLM_API_KEY')
    if key:
        data = _model(text, key)
        if not isinstance(data, dict) or set(data) != {'recipient', 'amount', 'asset', 'memo'}:
            raise ValueError('Expected one complete payment.')
        name, amount, asset, memo = (data[field] for field in ('recipient','amount','asset','memo'))
    else:
        first = re.fullmatch(fr'(?:pay|send)\s+({NAME})\s+({NUMBER})\s+({TOKEN})'+TAIL, text, re.I)
        second = re.fullmatch(fr'(?:pay|send)\s+({NUMBER})\s+({TOKEN})\s+to\s+({NAME})'+TAIL, text, re.I)
        if first:
            name, amount, asset, memo = first.groups()
        elif second:
            amount, asset, name, memo = second.groups()
        else:
            raise ValueError('Try “Pay Alice 25 XLM for design work” or “send 10 USDC to Bob memo invoice-42”.')
        memo = memo or ''
    if not all(isinstance(value, str) and not sensitive(value) and value.isprintable()
               for value in (name, amount, asset, memo)):
        raise ValueError('Invalid payment fields.')
    if not re.fullmatch(NAME, name) or not re.fullmatch(TOKEN, asset):
        raise ValueError('Invalid recipient or asset.')
    if not re.fullmatch(NUMBER, amount) or Decimal(amount) <= 0:
        raise ValueError('Use a positive amount with at most seven decimal places.')
    if len(memo.encode()) > 28:
        raise ValueError('Memo exceeds 28 UTF-8 bytes.')
    return PaymentIntent(name, Decimal(amount), asset.upper(), memo)
