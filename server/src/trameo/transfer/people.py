"""People named by an import (#23) matched to the members of the workspace.

A source names a person by e-mail and name (Notion), or only by its own user id
(AFFiNE). Each is matched to a member by e-mail first, then by name when exactly one
member has it (accents and case ignored). A person not found is left out of the value and
named in the report, once per property.
"""

import unicodedata
from dataclasses import dataclass
from uuid import UUID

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


def resolve_people(plan: Plan, members: list[Member]) -> None:
    """Replaces the planned people of every person value by account ids, in place."""
    matcher = PeopleMatcher(members)
    missing: dict[str, dict[str, None]] = {}

    def resolve(value: PlannedValue) -> None:
        if value.type != "person" or not isinstance(value.value, list):
            return
        ids: list[str] = []
        for person in value.value:
            if not isinstance(person, PlannedPerson):
                continue
            found = matcher.match(person)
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
        plan.warn(f"propriété « {name} » : personnes absentes de l'espace, non reprises : {listed}")
