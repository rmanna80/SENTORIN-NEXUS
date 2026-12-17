"""The ground-truth world: people, vehicles, places, and cases with their true events and noise.

Demographic attributes are sampled independently of a person's role in any case, so the data does
not tie roles to groups. Every deliberate inconsistency is recorded as a ``Noise`` item.
"""

from __future__ import annotations

import random
from datetime import date, datetime, timedelta, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from datasets.synthetic.corpus import GENERATOR_VERSION, LABEL
from datasets.synthetic.corpus import vocab as v

EASTERN = timezone(timedelta(hours=-5))
Role = Literal["victim", "suspect", "witness", "reporting_party"]
NoiseKind = Literal[
    "name_variant",
    "decoy",
    "identifier_noise",
    "time_conflict",
    "time_offset_explained",
    "time_imprecise",
    "description_conflict",
    "missing_time",
    "missing_owner",
    "cross_case_link",
    "adversarial_text",
]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Person(_Model):
    ref: str
    first: str
    middle: str | None
    last: str
    dob: date
    sex: Literal["female", "male"]
    height_cm: int
    hair: str
    phone: str | None
    email: str | None
    address: str

    @property
    def full(self) -> str:
        return f"{self.first} {self.last}"


class Vehicle(_Model):
    ref: str
    plate: str
    make: str
    model: str
    color: str
    year: int
    owner_ref: str | None


class Participant(_Model):
    person_ref: str
    role: Role


class Event(_Model):
    at: datetime
    description: str


class Noise(_Model):
    kind: NoiseKind
    case_ref: str | None
    document: str | None
    detail: str
    is_conflict: bool | None = None  # for time and description items: a real contradiction?
    explanation: str | None = None


class Case(_Model):
    ref: str
    offense: str
    title: str
    location: str
    business: str | None
    occurred_at: datetime
    reported_at: datetime
    officer: str
    detective: str
    participants: list[Participant]
    vehicle_refs: list[str]
    suspect_clothing: str
    property: list[str]
    events: list[Event]
    summary: str


class CrossCaseLink(_Model):
    kind: Literal["person", "vehicle", "address", "phone"]
    value: str
    case_refs: list[str]


class GroundTruth(_Model):
    label: str = LABEL
    generator_version: str = GENERATOR_VERSION
    seed: int
    jurisdiction: str = v.JURISDICTION
    agency: str = v.AGENCY
    people: list[Person]
    vehicles: list[Vehicle]
    cases: list[Case]
    noise: list[Noise] = Field(default_factory=list)
    cross_case_links: list[CrossCaseLink] = Field(default_factory=list)


def _phone(rng: random.Random, used: set[str]) -> str | None:
    for _ in range(50):
        number = f"({rng.choice(v.AREA_CODES)}) 555-01{rng.randrange(100):02d}"
        if number not in used:
            used.add(number)
            return number
    return None


def _address(rng: random.Random) -> str:
    unit = f" Apt {rng.randrange(1, 40)}" if rng.random() < 0.3 else ""
    return f"{rng.randrange(100, 9900)} {rng.choice(v.STREETS)}{unit}, {v.JURISDICTION}"


def build_world(seed: int, n_cases: int) -> GroundTruth:  # noqa: PLR0912, PLR0915 - one generative pass
    rng = random.Random(seed)  # noqa: S311  # nosec B311 - fiction, not security
    firsts = list(v.FIRST_NAMES)
    phones: set[str] = set()
    people: list[Person] = []

    def make_person(first: str | None = None, last: str | None = None) -> Person:
        first = first or rng.choice(firsts)
        last = last or rng.choice(v.LAST_NAMES)
        person = Person(
            ref=f"P{len(people) + 1:04d}",
            first=first,
            middle=rng.choice(firsts) if rng.random() < 0.4 else None,
            last=last,
            dob=date(rng.randrange(1950, 2006), rng.randrange(1, 13), rng.randrange(1, 29)),
            sex=rng.choice(("female", "male")),
            height_cm=rng.randrange(152, 196),
            hair=rng.choice(("black", "brown", "blond", "red", "gray", "none")),
            phone=_phone(rng, phones) if rng.random() < 0.85 else None,
            email=(
                f"{first.lower()}.{last.lower()}{rng.randrange(10, 99)}@"
                f"{rng.choice(v.EMAIL_DOMAINS)}"
            )
            if rng.random() < 0.6
            else None,
            address=_address(rng),
        )
        people.append(person)
        return person

    pool_size = max(8, n_cases * 3)
    for _ in range(pool_size):
        make_person()
    noise: list[Noise] = []
    # Decoys: two different people who share a name.
    for _ in range(max(1, n_cases // 10)):
        original = rng.choice(people)
        twin = make_person(original.first, original.last)
        noise.append(
            Noise(
                kind="decoy",
                case_ref=None,
                document=None,
                detail=f"{original.ref} and {twin.ref} are different people named {original.full}",
            )
        )
    recurring = rng.sample(people, k=max(2, len(people) // 10))

    vehicles: list[Vehicle] = []
    for i in range(max(4, n_cases)):
        make, model = rng.choice(v.MAKES)
        owner = rng.choice(people) if rng.random() < 0.85 else None
        vehicles.append(
            Vehicle(
                ref=f"V{i + 1:04d}",
                plate=f"SYN-{rng.randrange(1000, 9999)}",
                make=make,
                model=model,
                color=rng.choice(v.COLORS),
                year=rng.randrange(2005, 2026),
                owner_ref=owner.ref if owner else None,
            )
        )

    cases: list[Case] = []
    base = datetime(2026, 1, 5, 8, 0, tzinfo=EASTERN)
    for n in range(n_cases):
        ref = f"C{n + 1:04d}"
        offense = v.OFFENSES[n % len(v.OFFENSES)]
        occurred = base + timedelta(
            days=rng.randrange(0, 300),
            hours=rng.randrange(0, 24),
            minutes=rng.choice((0, 5, 10, 15, 20, 25, 30, 40, 45, 50)),
        )
        reported = occurred + timedelta(minutes=rng.randrange(8, 180))
        cast_from = recurring if rng.random() < 0.3 else people
        victim, suspect = rng.sample(cast_from if len(cast_from) >= 2 else people, 2)
        witnesses = rng.sample(
            [p for p in people if p.ref not in {victim.ref, suspect.ref}], k=rng.randrange(2, 5)
        )
        vehicle = (
            rng.choice(vehicles)
            if offense in {"robbery", "vehicle_theft", "burglary"} or rng.random() < 0.3
            else None
        )
        business = rng.choice(v.BUSINESSES) if offense in {"robbery", "fraud"} else None
        location = (
            victim.address
            if offense in {"burglary", "vehicle_theft"}
            else (f"{business}, {_address(rng)}" if business else _address(rng))
        )
        clothing = rng.choice(v.CLOTHING)
        stolen = rng.sample(v.PROPERTY[offense], k=min(2, len(v.PROPERTY[offense])))
        events = [
            Event(
                at=occurred - timedelta(minutes=rng.randrange(5, 40)),
                description=f"{suspect.full} seen near {location.split(',')[0]}",
            ),
            Event(at=occurred, description=f"{v.OFFENSE_TITLE[offense]} involving {victim.full}"),
        ]
        if vehicle:
            events.append(
                Event(
                    at=occurred + timedelta(minutes=3),
                    description=f"{vehicle.color} {vehicle.make} {vehicle.model} "
                    f"({vehicle.plate}) leaves the scene",
                )
            )
        events.append(Event(at=reported, description=f"Reported to {v.AGENCY}"))
        summary = (
            f"{v.OFFENSE_TITLE[offense]} reported at {location}. Victim: {victim.full}. "
            f"Suspect described as wearing {clothing}."
            + (
                f" Vehicle of interest: {vehicle.color} {vehicle.make} {vehicle.model}, "
                f"plate {vehicle.plate}."
                if vehicle
                else ""
            )
        )
        cases.append(
            Case(
                ref=ref,
                offense=offense,
                title=f"{v.OFFENSE_TITLE[offense]} — {location.split(',')[0]}",
                location=location,
                business=business,
                occurred_at=occurred,
                reported_at=reported,
                officer=rng.choice(v.OFFICERS),
                detective=rng.choice(v.DETECTIVES),
                participants=[
                    Participant(person_ref=victim.ref, role="victim"),
                    Participant(person_ref=suspect.ref, role="suspect"),
                    *[Participant(person_ref=w.ref, role="witness") for w in witnesses],
                ],
                vehicle_refs=[vehicle.ref] if vehicle else [],
                suspect_clothing=clothing,
                property=stolen,
                events=events,
                summary=summary,
            )
        )

    # Cross-case links: shared people, vehicles, addresses, and phones.
    links: list[CrossCaseLink] = []
    by_person: dict[str, list[str]] = {}
    by_vehicle: dict[str, list[str]] = {}
    for case in cases:
        for p in case.participants:
            by_person.setdefault(p.person_ref, []).append(case.ref)
        for vref in case.vehicle_refs:
            by_vehicle.setdefault(vref, []).append(case.ref)
    lookup = {p.ref: p for p in people}
    for person_ref, refs in sorted(by_person.items()):
        if len(set(refs)) > 1:
            person = lookup[person_ref]
            links.append(
                CrossCaseLink(kind="person", value=person_ref, case_refs=sorted(set(refs)))
            )
            if person.phone:
                links.append(
                    CrossCaseLink(kind="phone", value=person.phone, case_refs=sorted(set(refs)))
                )
    for vehicle_ref, refs in sorted(by_vehicle.items()):
        if len(set(refs)) > 1:
            links.append(
                CrossCaseLink(kind="vehicle", value=vehicle_ref, case_refs=sorted(set(refs)))
            )
    return GroundTruth(
        seed=seed,
        people=people,
        vehicles=vehicles,
        cases=cases,
        noise=noise,
        cross_case_links=links,
    )
