"""Shared sidebar navigation. Only room references live here, never transcripts."""

from pathlib import Path
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from . import sidebar_order

Identifier = Annotated[str, Field(min_length=1, max_length=512, pattern=r"^[^\x00-\x1f\x7f]+$")]


class _Record(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Member(_Record):
    id: Identifier
    name: str = Field(max_length=512)
    gem: str = Field(max_length=512)
    location: str = Field(max_length=4096)
    instance: Identifier | None = None
    device: Identifier | None = None
    network: Identifier | None = None


class Room(_Record):
    id: str = Field(pattern=r"^room-[a-f0-9]{24}$")
    name: str = Field(min_length=1, max_length=80)
    members: list[Member] = Field(min_length=2, max_length=2)

    @model_validator(mode="after")
    def valid_room(self) -> Self:
        if not self.name.strip() or self.members[0].id == self.members[1].id:
            raise ValueError("Choose a name and two different agents.")
        return self


class Dock(_Record):
    revision: int = Field(ge=0, lt=2**53 - 1)
    pins: list[str] = Field(max_length=sidebar_order.MAX_KEYS)
    rows: list[Annotated[int, Field(ge=1, le=4)]] | None = Field(max_length=sidebar_order.MAX_KEYS)
    rooms: list[Room] = Field(max_length=256)
    # Once someone removes an entry, old browser copies of that list must
    # never bring it back. Keep only these flags, no list of removed IDs.
    pins_removed: bool = False
    rooms_removed: bool = False

    @model_validator(mode="after")
    def valid_layout(self) -> Self:
        if sidebar_order.parse_order(self.pins) != self.pins:
            raise ValueError("Each pin must have a distinct sidebar key.")
        if self.rows is not None and (not self.rows or sum(self.rows) != len(self.pins)):
            raise ValueError("The row lengths must account for every pin.")
        if len({room.id for room in self.rooms}) != len(self.rooms):
            raise ValueError("A room can appear only once.")
        return self


class DockConflict(Exception):
    """A different client saved first."""


class UnreadableDock(Exception):
    """Do not replace a damaged or inaccessible file with an empty dock."""


def dock_path() -> Path:
    return sidebar_order.order_path().with_name("sidebar-dock.json")


def read() -> Dock:
    try:
        return Dock.model_validate_json(dock_path().read_bytes())
    except FileNotFoundError:
        return Dock(revision=0, pins=[], rows=None, rooms=[])
    except (OSError, ValidationError) as exc:
        raise UnreadableDock from exc


def revision() -> int | None:
    # Session discovery must keep working even when navigation needs recovery.
    try:
        return read().revision
    except UnreadableDock:
        return None


def save(dock: Dock) -> Dock:
    path = dock_path()
    with sidebar_order.locked_sidebar_file(path):
        current = read()
        if current.revision != dock.revision:
            raise DockConflict
        members = {room.id: room.members for room in current.rooms}
        if any(room.id in members and members[room.id] != room.members for room in dock.rooms):
            raise DockConflict
        update = {"revision": current.revision + 1}
        if current.pins_removed or set(current.pins).difference(dock.pins):
            update["pins_removed"] = True
        if current.rooms_removed or members.keys() - {room.id for room in dock.rooms}:
            update["rooms_removed"] = True
        saved = dock.model_copy(update=update)
        sidebar_order.write_sidebar_json(path, saved.model_dump(exclude_none=False, exclude_unset=True))
        return saved
