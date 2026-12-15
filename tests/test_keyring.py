import json
import logging
import os

import pytest
from pytest_mock import MockerFixture

from mano import load_keyring
from mano.mano import ENV_KEYS, KeyringError, LEGACY_ENV_KEYS
from mano.messages import LEGACY_CREDENTIALS_WARNING_MSG


DIR = os.path.dirname(__file__)



# The encrypted keyring file is the main way users store their credentials, so a correct passphrase
# must return them intact.
def test_keyring_loads_from_encrypted_file(keyring: dict[str, str]):
    _environ = dict(os.environ)
    try:
        os.environ["NRG_KEYRING_PASS"] = "foobar"
        f = os.path.join(DIR, "keyring.enc")
        ans = load_keyring("beiwe.onnela", keyring_file=f)
        assert ans == keyring
    finally:
        os.environ.clear()
        os.environ.update(_environ)


# Users who skip both keyring and env vars need an error that says which variables are missing.
def test_keyring_empty_environment():
    _environ = dict(os.environ)
    try:
        for k in ENV_KEYS + LEGACY_ENV_KEYS:
            if k in os.environ:
                del os.environ[k]
        with pytest.raises(KeyringError, match=r".*environment variable\(s\) not found:.*"):
            _ = load_keyring(None)
    finally:
        os.environ.clear()
        os.environ.update(_environ)


# Empty variables are a common setup mistake, and need a different message from missing ones.
def test_keyring_empty_string_environment_all():
    _environ = dict(os.environ)
    try:
        for k in ENV_KEYS:
            os.environ[k] = ""
        with pytest.raises(KeyringError, match=".*are present but empty.$"):
            _ = load_keyring(None)
    finally:
        os.environ.clear()
        os.environ.update(_environ)


# One blank variable among good ones must still be refused, since the request would fail later with
# a confusing error.
def test_keyring_empty_string_environment_one_by_one():
    _environ = dict(os.environ)
    try:
        for k in ENV_KEYS:
            os.environ[k] = "x"
        for k in ENV_KEYS:
            os.environ[k] = ""
            with pytest.raises(KeyringError):
                _ = load_keyring(None)
            os.environ[k] = "x"
    finally:
        os.environ.clear()
        os.environ.update(_environ)


# A wrong passphrase must raise KeyringError and not return garbage credentials.
def test_keyring_wrong_password():
    _environ = dict(os.environ)
    try:
        os.environ["NRG_KEYRING_PASS"] = "**wrong**"
        f = os.path.join(DIR, "keyring.enc")
        with pytest.raises(KeyringError):
            _ = load_keyring("beiwe.onnela", keyring_file=f)
    finally:
        os.environ.clear()
        os.environ.update(_environ)


# A wrong file path must be reported as a file problem, not mistaken for a bad passphrase.
def test_keyring_missing_file():
    _environ = dict(os.environ)
    try:
        os.environ["NRG_KEYRING_PASS"] = "foobar"
        f = os.path.join(DIR, "no-such-file.enc")
        with pytest.raises(IOError):
            _ = load_keyring("beiwe.onnela", keyring_file=f)
    finally:
        os.environ.clear()
        os.environ.update(_environ)


# Environment variables are the way to supply credentials in CI and containers with no keyring file.
def test_keyring_from_env(keyring: dict[str, str]):
    _environ = dict(os.environ)
    try:
        # make sure legacy variables from the real environment cannot affect this test
        for k in LEGACY_ENV_KEYS:
            os.environ.pop(k, None)
        os.environ["BEIWE_URL"] = keyring["URL"]
        os.environ["BEIWE_ACCESS_KEY"] = keyring["ACCESS_KEY"]
        os.environ["BEIWE_SECRET_KEY"] = keyring["SECRET_KEY"]
        ans = load_keyring(None)
        assert ans == {
            "URL": keyring["URL"], "ACCESS_KEY": keyring["ACCESS_KEY"], "SECRET_KEY": keyring["SECRET_KEY"]
        }
    finally:
        os.environ.clear()
        os.environ.update(_environ)


def test_keyring_prompts_for_passphrase_when_not_provided(mocker: MockerFixture, keyring: dict[str, str]):
    """ When no passphrase is given and NRG_KEYRING_PASS isn't set, fall back to an interactive prompt. """
    _environ = dict(os.environ)
    try:
        os.environ.pop("NRG_KEYRING_PASS", None)
        mock_getpass = mocker.patch("mano.mano.getpass.getpass", return_value="foobar")
        f = os.path.join(DIR, "keyring.enc")
        ans = load_keyring("beiwe.onnela", keyring_file=f)
        assert ans == keyring
        mock_getpass.assert_called_once_with("enter keyring passphrase: ")
    finally:
        os.environ.clear()
        os.environ.update(_environ)


# A partial set of variables must fail instead of producing a half-empty keyring.
def test_keyring_from_env_missing_url_raises(keyring: dict[str, str]):
    _environ = dict(os.environ)
    try:
        os.environ.pop("BEIWE_URL", None)
        os.environ["BEIWE_ACCESS_KEY"] = keyring["ACCESS_KEY"]
        os.environ["BEIWE_SECRET_KEY"] = keyring["SECRET_KEY"]
        with pytest.raises(KeyringError):
            _ = load_keyring(None)
    finally:
        os.environ.clear()
        os.environ.update(_environ)


#
## Legacy USERNAME / PASSWORD handling. These are never required, and warn if present.
#
def _set_required_env(monkeypatch: pytest.MonkeyPatch, keyring: dict[str, str]):
    """ Set only the required environment variables, and clear the legacy ones. """
    for k in LEGACY_ENV_KEYS:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("BEIWE_URL", keyring["URL"])
    monkeypatch.setenv("BEIWE_ACCESS_KEY", keyring["ACCESS_KEY"])
    monkeypatch.setenv("BEIWE_SECRET_KEY", keyring["SECRET_KEY"])


def _legacy_warnings(caplog: pytest.LogCaptureFixture) -> list[str]:
    """ Messages of every logged warning that is the legacy credentials warning. """
    return [
        r.getMessage() for r in caplog.records
        if r.levelno == logging.WARNING and r.getMessage() == LEGACY_CREDENTIALS_WARNING_MSG
    ]


# The exact wording was chosen by the maintainer, so pin it.
def test_legacy_credentials_warning_text():
    assert LEGACY_CREDENTIALS_WARNING_MSG == (
        "Found BEIWE_USERNAME or BEIWE_PASSWORD in keyring. This is an unsafe legacy detail and "
        "should be removed from your keyring. Mano no longer requires these credentials."
    )


# Users with only the three required variables must get a working keyring and no warning.
def test_keyring_from_env_without_legacy_vars_no_warning(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, keyring: dict[str, str]
):
    _set_required_env(monkeypatch, keyring)
    with caplog.at_level(logging.WARNING, logger="mano"):
        ans = load_keyring(None)
    assert "USERNAME" not in ans and "PASSWORD" not in ans
    assert _legacy_warnings(caplog) == []


# Checks that setting either or both legacy env vars warns exactly once and passes values through.
#   (which legacy env vars to set, expected extra keyring entries)
@pytest.mark.parametrize(
    ("legacy_env", "expected_extra"),
    [
        ({"BEIWE_USERNAME": "foobar"}, {"USERNAME": "foobar"}),                  # username only
        ({"BEIWE_PASSWORD": "bizbat"}, {"PASSWORD": "bizbat"}),                  # password only
        (
            {"BEIWE_USERNAME": "foobar", "BEIWE_PASSWORD": "bizbat"},
            {"USERNAME": "foobar", "PASSWORD": "bizbat"},                        # both
        ),
    ],
)
def test_keyring_from_env_with_legacy_vars_warns_and_passes_through(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    keyring: dict[str, str],
    legacy_env: dict[str, str],
    expected_extra: dict[str, str],
):
    _set_required_env(monkeypatch, keyring)
    for k, v in legacy_env.items():
        monkeypatch.setenv(k, v)
    with caplog.at_level(logging.WARNING, logger="mano"):
        ans = load_keyring(None)
    assert ans == {
        "URL": keyring["URL"], "ACCESS_KEY": keyring["ACCESS_KEY"], "SECRET_KEY": keyring["SECRET_KEY"],
        **expected_extra,
    }
    assert len(_legacy_warnings(caplog)) == 1


# Legacy variables are optional, so the "not found" error must only name the required variables.
def test_keyring_from_env_missing_required_error_names_only_required_vars(
    monkeypatch: pytest.MonkeyPatch, keyring: dict[str, str]
):
    for k in ENV_KEYS + LEGACY_ENV_KEYS:
        monkeypatch.delenv(k, raising=False)
    with pytest.raises(KeyringError) as excinfo:
        load_keyring(None)
    message = str(excinfo.value)
    for k in ENV_KEYS:
        assert k in message
    for k in LEGACY_ENV_KEYS:
        assert k not in message


# A keyring file with USERNAME/PASSWORD (the test file has them) must warn once and come back unchanged.
def test_keyring_file_with_legacy_credentials_warns(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, keyring: dict[str, str]
):
    monkeypatch.setenv("NRG_KEYRING_PASS", "foobar")
    f = os.path.join(DIR, "keyring.enc")
    with caplog.at_level(logging.WARNING, logger="mano"):
        ans = load_keyring("beiwe.onnela", keyring_file=f)
    assert ans == keyring
    assert len(_legacy_warnings(caplog)) == 1


# A keyring file without USERNAME/PASSWORD is the modern form, and must not warn.
# (mocks decryption so we do not need a second encrypted fixture file)
def test_keyring_file_without_legacy_credentials_no_warning(
    mocker: MockerFixture, caplog: pytest.LogCaptureFixture, keyring: dict[str, str]
):
    modern = {k: v for k, v in keyring.items() if k not in ("USERNAME", "PASSWORD")}
    mocker.patch("mano.mano.crypt.key_from_file")
    mocker.patch("mano.mano.crypt.decrypt", return_value=[json.dumps({"beiwe.onnela": modern}).encode()])
    f = os.path.join(DIR, "keyring.enc")
    with caplog.at_level(logging.WARNING, logger="mano"):
        ans = load_keyring("beiwe.onnela", keyring_file=f, passphrase="foobar")
    assert ans == modern
    assert _legacy_warnings(caplog) == []
