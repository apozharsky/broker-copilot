"""Revision metadata for evaluation reports, so a saved report can be tied to one code revision and one dataset.

The evaluation runners (eval.run_eval, eval.run_adversarial) and scripts/business_case.py build the same dictionary.
The runners put it in the header of the Markdown report and, when run with ``--write``, also save it as a ``*.meta.json``
sidecar next to the raw results. scripts/business_case.py only prints the same header to stdout; it has no ``--write``
path and writes no sidecar.
Nothing here calls a model or reads a secret.

``revision`` is the Git commit SHA when the working tree matches HEAD, and the literal ``uncommitted`` otherwise (the
measured code is then not identified by any commit; ``base_commit`` only names the commit it started from).
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from copilot.schemas import SUPPORTED_LANGUAGES

ROOT = Path(__file__).resolve().parent.parent
METADATA_VERSION = 1
CONFIG_FIELDS = ("kb_mode", "reasoning_effort", "retries", "timeout_s", "max_ticket_cost_usd")


def _git(args: list[str], root: Path) -> str | None:
    try:
        out = subprocess.run(["git", *args], cwd=str(root), capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() if out.returncode == 0 else None


def git_state(root: Path = ROOT) -> dict[str, str]:
    """Return ``revision`` (SHA, ``uncommitted`` or ``unavailable``) and ``base_commit`` (HEAD SHA or ``unavailable``).
    Ignored files (``.env``, ``outbox/``, ``eval/results/``) do not make the tree dirty; tracked changes and untracked,
    non-ignored files do."""
    head = _git(["rev-parse", "HEAD"], root)
    status = _git(["status", "--porcelain"], root)
    if head is None or status is None:
        return {"revision": "unavailable", "base_commit": "unavailable"}
    return {"revision": "uncommitted" if status else head, "base_commit": head}


def file_sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def build_metadata(bot: Any, dataset: Path, scorer: str, command: list[str] | None = None, run_config: dict | None = None,
                   judge_model: str | None = None, judge_effort: str | None = None, root: Path = ROOT) -> dict:
    """``bot`` is a ``copilot.pipeline.Copilot``; its version block already holds the KB hash, prompt hash and model ids."""
    versions = bot.versions
    cfg = bot.config
    dataset = Path(dataset)
    try:
        shown = str(dataset.resolve().relative_to(root))
    except ValueError:
        shown = dataset.name
    models = dict(versions.get("models", {}))
    if judge_model:
        models["judge"] = judge_model
    return {
        "metadata_version": METADATA_VERSION,
        **git_state(root),
        "created_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "kb_hash": versions.get("kb"),
        "prompt_hash": versions.get("prompts"),
        "kb_mode": versions.get("kb_mode", cfg.kb_mode),
        "models": models,
        "supported_languages": sorted(SUPPORTED_LANGUAGES),
        "scorer": scorer,
        "judge_model": judge_model,
        "judge_reasoning_effort": judge_effort if judge_model else None,
        "dataset": {"file": shown, "sha256": file_sha256(dataset)},
        "command": " ".join(command if command is not None else [sys.executable, *sys.argv]),
        "configuration": {**{k: getattr(cfg, k) for k in CONFIG_FIELDS}, **(run_config or {})},
    }


def render_header(meta: dict) -> list[str]:
    """Markdown lines for the top of a report; the same facts as the sidecar, one per line."""
    models = ", ".join("%s=%s" % kv for kv in sorted(meta["models"].items())) or "n/a"
    judge = "%s (reasoning effort %s)" % (meta["judge_model"], meta["judge_reasoning_effort"]) if meta["judge_model"] else "none"
    return ["## Run metadata",
            "- Revision: %s (base commit %s)" % (meta["revision"], meta["base_commit"]),
            "- Timestamp (UTC): %s" % meta["created_at_utc"],
            "- KB hash: %s | KB mode: %s" % (meta["kb_hash"], meta["kb_mode"]),
            "- Prompt hash: %s" % meta["prompt_hash"],
            "- Models: %s" % models,
            "- Supported drafting languages: %s" % ", ".join(meta["supported_languages"]),
            "- Scorer: %s | judge: %s" % (meta["scorer"], judge),
            "- Dataset: %s sha256:%s" % (meta["dataset"]["file"], meta["dataset"]["sha256"]),
            "- Command: %s" % meta["command"],
            "- Configuration: %s" % json.dumps(meta["configuration"], sort_keys=True), ""]


def write_sidecar(meta: dict, path: Path) -> None:
    Path(path).write_text(json.dumps(meta, indent=2, sort_keys=True) + "\n", encoding="utf-8")
