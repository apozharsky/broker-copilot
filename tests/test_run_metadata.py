"""Revision metadata of evaluation reports (SR-006): offline, no model call, no change to locked datasets."""
import hashlib
import json
import subprocess
from pathlib import Path
import pytest
from copilot.llm import make_llm
from copilot.pipeline import Copilot
from copilot.schemas import SUPPORTED_LANGUAGES
from eval import run_adversarial, run_eval
from eval.run_metadata import build_metadata, file_sha256, git_state, render_header, write_sidecar
ROOT = Path(__file__).resolve().parent.parent
REQUIRED = {"revision", "base_commit", "created_at_utc", "kb_hash", "prompt_hash", "kb_mode", "models", "supported_languages",
            "scorer", "judge_model", "dataset", "command", "configuration"}
@pytest.fixture(scope="module")
def bot():
    return Copilot(make_llm("mock"))
def test_metadata_has_every_field_and_matches_the_run(bot):
    ds = ROOT / "eval" / "adversarial_v2.jsonl"
    m = build_metadata(bot, ds, scorer="adversarial scorer v2+judge", command=["python", "-m", "eval.run_adversarial", "--set", "v2"],
                       judge_model="judge-x", judge_effort="medium", run_config={"llm": "mock", "workers": 3})
    assert REQUIRED <= set(m)
    assert m["kb_hash"] == bot.versions["kb"] and m["prompt_hash"] == bot.versions["prompts"] and m["kb_mode"] == bot.config.kb_mode
    assert m["models"] == {**bot.versions["models"], "judge": "judge-x"} and m["judge_model"] == "judge-x"
    assert m["supported_languages"] == sorted(SUPPORTED_LANGUAGES) == ["ar", "en", "es", "ru"]
    assert m["dataset"] == {"file": "eval/adversarial_v2.jsonl", "sha256": hashlib.sha256(ds.read_bytes()).hexdigest()}
    assert m["command"] == "python -m eval.run_adversarial --set v2"
    assert m["configuration"]["llm"] == "mock" and m["configuration"]["workers"] == 3 and m["configuration"]["retries"] == bot.config.retries
    assert m["created_at_utc"].endswith("Z") and len(m["created_at_utc"]) == 20
    assert m["revision"] == "uncommitted" or len(m["revision"]) == 40
    json.dumps(m)                                                   # sidecar-serialisable
def test_locked_dataset_hash_is_reported_not_changed(bot):
    from tests.test_adversarial_lock import LOCKED
    for name, digest in LOCKED.items():
        assert build_metadata(bot, ROOT / "eval" / name, "s")["dataset"]["sha256"] == digest == file_sha256(ROOT / "eval" / name)
def test_no_judge_means_no_judge_fields(bot):
    m = build_metadata(bot, ROOT / "eval" / "tickets.jsonl", "run_eval")
    assert m["judge_model"] is None and m["judge_reasoning_effort"] is None and "judge" not in m["models"]
    assert "judge: none" in "\n".join(render_header(m))
def _git(cwd, *a):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=cwd, check=True, capture_output=True)
def test_git_state_is_sha_when_clean_uncommitted_when_dirty_and_unavailable_outside_git(tmp_path):
    outside = tmp_path / "plain"
    outside.mkdir()
    assert git_state(outside) == {"revision": "unavailable", "base_commit": "unavailable"}
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    (repo / ".gitignore").write_text("ignored/\n")
    (repo / "a.txt").write_text("a")
    _git(repo, "add", "."); _git(repo, "commit", "-q", "-m", "c")
    sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True).stdout.strip()
    assert git_state(repo) == {"revision": sha, "base_commit": sha}
    (repo / "ignored").mkdir(); (repo / "ignored" / "x").write_text("x")      # ignored output never makes the tree dirty
    assert git_state(repo)["revision"] == sha
    (repo / "a.txt").write_text("changed")
    assert git_state(repo) == {"revision": "uncommitted", "base_commit": sha}
    (repo / "a.txt").write_text("a"); (repo / "new.txt").write_text("n")      # untracked, not ignored
    assert git_state(repo)["revision"] == "uncommitted"
def test_header_and_sidecar_carry_the_same_facts(bot, tmp_path):
    m = build_metadata(bot, ROOT / "eval" / "tickets.jsonl", "run_eval metrics", command=["python", "-m", "eval.run_eval"])
    header = "\n".join(render_header(m))
    for needle in (m["revision"], m["base_commit"], m["created_at_utc"], m["kb_hash"], m["prompt_hash"], m["kb_mode"], "ar, en, es, ru",
                   m["dataset"]["sha256"], "eval/tickets.jsonl", "python -m eval.run_eval", "run_eval metrics"):
        assert needle in header, needle
    write_sidecar(m, tmp_path / "x.meta.json")
    assert json.loads((tmp_path / "x.meta.json").read_text()) == m
def test_both_report_renderers_start_with_the_metadata_block(bot):
    meta = build_metadata(bot, ROOT / "eval" / "tickets.jsonl", "run_eval metrics")
    rows = run_eval.load("dev")
    rep = run_eval.render(run_eval.evaluate(rows, bot), "dev", "mock", meta)
    assert "## Run metadata" in rep and meta["kb_hash"] in rep and rep.index("## Run metadata") < rep.index("## Hard rules")
    adv = run_adversarial.report(run_adversarial.run("mock", 1, "v1", False, bot=bot), "mock, set=v1, scorer=v1", meta)
    assert "## Run metadata" in adv and adv.index("## Run metadata") < adv.index("## Hard-rule violations")
    assert "Run metadata" not in run_eval.render(run_eval.evaluate(rows, bot), "dev", "mock")      # header is opt-in for library callers
