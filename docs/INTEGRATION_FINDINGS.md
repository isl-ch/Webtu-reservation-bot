# Integration investigation summary

This is a high-level record of the investigation, not a signing-key extraction guide. No secret values, APKs, raw captures, student data or disassembly are included in the published project.

## What was investigated

The original project used the supplied WebEtu 2.5.0 Android installation as a workflow reference. Static inspection identified Expo/React Native with Hermes bytecode. App navigation and authenticated, read-only checks established that WebEtu account authentication and ONOU catering authentication are separate stages.

Ordinary account credentials were enough for the WebEtu login. They were not enough, by themselves, to reproduce the catering requests. Initial catering calls were rejected, so the investigation examined how the app prepared its outgoing requests. It identified a client-side request-signing step using a shared application secret, separate from a student's password and session token.

The initial investigation recovered that secret from the supplied app. That should not have been presented as an ordinary student setup requirement. This repository does not reproduce the extraction procedure, embed or distribute the recovered value, or automatically extract a replacement. The former version-specific discovery helper has been removed from setup.

## What the signing key means

The signing key is server integration configuration, not a key generated for each student. The inspected login response supplied session information; it did not supply a signing key. A username and password therefore cannot be used to calculate or obtain this signing secret through the observed login flow.

Students using an already configured bot only need the bot access password and their own WebEtu credentials. A separately hosted server needs an authorized integration configuration supplied privately by its administrator or service operator. Setup asks for the key using hidden input and links to the README's configuration guidance; Enter keeps an existing key. The key is not published in the README. Setup does not pretend a student login will discover it.

For a remake or backend you own, use an explicit, revocable integration-enrollment mechanism with scoped credentials rather than a secret shared across distributed clients. Service-controlled provisioning could make onboarding automatic; this project does not invent an enrollment endpoint for WebEtu.

## Verification and limits

- The original app inspection established the three-consecutive-day window and separate breakfast, lunch and dinner operations.
- A read-only check through a connected Android phone successfully authenticated with WebEtu, loaded academic and housing information, authenticated with catering, and retrieved the restaurant catalogue. No account values are included here.
- The WebEtu login response still contained the `token` and `uuid` fields expected by the client. Catering login returned a `token`; restaurant retrieval returned `depots`. Response field names/types were inspected without printing values, credentials, cookies or tokens.
- A previous timestamp rejection was traced to clock skew. The client calibrates its signing time using HTTPS response dates; the host should still maintain correct system time.
- These checks do not prove that every student profile or future application version will behave identically.
- Weekend restaurant mapping, persistence, verification and retries are covered by mocked API tests. Server acceptance of different restaurants across dates within a single meal request has not been verified live.
- No reservations were submitted during the 2026-12-25 login/JSON investigation.

## Publication and disclosure

Keep `.env`, credential encryption keys, session data, databases, APKs, investigation files and raw network responses private. Never publish a signing key in a repository or setup script. If a service secret has been exposed, deleting a post or commit is not sufficient: notify the service operator and arrange revocation or rotation. A client-side signing mechanism is not a replacement for server-side authentication and authorization.
