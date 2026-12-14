"""Post-deploy check that the API role cannot write what only the dream job may write.

Migration 14 revoked UPDATE on project_profile_entries.confidence and source_session_ids,
and migration 16 replaced the absorb function that took both as arguments. Run after
`supabase db push`; it exits 1 and names every grant that is still in place.

    uv run python -m scripts.check_deploy_grants   # reads SOMNIA_SERVICE_DATABASE_URL
"""

import argparse
import os
import sys

import psycopg
from psycopg import Connection

API_ROLE = "somnia_api"
REVOKED_COLUMNS = ("confidence", "source_session_ids")
RETIRED_FUNCTIONS = ("public.somnia_absorb_learnings(uuid, real, uuid[])",)


def find_violations(conn: Connection[tuple[object, ...]]) -> list[str]:
    """One message per problem, empty when the deploy is safe: a role the API role is a
    member of (itself included) that can still UPDATE a revoked project_profile_entries
    column, or a retired function that still exists."""
    # somnia_api is NOINHERIT and reaches the tables through `set role authenticated`, so
    # the check covers every role it can become, itself included.
    roles = [
        str(row[0])
        for row in conn.execute(
            "select rolname from pg_roles where pg_has_role(%s, oid, 'MEMBER') order by rolname",
            (API_ROLE,),
        ).fetchall()
    ]
    violations: list[str] = []
    for role in roles:
        for column in REVOKED_COLUMNS:
            row = conn.execute(
                "select has_column_privilege(%s, 'public.project_profile_entries', %s, 'UPDATE')",
                (role, column),
            ).fetchone()
            if row is None or row[0] is not False:
                violations.append(f"{role} can still UPDATE project_profile_entries.{column}")
    for signature in RETIRED_FUNCTIONS:
        row = conn.execute("select to_regprocedure(%s) is not null", (signature,)).fetchone()
        if row is None or row[0] is not False:
            violations.append(f"{signature} still exists")
    return violations


def main() -> None:
    """Connect with the service database URL from the environment and exit non-zero on
    any violation."""
    parser = argparse.ArgumentParser(prog="check-deploy-grants")
    parser.add_argument("--database-env", default="SOMNIA_SERVICE_DATABASE_URL")
    args = parser.parse_args()
    url = os.environ.get(args.database_env)
    if not url:
        sys.exit(f"DEPLOY CHECK FAILED: {args.database_env} is not set")
    with psycopg.connect(url, autocommit=True, connect_timeout=8) as conn:
        violations = find_violations(conn)
    for violation in violations:
        print(f"DEPLOY CHECK FAILED: {violation}", file=sys.stderr)
    if violations:
        sys.exit(1)
    print("deploy check ok: column revokes and retired functions are in place")


if __name__ == "__main__":
    main()
