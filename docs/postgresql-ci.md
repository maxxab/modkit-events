# Synthetic PostgreSQL installation CI

## Scope and design

The package workflow adds a fresh PostgreSQL 17.11 service for Events only.
This conventional disposable Actions service avoids installing a server, changing
network settings or using a database on the user's cloud or desktop computer.
The official image is pinned by digest. The job has a ten-minute limit, exposes
PostgreSQL only on the runner's loopback interface, mounts no persistent volume,
uses no existing credentials or repository secrets and uploads no artifacts.
Checkout credentials are not persisted. Actions owns service teardown, including
a failed or cancelled job. No custom kill, force-delete or retry fallback exists.

The fixed public password is a synthetic fixture value, not a confidential
credential. The checker accepts only the exact hosted Actions repository/context,
a fixed loopback target and an otherwise empty test database/server role set.
It rejects inherited PostgreSQL environment variables and arbitrary arguments.
These checks prevent accidental target selection; they are not a replacement for
workflow authorization or a sandbox against malicious code.

A bootstrap connection creates only four NOLOGIN product roles and four separate
non-superuser, non-inheriting fixture logins. Each login can select its one role,
without membership-administration rights. The owner role alone gets database
CREATE. The privileged bootstrap connection closes before installation checks.
All objects and memberships exist only inside that job's disposable service.
No deployment account, native authorization packet, prior grant or shared runtime
slot is read, reused or changed. Existing uncertain historical outcomes remain
unchanged.

## Checks

1. Package CI builds and audits the current Events wheel. The release workflow
   downloads and verifies the exact wheel and source archive against the build
   manifest before allowing publication. Each workflow installs the wheel with
   the `native` extra outside the checkout using Python 3.13.5, runs `pip check`
   and confirms psycopg binary 3.3.8 with libpq 18.6.
2. Verify installed origin and package resources. Execute the complete packaged
   initial and grants SQL under the selected non-login owner role in a transaction.
3. Bind the six owner-receipt fields using psycopg RawCursor, retaining the original
   packaged `$1` through `$6` placeholders. Check exact values and database time.
4. Inspect the actual catalog's twelve corrected single-column function return
   types and the expected function/table counts. Roll the installation back and
   verify the schema is absent.
5. Install again after that acknowledged intentional rollback. Verify the staged
   schema is invisible to a second connection, reject a duplicate receipt, and
   acknowledge a successful commit.
6. Connect separately as each restricted fixture login. Check the entire function
   execution matrix, schema permissions and table/column denial. Exercise actual
   read wrappers, mutation-access denial, private-function denial and role-switch
   denial. Only runtime/reconciler may call E14; operator must be denied.

7. Open a managed connection as the restricted runtime login. Across two
   distinct transactions, compare E14 with the caller's transaction ID and
   confirm E28 reports an absent publication. Acknowledge rollback, then
   commit, physically close the connection and verify that all lifecycle
   counters return to zero with no uncertain outcome.
8. Seed one synthetic job under the owner. Use restricted logins for all
   subsequent changes and observations. Let the server expire the claim,
   reject a stale renewal and stage E13 recovery. Prove a rival E13 scan skips
   the locked job. Roll back, check the original state, then commit recovery
   and verify one history entry. Reacquire under a new fence and dispatch once.
9. Let the second lease expire, recover the job to held and inject a lost
   acknowledgement after the server commits. Verify that the managed checkout
   refuses another root. Read E15, E19 and E21 independently to confirm the
   held state, exactly one recovery transition per phase and the original
   dispatch evidence. Exit the stopped process without reusing its ledger.

The extended lane also checks three negative preflight cases: an unselected LOGIN
owner, the runtime role selected as owner, and an already-installed target schema.
Each must return the exact expected PZ011 ownership/target refusal. A separate
owner connection observes namespace/object identities, owners, ACLs and receipt
rows before and after the acknowledged rollback; any difference fails the lane.
These additional cases require their own exact-commit hosted result and are not
included in the earlier six-check result below.

Each unexpected error stops the lane. It never repairs a fixture or retries an
uncertain operation. A passed lane qualifies these synthetic installed-wheel
installation and ACL cases only. It does not qualify the complete native transport,
recovery/fault scenarios, Workers composition, deployment or release readiness.
No PostgreSQL execution has passed until the exact-commit hosted run says so.

## Verified hosted result

The [17-job run at `9362f0d`](https://github.com/maxxab/modkit-events/actions/runs/42761194113)
completed successfully, including the fresh PostgreSQL installation and ACL job.
All six checks above passed against the unchanged corrected Events wheel and
migration. Standard Actions teardown removed the disposable service and network.
This result establishes only the stated synthetic scope; broader installation
negative cases, full native recovery and downstream composition remain separate.

## Offline preparation

The checker was implemented after nine offline guard tests failed on the missing
implementation. These controls run in the ordinary source suite without a server.
The exact workflow, role/bootstrap/cleanup scope and checker require independent
review before the workflow is published and executed.
