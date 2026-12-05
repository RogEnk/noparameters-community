"""Group-based forum permissions.

A member may do something in a forum if any of their groups has a
``ForumPermission`` row for that forum allowing it. Visitors who are not
logged in use the guest group. Superusers and admin groups may do everything.
"""

from apps.accounts.models import MemberGroup

from .models import Forum, ForumPermission

ACTIONS = ("view", "read", "start_topics", "reply", "upload", "download")


def groups_for(user):
    if user is None or not user.is_authenticated:
        guest = MemberGroup.guest_group()
        return [guest] if guest else []
    return user.member_groups()


def is_unrestricted(user):
    return bool(
        user is not None
        and user.is_authenticated
        and (user.is_superuser or user.in_any_group(is_admin=True))
    )


def can(user, action, forum):
    """Return True if ``user`` may perform ``action`` in ``forum``."""
    if action not in ACTIONS:
        raise ValueError(f"Unknown forum action: {action}")
    if is_unrestricted(user):
        return True
    groups = groups_for(user)
    if not groups:
        return False
    return ForumPermission.objects.filter(
        forum=forum, group__in=groups, **{f"can_{action}": True}
    ).exists()


def forums_where(user, action):
    """Queryset of forums where ``user`` may perform ``action``."""
    if action not in ACTIONS:
        raise ValueError(f"Unknown forum action: {action}")
    if is_unrestricted(user):
        return Forum.objects.all()
    groups = groups_for(user)
    return Forum.objects.filter(
        permissions__group__in=groups, **{f"permissions__can_{action}": True}
    ).distinct()


# Moderators -------------------------------------------------------------------

def moderated_forum_ids(user, warn=False):
    """Ids of the forums ``user`` moderates as a forum moderator (apps/moderation).

    With ``warn``, only those where they may also warn members. Members of a
    moderator or admin group moderate every forum: check ``moderates()``
    rather than this for a yes or no.
    """
    if user is None or not user.is_authenticated:
        return frozenset()
    attr = "_warn_forum_ids" if warn else "_moderated_forum_ids"
    cached = getattr(user, attr, None)
    if cached is not None:
        return cached
    from django.db.models import Q

    from apps.moderation.models import ForumModerator

    rows = ForumModerator.objects.filter(Q(user=user) | Q(group__in=[g.pk for g in user.member_groups()]))
    if warn:
        rows = rows.filter(can_warn=True)
    rows = list(rows.values_list("forum_id", "include_subforums"))
    ids = set()
    if rows:
        children = {}
        if any(sub for _, sub in rows):
            for pk, parent_id in Forum.objects.values_list("pk", "parent_id"):
                children.setdefault(parent_id, []).append(pk)
        for forum_id, include_subforums in rows:
            todo = [forum_id]
            while todo:
                pk = todo.pop()
                if pk not in ids:
                    ids.add(pk)
                    if include_subforums:
                        todo.extend(children.get(pk, []))
    setattr(user, attr, frozenset(ids))
    return getattr(user, attr)


def moderates(user, forum):
    """True if ``user`` may use the moderator tools in ``forum``.

    Superusers, admin groups and moderator groups moderate every forum; forum
    moderators only the forums they were given.
    """
    if user is None or not user.is_authenticated:
        return False
    if user.is_forum_moderator:
        return True
    forum_id = getattr(forum, "pk", forum)
    return forum_id is not None and forum_id in moderated_forum_ids(user)


def moderates_any(user):
    """True for global moderators and for anyone who moderates at least one forum."""
    return bool(user is not None and user.is_authenticated
                and (user.is_forum_moderator or moderated_forum_ids(user)))


def moderated_forums(user):
    """Queryset of forums ``user`` moderates."""
    if user is not None and user.is_authenticated and user.is_forum_moderator:
        return Forum.objects.all()
    return Forum.objects.filter(pk__in=moderated_forum_ids(user))
