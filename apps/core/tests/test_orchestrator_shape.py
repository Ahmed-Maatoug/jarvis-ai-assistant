"""Tests that the Orchestrator is still a whole object.

This exists because of a specific mistake. A module-level helper was inserted
directly above a method, which ended the class body — every method after that
point silently became unreachable code inside the helper, and `handle` lost
`_build_system_blocks`. Jarvis stopped answering on every surface at once.

The whole suite passed. Nothing imports a method by name, nothing asserts the
class is complete, and the failure only appears at runtime as an
AttributeError inside a turn. So the shape of the class is now asserted
directly, which is crude but is exactly the check that was missing.
"""

from __future__ import annotations

import inspect

from jarvis_core.orchestrator import Orchestrator, _preview

#: Everything a turn actually needs. Losing any of these breaks conversation
#: entirely rather than degrading, so they are worth naming.
REQUIRED = [
    "handle",
    "_build_system_blocks",
    "_dispatch_tool",
    "_run_fastpath",
]


def test_the_orchestrator_still_has_every_method_a_turn_needs():
    missing = [name for name in REQUIRED if not hasattr(Orchestrator, name)]
    assert not missing, (
        f"Orchestrator is missing {missing}. A module-level function defined "
        "between two methods ends the class body and swallows everything after "
        "it — check for a bare def between them."
    )


def test_those_methods_are_methods_rather_than_something_else():
    for name in REQUIRED:
        attr = getattr(Orchestrator, name)
        assert callable(attr), f"{name} is not callable"
        assert "self" in inspect.signature(attr).parameters, (
            f"{name} lost its self parameter, so it is no longer bound to the class"
        )


def test_no_method_is_accidentally_defined_after_a_module_level_function():
    """Catch the mistake structurally, not just its symptoms.

    Reading the source is the only way to see this: once the file is imported,
    the orphaned methods are simply gone and there is nothing left to inspect.
    """
    source = inspect.getsource(inspect.getmodule(Orchestrator))
    lines = source.splitlines()

    seen_module_function_after_class = False
    for index, line in enumerate(lines):
        if line.startswith("class Orchestrator"):
            seen_module_function_after_class = False
            continue
        if line.startswith("def ") and not line.startswith("def _preview"):
            seen_module_function_after_class = True
        elif line.startswith("def _preview"):
            seen_module_function_after_class = True
        elif line.startswith("    def ") and seen_module_function_after_class:
            # An indented def following a module-level def is unreachable.
            preceding = "\n".join(lines[max(0, index - 3):index + 1])
            raise AssertionError(
                f"line {index + 1} defines a method after a module-level "
                f"function, so it is dead code:\n{preceding}"
            )


def test_the_audit_preview_helper_survived_being_moved():
    assert _preview("a" * 900) == "a" * 500
    assert "image/png" in _preview([
        {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "x"}},
    ])
