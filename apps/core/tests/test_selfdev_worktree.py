"""Tests for where Jarvis edits his own code.

dev_start used to run `git checkout -b` in the live working tree. That swaps
the running code out from underneath a running Jarvis: files disappear, the
stack keeps executing whatever it had already loaded, and commits made in the
meantime end up stranded on whichever branch happened to be current.

It happened mid-conversation. An evening's work ended up on a branch nobody was
looking at, scripts/stop.ps1 vanished from disk while git insisted it had been
committed, and Jarvis was correct when he said the file did not exist.

So the property under test is simple: nothing selfdev does may move the live
checkout.
"""

from __future__ import annotations

import subprocess

import pytest
from mcp_selfdev import server as S


def git(repo, *args):
    return subprocess.run(
        ["git", *args], cwd=repo, capture_output=True, text=True,
        stdin=subprocess.DEVNULL,
    )


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """A tiny git repo standing in for jarvis."""
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-b", "main")
    git(root, "config", "user.email", "t@t")
    git(root, "config", "user.name", "T")
    (root / "code.py").write_text("original\n", encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-m", "first")

    monkeypatch.setattr(S, "REPO", root)
    monkeypatch.setattr(S, "WORKTREES", root / ".jarvis-work")
    monkeypatch.setattr(S, "ACTIVE", root / ".jarvis-work" / "active")
    return root


def branch_of(repo) -> str:
    return git(repo, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()


@pytest.mark.asyncio
async def test_starting_work_does_not_move_the_live_checkout(repo):
    before = branch_of(repo)
    await S.call_tool("dev_start", {"name": "some-feature", "goal": "try something"})
    assert branch_of(repo) == before == "main"


@pytest.mark.asyncio
async def test_starting_work_leaves_the_live_files_alone(repo):
    await S.call_tool("dev_start", {"name": "some-feature", "goal": "try something"})
    assert (repo / "code.py").read_text(encoding="utf-8") == "original\n"


@pytest.mark.asyncio
async def test_the_work_happens_somewhere_else(repo):
    await S.call_tool("dev_start", {"name": "some-feature", "goal": "try something"})
    work = S.workdir()
    assert work != repo
    assert work.exists()
    assert (work / "code.py").exists()


@pytest.mark.asyncio
async def test_editing_in_the_worktree_does_not_touch_the_live_tree(repo):
    await S.call_tool("dev_start", {"name": "some-feature", "goal": "try something"})
    (S.workdir() / "code.py").write_text("changed\n", encoding="utf-8")
    assert (repo / "code.py").read_text(encoding="utf-8") == "original\n"


@pytest.mark.asyncio
async def test_uncommitted_work_is_never_stashed(repo):
    # dev_start used to `git stash push -u`, which pockets whatever the user
    # had in progress. Their uncommitted work is theirs.
    (repo / "scratch.txt").write_text("half-finished\n", encoding="utf-8")
    await S.call_tool("dev_start", {"name": "some-feature", "goal": "try something"})
    assert (repo / "scratch.txt").exists()
    assert git(repo, "stash", "list").stdout.strip() == ""


@pytest.mark.asyncio
async def test_no_worktree_means_no_proposal(repo):
    out = await S.call_tool("dev_propose", {"summary": "nothing"})
    assert "dev_start" in out[0].text


@pytest.mark.asyncio
async def test_applying_refuses_when_the_tree_is_not_on_main(repo):
    # Switching the live tree to merge is exactly the move that broke things.
    git(repo, "checkout", "-b", "something-else")
    out = await S.call_tool("dev_apply", {"branch": "jarvis/whatever"})
    assert "will not" in out[0].text.lower() or "not main" in out[0].text.lower()
    assert branch_of(repo) == "something-else"


@pytest.mark.asyncio
async def test_rollback_refuses_to_reset_a_branch_it_is_not_on(repo):
    git(repo, "checkout", "-b", "something-else")
    out = await S.call_tool("dev_rollback", {})
    assert "refusing" in out[0].text.lower()
    assert branch_of(repo) == "something-else"


@pytest.mark.asyncio
async def test_starting_twice_reuses_rather_than_failing(repo):
    await S.call_tool("dev_start", {"name": "same", "goal": "one"})
    first = S.workdir()
    out = await S.call_tool("dev_start", {"name": "same", "goal": "again"})
    assert "could not start" not in out[0].text
    assert S.workdir() == first


def test_workdir_is_the_repo_when_nothing_is_in_progress(repo):
    assert S.workdir() == repo
