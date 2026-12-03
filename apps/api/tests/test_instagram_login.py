import logging

import pytest

from app.core.config import settings
from app.services import instagram
from app.services.instagram import NotConnectedError


class FakeClient:
    username = "sid_user"

    def __init__(self, password_ok: bool):
        self.password_ok = password_ok

    def login_by_sessionid(self, sid):
        raise RuntimeError("sid rejected")

    def login(self, user, pw):
        if not self.password_ok:
            raise RuntimeError("bad password")


@pytest.fixture(autouse=True)
def creds(monkeypatch):
    monkeypatch.setattr(settings, "instagram_sessionid", "SECRET-SID")
    monkeypatch.setattr(settings, "instagram_username", "u")
    monkeypatch.setattr(settings, "instagram_password", "SECRET-PW")


def test_fallback_success_logs_warning(caplog):
    with caplog.at_level(logging.WARNING, logger=instagram.logger.name):
        assert instagram._login_from_env(FakeClient(True)) == "u"
    assert "sid rejected" in caplog.text
    assert "SECRET" not in caplog.text


def test_both_fail_reports_sessionid_error():
    with pytest.raises(NotConnectedError) as ei:
        instagram._login_from_env(FakeClient(False))
    assert "sid rejected" in str(ei.value) and "bad password" in str(ei.value)
    assert "SECRET" not in str(ei.value)
    assert "sid rejected" in str(ei.value.__cause__)
