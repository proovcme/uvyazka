"""Local dashboard routes for the meeting workspace."""
import json

from .meeting_materials import audio_available
from .meeting_work import MeetingConflict, MeetingWork

PREFIX = "/api/meetings/"


def get(handler, materials, token, path, query):
    action = path.removeprefix(PREFIX)
    if action == "runtime":
        return handler.send({"write_token": token, "audio_available": audio_available()})
    project_id = query["project_id"]
    work = MeetingWork(materials.workspace, project_id)
    if action == "work":
        return handler.send({**work.view(), "imports": materials.jobs(project_id)})
    if action == "history":
        return handler.send({"items": work.history(query["task_id"])})
    handler.send({"error": "Раздел совещаний не найден."}, status=404)


def post(handler, materials, path, query):
    project_id = query["project_id"]
    action = path.removeprefix(PREFIX)
    if handler.headers.get("Transfer-Encoding"):
        raise ValueError("Укажите размер запроса.")
    length = int(handler.headers.get("Content-Length", 0))
    content_type = handler.headers.get("Content-Type", "").split(";")[0]
    handler.connection.settimeout(120)
    if action == "upload":
        if content_type != "application/octet-stream":
            raise ValueError("Ожидается файл совещания.")
        result = materials.receive(project_id, query["filename"], length, handler.rfile,
                                   query.get("topic", ""), query.get("date", ""), query.get("kind", "Протокол"))
        return handler.send(result, status=202 if "job_id" in result else 200)
    if content_type != "application/json" or not 2 <= length <= 32768:
        raise ValueError("Ожидаются данные в JSON.")
    body = json.loads(handler.rfile.read(length))
    if not isinstance(body, dict):
        raise ValueError("Ожидается объект JSON.")
    work = MeetingWork(materials.workspace, project_id)
    try:
        if action == "register":
            result = materials.register(project_id, **body)
        elif action == "telemost":
            result = materials.telemost(project_id, **body)
        elif action == "propose":
            result = work.propose(**{k:v for k,v in body.items() if k != 'actor'}, origin="human")
        elif action == "decide":
            result = work.decide(**{k:v for k,v in body.items() if k not in ('actor','account')})
        elif action == "retry":
            result = materials.retry(project_id, body["job_id"])
        else:
            return handler.send({"error": "Действие совещания не найдено."}, status=404)
    except MeetingConflict as exc:
        return handler.send({"error": str(exc)}, status=409)
    handler.send(result)
