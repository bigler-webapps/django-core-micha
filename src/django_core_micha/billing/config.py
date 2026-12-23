"""The billing settings read lazily, among them the app's own answers about its projects.

With ``DCM_BILLING_PROJECTS`` the shared balance pays in the payer's own projects and the payer gives seats to
their members. The core checks the shape of every answer of the app and never fills a gap with a guess.
"""
import logging
from collections.abc import Mapping
from dataclasses import dataclass

from django.conf import settings
from django.db import transaction
from django.utils.module_loading import import_string

log = logging.getLogger(__name__)

OWNERS_UNAVAILABLE = "project_owner_unavailable"
PEOPLE_UNAVAILABLE = "project_people_unavailable"


class ProjectsUnavailable(Exception):
    """The app could not answer; ``code`` is the refusal the caller passes on."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Person:
    user_id: int | None  # None: an open project invitation
    email: str | None  # as the app names it
    name: str


def central_payment_settings():
    """Read the central payment connection lazily; the app's one credential is its enrollment credential."""
    return (getattr(settings, "BCO_PAYMENTS_URL", ""),
            getattr(settings, "DCM_AI_POLICY_ENROLLMENT_CREDENTIAL", ""),
            getattr(settings, "BCO_PAYMENTS_ENVIRONMENT", ""))


def counts_by_owner():
    """Whether projects count by their owner: the app has set ``DCM_BILLING_PROJECTS``."""
    return getattr(settings, "DCM_BILLING_PROJECTS", None) not in (None, "")


def _projects_object():
    value = settings.DCM_BILLING_PROJECTS
    return import_string(value) if isinstance(value, str) else value


def projects_setting_problem():
    """Why a set ``DCM_BILLING_PROJECTS`` is unusable, or ``""``; an unset setting is fine."""
    if not counts_by_owner():
        return ""
    try:
        named = _projects_object()
    except Exception as exc:
        return f"DCM_BILLING_PROJECTS cannot be loaded ({type(exc).__name__})."
    if isinstance(named, type) or not all(callable(getattr(named, name, None)) for name in ("owners", "people")):
        return "DCM_BILLING_PROJECTS must name an object, not a class, with owners(project_refs) and people(payer)."
    return ""


def _ask(code, read):
    """Run one of the app's answers; every failure is ``code`` and leaves the caller's transaction usable."""
    try:
        with transaction.atomic():
            return read(_projects_object())
    except Exception as exc:
        log.error("DCM_BILLING_PROJECTS could not answer (%s, %s)", code, type(exc).__name__)
        raise ProjectsUnavailable(code) from None


def project_owners(project_refs):
    """``{project_ref: owner's user id}`` of the known ones among ``project_refs``, in one question to the app."""
    def read(named):
        answer = named.owners(list(project_refs))
        if not isinstance(answer, Mapping):
            raise TypeError("owners_must_be_a_mapping")
        owners, asked = dict(answer), set(project_refs)
        if not all(ref in asked and type(owner) is int for ref, owner in owners.items()):
            raise ValueError("owners_answer_unusable")
        return owners

    return _ask(OWNERS_UNAVAILABLE, read)


def _person(item):
    if not isinstance(item, Mapping):
        raise TypeError("person_must_be_a_mapping")
    user_id, email, name = item.get("user_id"), item.get("email"), item.get("name")
    if ((user_id is not None and type(user_id) is not int) or (email is not None and not isinstance(email, str))
            or not isinstance(name, str)):
        raise TypeError("person_field_unusable")
    email = (email or "").strip() or None
    if user_id is None and email is None:
        raise ValueError("person_needs_a_user_id_or_an_address")
    return Person(user_id, email, name.strip())


def project_people(payer):
    """The persons of the projects ``payer`` owns, without the payer: one entry per user and per open address."""
    def read(named):
        answer = named.people(payer)
        if isinstance(answer, (str, bytes, Mapping)):
            raise TypeError("people_must_be_a_list")
        people, member_addresses = {}, set()
        for person in map(_person, answer):
            if person.user_id == payer.pk:
                continue
            if person.user_id is not None and person.email:
                member_addresses.add(person.email.lower())
            key = person.user_id if person.user_id is not None else person.email.lower()
            if key not in people or (person.email and not people[key].email):
                people[key] = person
        # An open invitation to a listed member's address is that member.
        return [person for person in people.values()
                if person.user_id is not None or person.email.lower() not in member_addresses]

    return _ask(PEOPLE_UNAVAILABLE, read)
