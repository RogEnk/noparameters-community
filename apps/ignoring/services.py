"""Who a member ignores, and what of theirs is hidden.

Staff (administrators and moderators) can't be ignored, so members always see
moderators' posts and warnings. A member who becomes staff after being ignored
stops being hidden, without the ignore being removed.
"""

from django.contrib.auth import get_user_model
from django.db.models import Q

from .models import IgnoredMember

KINDS = IgnoredMember.KINDS


def is_staff_member(member):
    return bool(member.is_superuser or member.is_staff or member.is_forum_moderator)


def can_ignore(user, member):
    """Whether ``user`` may ignore ``member``."""
    return bool(
        user.is_authenticated and member is not None and member.pk != user.pk
        and member.is_active and not is_staff_member(member)
    )


def _staff_ids(ids):
    """The staff among these member ids."""
    if not ids:
        return set()
    staff = (
        Q(is_superuser=True) | Q(is_staff=True)
        | Q(primary_group__is_moderator=True) | Q(primary_group__is_admin=True)
        | Q(secondary_groups__is_moderator=True) | Q(secondary_groups__is_admin=True)
    )
    return set(get_user_model().objects.filter(staff, pk__in=ids).values_list("pk", flat=True))


def _load(user):
    rows = list(IgnoredMember.objects.filter(owner=user).values("ignored_id", *KINDS))
    staff = _staff_ids({row["ignored_id"] for row in rows})
    found = {kind: set() for kind in KINDS}
    for row in rows:
        if row["ignored_id"] in staff:
            continue
        for kind in KINDS:
            if row[kind]:
                found[kind].add(row["ignored_id"])
    return {kind: frozenset(ids) for kind, ids in found.items()}


def ignored_ids(user, kind):
    """Ids of the members whose ``kind`` (posts, signatures, messages, chat, mentions) ``user`` hides.

    Read once per request: the answer is kept on the user object.
    """
    if kind not in KINDS:
        raise ValueError(f"Unknown kind: {kind}")
    if user is None or not user.is_authenticated:
        return frozenset()
    cache = getattr(user, "_ignored_cache", None)
    if cache is None:
        cache = user._ignored_cache = _load(user)
    return cache[kind]


def owners_ignoring(member, kind, owner_ids):
    """Which of ``owner_ids`` hide ``member``'s ``kind``."""
    if kind not in KINDS:
        raise ValueError(f"Unknown kind: {kind}")
    owner_ids = set(owner_ids)
    if not owner_ids or member is None or is_staff_member(member):
        return set()
    return set(
        IgnoredMember.objects.filter(owner_id__in=owner_ids, ignored=member, **{kind: True})
        .values_list("owner_id", flat=True)
    )


def ignores(owner, member, kind):
    """Whether ``owner`` hides ``member``'s ``kind``."""
    owner_id = getattr(owner, "pk", owner)
    return owner_id in owners_ignoring(member, kind, [owner_id])


def ignore(owner, member, **kinds):
    """Start ignoring ``member`` (everything, unless ``kinds`` says otherwise), or change what is hidden."""
    if not can_ignore(owner, member):
        raise ValueError("That member can't be ignored.")
    values = {kind: bool(kinds.get(kind, True)) for kind in KINDS}
    row, _ = IgnoredMember.objects.update_or_create(owner=owner, ignored=member, defaults=values)
    owner.__dict__.pop("_ignored_cache", None)
    return row


def stop_ignoring(owner, member_id):
    owner.__dict__.pop("_ignored_cache", None)
    return IgnoredMember.objects.filter(owner=owner, ignored_id=member_id).delete()[0] > 0
