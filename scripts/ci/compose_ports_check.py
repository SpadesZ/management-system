#!/usr/bin/env python3
# File Path: scripts/ci/compose_ports_check.py
# Timestamp: 2026-12-20T12:00:00+08:00
# Version: v0.1
#
# MS-BE-045 (SAI-MS v1.2.0-rc.3, plan section 25.9 M1 "fix first": compose port binding), static check.
# For every compose file tracked in the repository, `docker compose config --format json` must show:
#   1. with no environment variables and an empty .env: every published port binds 127.0.0.1 or ::1;
#   2. with the documented .env.example as .env: the same;
#   3. with COMPOSE_BIND_ADDRESS=0.0.0.0: PostgreSQL and Redis still bind 127.0.0.1 or ::1.
# `--self-test` proves the check can fail: it writes mutated copies (a port without an address, a
# PostgreSQL port that follows COMPOSE_BIND_ADDRESS) and requires the check to reject each of them.
# Needs only the docker compose CLI; it builds and starts nothing.

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LOOPBACK = {"127.0.0.1", "::1"}
COMPOSE_NAME = re.compile(r"(^|/)(docker-)?compose(\.[^/]*)?\.ya?ml$")
DATA_STORES = ("postgres", "redis")


def tracked_compose_files() -> list[Path]:
    out = subprocess.run(["git", "-C", str(ROOT), "ls-files"], check=True, capture_output=True, text=True).stdout
    return [ROOT / name for name in out.splitlines() if COMPOSE_NAME.search(name)]


def compose_config(compose_file: Path, env_text: str, extra_env: dict[str, str]) -> dict:
    with tempfile.TemporaryDirectory() as project:
        Path(project, ".env").write_text(env_text, encoding="utf-8")
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": os.environ.get("HOME", project)}
        if "DOCKER_HOST" in os.environ:
            env["DOCKER_HOST"] = os.environ["DOCKER_HOST"]
        env.update(extra_env)
        result = subprocess.run(
            [
                "docker", "compose", "-f", str(compose_file), "--project-directory", project,
                "--env-file", str(Path(project, ".env")), "config", "--format", "json",
            ],
            capture_output=True, text=True, env=env, check=False,
        )
        if result.returncode != 0:
            raise RuntimeError(f"docker compose config failed for {compose_file}: {result.stderr.strip()}")
        return json.loads(result.stdout)


def is_data_store(name: str, service: dict) -> bool:
    image = str(service.get("image") or "").lower()
    return any(store in name.lower() or image.split("/")[-1].startswith(store) for store in DATA_STORES)


def published_ports(config: dict) -> list[tuple[str, dict, str]]:
    rows = []
    for name, service in sorted(config.get("services", {}).items()):
        for port in service.get("ports") or []:
            rows.append((name, service, str(port.get("host_ip") or "")))
    return rows


def problems_for(compose_file: Path) -> list[str]:
    problems: list[str] = []
    example = (ROOT / ".env.example").read_text(encoding="utf-8") if (ROOT / ".env.example").exists() else ""
    scenarios = [
        ("no variables, empty .env", "", {}, lambda name, svc: True),
        (".env.example as .env", example, {}, lambda name, svc: True),
        ("COMPOSE_BIND_ADDRESS=0.0.0.0", "", {"COMPOSE_BIND_ADDRESS": "0.0.0.0"}, is_data_store),
    ]
    for label, env_text, extra_env, must_be_loopback in scenarios:
        config = compose_config(compose_file, env_text, extra_env)
        rows = published_ports(config)
        print(f"{compose_file.relative_to(ROOT) if compose_file.is_relative_to(ROOT) else compose_file.name}"
              f" [{label}]: " + ", ".join(f"{name}={host_ip or '<any>'}" for name, _, host_ip in rows))
        for name, service, host_ip in rows:
            if must_be_loopback(name, service) and host_ip not in LOOPBACK:
                problems.append(f"{compose_file.name} [{label}]: service {name} publishes on '{host_ip or '<any>'}'")
    # The main compose file must still contain both data stores, so rule 3 cannot pass by checking nothing.
    if compose_file.name == "docker-compose.yml":
        services = config.get("services", {})
        for store in DATA_STORES:
            if not any(store in name.lower() or str(svc.get("image") or "").lower().split("/")[-1].startswith(store)
                       for name, svc in services.items()):
                problems.append(f"{compose_file.name}: no {store} service found, rule 3 checked nothing for it")
    return problems


def check(files: list[Path]) -> list[str]:
    if not files:
        return ["no compose file found"]
    problems: list[str] = []
    for compose_file in files:
        problems.extend(problems_for(compose_file))
    return problems


def self_test() -> int:
    source = ROOT / "docker-compose.yml"
    text = source.read_text(encoding="utf-8")
    mutations = {
        "backend port without an address": text.replace(
            '"${COMPOSE_BIND_ADDRESS:-127.0.0.1}:18001:8000"', '"18001:8000"'
        ),
        "postgres port follows COMPOSE_BIND_ADDRESS": text.replace(
            '"127.0.0.1:5432:5432"', '"${COMPOSE_BIND_ADDRESS:-127.0.0.1}:5432:5432"'
        ),
        "redis on every interface": text.replace('"127.0.0.1:6380:6379"', '"0.0.0.0:6380:6379"'),
        "frontend default is 0.0.0.0": text.replace(
            '"${COMPOSE_BIND_ADDRESS:-127.0.0.1}:5173:5173"', '"${COMPOSE_BIND_ADDRESS:-0.0.0.0}:5173:5173"'
        ),
    }
    failures = 0
    if check([source]):
        print("self-test: the unmodified compose file must pass first", file=sys.stderr)
        return 1
    with tempfile.TemporaryDirectory() as tmp:
        for label, mutated in mutations.items():
            if mutated == text:
                print(f"self-test: mutation '{label}' did not apply (compose file changed?)", file=sys.stderr)
                failures += 1
                continue
            target = Path(tmp, "docker-compose.yml")
            target.write_text(mutated, encoding="utf-8")
            found = check([target])
            if found:
                print(f"self-test: '{label}' rejected as expected: {found[0]}")
            else:
                print(f"self-test: '{label}' was NOT rejected", file=sys.stderr)
                failures += 1
    return 1 if failures else 0


def main(argv: list[str]) -> int:
    if shutil.which("docker") is None:
        print("docker CLI not found", file=sys.stderr)
        return 2
    if argv[1:] == ["--self-test"]:
        return self_test()
    problems = check(tracked_compose_files())
    for problem in problems:
        print(problem, file=sys.stderr)
    print("compose port binding check " + ("FAILED" if problems else "passed"))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
