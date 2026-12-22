"""People named by an import (#23) matched to the members of the workspace.

A source names a person by e-mail and name (Notion), or only by its own user id
(AFFiNE). Each is matched to a member by e-mail first, then by name when exactly one
member has it (accents and case ignored). A person not found is left out of the value and
named in the report, once per property.

People no member matches, and every account of a source known only by its own ids
(AFFiNE backups), are asked to the person who imports before anything is written (#26):
they choose a member for each, or leave it out.
"""

import unicodedata
from collections.abc import Mapping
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


def person_key(person: PlannedPerson) -> str:
    """Identifies a person of the source across the values of an import."""
    if person.source_id:
        return person.source_id
    if person.email:
        return "email:" + _fold(person.email)
    return "name:" + _fold(person.name or "")


@dataclass(slots=True)
class PersonQuestion:
    """A person of the source no member matches, to be mapped by hand (#26)."""

    key: str
    label: str
    email: str | None
    count: int
    columns: list[str]
    # The member proposed: the account that imports, for the only account of a source
    # that names people by its own ids.
    suggested: UUID | None = None


def _person_values(plan: Plan) -> list[tuple[PlannedValue, PlannedPerson]]:
    return [
        (value, person)
        for item in plan.items
        for value in item.properties
        if value.type == "person" and isinstance(value.value, list)
        for person in value.value
        if isinstance(person, PlannedPerson)
    ]


def people_questions(
    plan: Plan, members: list[Member], importer: UUID | None = None
) -> list[PersonQuestion]:
    """The people of the source that match no member (by e-mail, then name), with how
    many values name them and in which properties; the most named first. A source known
    only by its own ids is always asked: with a single account, the account that imports
    is proposed."""
    matcher = PeopleMatcher(members)
    found: dict[str, PersonQuestion] = {}
    anonymous: set[str] = set()
    for value, person in _person_values(plan):
        if not _anonymous(person) and matcher.match(person) is not None:
            continue
        key = person_key(person)
        if _anonymous(person):
            anonymous.add(key)
        question = found.get(key)
        if question is None:
            question = found[key] = PersonQuestion(key, person.label, person.email, 0, [])
        question.count += 1
        if value.name not in question.columns:
            question.columns.append(value.name)
    if len(anonymous) == 1 and importer is not None and any(m.user_id == importer for m in members):
        found[next(iter(anonymous))].suggested = importer
    return sorted(found.values(), key=lambda q: (-q.count, q.label.casefold()))


def resolve_people(
    plan: Plan, members: list[Member], answers: Mapping[str, UUID | None] | None = None
) -> None:
    """Replaces the planned people of every person value by account ids, in place: the
    member chosen for them (`answers`, by `person_key`; None: not kept), else the member
    matched by e-mail or name. A person left out is named in the report, once per
    property."""
    matcher = PeopleMatcher(members)
    chosen = dict(answers or {})
    missing: dict[str, dict[str, None]] = {}

    def resolve(value: PlannedValue) -> None:
        if value.type != "person" or not isinstance(value.value, list):
            return
        ids: list[str] = []
        for person in value.value:
            if not isinstance(person, PlannedPerson):
                continue
            key = person_key(person)
            if key in chosen:
                found = chosen[key]
            else:
                found = None if _anonymous(person) else matcher.match(person)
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
