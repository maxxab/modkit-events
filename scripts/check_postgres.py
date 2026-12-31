"""Fresh Actions-only PostgreSQL installation checks, never a deployment runner.

The credentials below are public, disposable fixture values. No existing account,
connection string, native authorization packet, or secret is accepted.
"""

import importlib.metadata
import os
import sys
from contextlib import contextmanager
from pathlib import Path

DATABASE = "modkit_events_ci"
PASSWORD = "modkit-ci-public-fixture-only"
LOGIN_ROLES = {
    "modkit_ci_bootstrap": None,
    "modkit_ci_owner_login": "modkit_owner",
    "modkit_ci_runtime_login": "modkit_runtime",
    "modkit_ci_reconciler_login": "modkit_reconciler",
    "modkit_ci_operator_login": "modkit_operator",
}
READ_FUNCTIONS = {
    "e09",
    "e15",
    "e16",
    "e17",
    "e18",
    "e19",
    "e20",
    "e21",
    "e28",
    "e29",
    "e30",
    "e33",
    "e34",
}
RUNTIME_FUNCTIONS = {
    "e01",
    "e02",
    "e03",
    "e04",
    "e05",
    "e06",
    "e07",
    "e08",
    "e10",
    "e11",
    "e22",
    "e23",
    "e24",
    "e25",
    "e32",
}
RECONCILER_FUNCTIONS = {"e12", "e13", "e26", "e27", "e31"}


def require_ci_environment(env):
    expected = {
        "GITHUB_ACTIONS": "true",
        "RUNNER_ENVIRONMENT": "github-hosted",
        "GITHUB_REPOSITORY": "maxxab/modkit-events",
        "MODKIT_POSTGRES_TEST": "events-installation-v1",
    }
    if any(env.get(key) != value for key, value in expected.items()):
        raise ValueError("explicit synthetic GitHub CI context required")
    if any(key.startswith("PG") for key in env):
        raise ValueError("existing PostgreSQL environment must not be inherited")


def connection_options(login):
    if login not in LOGIN_ROLES:
        raise ValueError("unknown fixture login")
    return {
        "host": "127.0.0.1",
        "hostaddr": "127.0.0.1",
        "port": 5432,
        "dbname": DATABASE,
        "user": login,
        "password": PASSWORD,
        "connect_timeout": 5,
        "passfile": "/dev/null",
        "sslmode": "disable",
        "options": "-c statement_timeout=10000 -c lock_timeout=2000 -c idle_in_transaction_session_timeout=15000 -c timezone=UTC",
        "autocommit": True,
    }


def validate_target(row, roles, schemas, objects):
    if not (
        len(row) == 4
        and type(row[0]) is int
        and 170000 <= row[0] < 180000
        and row[1:] == (DATABASE, "modkit_ci_bootstrap", "modkit_ci_bootstrap")
        and roles == ["modkit_ci_bootstrap"]
        and schemas == []
        and objects == []
    ):
        raise ValueError("fresh synthetic PostgreSQL 17 target required")


def expected_function_roles(name, arity):
    if name.startswith("_") or (name == "e04" and arity == 9):
        return set()
    if name in READ_FUNCTIONS:
        return {"modkit_runtime", "modkit_reconciler", "modkit_operator"}
    if name in RUNTIME_FUNCTIONS:
        return {"modkit_runtime"}
    if name in RECONCILER_FUNCTIONS:
        return {"modkit_reconciler"}
    if name == "e14":
        return {"modkit_runtime", "modkit_reconciler"}
    raise ValueError("unexpected public function")


def bootstrap(psycopg):
    with psycopg.connect(**connection_options("modkit_ci_bootstrap")) as connection:
        row = connection.execute(
            "SELECT current_setting('server_version_num')::int, current_database(), session_user, current_user"
        ).fetchone()
        roles = [
            r[0]
            for r in connection.execute(
                "SELECT rolname FROM pg_roles WHERE rolname !~ '^pg_' ORDER BY rolname"
            )
        ]
        schemas = [
            r[0]
            for r in connection.execute(
                "SELECT nspname FROM pg_namespace WHERE nspname !~ '^pg_' AND nspname NOT IN ('public','information_schema') ORDER BY nspname"
            )
        ]
        objects = connection.execute(
            "SELECT 'relation',relname::text FROM pg_class WHERE relnamespace='public'::regnamespace "
            "UNION ALL SELECT 'function',proname::text FROM pg_proc WHERE pronamespace='public'::regnamespace "
            "UNION ALL SELECT 'type',typname::text FROM pg_type WHERE typnamespace='public'::regnamespace "
            "ORDER BY 1,2"
        ).fetchall()
        validate_target(row, roles, schemas, objects)
        with connection.transaction():
            connection.execute("REVOKE ALL ON DATABASE modkit_events_ci FROM PUBLIC")
            for login, role in LOGIN_ROLES.items():
                if role is None:
                    continue
                connection.execute(
                    psycopg.sql.SQL(
                        "CREATE ROLE {} NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS"
                    ).format(psycopg.sql.Identifier(role))
                )
                connection.execute(
                    psycopg.sql.SQL(
                        "CREATE ROLE {} LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD {}"
                    ).format(psycopg.sql.Identifier(login), psycopg.sql.Literal(PASSWORD))
                )
                connection.execute(
                    psycopg.sql.SQL("GRANT {} TO {} WITH INHERIT FALSE, SET TRUE").format(
                        psycopg.sql.Identifier(role), psycopg.sql.Identifier(login)
                    )
                )
                connection.execute(
                    psycopg.sql.SQL("GRANT CONNECT ON DATABASE modkit_events_ci TO {}").format(
                        psycopg.sql.Identifier(login)
                    )
                )
            connection.execute("GRANT CREATE ON DATABASE modkit_events_ci TO modkit_owner")
    print("PASS fresh PostgreSQL 17 fixture bootstrap; privileged connection closed")


def selected_role(connection, psycopg, login):
    role = LOGIN_ROLES[login]
    connection.execute(psycopg.sql.SQL("SET LOCAL ROLE {}").format(psycopg.sql.Identifier(role)))
    assert connection.execute("SELECT session_user, current_user").fetchone() == (login, role)
    flags = connection.execute(
        "SELECT rolsuper,rolcreatedb,rolcreaterole,rolreplication,rolbypassrls FROM pg_roles WHERE rolname=session_user"
    ).fetchone()
    assert flags == (False,) * 5


def install(connection, psycopg, migration, initial, grants, receipt):
    selected_role(connection, psycopg, "modkit_ci_owner_login")
    connection.execute(initial, prepare=False)
    connection.execute(grants, prepare=False)
    values = (
        migration.component,
        migration.version,
        bytes.fromhex(migration.migration_digest),
        migration.catalog_contract_id,
        migration.scope_format_id,
        migration.intent_format_id,
    )
    before = connection.execute("SELECT clock_timestamp()").fetchone()[0]
    # RawCursor preserves the packaged $1-$6 placeholders. No SQL rewriting.
    with psycopg.RawCursor(connection) as cursor:
        cursor.execute(receipt, values)
    row = connection.execute(
        "SELECT component,version,migration_digest,catalog_contract_id,scope_format_id,intent_format_id,applied_at FROM modkit_events.schema_versions"
    ).fetchone()
    after = connection.execute("SELECT clock_timestamp()").fetchone()[0]
    assert row[:6] == values
    assert before <= row[6] <= after
    # Test the actual catalog ABI, independently of the migration inventory.
    abi = dict(
        connection.execute(
            "SELECT proname,prorettype::regtype::text FROM pg_proc WHERE pronamespace='modkit_events'::regnamespace AND proname IN ('e14','e10','e01','e02','e07','e24','e25','e11','e05','e23','e06','e12')"
        )
    )
    assert abi == {
        "e14": "xid8",
        "e10": "boolean",
        "e01": "boolean",
        "e02": "boolean",
        "e07": "boolean",
        "e24": "boolean",
        "e25": "boolean",
        "e11": "boolean",
        "e05": "timestamp with time zone",
        "e23": "timestamp with time zone",
        "e06": "integer",
        "e12": "text",
    }
    assert connection.execute(
        "SELECT count(*) FROM pg_proc WHERE pronamespace='modkit_events'::regnamespace"
    ).fetchone() == (68,)
    assert connection.execute(
        "SELECT count(*) FROM pg_class WHERE relnamespace='modkit_events'::regnamespace AND relkind='r'"
    ).fetchone() == (12,)
    return values


class RollbackProbe(Exception):
    """Deliberate, acknowledged rollback test, never a failure retry."""


def denied(connection, psycopg, statement):
    try:
        with connection.transaction():
            connection.execute(statement)
            raise AssertionError("forbidden operation unexpectedly succeeded")
    except psycopg.Error as error:
        assert error.sqlstate == "42501", error.sqlstate


def restricted_checks(psycopg, values):
    for login, role in LOGIN_ROLES.items():
        if role not in {"modkit_runtime", "modkit_reconciler", "modkit_operator"}:
            continue
        with psycopg.connect(**connection_options(login)) as connection:
            with connection.transaction():
                selected_role(connection, psycopg, login)
                assert connection.execute(
                    "SELECT * FROM modkit_events.e33('events')"
                ).fetchall() == [values]
                functions = connection.execute(
                    "SELECT proname,pronargs,has_function_privilege(current_user,oid,'EXECUTE') FROM pg_proc WHERE pronamespace='modkit_events'::regnamespace"
                ).fetchall()
                assert len(functions) == 68
                for name, arity, allowed in functions:
                    assert allowed is (role in expected_function_roles(name, arity)), (
                        role,
                        name,
                        arity,
                    )
                assert connection.execute(
                    "SELECT has_schema_privilege(current_user,'modkit_events','USAGE'),has_schema_privilege(current_user,'modkit_events','CREATE')"
                ).fetchone() == (True, False)
                assert connection.execute(
                    "SELECT count(*) FROM pg_class WHERE relnamespace='modkit_events'::regnamespace AND relkind='r' AND (has_table_privilege(current_user,oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER') OR has_any_column_privilege(current_user,oid,'SELECT,INSERT,UPDATE,REFERENCES'))"
                ).fetchone() == (0,)
                for query in (
                    "SELECT * FROM modkit_events.schema_versions",
                    "INSERT INTO modkit_events.schema_versions DEFAULT VALUES",
                    "SELECT work_id FROM modkit_events.work",
                    "CREATE TABLE modkit_events.ci_forbidden(value integer)",
                    "SELECT modkit_events._utf8_valid(''::bytea,1,false)",
                    "SET ROLE modkit_owner",
                    "SET ROLE modkit_ci_bootstrap",
                ):
                    denied(connection, psycopg, query)
                if role == "modkit_operator":
                    denied(connection, psycopg, "SELECT * FROM modkit_events.e14()")
                else:
                    assert (
                        len(connection.execute("SELECT * FROM modkit_events.e14()").fetchall()) == 1
                    )
        print("PASS restricted-role authorization:", role)


def installation_snapshot(psycopg):
    """Read the installation identity from a separate unprivileged connection."""
    with psycopg.connect(**connection_options("modkit_ci_owner_login")) as observer:
        with observer.transaction():
            selected_role(observer, psycopg, "modkit_ci_owner_login")
            schema = observer.execute(
                "SELECT oid,nspowner,nspacl::text FROM pg_namespace WHERE nspname='modkit_events'"
            ).fetchone()
            if schema is None:
                return None
            relations = observer.execute(
                "SELECT oid,relname,relowner,relacl::text FROM pg_class WHERE relnamespace='modkit_events'::regnamespace ORDER BY oid"
            ).fetchall()
            functions = observer.execute(
                "SELECT oid,proname,proowner,proacl::text FROM pg_proc WHERE pronamespace='modkit_events'::regnamespace ORDER BY oid"
            ).fetchall()
            receipts = observer.execute(
                "SELECT * FROM modkit_events.schema_versions ORDER BY component"
            ).fetchall()
            return schema, relations, functions, receipts


def preflight_refusal(psycopg, initial, *, login, select, present):
    before = installation_snapshot(psycopg)
    assert (before is not None) is present, "unexpected fixture state before rejection"
    with psycopg.connect(**connection_options(login)) as connection:
        try:
            with connection.transaction():
                if select:
                    selected_role(connection, psycopg, login)
                connection.execute(initial, prepare=False)
                raise AssertionError("invalid installation unexpectedly succeeded")
        except psycopg.Error as error:
            assert error.sqlstate == "PZ011", error.sqlstate
            assert error.diag.message_primary == "invalid installation ownership or target"
    # The failed transaction has exited and acknowledged rollback before this read.
    assert installation_snapshot(psycopg) == before, "fixture changed after rejected installation"
    print("PASS installation preflight refusal:", login, "selected", select, "existing", present)


def require_native_driver(driver):
    if (
        driver.__version__ != "3.3.8"
        or driver.pq.__impl__ != "binary"
        or driver.pq.version() != 180006
    ):
        raise ValueError("unexpected native driver profile")


def native_transactions(psycopg):
    """Exercise the installed managed runtime against this job's fresh schema."""
    from modkit_events.persistence import managed_lifecycle as managed
    from modkit_events.persistence import native_execution as issuer
    from modkit_events.persistence import native_sync as native
    from modkit_events.persistence.catalog import get_statement
    from modkit_events.persistence.ledger import ExecutionLedger

    ledger = ExecutionLedger()
    managed.configure_managed_registry(
        limits=managed.LifecycleLimits(
            retained_cells=1,
            admitted_live=1,
            checkouts=1,
            roots=1,
            roots_per_checkout=1,
            executions=1,
            preparations=1,
            preparations_per_execution=1,
            prepare_bytes=4096,
            prepare_bytes_per_execution=4096,
            results=1,
            results_per_ticket=1,
            result_bytes=5252364,
            result_bytes_per_ticket=5252364,
            cleanup_bundles=1,
            cleanup_bytes=4096,
            construction_slots=2,
        ),
        execution_ledger=ledger,
    )
    execution = managed.reserve_execution(ledger)
    login = "modkit_ci_runtime_login"
    options = connection_options(login)
    options["autocommit"] = False
    connection = native.ManagedConnection.connect(execution_ledger=ledger, **options)
    checkout = native.attach_native(connection, execution, execution_ledger=ledger)
    xids = set()
    for commit in (False, True):
        root = native.start_root(checkout, execution_ledger=ledger)
        selected_role(connection, psycopg, login)
        xid = int(connection.execute("SELECT pg_current_xact_id()::text").fetchone()[0])
        xids.add(xid)
        for key, params, expected, size in (
            ("E14", (), xid, 64),
            ("E28", (b"ci-missing-event",), None, 4194304),
        ):
            preparation = issuer.prepare(
                execution, get_statement(key), params, execution_ledger=ledger, capacity=4096
            )
            ticket = managed.admit(root, preparation, execution_ledger=ledger)
            result = managed.reserve_result(ticket, size, execution_ledger=ledger)
            issuer.execute(ticket, result, execution_ledger=ledger)
            assert managed.read_result(result, execution_ledger=ledger) == expected
            managed.release_result(result, execution_ledger=ledger)
            managed.release_ticket(ticket, execution_ledger=ledger)
            managed.release_preparation(preparation, execution_ledger=ledger)
        if commit:
            receipt = native.commit(root, execution_ledger=ledger)
            outcome = managed.acknowledge_commit_result(receipt, execution_ledger=ledger)
            assert outcome is managed.CommitOutcome.COMMITTED
        else:
            receipt = native.rollback(root, execution_ledger=ledger)
            managed.acknowledge_root_end(receipt, execution_ledger=ledger)
        managed.release_root(root, execution_ledger=ledger)
    assert len(xids) == 2
    managed.retire(checkout, execution_ledger=ledger)
    intent = managed.prepare_cleanup(checkout, execution_ledger=ledger)
    bundle = managed.reserve_cleanup(intent, 4096, execution_ledger=ledger)
    permit = managed.pin_cleanup(bundle, execution_ledger=ledger)
    receipt = native.close(permit, execution_ledger=ledger)
    managed.acknowledge_physical_close(receipt, execution_ledger=ledger)
    assert connection.closed
    managed.release_cleanup(bundle, execution_ledger=ledger)
    managed.detach_terminal(checkout, execution_ledger=ledger)
    managed.dispose_execution(execution, execution_ledger=ledger)
    assert not any(managed.capacity_snapshot(execution_ledger=ledger).values())
    assert not ledger.uncertainty.present
    print("PASS native E14 and absent E28, rollback, commit and physical close")


def check_recovered_page(page, work_id, revision, dispatch_id):
    assert page.visited == 1 and page.next_cursor == work_id and not page.pass_exhausted
    (item,) = page.items
    assert item.work_id == work_id and item.ownership_revision == revision
    assert item.token is None and item.lease_until is None
    assert item.dispatch_id == dispatch_id
    assert (item.state, item.attempt_count) == (
        ("queued", 0) if dispatch_id is None else ("held", 1)
    )


@contextmanager
def fixture_transaction(psycopg, login):
    with psycopg.connect(**connection_options(login)) as connection:
        with connection.transaction():
            selected_role(connection, psycopg, login)
            yield connection


def seed_job(psycopg, work_id):
    """Create one valid synthetic job without importing the Workers distribution."""
    from datetime import datetime, timezone

    from modkit_events.persistence import bindings, models
    from modkit_events.persistence.scope import Scope, canonical_scope

    available = datetime(2020, 1, 1, tzinfo=timezone.utc)
    scope = models.ScopeEvidence(
        canonical_version=1,
        canonical=canonical_scope(Scope("app")),
        application=b"app",
        tenant=None,
        owner=None,
    )
    identity = models.WorkIdentity(
        work_id=work_id,
        kind=models.WorkKind.JOB,
        subscription_id=None,
        namespace="jobs",
        command_type="run",
        scope=scope,
        idempotency_key=None,
    )
    material = models.ProtectedBindingInput(
        material_state=models.MaterialState.ABSENT,
        codec=None,
        key_version=None,
        expires_at=None,
        cleanup_policy=models.CleanupPolicy.RETAIN,
        sidecar=None,
        reference=None,
        content_binding=b"",
        recovery_metadata=b"",
        projection_metadata={},
    )
    job = models.AdmissionInput(
        identity=identity,
        schema_version=1,
        semantic_input=bindings.canonical_json({}),
        replay_input=b"{}",
        protected_binding=bindings.canonical_protected_binding(material).content,
        replay_policy=models.ReplayPolicy.DISABLED,
        max_attempts=3,
        deadline=None,
        original_available_at=available,
    )
    with fixture_transaction(psycopg, "modkit_ci_owner_login") as owner:
        owner.execute(
            """INSERT INTO modkit_events.work
              (work_id,kind,namespace,command_type,schema_version_decimal,runnable_version,
               canonical_version,scope_evidence,scope_application,intent_evidence,semantic_input,
               replay_input,protected_binding,replay_policy,max_attempts,original_available_at,
               state,cancellation_requested,ownership_revision,available_at,cycle,attempt_count,
               created_at,updated_at)
             VALUES (%s,'job','jobs','run','1',1,1,%s,'app',%s,%s,%s,%s,'disabled',3,%s,
                     'queued',false,0,%s,1,0,now(),now())""",
            (
                work_id,
                scope.canonical,
                bindings.canonical_intent(job).content,
                job.semantic_input,
                job.replay_input,
                job.protected_binding,
                available,
                available,
            ),
        )
        owner.execute(
            """INSERT INTO modkit_events.job_payloads
              (job_work_id,job_application,job_protected_binding,job_semantic_input,material_state,
               protected_recovery_metadata,protected_cleanup_policy,projection_metadata)
             VALUES (%s,'app',%s,%s,'absent','','retain',%s)""",
            (work_id, job.protected_binding, job.semantic_input, bindings.canonical_json({})),
        )
        owner.execute(
            """INSERT INTO modkit_events.work_history
              (work_id,cycle,attempt,transition,reason,ownership_revision,evidence,recorded_at)
             VALUES (%s,1,0,'intake_runnable','intake_runnable',0,'',now())""",
            (work_id,),
        )


def acquire_job(psycopg, work_id, dispatch_id):
    with fixture_transaction(psycopg, "modkit_ci_runtime_login") as runtime:
        (claim,) = runtime.execute(
            """SELECT work_id,token,ownership_revision,cycle,attempt_count,lease_until
               FROM modkit_events.e04('jobs','job',ARRAY['run']::bytea[],ARRAY[1],
                                      1,3::float8,NULL,128) WHERE record_type='item'"""
        ).fetchall()
        assert claim[0] == work_id and claim[4] == 0
        if dispatch_id is not None:
            assert runtime.execute(
                """SELECT * FROM modkit_events.e06(%s,%s,%s,%s,%s,%s,'effect','request',NULL)""",
                (*claim[:5], dispatch_id),
            ).fetchone() == (1,)
    # Wait on the server's clock, without directly editing a lease or its evidence.
    with fixture_transaction(psycopg, "modkit_ci_operator_login") as observer:
        observer.execute(
            "SELECT pg_sleep(GREATEST(0,extract(epoch FROM %s-clock_timestamp())))",
            (claim[5],),
        )
        assert observer.execute("SELECT clock_timestamp()>=%s", (claim[5],)).fetchone() == (True,)
    return claim[:4] + (int(dispatch_id is not None),)


def stale_renewal(psycopg, fence):
    with fixture_transaction(psycopg, "modkit_ci_runtime_login") as runtime:
        try:
            with runtime.transaction():
                runtime.execute("SELECT * FROM modkit_events.e05(%s,%s,%s,%s,%s,60::float8)", fence)
                raise AssertionError("expired owner renewed a stale lease")
        except psycopg.Error as error:
            assert error.sqlstate == "PZ003", error.sqlstate


def observe_job(psycopg, work_id):
    with fixture_transaction(psycopg, "modkit_ci_operator_login") as observer:
        state = observer.execute(
            "SELECT state,ownership_revision,token,dispatch_id FROM modkit_events.e15(%s)",
            (work_id,),
        ).fetchone()
        history = observer.execute(
            """SELECT transition,ownership_revision FROM modkit_events.e19(%s,0,32)
                WHERE transition IN ('recover_claim','recover_dispatched') ORDER BY history_id""",
            (work_id,),
        ).fetchall()
        attempts = observer.execute(
            """SELECT dispatch_id,effect_id,request_evidence,outcome,evidence
                 FROM modkit_events.e21(%s,0,0,32)""",
            (work_id,),
        ).fetchall()
    return state, history, attempts


def commit_without_ack(psycopg, native, root, checkout, ledger):
    """Hide one real COMMIT result at the driver boundary, then prove fail-stop."""
    from unittest.mock import patch

    from modkit_events.persistence.errors import ErrorCode, PersistenceError

    execute = psycopg.Cursor.execute

    class LostAcknowledgement(Exception):
        pass

    def lose_ack(cursor, query, *args, **kwargs):
        assert query == "COMMIT"
        execute(cursor, query, *args, **kwargs)
        assert cursor.statusmessage == "COMMIT"
        raise LostAcknowledgement

    with patch.object(psycopg.Cursor, "execute", lose_ack):
        try:
            native.commit(root, execution_ledger=ledger)
            raise AssertionError("missing acknowledgement was treated as confirmed")
        except LostAcknowledgement:
            pass
    assert ErrorCode.OUTCOME_UNKNOWN in ledger.uncertainty.categories
    try:
        native.start_root(checkout, execution_ledger=ledger)
        raise AssertionError("uncertain checkout was reused")
    except PersistenceError as error:
        assert error.unconfirmed
    # No cleanup or retry on this stopped ledger. The disposable process exits.


def native_recovery(psycopg):
    from uuid import uuid4

    from modkit_events.persistence import managed_lifecycle as managed
    from modkit_events.persistence import native_execution as issuer
    from modkit_events.persistence import native_sync as native
    from modkit_events.persistence.ledger import ExecutionLedger

    work_id, dispatch_id = uuid4(), uuid4()
    seed_job(psycopg, work_id)
    original = acquire_job(psycopg, work_id, None)
    stale_renewal(psycopg, original)
    assert original[2] == 1
    claimed = (("claimed", 1, original[1], None), [], [])
    assert observe_job(psycopg, work_id) == claimed

    ledger = ExecutionLedger()
    execution = managed.reserve_execution(ledger)
    login = "modkit_ci_reconciler_login"
    options = connection_options(login)
    options["autocommit"] = False
    connection = native.ManagedConnection.connect(execution_ledger=ledger, **options)
    checkout = native.attach_native(connection, execution, execution_ledger=ledger)

    def recover(revision, dispatch):
        root = native.start_root(checkout, execution_ledger=ledger)
        selected_role(connection, psycopg, login)
        prep = issuer.prepare_recovery(
            execution,
            execution_ledger=ledger,
            capacity=761,
            namespace=b"jobs",
            kind="job",
            limit=1,
            scan_after=None,
            discovery_budget=128,
        )
        ticket = managed.admit(root, prep, execution_ledger=ledger)
        capacity = managed.result_capacity(ticket, execution_ledger=ledger)
        result = managed.reserve_result(ticket, capacity, execution_ledger=ledger)
        issuer.execute(ticket, result, execution_ledger=ledger)
        check_recovered_page(
            managed.read_result(result, execution_ledger=ledger), work_id, revision, dispatch
        )
        managed.release_result(result, execution_ledger=ledger)
        managed.release_ticket(ticket, execution_ledger=ledger)
        managed.release_preparation(prep, execution_ledger=ledger)
        return root

    root = recover(2, None)
    assert observe_job(psycopg, work_id) == claimed
    with fixture_transaction(psycopg, login) as rival:
        assert rival.execute(
            """SELECT record_type,visited,next_cursor,pass_exhausted
                FROM modkit_events.e13('jobs','job',1,NULL,128)"""
        ).fetchall() == [("header", 1, work_id, True)]
    receipt = native.rollback(root, execution_ledger=ledger)
    managed.acknowledge_root_end(receipt, execution_ledger=ledger)
    managed.release_root(root, execution_ledger=ledger)
    assert observe_job(psycopg, work_id) == claimed

    root = recover(2, None)
    receipt = native.commit(root, execution_ledger=ledger)
    outcome = managed.acknowledge_commit_result(receipt, execution_ledger=ledger)
    assert outcome is managed.CommitOutcome.COMMITTED
    managed.release_root(root, execution_ledger=ledger)
    assert observe_job(psycopg, work_id) == (("queued", 2, None, None), [("recover_claim", 2)], [])
    successor = acquire_job(psycopg, work_id, dispatch_id)
    assert successor[2] == 3 and successor[1] != original[1]
    stale_renewal(psycopg, original)
    stale_renewal(psycopg, successor)
    running = observe_job(psycopg, work_id)
    assert running[0] == ("running", 3, successor[1], dispatch_id)
    root = recover(4, dispatch_id)
    assert observe_job(psycopg, work_id) == running
    commit_without_ack(psycopg, native, root, checkout, ledger)
    assert observe_job(psycopg, work_id) == (
        ("held", 4, None, dispatch_id),
        [("recover_claim", 2), ("recover_dispatched", 4)],
        [(dispatch_id, b"effect", b"request", "uncertain", b"")],
    )
    print("PASS E13 concurrent recovery, stale fences, durable held evidence and lost commit ACK")


def main():
    require_ci_environment(os.environ)
    if (
        len(sys.argv) != 1
        or not sys.flags.isolated
        or sys.flags.optimize
        or sys.platform != "linux"
        or tuple(sys.version_info[:3]) != (3, 13, 5)
    ):
        raise ValueError("isolated non-optimized Linux Python 3.13.5 without arguments required")
    import psycopg

    import modkit_events
    from modkit_events.persistence.migrations import manifest, read_owner_receipt, read_sql

    prefix = Path(sys.prefix).resolve()
    origin = Path(modkit_events.__file__).resolve()
    if sys.prefix == sys.base_prefix or not origin.is_relative_to(prefix):
        raise ValueError("fresh outside-checkout installed package required")
    assert importlib.metadata.version("modkit-events") == "0.2.1"
    require_native_driver(psycopg)
    (migration,) = manifest()
    initial, grants = (read_sql(migration, item) for item in migration.resources)
    assert migration.resources[0].path.endswith("0001_initial.sql")
    assert migration.resources[1].path.endswith("grants_runtime.sql")
    receipt = read_owner_receipt(migration)
    bootstrap(psycopg)
    preflight_refusal(psycopg, initial, login="modkit_ci_owner_login", select=False, present=False)
    preflight_refusal(psycopg, initial, login="modkit_ci_runtime_login", select=True, present=False)
    # This is an intentional rollback test followed by a fresh acknowledged commit.
    # Any unexpected error stops the job; it is never retried or repaired in-place.
    with psycopg.connect(**connection_options("modkit_ci_owner_login")) as connection:
        try:
            with connection.transaction():
                install(connection, psycopg, migration, initial, grants, receipt)
                raise RollbackProbe
        except RollbackProbe:
            pass
        assert connection.execute("SELECT to_regnamespace('modkit_events')").fetchone() == (None,)
        print("PASS installation, exact catalog ABI and receipt rolled back completely")
        with connection.transaction():
            values = install(connection, psycopg, migration, initial, grants, receipt)
            with psycopg.connect(**connection_options("modkit_ci_owner_login")) as observer:
                assert observer.execute("SELECT to_regnamespace('modkit_events')").fetchone() == (
                    None,
                )
            try:
                with connection.transaction():
                    with psycopg.RawCursor(connection) as cursor:
                        cursor.execute(receipt, values)
                    raise AssertionError("duplicate receipt unexpectedly succeeded")
            except psycopg.errors.UniqueViolation:
                pass
            assert connection.execute(
                "SELECT count(*) FROM modkit_events.schema_versions"
            ).fetchone() == (1,)
        print("PASS installation, complete grants and six-bind receipt committed")
    preflight_refusal(psycopg, initial, login="modkit_ci_owner_login", select=True, present=True)
    restricted_checks(psycopg, values)
    native_transactions(psycopg)
    native_recovery(psycopg)
    print(
        "PASS synthetic installed-wheel PostgreSQL checks; migration:", migration.migration_digest
    )
    print("Not full native recovery, fault, deployment or release qualification.")


if __name__ == "__main__":
    main()
