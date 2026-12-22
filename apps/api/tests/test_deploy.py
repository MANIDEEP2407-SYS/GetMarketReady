"""Milestone 9: the deployment files agree with the application.

These read the files. Building the images and starting them is the CI job "Production images".
"""

import ipaddress
import re
from pathlib import Path

import pytest
import yaml

from vibe_audit.core.crypto import new_key
from vibe_audit.core.settings import Settings

ROOT = Path(__file__).parents[3]
COMPOSE = yaml.safe_load((ROOT / "deploy/docker-compose.yml").read_text(encoding="utf-8"))
SERVICES = COMPOSE["services"]
OURS = ("api", "worker", "migrate", "ops")
EXAMPLE = (ROOT / "deploy/production.env.example").read_text(encoding="utf-8")


def example(*, optional=False):
    pattern = r"^(?:# )?([A-Z][A-Z0-9_]+)=(.*)$" if optional else r"^([A-Z][A-Z0-9_]+)=(.*)$"
    return dict(re.findall(pattern, EXAMPLE, re.M))


def test_every_setting_named_in_the_files_exists():
    names = {k for k in example(optional=True) if k.startswith("VIBE_")}
    names |= {k for s in OURS for k in SERVICES[s]["environment"]}
    known = {f"VIBE_{name.upper()}" for name in Settings.model_fields}
    assert names - known == {"VIBE_DOMAIN"}  # used by the compose file and the proxy


def test_the_documented_defaults_are_the_real_ones():
    quotas = {k: v for k, v in example(optional=True).items() if k.startswith("VIBE_QUOTA_")}
    assert len(quotas) == 6
    for name, value in quotas.items():
        assert float(value) == Settings.model_fields[name[5:].lower()].default, name


def test_the_example_is_accepted_once_filled_in(monkeypatch):
    for name, value in (example() | SERVICES["api"]["environment"]).items():
        value = re.sub(r"\$\{VIBE_DOMAIN:\?\}", example()["VIBE_DOMAIN"], value)
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("VIBE_ENCRYPTION_KEYS", f"k1:{new_key()}")
    settings = Settings(_env_file=None)
    assert settings.environment == "production" and settings.secure_cookies
    assert settings.web_url == "https://audit.example.com"
    # Without a key it must not start.
    monkeypatch.setenv("VIBE_ENCRYPTION_KEYS", "")
    with pytest.raises(ValueError, match="encryption_keys"):
        Settings(_env_file=None)


def test_only_the_proxy_is_reachable_and_the_database_is_cut_off():
    assert [name for name, s in SERVICES.items() if "ports" in s] == ["proxy"]
    assert SERVICES["postgres"]["networks"] == ["data"]
    assert COMPOSE["networks"]["data"]["internal"] is True
    assert "data" not in SERVICES["web"]["networks"]


def test_only_the_proxy_is_believed_about_addresses():
    proxy = SERVICES["proxy"]["networks"]["front"]["ipv4_address"]
    [trusted] = re.findall(r"--forwarded-allow-ips (\S+)", SERVICES["api"]["command"])
    assert trusted == proxy
    [pool] = COMPOSE["networks"]["front"]["ipam"]["config"]
    assert ipaddress.ip_address(proxy) in ipaddress.ip_network(pool["subnet"])
    assert ipaddress.ip_address(proxy) not in ipaddress.ip_network(pool["ip_range"])


def test_our_containers_have_no_privileges():
    for name in OURS:
        service = SERVICES[name]
        assert service["cap_drop"] == ["ALL"] and service["read_only"] is True, name
        assert "no-new-privileges:true" in service["security_opt"], name
    for app, user in (("api", "vibe"), ("web", "node")):
        lines = (ROOT / f"apps/{app}/Dockerfile").read_text(encoding="utf-8").splitlines()
        assert [line for line in lines if line.startswith("USER ")] == [f"USER {user}"]


def test_connections_fit_the_database():
    [workers] = re.findall(r"--workers (\d+)", SERVICES["api"]["command"])
    processes = int(workers) + 3  # worker, migrate and one operator command
    assert processes * Settings.model_fields["database_pool_size"].default < 100


def test_secrets_stay_out_of_git_and_out_of_the_images():
    ignored = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert "deploy/production.env" in ignored and "deploy/backups/" in ignored
    for app in ("api", "web"):
        lines = (ROOT / f"apps/{app}/.dockerignore").read_text(encoding="utf-8").splitlines()
        assert ".env*" in lines
