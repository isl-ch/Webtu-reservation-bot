# WebEtu Telegram Meal Reservation Bot

An unofficial Telegram assistant for Algerian students to configure WebEtu meals for the next three consecutive days. Choose breakfast, lunch and dinner restaurants, with independent Friday/Saturday weekend choices. Review the exact dates and restaurants before confirming. Each student has separate credentials, history and reminders; reservations are never submitted automatically.

Suggested GitHub description: **Telegram meal-reservation assistant for WebEtu: weekday/weekend restaurant choices, private multi-user accounts, confirmed reservations and local-time reminders.**

## Students: use an existing bot

You do not need to install a server or obtain a signing key. Ask the bot owner for its Telegram link and access password, then:

1. Open a private chat and send `/unlock`. Enter the bot access password when asked.
2. Send `/login`. Enter your own WebEtu registration number, then your own WebEtu password.
3. Send `/reserve`, select the restaurants, check the dates, and confirm.

`/help` explains every command. Your account is separate from other students' accounts. Friday and Saturday are weekends; the bot asks for separate restaurants only when weekend dates occur in the three-day period.

## Keys and passwords explained

| Item                                    | Who needs it?             | Purpose                                                                                |
| --------------------------------------- | ------------------------- | -------------------------------------------------------------------------------------- |
| Bot access password                     | Students joining the bot  | Unlocks access; chosen by the server owner during setup.                               |
| WebEtu registration number and password | Each student              | Signs into that student's own account through `/login`.                                |
| Telegram bot token                      | Server owner only         | Connects the server to its Telegram bot; provided by BotFather.                        |
| ONOU signing key                        | Server administrator only | Server-side integration secret for signed catering requests; not a student credential. |


An existing configured server can serve multiple authorized students without each student supplying a key. A fresh self-hosted installation still requires an administrator to provision an authorized integration configuration. Setup asks for it privately with hidden input; Enter keeps an existing key. This project does not offer a fully automatic, key-free fresh-server installation. Never share the server's `.env`, publish its key, or paste secrets into an issue.

For the high-level history of how the signing requirement was discovered and what was verified, see [Integration investigation summary](docs/INTEGRATION_FINDINGS.md). It contains no key values or extraction instructions.

The dry-run reservation window is the three consecutive calendar dates immediately after the current date in `Africa/Algiers` (tomorrow, tomorrow + 1, tomorrow + 2), matching the observed three-day window.

Keep dry-run enabled until the displayed restaurants and dates have been reviewed. The bot now discovers the catering wilaya and residence from the authenticated WebEtu profile; the two environment variables are optional overrides. No reservation request is sent in dry-run mode, but login and read-only restaurant retrieval still use the real services.

## Interactive server setup (Linux)

Install Python 3.12+ with its `venv` support, then run from the project directory as your normal user, **not with sudo**:

```bash
bash setup.sh
```

The script creates `.venv` and installs requirements. With the private server integration configuration already provisioned, it prompts for your BotFather token (hidden input), administrator's numeric Telegram user ID, bot access password, timezone (default `Africa/Algiers`, GMT+01:00), boot runtime (default 20 minutes; 0 means continuous) and dry-run mode. The ONOU key is requested with hidden input; Enter keeps an existing value. No WebEtu credentials are entered in setup; students enter those with `/login` afterward.

For a new host, copy `.env.example` to a private `.env` and have an authorized administrator provision the `WEBETU_ONOU_SIGNING_KEY` prerequisite before running setup. Do not copy another person's complete `.env`: it contains their bot token and account settings. On Debian/Ubuntu, missing prerequisites can be installed with `sudo apt install python3 python3-venv`; Python must be version 3.12 or newer.

It can verify the Telegram token, writes an owner-readable-only `.env`, initializes SQLite and credential encryption, then offers to install and start the systemd boot service. Only that last step requests sudo. Stop any manually running copy before installing the service. New installations default to dry-run; rerunning setup preserves existing mode and encryption key. Existing `.env` WebEtu credentials can be migrated into encrypted storage and are removed from the generated `.env`.

In a private chat with your bot, use `/start`, then `/login`. Send your WebEtu username and password as separate messages when prompted. After successful authentication, use `/reserve`. No reservation is submitted without confirmation, and dry-run never submits one.

### Allowing other students

Setup also prompts for a shared **bot access password** (at least 12 characters, entered twice). Share this password—not your Telegram token or WebEtu credentials—only with students you authorize. Each new user sends `/unlock`, enters the password in the next message, then uses `/login` with their own WebEtu account. `/help` explains every command. The configured administrator is already authorized. Without `BOT_ACCESS_PASSWORD_HASH`, the bot remains administrator-only.

Only a salted PBKDF2-SHA256 hash of the access password is stored. Enrollment persists across restarts; changing the password through setup invalidates previous guest authorizations, so guests must unlock again. Wrong attempts are limited to five per user per fifteen minutes and thirty globally per minute while the process runs. Unlock prompts expire after five minutes, and password message deletion is attempted.

Each guest has a separate API session, encrypted credentials/key, history database, reminder coverage and delivery claims under `.secrets/users/<telegram-user-id>/`. The administrator's existing files are preserved. Retry buttons can only access attempts in the caller's database. Reminders are delivered separately to each currently authorized account. Server runtime, timezone and live/dry-run mode are shared server settings. These files remain accessible to the server administrator; this is not isolation from the host owner.

### Credential handling

`/login` is restricted to authorized users in a private chat, expires after five minutes, and attempts to delete both credential messages. Deletion is not guaranteed; the bot warns if it fails. Telegram bot chats are **not end-to-end encrypted**: Telegram processes these messages. Never send credentials in a group.

Successful login credentials are encrypted in `.secrets/webetu.enc` with an owner-only key at `.secrets/webetu.key`, so the bot can authenticate after restarting without asking again. Passwords are not logged or stored in the conversation state; session tokens stay in memory. A person with access to both the server key and encrypted file can decrypt them. Keep the server secure, exclude both files from source control, and back up both securely if you need recovery. Setup does not rotate an existing key.

## Manual installation / Android (Termux)

```bash
pkg update
pkg install python
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Create a Telegram bot with BotFather. Configure its token and your numeric Telegram user ID in a private `.env`; the server's authorized ONOU integration configuration is also required as explained above. Enter WebEtu credentials using `/login` in the authorized private chat, not in `.env`. Keep `WEBETU_DRY_RUN=true` until all values are verified. Termux does not use the Linux systemd boot installer.

Run:

```bash
python main.py
```

Commands: `/start`, `/unlock`, `/login`, `/reserve`, `/status`, `/history`, `/cancel`, `/help`.

| Command    | What it does                                                                        |
| ---------- | ----------------------------------------------------------------------------------- |
| `/start`   | Introduces the bot and displays its reservation mode to authorized users.           |
| `/unlock`  | Asks for the bot access password and authorizes your Telegram account.              |
| `/login`   | Asks for your WebEtu credentials privately and saves a successful login encrypted.  |
| `/reserve` | Lets you choose weekday/weekend restaurants, review dates and confirm reservations. |
| `/status`  | Shows your authentication, mode and reminder coverage.                              |
| `/history` | Shows your own previous reservation attempts and results.                           |
| `/cancel`  | Cancels the current prompt; does not delete already submitted reservations.         |
| `/help`    | Explains the commands and safety notices.                                           |

## Testing and updating

Development dependencies and tests:

```bash
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q
```

Tests use mock API responses and temporary databases; they do not submit real reservations. After updating source files, restart the service to load the new code:

```bash
sudo systemctl restart webetu-bot.service
```

Start a fresh `/reserve` after restarting: unfinished selection menus are not persisted. The history and saved credentials remain on disk. Run `bash setup.sh` again only if you need to change setup or reinstall the boot service; it preserves existing encryption keys. Source updates do not replace the private `.env`.

Before publishing, exclude `.env`, `.secrets`, databases and sidecars, APKs, investigation files, local output and logs. `.gitignore` covers these paths, but previously committed secrets require separate remediation; ignoring a file does not remove it from Git history. Do not upload your whole working directory as an archive.

## Dynamic reminders and PC startup

A fully verified live cycle for December 4–6 makes December 6 the next reminder day. There is no fixed reminder hour: on that day, the bot sends a reminder at its first startup or subsequent one-minute check. All calendar decisions and reminder text use `Africa/Algiers`, independent of the PC's timezone. Partial failures, cancelled flows and dry runs do not advance coverage. If overdue, the bot reminds at most once per local day until all three meals succeed for a new period. With no successful cycle on record, the first startup prompts you to reserve. Existing verified live cycles in SQLite are used automatically; obsolete fixed-interval settings are ignored.

Sending a reminder does not reset the schedule. SQLite records a delivery claim before contacting Telegram so routine restarts and concurrent checks do not send duplicates. A definite Telegram error releases the claim for retry. A crash or uncertain network failure during delivery cannot guarantee both delivery and exactly-once behavior; the claim favors preventing duplicates and the next local day's reminder remains available.

`BOT_RUN_MINUTES=20` stops polling after twenty minutes. An active reservation handler gets up to two additional minutes to finish reporting. Responses received while the PC/bot is offline wait for the next launch; unfinished restaurant selections are held in memory, so start `/reserve` again after a restart. For continuous operation use `python main.py --run-for-minutes 0`.

To install actual PC **boot** startup (no desktop login required), run once:

```bash
cd /path/to/Webtu-reservation-bot
sudo python3 tools/install_startup.py --install
```

The interactive setup above can do this for you. The standalone installer defaults to twenty minutes and `Africa/Algiers`; pass `--minutes 30 --timezone Africa/Algiers` to customize it (`--minutes 0` runs continuously). It creates `/etc/systemd/system/webetu-bot.service`, enables it at boot, and starts it now. It runs as the project owner, reads the project's `.env`, waits for the network-online target, and stops after the configured window. Timed services do not restart automatically afterward; continuous services restart on failure. A database-scoped file lock prevents a manual launch from creating a second poller. Stop a manually running older bot before installing.

```bash
systemctl status webetu-bot.service
journalctl -u webetu-bot.service -n 50
sudo systemctl restart webetu-bot.service  # another 20-minute response window
sudo systemctl disable --now webetu-bot.service  # disable startup
```

The workspace agent cannot write `/etc/systemd/system`; installation requires the command above in your PC terminal. The unit can be previewed without installing by running `python3 tools/install_startup.py`. This service runs the bot directly on the PC's network, not through the development ADB relay. Keep system network time synchronization enabled.

For live reservations set `WEBETU_DRY_RUN=false` in the local `.env` and restart
the running bot. `/status` must show `LIVE`. Use `/login`, then `/reserve`, pick
one restaurant per meal, check the dates, and press **Confirm reservations**.
The confirmation submits three independent requests and verifies each against
WebEtu history. Open WebEtu's “عرض حجوزاتي” afterward to check the real records.
The example environment file keeps dry-run enabled by default.

## Student-specific restaurant catalogue

### Separate weekend restaurants

`/reserve` uses Friday and Saturday as weekend days, and Sunday–Thursday as weekdays. For each meal it asks separately for the day groups present in the next three dates. A wholly weekday window needs only three selections; a mixed window needs six. The confirmation and results list the exact restaurant for every date. Nothing is submitted during selection.

For example, Thursday can use Central while Friday and Saturday use Residence. The adapter still sends only three independent requests (breakfast, lunch, dinner), each with three date details and the appropriate `idDepot` on each detail. History verification checks the restaurant against each date, and retries restore the saved date-to-restaurant plan rather than replacing weekend choices. Older reservation attempts remain retryable with their original single restaurant. An automatic SQLite migration adds the saved plan without deleting history.

This mixed-restaurant behavior is covered by mocked API tests; server acceptance of different restaurants within one meal request has not yet been verified live. If the server rejects it, the failure is reported; the bot does not silently split or duplicate submissions.

Each successful `/login` fetches `/getdepotres` using that student's authenticated identity and populates `client.restaurant_catalog`. The catalogue contains its student UUID, fetch time, and restaurant records indexed through `catalog.by_id`. Each record stores the real ID, Arabic/French/English name aliases, available meals and the original restaurant details (`isRu`, `breakfast`, `lunch`, `dinner`, and other returned fields).

`catalog.for_meal(Meal.BREAKFAST)` returns only that account's restaurants serving breakfast; lunch and dinner use the corresponding meal filter. Telegram builds its buttons from these records. `/reserve` refreshes the list, and live submission checks availability again. A new login clears the previous catalogue; failed authentication or session expiration clears it too. No restaurant IDs or student-specific names are hardcoded. Each authorized Telegram user has a separate WebEtu account context.

The old `WEBETU_RESTAURANTS_JSON` setting is no longer used; restaurants come directly from WebEtu in both dry-run and live modes.

## Safety properties

- Only the administrator and password-authorized users in private chat can access accounts.
- `/login` requests credentials only in the authorized private chat, attempts message deletion, and encrypts credentials at rest. Credentials/tokens are not logged.
- Nothing is submitted before the confirmation callback.
- Breakfast, lunch, and dinner are executed as three separate adapter calls.
- Session tokens are memory-only and are never logged.
- Uncertain submissions are checked against reservation history; they are not reported as successful merely because HTTP returned 200.
- SQLite records each meal separately and scheduler timestamps prevent duplicate reminders after restart.

## Verified WebEtu 2.5.0 contract

The supplied APK is WebEtu 2.5.0 (`app.progres.webetu`), built with Expo/React Native and Hermes bytecode v96. Static disassembly and live UI inspection established:

- Authentication: `POST https://api-webetu.mesrs.dz/api/authentication/v1/` with JSON `username` and `password`; response supplies `token` and `uuid`. MFA is reported as requiring manual app completion.
- Catering identity: current academic year, DIA, housing history and registration wilaya are retrieved from `/api/infos`; the active housing row supplies `idResidance`. `POST https://gs-api.onou.dz/api/loginpwebetu` exchanges this identity for the catering token.
- Restaurants: `GET https://gs-api.onou.dz/api/getdepotres` with the account identity query and bearer header. The verified live response has top-level `depots` with `id`, `nameAR`, `nameFR`, `nameEN`, `isRu`, `breakfast`, `lunch`, and `dinner`. The adapter also supports a `data` wrapper.
- Reservation: `POST https://gs-api.onou.dz/api/reservemeal` with `uuid`, `wilaya`, `residence`, `token`, and `details`. Each detail is a JSON string containing `date_reserve`, `menu_type`, and `idDepot`.
- Meal IDs: breakfast `1`, lunch `2`, dinner `3`.
- Verification: `GET https://gs-api.onou.dz/api/meal-reservations/student` with the same identity and bearer header.
- Date rule: tomorrow and the following two calendar days, including Friday/weekends. Live inspection on 2026-12-03 showed December 4, 5, and 6.

The bot calls the reservation endpoint three times—once per meal. A single call contains only one meal ID across its three dates.

## Current live validation status

WebEtu login and the academic-year, DIA, housing and wilaya calls succeeded through the connected phone. Initial ONOU requests returned `Unauthorized`. Further disassembly identified the omitted ONOU signing interceptor: `X-Timestamp`, a UUID `X-Nonce`, and a hexadecimal HMAC-SHA256 `X-Signature` over `timestamp|nonce|exact JSON body`. GET requests sign an empty body. The adapter now reproduces that protocol with `WEBETU_ONOU_SIGNING_KEY`, configured locally from the supplied app. Credentials and signing keys are never printed.

Read-only validation confirmed ONOU authentication and restaurant retrieval. The adapter calibrates signing time from fresh HTTPS server response dates to handle clock skew. Network access is required on the server running the bot. Run this read-only check on a network-connected host (including Termux on a phone):

```bash
python -m tools.validate_integration
```

For development through the phone, run `python3 tools/adb_relay.py` outside the sandbox, then:

```bash
python -m tools.validate_integration --adb-relay
```

The authorized app submission test displayed “This restaurant does not serve breakfast.” That message does not establish a successful reservation. The earlier claim that the app depended on an older persisted ONOU session was an unverified inference and is withdrawn.

## Signing-key prompt

Setup asks for the ONOU signing key using hidden input and links to this README for configuration guidance. Enter keeps an already configured key. A fresh server requires a key supplied through an authorized integration configuration. No key value or extraction instructions are published here; it is not derived from student credentials.
