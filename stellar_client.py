import base64
import binascii
import json
import os
from pathlib import Path
from urllib.request import Request, urlopen

from parser import PaymentIntent

ROOT = Path(__file__).resolve().parent
CONTACTS = ROOT / 'contacts.json'
WALLET = ROOT / '.env.local'
HORIZON = 'https://horizon-testnet.stellar.org'
EXPLORER = 'https://stellar.expert/explorer/testnet/tx/'


def resolve(name: str) -> str:
    contacts = json.loads(CONTACTS.read_text())
    address = contacts.get(name.lower(), name) if len(name) != 56 else name
    if not isinstance(address, str) or len(address) != 56 or not address.startswith('G'):
        raise ValueError('Unknown contact. Run init or supply a Stellar public key.')
    raw = base64.b32decode(address)
    if raw[0] != 48 or binascii.crc_hqx(raw[:-2], 0) != int.from_bytes(raw[-2:], 'little'):
        raise ValueError('Invalid Stellar public key checksum.')
    return address


def wallet():
    from stellar_sdk import Keypair

    if not WALLET.exists():
        raise ValueError('Run init before making payments.')
    return Keypair.from_secret(WALLET.read_text().strip().removeprefix('STELLAR_SECRET='))


def initialize() -> str:
    from stellar_sdk import Keypair, Server
    from stellar_sdk.exceptions import NotFoundError

    if not WALLET.exists():
        pair = Keypair.random()
        with os.fdopen(os.open(WALLET, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), 'w') as out:
            out.write(f'STELLAR_SECRET={pair.secret}\n')
    public = wallet().public_key
    contacts = json.loads(CONTACTS.read_text())
    if 'alice' not in contacts:
        contacts['alice'] = Keypair.random().public_key
        CONTACTS.write_text(json.dumps(contacts, indent=2) + '\n')
    server = Server(HORIZON)
    for address in (public, resolve('alice')):
        try:
            server.load_account(address)
        except NotFoundError:
            req = Request('https://friendbot.stellar.org?addr=' + address,
                          headers={'User-Agent': 'OrbitPayAgent/0.1'})
            with urlopen(req, timeout=30) as response:
                response.read()
    return public


def balance() -> list[dict]:
    from stellar_sdk import Server

    return Server(HORIZON).accounts().account_id(wallet().public_key).call()['balances']


def prepare(intent: PaymentIntent, destination: str):
    from stellar_sdk import Asset, Network, Server, TransactionBuilder

    if intent.asset != 'XLM':
        raise ValueError('Only native XLM can be submitted.')
    pair = wallet()
    server = Server(HORIZON)
    builder = TransactionBuilder(server.load_account(pair.public_key),
                                 Network.TESTNET_NETWORK_PASSPHRASE, server.fetch_base_fee())
    builder.append_payment_op(destination=destination, asset=Asset.native(),
                              amount=format(intent.amount, 'f'))
    if intent.memo:
        builder.add_text_memo(intent.memo)
    envelope = builder.set_timeout(60).build()
    envelope.sign(pair)
    return envelope.hash_hex(), lambda: server.submit_transaction(envelope)
