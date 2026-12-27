"""Literal subtitle evidence. A caption number is not a transcript utterance number."""
import html
import re

TIME = r"(?:(?:\d{2,}):)?[0-5]\d:[0-5]\d[.,]\d{3}"
INTERVAL = re.compile(rf"({TIME})\s+-->\s+({TIME})(?:\s+.*)?")
VOICE = re.compile(r"<v(?:\.[^ >]+)*\s+([^>]+)>", re.I)


def milliseconds(value):
    parts = value.replace(",", ".").split(":")
    seconds, ms = parts[-1].split(".")
    return ((int(parts[0]) * 60 if len(parts) == 3 else 0) + int(parts[-2])) * 60000 + int(seconds)*1000 + int(ms)


def captions(raw, suffix):
    body = raw.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n").strip()
    parts = re.split(r"\n[ \t]*\n+", body)
    if suffix == ".vtt":
        if not parts[0].startswith("WEBVTT") or "-->" in parts[0]:
            raise ValueError("Проверьте заголовок WebVTT")
        parts = parts[1:]
    count = 0
    for part in parts:
        if suffix == ".vtt" and re.match(r"^(NOTE|STYLE|REGION)(?:\s|$)", part):
            continue
        lines = part.splitlines()
        index = 0 if "-->" in lines[0] else 1
        bounds = INTERVAL.fullmatch(lines[index].strip()) if len(lines) > index else None
        if not bounds or milliseconds(bounds[1]) > milliseconds(bounds[2]):
            raise ValueError(f"Неверный интервал субтитров, блок {count+1}")
        content = "\n".join(lines[index+1:]).strip()
        if not content or "-->" in content:
            raise ValueError(f"Проверьте текст субтитров, блок {count+1}")
        count += 1
        if count > 100000 or len(content) > 16000:
            raise ValueError("Разделите расшифровку на части")
        speakers = list(dict.fromkeys(html.unescape(s.strip()) for s in VOICE.findall(content)))
        # Retain voice boundaries in the text, including overlapping speakers.
        content = VOICE.sub(lambda m: m[1].strip()+": ", content)
        content = html.unescape(re.sub(r"</?(?:v|i|b|u|c(?:\.[^ >]+)*)>", "", content))
        yield dict(text=content, locator=dict(kind="caption", caption=count, start=bounds[1], end=bounds[2],
                                             speakers=speakers, cue=lines[0][:200] if index else ""))
    if not count:
        raise ValueError("В расшифровке нет реплик")
