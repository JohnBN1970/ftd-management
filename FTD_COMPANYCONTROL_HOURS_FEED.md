# CompanyControl: FTD written-hours feed

FTD remains the source of manually written project hours. OnSite remains the independent
clock source. CompanyControl compares the two; this feed cannot approve, post, correct,
invoice or delete FTD records.

## Read-only contract

GET /integrations/companycontrol/v1/hours/{ISO-year}/{ISO-week}

Disabled unless FTD_COMPANYCONTROL_EXPORT_ENABLED=enabled. A separately provisioned
64-lowercase-hex cryptographically random bearer credential is supplied in the
Authorization header; no cookie or query-string credential is accepted.
Require TLS via the verified trusted reverse proxy. Do not expose the Flask/Gunicorn
listener or trust arbitrary forwarded TLS headers. Never put tokens or source data in Git,
workflow logs, URL parameters or public artifacts. Provision/rotate credentials through
the existing protected server configuration, and restrict network access to the intended
CompanyControl consumer.

FTD_COMPANYCONTROL_EXPORT_SCOPE is a private server-side JSON object containing
source_instance (same stable identity as project export), works (explicit pairs
[FTD project ID, generation]), people (explicit pairs [FTD person ID, generation]),
first_week and last_week (both [ISO year, ISO week]). No wildcard; maximum 400
identities of each kind per credential. The authorized operator chooses the actual
scope after project and employee identities are reviewed. Missing or reused identities,
incomplete source schemas, invalid rows, or failed authentication never produce a
successful empty snapshot.

Each response is one consistent SQLite read-only snapshot with complete=true,
exact scope and its SHA-256, ISO period, row_count, FTD week status, records with
source hour ID **and source_generation** plus project/person ID + generation, archive flags, date, exact
decimal written hours from the stored SQLite value (not silently rounded to minutes),
FTD open/submitted/approved and invoiced flags. Names, owners, rates, invoice IDs,
amounts, and comments are excluded. Content and snapshot digests are computed
from canonical JSON (sorted keys, compact separators, ASCII escapes); timestamp is
excluded from the snapshot digest. Digests are not sequence numbers. Active hour identity is source_instance + source_id + source_generation. The additive SQLite startup migration assigns durable AUTOINCREMENT generations and tracks physical inserts, deletes and natural-key changes; corrections of quantity or status retain the generation. Archive restoration is a new active incarnation, explicitly reconciled with previous history, never an automatic duplicate booking. Missing tracking or noncanonical dates anywhere in the authorized project/person scope fail closed before week selection. New manual writes reject noncanonical dates. Restore of an older database backup requires controlled reconciliation and a new source-instance identity before exposing snapshots; never silently reuse the former sequence namespace.

CompanyControl must reconcile a complete identical scope and week idempotently,
retain source evidence and mark absence as a possible withdrawal only after verified
successful refresh. No hard deletion or automatic reversal of booked history.
Missing mapping, stale or failed source, open rows, missing clock evidence or
unconfigured tolerance block bulk release. A separate reviewed consumer and
approval/financial integration are required. No activation or production deploy
without explicit release approval. Tests use fictional SQLite records and a local
Flask test client; no live source queried.
