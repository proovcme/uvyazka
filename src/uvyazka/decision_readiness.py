"""Selected quality checks before a decision. Classification is supplied by the caller."""
from contextlib import nullcontext
import json

from .core import connection, now
from .document_tables import bounded
from .review_work import ReviewWork, identifier


GROUPS = {"verification": "Верификация", "validation": "Валидация"}
REASONS = {
    "needs_recheck": "Перепроверить источники и вывод",
    "blocked": "Получить недостающие данные",
    "working": "Завершить проверку",
    "pending": "Начать проверку",
    "question": "Уточнить открытый вопрос",
    "discrepancy": "Разобрать расхождение",
    "unchecked": "Проверить условие",
    "reused_check": "Уточнить основание валидации. Этот же вывод уже учтён в верификации",
}


def decision_readiness(workspace, project_id, verification, validation, *, _db=None, _work=None):
    """Evaluate the latest revisions together, independently of task and unit pagination."""
    groups = {"verification": verification, "validation": validation}
    seen = set()
    for kind, task_ids in groups.items():
        if not isinstance(task_ids, list):
            raise ValueError(f"{kind} must be a list of review task IDs")
        for task_id in task_ids:
            identifier(task_id, "task_id")
            if task_id in seen:
                raise ValueError(f"Duplicate review task: {task_id}")
            seen.add(task_id)
    if len(seen) > 20:
        raise ValueError("Select at most 20 review tasks")

    work = _work or ReviewWork(workspace, project_id)
    cache, summaries = {}, {}
    verified_checks = set()
    with (connection(work.path, readonly=True) if _db is None else nullcontext(_db)) as db:
        if _db is None:
            db.execute("begin")
        for kind, task_ids in groups.items():
            tasks = []
            for task_id in task_ids:
                row = db.execute(
                    "select payload from review_tasks where task_id=? order by revision desc limit 1",
                    (task_id,),
                ).fetchone()
                if not row:
                    raise ValueError(f"Unknown review task in this project: {task_id}")
                task = work.present(db, json.loads(row[0]), True, cache)
                issues = []
                for unit in task["units"]:
                    state = unit["effective_state"]
                    reason = unit["outcome"] if state == "reviewed" else state
                    # Two task IDs can still point to the very same saved check.
                    if reason == "match":
                        ref = unit["result"]
                        key = tuple(ref[k] for k in ("analysis_id", "reader", "revision", "check_id"))
                        if kind == "verification":
                            verified_checks.add(key)
                        elif key in verified_checks:
                            reason = "reused_check"
                    if reason != "match":
                        issues.append(dict(unit_id=unit["id"], title=unit["title"], reason=reason,
                                           stale_reasons=unit["stale_reasons"]))
                tasks.append(dict(task_id=task_id, revision=task["revision"], title=task["title"],
                                  object_id=task.get("object_id"), scope=task["scope"],
                                  counts=task["counts"], outcomes=task["outcomes"], issues=issues))
            total = sum(t["counts"]["total"] for t in tasks)
            unresolved = sum(len(t["issues"]) for t in tasks)
            status = "missing" if not tasks else "needs_attention" if unresolved else "all_matched"
            summaries[kind] = dict(status=status, tasks=tasks, total=total, unresolved=unresolved)

    clear = all(group["status"] == "all_matched" for group in summaries.values())
    return bounded(dict(
        schema="uvyazka-decision-readiness-1", project_id=project_id, generated_at=now(),
        groups=summaries, status="ready_for_consideration" if clear else "needs_attention",
        accepted=False, complete_project_review=False, freshness_method="actual_hash",
        warning="Учтены только выбранные задачи. Состав проверок и их назначение задаёт пользователь. "
                "Сводка не подтверждает полноту модели и не утверждает переход.",
    ))


def summary_text(report):
    lines = [f"Проект {report['project_id']} · {report['generated_at']}",
             "Можно передать на рассмотрение" if report["status"] == "ready_for_consideration"
             else "Есть вопросы перед принятием решения"]
    for kind, label in GROUPS.items():
        group = report["groups"][kind]
        if group["status"] == "missing":
            lines.append(f"{label} — выберите задачи")
            continue
        lines.append(f"{label} — требуют внимания {group['unresolved']} из {group['total']}")
        for task in group["tasks"]:
            lines.append(f"  {task['title']} ({task['task_id']}, версия {task['revision']})")
            lines.append(f"    Объём проверки — {task['scope']}")
            for issue in task["issues"]:
                lines.append(f"    {issue['unit_id']} · {issue['title']} — {REASONS[issue['reason']]}")
    return "\n".join([*lines, report["warning"]])
