"""People named by an import (#23) matched to the members of the workspace.

A source names a person by e-mail and name (Notion), or only by its own user id
(AFFiNE). Each is matched to a member by e-mail first, then by name when exactly one
member has it (accents and case ignored). A person not found is left out of the value and
named in the report, once per property.

A source known only by its own ids (AFFiNE backups): when the whole import names a single
such account, it is the account running the import (a personal workspace), and the report
says so. With several, they stay unmatched (mapping them by hand: #26).
"""

import unicodedata
from dataclasses import dataclass
from uuid import UUID

from trameo.core.i18n import tr
from trameo.core.planned import PlannedPerson, PlannedValue
from trameo.transfer.model import Plan


@dataclass(frozen=True, slots=True)
class Member:
    user_id: UUID
    name: str
    email: str


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).casefold().strip()


class PeopleMatcher:
    def __init__(self, members: list[Member]) -> None:
        self._by_email = {_fold(m.email): m.user_id for m in members if m.email}
        names: dict[str, list[UUID]] = {}
        for member in members:
            if member.name.strip():
                names.setdefault(_fold(member.name), []).append(member.user_id)
        self._by_name = {name: ids[0] for name, ids in names.items() if len(ids) == 1}

    def match(self, person: PlannedPerson) -> UUID | None:
        if person.email and _fold(person.email) in self._by_email:
            return self._by_email[_fold(person.email)]
        if person.name:
            return self._by_name.get(_fold(person.name))
        return None


def _anonymous(person: PlannedPerson) -> bool:
    return not person.name and not person.email and person.source_id is not None


def resolve_people(plan: Plan, members: list[Member], importer: UUID | None = None) -> None:
    """Replaces the planned people of every person value by account ids, in place.
    `importer`: the account running the import, given a lone anonymous account."""
    matcher = PeopleMatcher(members)
    missing: dict[str, dict[str, None]] = {}
    anonymous = {
        person.source_id
        for item in plan.items
        for value in item.properties
        if value.type == "person" and isinstance(value.value, list)
        for person in value.value
        if isinstance(person, PlannedPerson) and _anonymous(person)
    }
    sole: UUID | None = None
    if len(anonymous) == 1 and importer is not None and any(m.user_id == importer for m in members):
        sole = importer
        plan.warn(
            tr(
                "People: the only account of the source ({account}) goes to the account that"
                " imports",
                account=next(iter(anonymous)),
            )
        )

    def resolve(value: PlannedValue) -> None:
        if value.type != "person" or not isinstance(value.value, list):
            return
        ids: list[str] = []
        for person in value.value:
            if not isinstance(person, PlannedPerson):
                continue
            found = sole if sole is not None and _anonymous(person) else matcher.match(person)
            if found is None:
                missing.setdefault(value.name, {})[person.label] = None
            elif str(found) not in ids:
                ids.append(str(found))
        # No match: the page still carries the property, empty (ADR 0017).
        value.value = ids or None

    for item in plan.items:
        for value in item.properties:
            resolve(value)
    for name, people in missing.items():
        listed = ", ".join(list(people)[:10]) + (" …" if len(people) > 10 else "")
        plan.warn(
            tr(
                "Property “{name}”: people missing from the workspace, not kept: {listed}",
                name=name,
                listed=listed,
            )
        )
