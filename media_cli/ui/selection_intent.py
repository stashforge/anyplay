"""Selection policy for live data: follow defaults until the user takes control."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import TypeVar

T = TypeVar("T")


@dataclass
class SelectionIntent:
    engaged: bool = False

    def observe(self, key: str, *, editing: bool = False) -> None:
        if (
            key
            in {
                "UP",
                "DOWN",
                "HOME",
                "END",
                "PAGE_UP",
                "PAGE_DOWN",
                "/",
                "ENTER",
                "RIGHT",
                "LEFT",
                "TAB",
                "BTAB",
                "CTRL_O",
                " ",
                "DELETE",
                "CTRL_R",
                "ALT_R",
                "F5",
                "?",
            }
            or editing
        ):
            self.engaged = True

    def choose(self, identities: Sequence[T], previous: T | None, position: int = 0) -> T | None:
        if not identities:
            return None
        if not self.engaged:
            return identities[0]
        if previous in identities:
            return previous
        return identities[max(0, min(position, len(identities) - 1))]
