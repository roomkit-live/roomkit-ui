"""Root certificates when this Python's OpenSSL finds none (the macOS build)."""

import ssl

import certifi
import pytest

from roomkit_assistant import ca_bundle, cli_exec


def _paths(cafile=None, capath=None):
    # What python.org's macOS Python reports on a Mac without its framework.
    return ssl.DefaultVerifyPaths(
        cafile,
        capath,
        "SSL_CERT_FILE",
        "/Library/Frameworks/Python.framework/Versions/3.12/etc/openssl/cert.pem",
        "SSL_CERT_DIR",
        "/Library/Frameworks/Python.framework/Versions/3.12/etc/openssl/certs",
    )


@pytest.fixture(autouse=True)
def _nothing_applied(monkeypatch):
    monkeypatch.setattr(ca_bundle, "_applied", None)


def test_no_store_verifies_against_certifi():
    environ: dict[str, str] = {}

    assert ca_bundle.apply(_paths(), environ) == certifi.where()
    assert environ == {"SSL_CERT_FILE": certifi.where()}
    assert ca_bundle.applied() == certifi.where()


@pytest.mark.parametrize(
    "paths",
    [_paths(cafile="/etc/ssl/cert.pem"), _paths(capath="/etc/ssl/certs")],
    ids=["file", "folder"],
)
def test_a_store_openssl_finds_is_kept(paths):
    environ: dict[str, str] = {}

    assert ca_bundle.apply(paths, environ) is None
    assert environ == {}
    assert ca_bundle.applied() is None


@pytest.mark.parametrize("name", ["SSL_CERT_FILE", "SSL_CERT_DIR"])
def test_the_users_own_choice_stays(name):
    # Even one OpenSSL cannot open: the user asked for it.
    environ = {name: "/corp/roots.pem"}

    assert ca_bundle.apply(_paths(), environ) is None
    assert environ == {name: "/corp/roots.pem"}


def test_a_child_gets_the_environment_it_would_have_had(monkeypatch):
    # setenv first, so monkeypatch restores the variable apply() writes.
    monkeypatch.setenv("SSL_CERT_FILE", "")
    monkeypatch.delenv("SSL_CERT_FILE")
    ca_bundle.apply(_paths())

    assert ca_bundle.applied() is not None
    assert "SSL_CERT_FILE" not in cli_exec.child_env()


def test_a_child_keeps_the_users_ca_file(monkeypatch):
    monkeypatch.setattr(ca_bundle, "_applied", ("SSL_CERT_FILE", certifi.where()))
    monkeypatch.setenv("SSL_CERT_FILE", "/corp/roots.pem")

    assert cli_exec.child_env()["SSL_CERT_FILE"] == "/corp/roots.pem"


def test_openssl_reads_the_variable_on_each_new_context(monkeypatch, tmp_path):
    # Why setting it at startup is enough: urllib and websockets build their
    # context per connection, and OpenSSL reads the variable then.
    monkeypatch.setenv("SSL_CERT_FILE", str(tmp_path / "none.pem"))
    monkeypatch.setenv("SSL_CERT_DIR", str(tmp_path / "none"))
    assert ssl.create_default_context().cert_store_stats()["x509_ca"] == 0

    monkeypatch.setenv("SSL_CERT_FILE", certifi.where())
    assert ssl.create_default_context().cert_store_stats()["x509_ca"] > 0
