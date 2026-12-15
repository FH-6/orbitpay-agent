# OrbitPay Agent

Turn “Pay Alice 25 XLM for design work” into a reviewed Stellar payment. Built for small teams and agent developers who want plain-language instructions without giving a language model custody of a wallet. Both interfaces use the same deterministic policy gate and local ledger.

**Stellar testnet only. Never supply a mainnet seed or real funds.** Native XLM is the only executable asset. No payment is simulated by the app.

## Quickstart

Use Python 3.11+ on Linux or macOS (`fcntl` file locks). Run from the project directory:

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -m pytest -q
python cli.py init
python cli.py balance
python cli.py pay "Pay Alice 25 XLM for design work" --preview
python cli.py pay "Pay Alice 25 XLM for design work" --yes
python cli.py history
python cli.py web
```

Open **http://127.0.0.1:8000**. Type the instruction, review the amount, destination, memo and policy result, then click **Confirm payment**. Use the Explorer link to check the hash. Stop with Ctrl+C. The UI always asks for confirmation; CLI payments at or below the threshold execute immediately unless `--preview` is present. Without `--yes`, a larger CLI payment returns an approval request and exits nonzero.

`init` saves the sender in `.env.local` (created with mode 0600), adds a demo `alice` to `contacts.json`, and requests Friendbot funding for missing accounts. It prints only the sender public key on success. Retry after connectivity or rate-limit failures: existing keys are reused. Alice's private key is discarded; this is a receive-only demo. Add lowercase names such as `bob` mapped to funded testnet G-addresses in the JSON object. Review contact changes before publishing.

### Offline demo

With `LLM_API_KEY` unset, parsing, previews, history and the browser work with just Python. Before initialization, use this public-key format fixture for a **preview only** (no claim it is funded):

```sh
python3 cli.py pay "send 10 XLM to GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF memo invoice-42" --preview
python3 cli.py web
```

Try `Pay Alice 101 XLM` after setup to see a hard rejection. Try `send 10 USDC to alice memo invoice-42` to see the parsed intent and unsupported-execution message. Offline rules accept `pay` or `send`, recipient first or `amount asset to recipient`, and optional `for` or `memo` text. Amounts use decimal strings with up to seven fractional digits. Memos permit 28 UTF-8 bytes.

## Architecture

```text
 CLI / http.server
        |
        v
 payments.process -> parser (rules OR chat completions) -> PaymentIntent
        |                                                   |
        +<---------- contacts.json + public key validation <-+
        |
        v
 policy + UTC spend <---- audit.jsonl (exclusive lock)
        |                        ^
        +-- deny / review -------+   no signing
        |                        |
        +-- allowed -> SDK sign -> pending -> Horizon -> outcome
```

## Policy configuration

Export environment variables before running a command or starting the server. `.env.local` is a private wallet file, not a general configuration loader.

| Variable | Default | Meaning |
| --- | --- | --- |
| `PER_TX_LIMIT` | `100` | Maximum XLM per payment, inclusive |
| `DAILY_LIMIT` | `250` | Maximum XLM reserved or sent per UTC day |
| `APPROVAL_THRESHOLD` | `20` | Above this amount requires explicit approval; set `0` for every payment |
| `RECIPIENT_ALLOWLIST` | empty | Comma-separated exact public keys, not aliases; empty permits any valid destination |
| `ASSET_ALLOWLIST` | `XLM,USDC` | Uppercase codes; cannot enable unsupported execution |
| `LLM_API_KEY` | unset | Enables remote parsing; set securely in your environment |
| `LLM_BASE_URL` | `https://api.openai.com/v1` | Trusted OpenAI-compatible API root; appends `/chat/completions` |
| `LLM_MODEL` | `gpt-4o-mini` | Model ID offered by your provider |

## Security and limitations

- The parser never receives the wallet. With a key configured, the provider receives your instruction. Model errors fail closed, but plausible misinterpretations are possible. Prefer web review: a five-minute single-use token binds the parsed intent and destination. Confirmation rechecks the contact and budget. Separate CLI invocations parse independently; `--yes` approves that invocation, not an earlier preview.
- Approval cannot override a hard limit. Only the allowed execution branch signs, using the testnet passphrase and `https://horizon-testnet.stellar.org`. USDC is parsed and policy-checked but not signed: issuer selection and trustlines are not implemented.
- `audit.jsonl` records previews, refusals, approvals needed, signed reservations and outcomes. Pending and unknown hashes conservatively consume budget once per hash per UTC day. If submission times out, inspect the hash before retrying. Fees and transfers outside this app are excluded. Do not delete or edit the ledger. It is append-only by convention, not tamper-proof.
- Local single-user demo, not a hosted custody service. Keep the server on loopback and protect local files. The seed is stored in plaintext. Never paste secrets into instructions: seed-like strings are rejected and redacted, but history contains ordinary instructions and memos, and submitted memos are public. Testnet resets may require re-running `init`.
- Tests use temporary files and mock provider and signing/submission boundaries; they never contact the network. `python3 -m unittest -v` runs the same suite without dependencies. Live funding, balances and sending require the SDK and network access.

## Testnet proof

Live testnet run on 2026-12-15 (friendbot-funded sender, two confirmed payments, one policy rejection at 101 XLM):

- Sender account: `GBKZMMJ26UFK4LZVXNJ3KEOVWO6MGDQYR4KGX6275QU57HC2QD43QMSQ`
- Payment transaction hash 1 (25 XLM, memo "design work"): `0317a46a7332c5a4d7050065c9f730c5538b4e98886ea2719de2e2d735a3f6a1`
- Payment transaction hash 2 (10 XLM, memo "invoice-42"): `130d95eb18e5eac67b67ad0a1bafacd063419bfe31228e3d175c6521d7603e43`
- Explorer: `https://stellar.expert/explorer/testnet/tx/<hash>`

## Hackathon

Built for Stellar Hacks: Full Orbit. Submitted to Stellar Hacks: Full Orbit on DoraHacks.
