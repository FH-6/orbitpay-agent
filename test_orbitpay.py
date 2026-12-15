import json
import os
import re
import tempfile
import unittest
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock, patch

import audit
import stellar_client as stellar
import web
from parser import PaymentIntent, parse
from payments import process
from policy import Policy

ADDRESS = 'G' + 'A' * 52 + 'WHF'


class OfflineTest(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(patch.dict(os.environ, {}, clear=True))


class ParserTests(OfflineTest):
    def test_pay(self) -> None:
        self.assertEqual(parse('Pay Alice 25 XLM for design work'),
                         PaymentIntent('Alice', Decimal('25'), 'XLM', 'design work'))

    def test_send(self) -> None:
        self.assertEqual(parse(f'send 10 USDC to {ADDRESS} memo invoice-42'),
                         PaymentIntent(ADDRESS, Decimal('10'), 'USDC', 'invoice-42'))

    def test_precision(self) -> None:
        self.assertEqual(parse('pay bob 0.0000001 xlm').amount, Decimal('0.0000001'))

    def test_invalid_amounts(self) -> None:
        for value in ('0', '-1', '1.00000001', 'NaN', '1e2', 'Infinity'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse(f'Pay Alice {value} XLM')

    def test_memo_bytes(self) -> None:
        with self.assertRaises(ValueError):
            parse('pay alice 3 XLM for ' + 'é' * 15)

    def test_incomplete(self) -> None:
        with self.assertRaises(ValueError):
            parse('pay 25 XLM')

    def test_model(self) -> None:
        os.environ['LLM_API_KEY'] = 'test-only'
        with patch('parser.urlopen') as request:
            response = request.return_value.__enter__.return_value
            content = json.dumps(dict(amount='2.1', recipient='Alice', asset='xlm', memo=''))
            response.read.return_value = json.dumps({'choices': [{'message': {'content': content}}]})
            self.assertEqual(parse('two point one lumens to Alice').amount, Decimal('2.1'))
            response.read.return_value = '{}'
            with self.assertRaises(ValueError):
                parse('bad result')


class PolicyTests(OfflineTest):
    def test_threshold(self) -> None:
        for amount, approved, expected in [('20', False, 'allowed'), ('20.1', False, 'approval'),
                                           ('100', True, 'allowed'), ('101', True, 'rejected')]:
            with self.subTest(amount=amount):
                intent = parse(f'pay alice {amount} XLM')
                self.assertEqual(Policy().check(intent, ADDRESS, Decimal(0), approved).status, expected)

    def test_daily(self) -> None:
        intent = parse('pay alice 10 XLM')
        self.assertEqual(Policy().check(intent, ADDRESS, Decimal('240')).status, 'allowed')
        self.assertEqual(Policy().check(intent, ADDRESS, Decimal('240.1'), True).status, 'rejected')

    def test_assets(self) -> None:
        for asset, expected in [('USDC', 'allowed'), ('BTC', 'rejected')]:
            self.assertEqual(Policy().check(parse(f'pay alice 1 {asset}'), ADDRESS, Decimal(0)).status, expected)

    def test_recipient(self) -> None:
        os.environ['RECIPIENT_ALLOWLIST'] = ADDRESS
        intent = parse('pay alice 5 XLM')
        self.assertEqual(Policy.load().check(intent, ADDRESS, Decimal(0)).status, 'allowed')
        self.assertEqual(Policy.load().check(intent, 'other', Decimal(0), True).status, 'rejected')

    def test_bad_configuration(self) -> None:
        os.environ['DAILY_LIMIT'] = 'NaN'
        with self.assertRaises(ValueError):
            Policy.load()


class FlowTests(OfflineTest):
    def setUp(self) -> None:
        super().setUp()
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(audit, 'LOG', directory / 'audit.jsonl'))
        self.enterContext(patch.object(stellar, 'CONTACTS', directory / 'contacts.json'))
        stellar.CONTACTS.write_text(json.dumps({'alice': ADDRESS}))
        self.prepare = self.enterContext(patch.object(stellar, 'prepare'))
        self.submit = Mock(return_value={'hash': 'abc', 'successful': True})
        self.prepare.return_value = ('abc', self.submit)

    def test_no_signing(self) -> None:
        for text, status in [('pay Alice 25 XLM', 'approval'), ('pay Alice 101 XLM', 'rejected'),
                             ('pay Alice 5 USDC', 'rejected'), ('pay Bob 2 XLM', 'rejected')]:
            self.assertEqual(process(text)[0]['status'], status)
        self.prepare.assert_not_called()
        self.assertEqual(len(audit.history()), 4)

    def test_confirm_exact_review(self) -> None:
        entry, review = process('pay Alice 25 XLM', preview=True)
        self.assertEqual(entry['policy'], 'approval')
        self.prepare.assert_not_called()
        with patch('payments.parse', side_effect=AssertionError):
            confirmed, _ = process('', review=review, approved=True)
        self.assertEqual(confirmed['status'], 'submitted')
        self.assertIn('stellar.expert/explorer/testnet/tx/abc', web.render().decode())
        with audit.locked() as stream:
            self.assertEqual(audit.spent_today(stream), Decimal('25'))

    def test_budget_rechecked(self) -> None:
        os.environ['DAILY_LIMIT'] = '10'
        _, review = process('pay Alice 8 XLM', preview=True)
        process('pay Alice 5 XLM')
        self.assertEqual(process('', review=review, approved=True)[0]['status'], 'rejected')
        self.prepare.assert_called_once()

    def test_unconfirmed_reserved(self) -> None:
        self.submit.side_effect = TimeoutError
        self.assertEqual(process('pay Alice 5 XLM')[0]['status'], 'unknown')
        with audit.locked() as stream:
            self.assertEqual(audit.spent_today(stream), Decimal('5'))

    def test_previous_day(self) -> None:
        with patch('audit.now', return_value='2000-01-01T00:00:00+00:00'):
            process('pay Alice 5 XLM')
        with audit.locked() as stream:
            self.assertEqual(audit.spent_today(stream), Decimal(0))

    def test_redaction(self) -> None:
        seed_like = 'S' + 'A' * 55
        process('pay ' + seed_like + ' 5 XLM')
        self.assertEqual(audit.history()[0]['instruction'], '[redacted]')

    def test_escape(self) -> None:
        process('pay Alice 5 XLM for <test>', preview=True)
        self.assertIn('&lt;test&gt;', web.render().decode())

    def test_browser_confirmation(self) -> None:
        def post(path: str, body: bytes) -> bytes:
            request = Mock()
            headers = (f'POST /{path} HTTP/1.1\r\nHost: localhost:8000\r\n'
                       f'Origin: http://localhost:8000\r\nContent-Length: {len(body)}\r\n\r\n')
            request.makefile.return_value = BytesIO(headers.encode() + body)
            web.Handler(request, ('localhost', 1234), Mock())
            return b''.join(call.args[0] for call in request.sendall.call_args_list)

        page = post('preview', b'instruction=Pay+Alice+25+XLM')
        self.assertIn(b'Policy: approval', page)
        token = b'token=' + re.search(b'name="token" value="([^"]+)"', page)[1]
        self.assertIn(b'Submitted', post('confirm', token))
        self.assertIn(b'expired', post('confirm', token))
        self.submit.assert_called_once()
