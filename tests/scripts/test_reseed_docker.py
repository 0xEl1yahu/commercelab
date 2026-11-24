"""The one-off Compose reseed script: syntax, --dry-run, and its refusals. Never touches Docker."""

import os
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "reseed_docker.sh"


def run(*args: str, stdin: str = "", env_extra: dict[str, str] | None = None):
    env = {k: v for k, v in os.environ.items() if not k.startswith("COMMERCE_")}
    env.update(env_extra or {})
    return subprocess.run(
        ["bash", str(SCRIPT), *args], input=stdin, capture_output=True, text=True, check=False,
        cwd=REPO, env=env, timeout=30,
    )


def test_script_is_valid_bash():
    assert subprocess.run(["bash", "-n", str(SCRIPT)], check=False).returncode == 0


def test_dry_run_prints_the_steps_and_touches_nothing():
    result = run("--dry-run", "--admin", "owner")
    assert result.returncode == 0, result.stderr
    for step in ("roles.sql", "scripts.reset_db", "create-admin", "pg_dump", "pg_restore",
                 "docker compose stop web api", "docker compose up -d api web"):
        assert step in result.stdout


def test_requires_an_admin_username():
    result = run("--dry-run")
    assert result.returncode != 0
    assert "--admin" in result.stderr


def test_refuses_without_the_database_passwords():
    result = run("--admin", "owner", stdin="replace\n")
    assert result.returncode != 0
    assert "COMMERCE_API_DB_PASSWORD" in result.stderr


def test_refuses_without_the_confirmation_word():
    result = run("--admin", "owner", stdin="no\n", env_extra={
        "COMMERCE_API_DB_PASSWORD": "x", "COMMERCE_AUTH_DB_PASSWORD": "y",
        "COMMERCE_DB_PASSWORD": "z"})
    assert result.returncode != 0
