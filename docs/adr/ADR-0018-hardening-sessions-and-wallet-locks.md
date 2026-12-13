# ADR-0018: Hardening: Auth Limits, Session Refresh and Wallet Locks

- **Status**: Accepted
- **Date**: 2026-12-13
- **Amends**: ADR-0002 (rate limiting, refresh token rotation), ADR-0017 (no lock on concurrent spends)

## 1. Separate auth rate limits

Every auth route used one setting: 10 requests per 60 seconds per address and route. A page load refreshes the session, so the eleventh reload within a minute returned 429.

| Bucket | Key | Limit |
|---|---|---|
| Login | IP address, and separately the username | 10 per 60 s each |
| Register | IP address, and separately the username | 10 per 60 s each |
| Enter demo | IP address | 10 per 60 s |
| Change password, delete account | user | 10 per 60 s, shared by both |
| Refresh | session (the refresh token's family) | 60 per 60 s |
| Refresh with an unknown token | IP address | 60 per 60 s |
| Logout | IP address | 60 per 60 s |

- The session key is the token family because the token itself changes on every refresh.
- Usernames are hashed before they become Redis keys.
- `services/auth_rate_limits.py` holds the buckets. Settings: `AUTH_RATE_LIMIT_*` and `AUTH_REFRESH_RATE_LIMIT_*`.

## 2. Refresh without a cookie answers 204

A visitor who never signed in is not an error. The 401 it used to return was logged by the browser on every visit to the sign-in and register pages. An expired, revoked or unknown token is still a 401.

The alternative was a "has a session" flag in browser storage. It can disagree with the cookie, so the server stays the only source.

## 3. One refresh shared across tabs

The tab that holds the Web Lock refreshes and posts the result, including the access token, on a `BroadcastChannel`. Tabs that were waiting for the lock use that result. The channel reaches open tabs of the same origin only, and nothing is stored. A tab that gets no result refreshes itself.

## 4. A 10-second grace period for rotated tokens

Reloading a page during its refresh loses the response that carried the new cookie, while the server has already rotated the token. The next load then sent the old token, which counted as theft, and the user was signed out. The shared rate limit had hidden this.

A rotated token now works for another 10 seconds (`REFRESH_REUSE_GRACE_SECONDS`, 0 to disable) if its session still has a live token. Repeated use does not extend the period. Logout now ends every token of the session, so neither logout nor a password change leaves a usable token.

## 5. Wallet rows are locked before the overdraft check

Two simultaneous spends could both pass the no-overdraft check and take the wallet below zero. In a test with 20 rounds of two 800-paise spends from a wallet holding 1,000, 12 rounds ended at -600.

- Creating an expense, editing the amount, type or wallet of one, and transferring now run `SELECT … FOR UPDATE` on the wallets first (`WalletRepository.lock_for_user`). The balance is read after the lock, and the lock is held until the write commits.
- Wallets are always locked in id order, so transfers A to B and B to A cannot wait for each other.
- Imports never check the overdraft setting, but inserting rows also locks their wallets through the foreign key. `create_many_for_user` takes those locks in the same id order, as `FOR KEY SHARE`, so imports still run side by side.
- An edit re-reads its transaction after the lock. If another request changed its amount, type or wallet in the meantime, the edit gets a 409 `TRANSACTION_CHANGED`.

SQLite ignores row locks, so these tests carry the `postgres` marker and run only when `TEST_DATABASE_URL` points to PostgreSQL. The tests drop every table, so they refuse a database whose name does not end in `_test`.

## Consequences

- While an import writes a batch of rows, spends and transfers from the same wallets wait for that batch to commit.

- Someone who steals a refresh token can use it alongside the owner for up to 10 seconds after the owner's browser rotates it, without the reuse check noticing. After that, reuse ends the session as before.
- An attacker can use up the 10 attempts per minute for a known username and so delay its owner's sign-in. Existing sessions are not affected.
- The address is the one that connects to the API. Behind a reverse proxy, configure uvicorn's `--forwarded-allow-ips`, or every visitor shares the proxy's bucket.
- Redis counts in fixed windows, so a burst across a window boundary can reach twice the limit.
