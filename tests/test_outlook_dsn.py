from types import SimpleNamespace
import pytest

from uvyazka.outlook_dsn import extract,LIMIT
from uvyazka.outlook_delivery import linked,notice
from uvyazka.outlook_cache import reports

PARENT="<outgoing@example.invalid>"
TARGET="user@example.invalid"
RAW=b"""Reporting-MTA: dns; mail.example.invalid

Final-Recipient: rfc822; other@example.invalid
Action: failed
Status: 5.1.1
Diagnostic-Code: smtp; 550 Address does not exist

Final-Recipient: rfc822; USER@example.invalid
Action: delayed
Status: 4.2.2
Diagnostic-Code: smtp; 452 secret detail
"""
EML=b"""Content-Type: multipart/report; report-type=delivery-status; boundary=x

--x
Content-Type: text/plain

Human-readable explanation
--x
Content-Type: message/delivery-status

"""+RAW+b"""
--x
Content-Type: message/rfc822

Message-ID: <outgoing@example.invalid>
Subject: original

private text
--x--
"""


def notification():
    return dict(message_class="REPORT.IPM.Note.NDR",received_at="2026-03-01",
                reference="source",message_id="<report@example.invalid>",has_attachments=True)


def test_dsn_cache():
    info=notification()
    item=SimpleNamespace(long_filename="n.eml",size=len(EML),read_buffer=lambda size:EML[:size])
    reports(SimpleNamespace(attachments=[item]),info)
    assert linked(info,PARENT) and not linked(info,"<other@example.invalid>")
    result=notice(info,PARENT,TARGET)
    assert result["kind"]=="delayed" and not result["partial"]
    assert result["results"][0]["selected"] is False
    assert result["results"][1]["smtp"]=="452"
    assert result["results"][1]["selected"]
    assert "private" not in str(info) and "secret" not in str(info)
    assert notice(info,PARENT,"other@example.invalid")["kind"]=="failed"
    assert notice(info,PARENT,"third@example.invalid")["kind"]=="report"


@pytest.mark.parametrize("mime",["text/rfc822-headers","message/rfc822"])
def test_split_status_and_original(mime):
    info=notification()
    attachments=[dict(number=2,mime_type="message/delivery-status"),dict(number=5,mime_type=mime)]
    original=("Message-ID: "+PARENT+"\r\n\r\n").encode()
    extract(info,attachments,lambda item,_: RAW if item["number"]==2 else original)
    assert notice(info,PARENT,TARGET)["kind"]=="delayed"
    info["in_reply_to"]="<different@example.invalid>"
    extract(info,attachments,lambda item,_: RAW if item["number"]==2 else original)
    result=notice(info,PARENT,TARGET)
    assert result["partial"] and result["kind"]=="report" and not result["results"]


def test_bad_values_and_bounds():
    info=notification()
    info["in_reply_to"]=PARENT
    extract(info,[dict(number=0,mime_type="message/delivery-status")],lambda *_:RAW.replace(b"4.2.2",b"5.2.2"))
    r=notice(info,PARENT,TARGET)
    assert r["kind"]=="report" and r["partial"]
    extract(info,[dict(number=1,mime_type="message/rfc822",size=LIMIT+1)],lambda *_:pytest.fail())
    assert info["dsn"]["partial"]
    info=notification()
    extract(info,[dict(number=0,mime_type="message/delivery-status"),dict(number=1,method=5)],
            lambda a,_: RAW if a["number"]==0 else PARENT)
    assert linked(info,PARENT) and notice(info,PARENT,TARGET)["code"]=="4.2.2"
