"""Who is allowed to ask Jarvis for what.

Other people are around: in the Discord server, and in the room when the
microphone is open. "Someone asked" and "Ahmed asked" are different facts that
every input surface delivers identically, so the distinction has to be made
here, once, rather than in each of them.

The rule is deliberately simple: anything that only reads is answered for
anyone; anything that changes the world is held until Ahmed says yes. He is
asked with the request quoted and the person named, so approving is a decision
rather than a reflex.

This sits beside the tool safety gate rather than replacing it. That one
decides whether an action is dangerous at all; this one decides whose word
counts. Both have to agree before anything happens.

It runs on raw phrasing, before a tool has been chosen, because by the time the
model has picked one the identity of whoever asked is long gone.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum


class Verdict(Enum):
    ALLOW = "allow"
    ASK_OWNER = "ask_owner"
    REFUSE = "refuse"


#: Verbs that change something — a file, a device, a message, money, the house.
#: Matched on the request text because the decision has to be made before the
#: model chooses a tool, and a stranger's phrasing is all there is to go on.
ACTING = (
    "delete", "remove", "erase", "wipe", "format", "uninstall", "kill",
    "shut down", "shutdown", "restart", "reboot", "turn off", "turn on",
    "switch off", "switch on", "unlock", "lock", "open the door",
    "send", "message", "email", "post", "tweet", "publish", "share",
    "buy", "sell", "trade", "transfer", "pay", "withdraw", "deposit",
    "install", "download", "run ", "execute", "launch",
    "write", "edit", "rename", "move ", "copy ", "overwrite",
    "create", "make a", "build a", "add a", "set ",
    "disable", "enable", "stop the", "start the",
)

#: Things nobody but Ahmed gets, no matter how they ask. These are not
#: dangerous so much as private, and a refusal is cheaper than a judgement.
PRIVATE = (
    "password", "token", "api key", "secret", "credential", "private key",
    "balance", "wallet", "seed phrase", "bank",
    "camera", "who is in", "who do you see", "face", "recording",
    "address", "where does he live", "where is he", "phone number",
)


@dataclass(slots=True)
class Request:
    """Something somebody asked for, and who they are."""

    text: str
    user_id: int
    display_name: str = ""
    is_owner: bool = False
    #: People Ahmed has vouched for, by Discord id.
    trusted: frozenset[int] = field(default_factory=frozenset)


def _mentions(text: str, phrases: tuple[str, ...]) -> str | None:
    lowered = f" {re.sub(r'[^a-z0-9 ]+', ' ', text.lower())} "
    for phrase in phrases:
        if f" {phrase.strip()} " in lowered or phrase in lowered:
            return phrase.strip()
    return None


def judge(request: Request) -> tuple[Verdict, str]:
    """What to do about a request, and why.

    The reason is returned because it gets shown to the person who asked. Being
    told "I need to check with Ahmed" is a different experience from silence,
    and it is also what stops someone repeating themselves louder.
    """
    if request.is_owner:
        return Verdict.ALLOW, ""

    private = _mentions(request.text, PRIVATE)
    if private:
        return (
            Verdict.REFUSE,
            f"That touches something private to Ahmed ({private}), so I will not "
            "answer it for anyone else.",
        )

    acting = _mentions(request.text, ACTING)
    if acting:
        return (
            Verdict.ASK_OWNER,
            f"That would change something ({acting.strip()}), so I have asked Ahmed "
            "whether to go ahead.",
        )

    # Trust buys speed on ordinary questions, never on the two cases above —
    # vouching for a friend should not hand them the house keys.
    return Verdict.ALLOW, ""


def approval_prompt(request: Request, reason: str) -> str:
    """What Ahmed is shown when somebody else wants something."""
    who = request.display_name or f"user {request.user_id}"
    return (
        f"**{who}** asked me:\n"
        f"> {request.text[:600]}\n\n"
        f"{reason}\n"
        "Reply **yes** to do it, or **no** to decline. Anything else and I leave it."
    )


YES = ("yes", "y", "ok", "okay", "sure", "go ahead", "do it", "approved", "allow")
NO = ("no", "n", "nope", "deny", "refuse", "dont", "don't", "stop", "cancel")


def read_answer(text: str) -> bool | None:
    """Whether Ahmed said yes, no, or something that was not an answer.

    Neither is the common case — he is mid-conversation about something else —
    so anything unrecognised leaves the request pending rather than guessing.
    """
    word = text.strip().lower().rstrip(".!")
    if word in YES:
        return True
    if word in NO:
        return False
    return None
