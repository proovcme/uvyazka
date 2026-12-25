import datetime as dt
from types import SimpleNamespace

import pytest

from uvyazka.mail_watch import MailInbox


def test_private_inbox(tmp_path):
    inbox = MailInbox(SimpleNamespace(project=lambda _: None), "sample", tmp_path)
    now = dt.datetime(2025, 1, 2, 12, tzinfo=dt.timezone.utc)
    message = dict(
        reference="abc",
        message_id="id",
        direction="in",
        sender="sender",
        date=now.isoformat(),
        subject="<b>Тема</b>",
    )
    calls = []

    def search(project, **args):
        calls.append(args)
        return dict(
            complete=True,
            errors=[],
            mailboxes=["local"],
            messages=[message],
            next_offset=1 if args["offset"] == 0 else None,
        )

    mail = SimpleNamespace(
        search=search,
        read=lambda *a, **k: dict(
            subject=message["subject"],
            body="Прошу проверить.\nFrom: sample",
            attachments=[dict(name="Протокол.pdf")],
        ),
    )
    assert inbox.scan(mail, "local", ["sample", "test"], now)["added"] == 1
    assert len(calls) == 4
    message["reference"] = "moved"
    assert (
        inbox.scan(mail, "local", ["sample"], now + dt.timedelta(minutes=5))["added"]
        == 0
    )
    assert inbox.report()["total"] == 1
    assert inbox.report()["messages"][0]["category"] == "Проверить протокол"
    assert "&lt;b&gt;" in (tmp_path / "index.html").read_text(encoding="utf8")
    mail.search = lambda *a, **k: {"complete": False}
    with pytest.raises(RuntimeError):
        inbox.scan(mail, "local", ["sample"], now + dt.timedelta(days=2))
    assert not inbox.report()["last"][1]
    mail.search = search
    assert (
        inbox.scan(mail, "local", ["sample"], now + dt.timedelta(days=3))["since"]
        == "2025-01-02"
    )
