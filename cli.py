import argparse
import json
import sys

import audit
import stellar_client as stellar
from payments import process


def main() -> int:
    parser = argparse.ArgumentParser(description='OrbitPay Agent · Stellar testnet only')
    commands = parser.add_subparsers(dest='command', required=True)
    for name in ('init', 'balance', 'history', 'web'):
        commands.add_parser(name)
    pay = commands.add_parser('pay')
    pay.add_argument('instruction')
    flags = pay.add_mutually_exclusive_group()
    flags.add_argument('--yes', action='store_true', help='Approve above-threshold payment')
    flags.add_argument('--preview', action='store_true', help='Review without signing')
    args = parser.parse_args()
    try:
        if args.command == 'init':
            print(stellar.initialize())
        elif args.command == 'balance':
            print(json.dumps(stellar.balance(), indent=2))
        elif args.command == 'history':
            for entry in audit.history():
                print(json.dumps(entry))
        elif args.command == 'web':
            from web import serve
            serve()
        else:
            entry, _ = process(args.instruction, preview=args.preview, approved=args.yes)
            print(json.dumps(entry, indent=2))
            if entry['tx_hash']:
                print(stellar.EXPLORER + entry['tx_hash'])
            return int(entry['status'] not in {'submitted', 'preview'})
    except Exception:
        print(f'{args.command} failed. Check dependencies, local files and testnet connectivity.', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
