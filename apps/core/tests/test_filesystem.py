"""Tests for scoped file access.

Everything rests on one function. If `resolve` can be talked into returning a
path outside the roots, nothing else in the server matters — so that is where
the tests concentrate, and they try the ways it actually gets bypassed:
traversal, symlinks, absolute paths, and credential files sitting legitimately
inside an allowed folder.
"""

from __future__ import annotations

import pytest
from mcp_filesystem.roots import OutsideRoots, human, resolve


@pytest.fixture
def roots(tmp_path):
    docs = tmp_path / "Documents"
    downloads = tmp_path / "Downloads"
    docs.mkdir()
    downloads.mkdir()
    (tmp_path / "secrets").mkdir()
    (tmp_path / "secrets" / "passwords.txt").write_text("hunter2", encoding="utf-8")
    return [docs.resolve(), downloads.resolve()]


# ---------------------------------------------------------------- the fence


def test_a_path_inside_a_root_resolves(roots):
    (roots[0] / "notes.txt").write_text("hi", encoding="utf-8")
    assert resolve(str(roots[0] / "notes.txt"), roots).name == "notes.txt"


def test_every_root_is_allowed(roots):
    for root in roots:
        assert resolve(str(root), roots) == root


def test_traversal_out_of_a_root_is_refused(roots):
    # The string looks like it stays inside; resolving it does not.
    with pytest.raises(OutsideRoots):
        resolve(str(roots[0] / ".." / "secrets" / "passwords.txt"), roots)


def test_an_absolute_path_elsewhere_is_refused(roots, tmp_path):
    with pytest.raises(OutsideRoots):
        resolve(str(tmp_path / "secrets" / "passwords.txt"), roots)


def test_a_symlink_pointing_out_is_refused(roots, tmp_path):
    link = roots[0] / "escape"
    try:
        link.symlink_to(tmp_path / "secrets", target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks need privileges on this platform")
    # Resolution happens before the check, so a symlink is judged by where it
    # actually goes rather than where it sits.
    with pytest.raises(OutsideRoots):
        resolve(str(link / "passwords.txt"), roots)


def test_a_relative_path_is_taken_against_the_first_root(roots):
    (roots[0] / "a.txt").write_text("x", encoding="utf-8")
    assert resolve("a.txt", roots).parent == roots[0]


def test_home_expansion_still_gets_checked(roots):
    with pytest.raises(OutsideRoots):
        resolve("~/.ssh/id_rsa", roots)


# ---------------------------------------------------------------- credentials


@pytest.mark.parametrize(
    "name",
    [".env", "id_rsa", "credentials.json", "server.pem", "cert.key", "Login Data"],
)
def test_credential_files_are_refused_even_inside_a_root(roots, name):
    # Being in an allowed folder does not make a private key readable.
    (roots[0] / name).write_text("secret", encoding="utf-8")
    with pytest.raises(OutsideRoots, match="credentials"):
        resolve(str(roots[0] / name), roots)


def test_an_ordinary_file_with_a_similar_name_is_fine(roots):
    (roots[0] / "environment.txt").write_text("not a secret", encoding="utf-8")
    assert resolve(str(roots[0] / "environment.txt"), roots).exists()


# ---------------------------------------------------------------- existence


def test_must_exist_raises_for_a_missing_file(roots):
    with pytest.raises(FileNotFoundError):
        resolve(str(roots[0] / "nope.txt"), roots, must_exist=True)


def test_a_path_that_does_not_exist_yet_resolves_for_writing(roots):
    # Writing a new file has to work, so absence alone is not a refusal.
    assert resolve(str(roots[0] / "new" / "file.txt"), roots).name == "file.txt"


# ---------------------------------------------------------------- formatting


@pytest.mark.parametrize(
    "size,expected",
    [(0, "0B"), (512, "512B"), (2048, "2.0KB"), (5 * 1024**2, "5.0MB")],
)
def test_sizes_read_the_way_a_person_would_say_them(size, expected):
    assert human(size) == expected


def test_naming_a_root_lands_in_that_root(roots):
    # "Downloads" previously resolved to Documents/Downloads, which reads as
    # the tool being broken rather than the path being relative.
    (roots[1] / "file.txt").write_text("x", encoding="utf-8")
    assert resolve("Downloads/file.txt", roots).parent == roots[1]


def test_a_relative_path_that_names_no_root_still_uses_the_first(roots):
    (roots[0] / "b.txt").write_text("x", encoding="utf-8")
    assert resolve("b.txt", roots).parent == roots[0]
