"""The installation's mailbox, read only by those who may.

Phase 13, second milestone. The mailbox Alfred is connected to is an external
account the installation's owner holds (``account:mailbox``). Every route to
it - Arthur checking mail, the Gmail connection, the heartbeat - goes through
the mailbox ``build_mailbox`` returns, which is this view: the owner reads it
as always; anyone else only when the owner granted ``account:mailbox read``.
Being allowed to work with Arthur is not being allowed into the owner's mail -
the two are granted separately.

A refusal is a ``MailboxError`` (so every caller that already handles a
mailbox failure reports it) and a ``PermissionError`` (so a caller can tell it
from the mailbox being down, and must not mark the account unavailable for
everyone because one person may not read it).
"""

from __future__ import annotations

from typing import Any

from src.services.authority.gates import decide
from src.services.authority.scope import Scope
from src.services.email.mailbox import Mailbox, MailboxError

MAILBOX_SCOPE = Scope("account", "mailbox")


class MailboxAccessRefused(MailboxError, PermissionError):
    """The acting person may not read the installation's mailbox."""


class AuthorisedMailbox:
    def __init__(self, inner: Mailbox) -> None:
        self._inner = inner

    @property  # type: ignore[misc]
    def __class__(self):  # noqa: D401 - reads as the mailbox it guards
        return type(self._inner)

    def unguarded(self) -> Mailbox:
        return self._inner

    def fetch(self, limit: int = 20, label: "str | None" = None) -> list:
        decision = decide(MAILBOX_SCOPE, "read")
        if not decision.allowed:
            raise MailboxAccessRefused(decision.reason)
        if label is None:
            return self._inner.fetch(limit=limit)
        return self._inner.fetch(limit=limit, label=label)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    def __repr__(self) -> str:
        return f"<AuthorisedMailbox over {self._inner!r}>"
