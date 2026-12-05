"""Creating and editing posts while keeping the denormalised counters right."""

from django.db import transaction
from django.db.models import F
from django.utils import timezone

from apps.accounts.models import User

from . import attachments, mentions, permissions, quotes, subscriptions
from .models import Forum, Post, PostRevision, Topic


def client_ip(request):
    return request.META.get("REMOTE_ADDR") or None


def _hold_reason(author, forum):
    """Why a new post must wait for a moderator (apps/moderation/approval.py), or None."""
    from apps.moderation import approval

    return approval.hold_reason(author, forum)


def _hold(post, why):
    from apps.moderation import approval

    approval.hold(post, why)


@transaction.atomic
def create_topic(forum, author, title, content, ip=None):
    """Start a topic. ``topic.is_pending`` says it waits for a moderator's approval."""
    now = timezone.now()
    held = _hold_reason(author, forum)
    topic = Topic.objects.create(
        forum=forum, title=title.strip(), author=author, created_at=now, last_post_at=now,
        is_hidden=bool(held),
    )
    post = Post.objects.create(
        topic=topic, author=author, content=content, created_at=now,
        ip_address=ip, is_first_post=True, is_hidden=bool(held),
    )
    topic.is_pending = bool(held)
    if held:
        # Hidden, uncounted and unannounced until a moderator approves it.
        attachments.link_to_post(post, author)
        _hold(post, held)
        return topic
    Forum.objects.filter(pk=forum.pk).update(
        topic_count=F("topic_count") + 1, post_count=F("post_count") + 1, last_post=post
    )
    User.objects.filter(pk=author.pk).update(post_count=F("post_count") + 1)
    attachments.link_to_post(post, author)
    transaction.on_commit(lambda: mentions.notify_post(post))
    transaction.on_commit(lambda: quotes.notify_quoted(post))
    return topic


@transaction.atomic
def create_reply(topic, author, content, ip=None):
    """Add a reply. ``post.is_pending`` says it waits for a moderator's approval."""
    now = timezone.now()
    held = _hold_reason(author, topic.forum)
    post = Post.objects.create(
        topic=topic, author=author, content=content, created_at=now, ip_address=ip, is_hidden=bool(held),
    )
    post.is_pending = bool(held)
    if held:
        attachments.link_to_post(post, author)
        _hold(post, held)
        return post
    Topic.objects.filter(pk=topic.pk).update(reply_count=F("reply_count") + 1, last_post_at=now)
    Forum.objects.filter(pk=topic.forum_id).update(post_count=F("post_count") + 1, last_post=post)
    User.objects.filter(pk=author.pk).update(post_count=F("post_count") + 1)
    attachments.link_to_post(post, author)
    # Email followers once the reply is saved for good.
    transaction.on_commit(lambda: subscriptions.notify_reply(post))
    transaction.on_commit(lambda: subscriptions.bell_reply(post))
    transaction.on_commit(lambda: mentions.notify_post(post))
    transaction.on_commit(lambda: quotes.notify_quoted(post))
    return post


@transaction.atomic
def edit_post(post, editor, content, title=None, reason=""):
    """Save an edit, keeping the text it replaces in the post's edit history."""
    title = (title or "").strip()
    # Lock the row so two edits at once each keep the text they really replaced.
    post.content = Post.objects.select_for_update().values_list("content", flat=True).get(pk=post.pk)
    old_title = post.topic.title if post.is_first_post else ""
    retitle = bool(title) and post.is_first_post and title != post.topic.title
    if content == post.content and not retitle:
        return False
    now = timezone.now()
    PostRevision.objects.create(
        post=post, content=post.content, title=old_title, edited_at=now,
        edited_by=editor, edited_by_name=editor.username, reason=reason.strip()[:255],
    )
    post.content = content
    post.edited_at = now
    post.edited_by_name = editor.username
    post.edit_reason = reason.strip()[:255]
    post.save(update_fields=["content", "edited_at", "edited_by_name", "edit_reason"])
    attachments.link_to_post(post, editor)
    transaction.on_commit(lambda: mentions.notify_post(post))  # names added in the edit
    transaction.on_commit(lambda: quotes.notify_quoted(post))
    if retitle:
        post.topic.title = title
        post.topic.save(update_fields=["title"])
    return True


def can_edit(user, post):
    if not user.is_authenticated:
        return False
    if permissions.moderates(user, post.topic.forum_id):
        return True
    return post.author_id == user.pk and not post.topic.is_locked


def recount_topic(topic):
    visible = topic.posts.filter(is_hidden=False)
    last = visible.order_by("-created_at", "-pk").first()
    topic.reply_count = max(visible.count() - 1, 0)
    if last:
        topic.last_post_at = last.created_at
    topic.save(update_fields=["reply_count", "last_post_at"])


def recount_forum(forum):
    topics = forum.topics.filter(is_hidden=False)
    posts = Post.objects.filter(topic__in=topics, is_hidden=False)
    forum.topic_count = topics.count()
    forum.post_count = posts.count()
    forum.last_post = posts.order_by("-created_at", "-pk").first()
    forum.save(update_fields=["topic_count", "post_count", "last_post"])


TOPIC_ACTIONS = {"pin", "unpin", "lock", "unlock", "hide", "unhide", "move", "delete"}
POST_ACTIONS = {"hide", "unhide", "delete"}


@transaction.atomic
def moderate_topic(topic, action, target_forum=None):
    """Apply a moderator action. Returns the forum to send the moderator back to."""
    forum = topic.forum
    if action in ("pin", "unpin"):
        topic.is_pinned = action == "pin"
        topic.save(update_fields=["is_pinned"])
    elif action in ("lock", "unlock"):
        topic.is_locked = action == "lock"
        topic.save(update_fields=["is_locked"])
    elif action in ("hide", "unhide"):
        topic.is_hidden = action == "hide"
        topic.save(update_fields=["is_hidden"])
        recount_forum(forum)
    elif action == "move":
        if target_forum is None or target_forum.is_category or target_forum == forum:
            raise ValueError("Pick a different forum to move the topic to.")
        topic.forum = target_forum
        topic.save(update_fields=["forum"])
        recount_forum(forum)
        recount_forum(target_forum)
    elif action == "delete":
        topic.delete()
        recount_forum(forum)
    else:
        raise ValueError(f"Unknown action: {action}")
    return forum


@transaction.atomic
def moderate_post(post, action):
    topic = post.topic
    if post.is_first_post and action != "unhide":
        raise ValueError("To remove the first post, hide or delete the whole topic.")
    if action in ("hide", "unhide"):
        post.is_hidden = action == "hide"
        post.save(update_fields=["is_hidden"])
    elif action == "delete":
        post.delete()
    else:
        raise ValueError(f"Unknown action: {action}")
    recount_topic(topic)
    recount_forum(topic.forum)
