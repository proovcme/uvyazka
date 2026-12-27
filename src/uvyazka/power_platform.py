"""Private Power Platform connections and read-only cloud flow results."""

import json
import os
from pathlib import Path
import re
import subprocess


def folder():
    local = os.environ.get("LOCALAPPDATA")
    if not local:
        raise RuntimeError("Power Platform requires a configured local Windows profile")
    return Path(local) / "Uvyazka" / "power-platform"


def load_profile(root):
    config = json.loads((root / "profile.json").read_text(encoding="utf-8-sig"))
    if not re.fullmatch(r"(?:Default-)?[a-fA-F0-9-]{36}", config["environment"]):
        raise ValueError("Invalid environment")
    return config


def verify(config, response):
    if response.get("success") is not True:
        raise RuntimeError("Could not read Power Platform connections")
    result = {}
    for key in ("shared_teams", "shared_planner"):
        expected = config["connections"][key]
        state = "Unavailable"
        for item in response["items"]:
            p = item["properties"]
            if (
                item["name"] == expected
                and p["apiId"] == "/providers/Microsoft.PowerApps/apis/" + key
                and p["environment"]["name"].lower() == config["environment"].lower()
                and (p.get("accountName") or "").lower() == config["account"].lower()
            ):
                states = [s.get("status") for s in p.get("statuses", [])]
                state = "Connected" if states == ["Connected"] else "Check connection"
                break
        result[key.removeprefix("shared_")] = state
    return result


def connection_status():
    root = folder()
    config = load_profile(root)
    pa = root / "node_modules" / "@microsoft" / "power-apps-cli" / "dist" / "Bin.js"
    run = subprocess.run(
        [
            "node",
            str(pa),
            "connection",
            "list",
            "--environment-id",
            config["environment"],
            "--non-interactive",
            "--json",
        ],
        cwd=root,
        capture_output=True,
        encoding="utf-8",
        timeout=60,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if run.returncode:
        raise RuntimeError("Power Apps CLI unavailable or sign-in required")
    return verify(config, json.loads(run.stdout))


def snapshot(root, source, query=""):
    if source not in ("teams", "planner"):
        raise ValueError("Choose teams or planner")
    config = load_profile(root)
    file = root / "snapshot.json"
    if not file.exists():
        return {
            "available": False,
            "reason": "No successful Power Automate snapshot yet",
        }
    data = json.loads(file.read_text(encoding="utf-8-sig"))
    if any(
        data.get(key) != config[key]
        for key in ("account", "environment", "connections")
    ):
        raise ValueError("Power Automate profile changed. Refresh the snapshot.")
    items = [
        {"id": item["id"], "name": item["name"]}
        for item in data[source]
        if query.casefold() in item["name"].casefold()
    ]
    return {
        "available": True,
        "as_of": data["stamp"],
        "partial": data[source + "_partial"],
        "items": items,
    }


def refresh_directory():
    root = folder()
    config = load_profile(root)
    binding = root / "flow.json"
    if not binding.exists():
        return {"updated": False, "reason": "Cloud flow setup required"}
    flow = json.loads(binding.read_text(encoding="utf-8-sig"))
    if flow["environment"] != config["environment"]:
        raise ValueError("Wrong Power Automate environment")
    script = Path(__file__).resolve().parents[2] / "tools" / "power_automate_read.ps1"
    if not script.is_file():
        raise RuntimeError("Run from the local Uvyazka source installation")
    file = root / "snapshot.json"
    before = file.stat().st_mtime_ns if file.exists() else None
    proc = subprocess.run(
        [
            str(
                Path(os.environ["SystemRoot"])
                / "System32"
                / "WindowsPowerShell"
                / "v1.0"
                / "powershell.exe"
            ),
            "-NoProfile",
            "-STA",
            "-File",
            str(script),
            "-ExistingOnly",
        ],
        cwd=root,
        capture_output=True,
        timeout=420,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if proc.returncode or not file.exists() or file.stat().st_mtime_ns == before:
        return {
            "updated": False,
            "reason": "No new snapshot. Check Power Automate run history before retrying.",
        }
    return {
        "updated": True,
        "counts": {
            source: len(snapshot(root, source)["items"])
            for source in ("teams", "planner")
        },
    }


def approval_receipt(root):
    config = load_profile(root)
    result = root / "approval-demo-result.json"
    if not result.exists():
        return {"available": False}
    data = json.loads(result.read_text(encoding="utf-8-sig"))
    binding = json.loads(
        (root / "approval-demo-run.json").read_text(encoding="utf-8-sig")
    )
    if (
        any(data.get(k) != config[k] for k in ("account", "environment"))
        or any(
            not data.get(k) or data[k] != binding[k] for k in ("flow", "run", "task")
        )
        or data.get("test") is not True
        or data.get("status") != "Succeeded"
        or data.get("decision") not in ("approve", "revise", "reject")
    ):
        raise ValueError("Unverified test response")
    return {
        "available": True,
        **{k: data[k] for k in ("task", "title", "decision", "stamp", "test")},
    }


def register_tools(mcp):
    read = {"readOnlyHint": True, "idempotentHint": True}

    @mcp.tool(annotations=read)
    def power_automate_status() -> dict:
        """Check Teams and Planner connector bindings for the local Power Platform profile. No flow execution."""
        return connection_status()

    @mcp.tool(annotations=read)
    def power_automate_directory(source: str, query: str = "") -> dict:
        """Read a private, dated Power Automate snapshot. Use teams for team names or planner for plans. Filter names by substring. No live call."""
        return snapshot(folder(), source, query)

    @mcp.tool(
        annotations={
            "readOnlyHint": False,
            "destructiveHint": False,
            "idempotentHint": False,
        }
    )
    def power_automate_refresh() -> dict:
        """Run the previously configured personal directory flow once. May open Microsoft sign-in. Updates local snapshot only, no messages or tasks."""
        return refresh_directory()

    @mcp.tool(annotations=read)
    def power_automate_test_receipt() -> dict:
        """Read the locally imported response to the test card. Never authorizes real task changes."""
        return approval_receipt(folder())
