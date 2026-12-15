import os
import secrets
import time
from html import escape
from http.server import BaseHTTPRequestHandler, HTTPServer
from string import Template
from urllib.parse import parse_qs

import audit
from payments import Review, process
from policy import Policy
from stellar_client import EXPLORER, ROOT, WALLET

PAGE = Template((ROOT / 'index.html').read_text())
REVIEWS: dict[str, tuple[float, Review]] = {}


def transaction(entry: dict) -> str:
    if not entry['tx_hash']:
        return ''
    return f'<a href="{EXPLORER}{escape(entry["tx_hash"])}" target="_blank" rel="noreferrer">Explorer ↗</a>'


def result(entry: dict, review: Review | None) -> str:
    intent = entry['intent']
    details = ''
    if intent:
        fields = {'Recipient': intent['recipient'], 'Amount': intent['amount'] + ' ' + intent['asset'],
                  'Memo': intent['memo'] or '—', 'Destination': entry.get('destination', 'Unresolved')}
        details = ''.join(f'<div>{key}<strong>{escape(value)}</strong></div>' for key, value in fields.items())
    if review:
        token = secrets.token_urlsafe(32)
        REVIEWS[token] = (time.monotonic() + 300, review)
        details += f'''<form method="post" action="/confirm">
          <input type="hidden" name="token" value="{token}">
          <button>Confirm payment →</button> <a href="/">Cancel</a></form>'''
    return f'''<article><h2>{escape(entry['status'].title())} · Policy: {escape(entry['policy'])}</h2>
        <p>{escape(entry['reason'])} {transaction(entry)}</p>{details}</article>'''


def render(message: str = '') -> bytes:
    policy = Policy.load()
    rows = ''.join(f'''<div class="row"><time>{escape(entry['timestamp'][:16].replace('T',' '))}</time>
        <span>{escape(entry['instruction'])}</span><b>{escape(entry['status'])}</b>{transaction(entry)}</div>'''
        for entry in reversed(audit.history()[-10:]))
    with audit.locked() as stream:
        spent = audit.spent_today(stream)
    return PAGE.substitute(message=message, rows=rows or '<p class="empty">No activity yet. Your first review will appear here.</p>',
                           mode='LLM' if os.getenv('LLM_API_KEY') else 'Local parser',
                           setup='' if WALLET.exists() else '<p>Run <code>python cli.py init</code> to fund your wallet and add Alice.</p>',
                           spent=spent, daily=policy.daily, cap=policy.per_tx, threshold=policy.threshold).encode()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args: object) -> None:
        pass

    def respond(self, message: str = '') -> None:
        try:
            body = render(message)
        except Exception:
            self.send_error(500, 'Check audit file and policy settings.')
            return
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Security-Policy', "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if self.path != '/':
            self.send_error(404)
            return
        self.respond()

    def do_POST(self) -> None:
        host = self.headers.get('Host')
        if host not in ('127.0.0.1:8000', 'localhost:8000') or self.headers.get('Origin') != f'http://{host}':
            self.send_error(403)
            return
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= 8192:
                raise ValueError
            data = parse_qs(self.rfile.read(size).decode(), max_num_fields=2)
            for token, (expires, _) in list(REVIEWS.items()):
                if time.monotonic() >= expires:
                    del REVIEWS[token]
            if self.path == '/preview':
                response = process(data['instruction'][0], preview=True)
            elif self.path == '/confirm':
                _, review = REVIEWS.pop(data['token'][0])
                response = process(review.instruction, approved=True, review=review)
            else:
                raise ValueError
        except KeyError:
            self.respond('<article>Missing or expired review. Preview again.</article>')
            return
        except Exception:
            self.send_error(400, 'Check request and audit file. Verify history before retrying.')
            return
        self.respond(result(*response))


def serve() -> None:
    with HTTPServer(('127.0.0.1', 8000), Handler) as server:
        print('OrbitPay Agent · http://127.0.0.1:8000', flush=True)
        server.serve_forever()


if __name__ == '__main__':
    serve()
