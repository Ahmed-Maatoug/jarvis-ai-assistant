"""Tests for sandboxed coding jobs.

The delivery guard is the part that matters. Everything a coding agent produces
is harmless while it stays under data/scratch; `code_deliver` is the single
point where it stops being harmless, so that is where the tests concentrate.
"""

from __future__ import annotations

import json

import pytest
from mcp_coder import jobs as J


@pytest.fixture
def scratch(tmp_path, monkeypatch):
    d = tmp_path / "scratch"
    d.mkdir()
    monkeypatch.setattr(J, "SCRATCH", d)
    return d


# ---------------------------------------------------------------- naming


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("exif-renamer", "exif-renamer"),
        ("../../escape", "______escape"),
        ("with spaces", "with_spaces"),
        ("", "job"),
    ],
)
def test_names_cannot_escape_the_scratch_dir(raw, expected):
    assert J.safe_name(raw) == expected


def test_long_names_are_truncated():
    assert len(J.safe_name("x" * 200)) == 60


# ---------------------------------------------------------------- job state


def test_job_round_trips_through_disk(scratch):
    job = J.Job(name="demo", task="build a thing")
    job.save()

    loaded = J.Job.load("demo")
    assert loaded is not None
    assert loaded.task == "build a thing"
    assert loaded.status == "running"


def test_loading_a_missing_job_is_none(scratch):
    assert J.Job.load("nope") is None


def test_corrupt_state_does_not_raise(scratch):
    (scratch / "broken").mkdir()
    (scratch / "broken" / J.STATE).write_text("{not json", encoding="utf-8")
    assert J.Job.load("broken") is None


def test_artifacts_exclude_bookkeeping(scratch):
    job = J.Job(name="demo", task="t")
    job.save()
    (job.directory / J.LOG).write_text("output", encoding="utf-8")
    (job.directory / "main.py").write_text("print(1)", encoding="utf-8")
    (job.directory / "pkg").mkdir()
    (job.directory / "pkg" / "util.py").write_text("x = 1", encoding="utf-8")

    assert job.artifacts() == ["main.py", "pkg/util.py"]


def test_a_job_with_no_live_process_is_unknown_not_done(scratch):
    # Claiming success for a process we cannot observe would be a lie.
    job = J.Job(name="orphan", task="t")
    job.save()
    assert J.JobRunner().refresh(job).status == "unknown"


def test_finished_jobs_are_left_alone(scratch):
    job = J.Job(name="fin", task="t", status="done", returncode=0)
    job.save()
    assert J.JobRunner().refresh(job).status == "done"


# ---------------------------------------------------------------- delivery guard


def test_refuses_to_deliver_into_the_jarvis_source_tree(tmp_path):
    repo = tmp_path / "jarvis"
    (repo / "apps" / "core").mkdir(parents=True)
    for target in ("apps", "services", "packages", "config", "scripts"):
        problem = J.check_destination(repo / target / "x", repo)
        assert problem is not None
        assert "selfdev" in problem


def test_refuses_the_repo_root_itself(tmp_path):
    repo = tmp_path / "jarvis"
    repo.mkdir()
    assert J.check_destination(repo, repo) is not None


def test_refuses_a_destination_that_already_has_files(tmp_path):
    repo = tmp_path / "jarvis"
    repo.mkdir()
    dest = tmp_path / "tools" / "existing"
    dest.mkdir(parents=True)
    (dest / "keep.txt").write_text("mine", encoding="utf-8")

    problem = J.check_destination(dest, repo)
    assert problem is not None and "not empty" in problem


def test_allows_a_clean_destination_outside_the_repo(tmp_path):
    repo = tmp_path / "jarvis"
    repo.mkdir()
    assert J.check_destination(tmp_path / "tools" / "new-cli", repo) is None


def test_allows_an_empty_existing_directory(tmp_path):
    repo = tmp_path / "jarvis"
    repo.mkdir()
    dest = tmp_path / "tools" / "empty"
    dest.mkdir(parents=True)
    assert J.check_destination(dest, repo) is None


def test_data_dir_inside_repo_is_still_allowed(tmp_path):
    # data/ is not source; delivering a generated tool beside its inputs is fine.
    repo = tmp_path / "jarvis"
    repo.mkdir()
    assert J.check_destination(repo / "data" / "generated", repo) is None


# ---------------------------------------------------------------- copying


def test_deliver_copies_artifacts_without_bookkeeping(scratch, tmp_path):
    job = J.Job(name="demo", task="t", status="done", returncode=0)
    job.save()
    (job.directory / J.LOG).write_text("noise", encoding="utf-8")
    (job.directory / "main.py").write_text("print(1)", encoding="utf-8")

    dest = tmp_path / "out"
    J.deliver(job, dest)

    assert (dest / "main.py").read_text(encoding="utf-8") == "print(1)"
    assert not (dest / J.LOG).exists()
    assert not (dest / J.STATE).exists()


def test_state_file_is_valid_json(scratch):
    job = J.Job(name="demo", task="build")
    job.save()
    data = json.loads((job.directory / J.STATE).read_text(encoding="utf-8"))
    assert data["name"] == "demo" and data["task"] == "build"
