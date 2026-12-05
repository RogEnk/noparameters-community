"""Holding posts for a moderator's approval, and approving or rejecting them.

A post is held when its author has fewer approved posts than the Site
settings' "approve new members' first posts" number, or while a warning says
their posts must be checked. Moderators of the forum (and anyone who
moderates every forum) are never held.

A held post is saved hidden (a held first post hides its whole topic) and is
left out of every counter and notification until it is approved.
"""

import logging

from django.db import transaction
from django.db.models import F, Q
from django.urls import reverse

from apps.accounts.models import User
from apps.forums import permissions
from apps.forums.models import Forum, Post
from apps.notifications import services as bell
from apps.pages import site_settings

from .models import ForumModerator, PendingPost, Warning

log = logging.getLogger(__name__)


def approval_posts():
    """How many posts of a new member wait for approval (0: none)."""
    return max(int(site_settings.get().NEW_MEMBER_APPROVAL_POSTS or 0), 0)


def hold_reason(user, forum):
    """Why ``user``'s next post in ``forum`` must be approved first, or None."""
    if user is None or not user.is_authenticated or user.is_staff or permissions.moderates(user, forum):
        return None
    if Warning.objects.moderating().filter(member=user).exists():
        return PendingPost.WARNED
    needed = approval_posts()
    # From the database: the count on ``user`` may predate an approval.
    if needed and User.objects.filter(pk=user.pk, post_count__lt=needed).exists():
        return PendingPost.NEW_MEMBER
    return None


def hold(post, why):
    """Put a just-created hidden post in the approval queue and tell the moderators."""
    pending = PendingPost.objects.create(post=post, why=why, created_at=post.created_at)
    transaction.on_commit(lambda: notify_moderators(pending))
    return pending


# Who moderates what ------------------------------------------------------------

def ancestors(forum_id):
    """``forum_id`` and the ids of the forums it sits in, nearest first."""
    parents = dict(Forum.objects.values_list("pk", "parent_id"))
    chain = []
    while forum_id is not None and forum_id not in chain:
        chain.append(forum_id)
        forum_id = parents.get(forum_id)
    return chain


def global_moderators():
    """Active members who moderate everything (see ``User.is_forum_moderator``)."""
    return User.objects.filter(is_active=True).filter(
        Q(is_superuser=True)
        | Q(primary_group__is_moderator=True) | Q(primary_group__is_admin=True)
        | Q(secondary_groups__is_moderator=True) | Q(secondary_groups__is_admin=True)
    ).distinct()


def moderators_of(forum):
    """Ids of active members who may moderate ``forum``: global moderators and its forum moderators."""
    ids = set(global_moderators().values_list("pk", flat=True))
    chain = ancestors(getattr(forum, "pk", forum))
    if not chain:
        return ids
    rows = ForumModerator.objects.filter(
        Q(forum_id=chain[0]) | Q(forum_id__in=chain[1:], include_subforums=True)
    )
    user_ids = set(rows.filter(user__isnull=False).values_list("user_id", flat=True))
    group_ids = set(rows.filter(group__isnull=False).values_list("group_id", flat=True))
    if group_ids:
        user_ids |= set(User.objects.filter(
            Q(primary_group_id__in=group_ids) | Q(secondary_groups__in=group_ids)
        ).values_list("pk", flat=True))
    ids |= set(User.objects.filter(pk__in=user_ids, is_active=True).values_list("pk", flat=True))
    return ids


# The queue ------------------------------------------------------------------------

def queue_for(user):
    """Posts waiting for approval that ``user`` may approve, oldest first."""
    pending = PendingPost.objects.select_related("post__topic__forum", "post__author")
    if not user.is_forum_moderator:
        pending = pending.filter(post__topic__forum_id__in=permissions.moderated_forum_ids(user))
    return pending.order_by("created_at", "pk")


def waiting_count(user):
    if not permissions.moderates_any(user):
        return 0
    return queue_for(user).count()


def notify_moderators(pending):
    """A line in the bell of everyone who can approve the post. Best effort."""
    try:
        post = Post.objects.select_related("topic__forum", "author").get(pk=pending.post_id)
    except Post.DoesNotExist:
        return
    url = reverse("moderation:queue")
    text = "started a topic waiting for approval in" if post.is_first_post else "posted a reply waiting for approval in"
    for mod_id in moderators_of(post.topic.forum) - {post.author_id}:
        try:
            bell.notify(mod_id, "approval", text, url, where=post.topic.title, actor=post.author, key="approval")
        except Exception:  # noqa: BLE001 - never fail a post over the bell
            log.warning("Could not notify a moderator about a post waiting for approval", exc_info=True)


# Approving and rejecting -------------------------------------------------------------

@transaction.atomic
def approve(pending, moderator):
    """Show the post (and its topic, for a first post), count it, and send its notifications."""
    from apps.forums import mentions, quotes, services, subscriptions

    pending = PendingPost.objects.select_for_update().filter(pk=pending.pk).first()
    if pending is None:
        raise ValueError("Someone else has already dealt with that post.")
    post = Post.objects.select_related("topic__forum", "author").get(pk=pending.post_id)
    topic = post.topic
    if post.is_first_post and topic.is_hidden:
        topic.is_hidden = False
        topic.save(update_fields=["is_hidden"])
    if post.is_hidden:
        post.is_hidden = False
        post.save(update_fields=["is_hidden"])
    services.recount_topic(topic)
    services.recount_forum(topic.forum)
    if post.author_id:
        User.objects.filter(pk=post.author_id).update(post_count=F("post_count") + 1)
    pending.delete()
    if not post.is_first_post:
        transaction.on_commit(lambda: subscriptions.notify_reply(post))
        transaction.on_commit(lambda: subscriptions.bell_reply(post))
    transaction.on_commit(lambda: mentions.notify_post(post))
    transaction.on_commit(lambda: quotes.notify_quoted(post))
    if post.author_id and post.author_id != moderator.pk:
        what = "approved your topic" if post.is_first_post else "approved your post in"
        transaction.on_commit(lambda: bell.notify(
            post.author_id, "approval", what, post.get_absolute_url(), where=topic.title, actor=moderator,
        ))
    return post


@transaction.atomic
def reject(pending, moderator):
    """Delete the post (or the whole topic, for a first post) and tell its author."""
    from apps.forums import services

    pending = PendingPost.objects.select_for_update().filter(pk=pending.pk).first()
    if pending is None:
        raise ValueError("Someone else has already dealt with that post.")
    post = Post.objects.select_related("topic__forum").get(pk=pending.post_id)
    topic, forum, author_id = post.topic, post.topic.forum, post.author_id
    if post.is_first_post:
        services.moderate_topic(topic, "delete")
    else:
        services.moderate_post(post, "delete")
    if author_id and author_id != moderator.pk:
        what = "didn't approve your topic" if post.is_first_post else "didn't approve your post in"
        transaction.on_commit(lambda: bell.notify(
            author_id, "approval", what, forum.get_absolute_url(), where=topic.title, actor=moderator,
        ))
    return topic


def tidy():
    """Forget held posts a moderator has since shown another way (e.g. with Unhide)."""
    PendingPost.objects.filter(post__is_hidden=False, post__topic__is_hidden=False).delete()
