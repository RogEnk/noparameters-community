"""Post edit history: who may see it, the versions of a post, and what changed."""

import difflib
import re
from dataclasses import dataclass, field
from html import unescape

from django.utils.html import escape
from django.utils.safestring import mark_safe

from . import permissions, services
from .models import Post, PostRevision

# Block-level tags end a line, so a diff of the plain text keeps paragraphs apart.
_BREAK_RE = re.compile(r"(?i)<\s*(br|/p|/div|/li|/h[1-6]|/blockquote|/tr|hr)\b[^>]*>")
_TAG_RE = re.compile(r"<[^>]+>")
_IMG_RE = re.compile(r"""(?i)<img\b[^>]*?\bsrc\s*=\s*["']([^"']+)["'][^>]*>""")
_TOKEN_RE = re.compile(r"\n|[^\S\n]+|[^\s]+")


def can_view(user, post):
    """The post's author and forum moderators. Callers check the post can be read at all."""
    if not user.is_authenticated:
        return False
    return permissions.moderates(user, post.topic.forum_id) or (
        post.author_id is not None and post.author_id == user.pk)


def can_delete_revision(user):
    """Moderators may remove a version's text, e.g. one that held personal details."""
    return user.is_authenticated and user.is_forum_moderator


def can_restore(user, post):
    return services.can_edit(user, post)


def revision_counts(posts):
    """{post id: number of saved edits} for the given posts."""
    from django.db.models import Count

    ids = [p.pk for p in posts]
    rows = PostRevision.objects.filter(post_id__in=ids).values("post_id").annotate(n=Count("pk"))
    return {row["post_id"]: row["n"] for row in rows}


def plain_text(html):
    """Post HTML as text for comparing versions; pictures show as [image: address]."""
    text = _IMG_RE.sub(lambda m: f" [image: {m.group(1)}] ", html or "")
    text = _BREAK_RE.sub("\n", text)
    text = unescape(_TAG_RE.sub("", text))
    lines = [" ".join(line.split()) for line in text.split("\n")]
    return "\n".join(line for line in lines if line).strip()


def diff_html(old_html, new_html):
    """The words removed (<del>) and added (<ins>) between two versions of a post."""
    old = _TOKEN_RE.findall(plain_text(old_html))
    new = _TOKEN_RE.findall(plain_text(new_html))
    out = []
    matcher = difflib.SequenceMatcher(None, old, new, autojunk=False)
    for op, a1, a2, b1, b2 in matcher.get_opcodes():
        if op == "equal":
            out.append(escape("".join(old[a1:a2])))
            continue
        if a2 > a1:
            out.append(f"<del>{escape(''.join(old[a1:a2]))}</del>")
        if b2 > b1:
            out.append(f"<ins>{escape(''.join(new[b1:b2]))}</ins>")
    return mark_safe("".join(out).replace("\n", "<br>"))


@dataclass
class Version:
    number: int
    content: str
    saved_at: object
    saved_by: str
    title: str = ""
    reason: str = ""
    is_current: bool = False
    is_original: bool = False
    # The revision holding this version's text, for restoring or deleting it.
    revision: PostRevision = None
    changes: str = ""
    removed: bool = False
    title_change: tuple = field(default=())


def versions(post: Post):
    """Every known version of the post, newest first.

    Revision N holds the text from before edit N, so the text that edit N
    saved is in revision N+1, or is the post's current text for the last edit.
    """
    revisions = list(post.revisions.all())
    current_title = post.topic.title if post.is_first_post else ""
    result = []
    for i, revision in enumerate(revisions):
        if i == 0:
            # The oldest known text. It is the original post unless IPB pruned earlier edits.
            saved_at, saved_by, reason = post.created_at, post.author_name, ""
        else:
            before = revisions[i - 1]
            saved_at, saved_by, reason = before.edited_at, before.edited_by_name, before.reason
        result.append(Version(
            number=i + 1, content=revision.content, saved_at=saved_at, saved_by=saved_by,
            title=revision.title, reason=reason, revision=revision,
            is_original=i == 0 and not revision.ipb_id, removed=not revision.content,
        ))
    # The post's own "Edited" details are right even when IPB didn't log its last edit.
    edited = post.edited_at is not None
    result.append(Version(
        number=len(revisions) + 1, content=post.content,
        saved_at=post.edited_at if edited else post.created_at,
        saved_by=(post.edited_by_name if edited else post.author_name),
        title=current_title, reason=post.edit_reason if edited else "", is_current=True,
        is_original=not revisions and not edited,
    ))
    for older, newer in zip(result, result[1:]):
        if older.removed or newer.removed:
            continue
        newer.changes = diff_html(older.content, newer.content)
        if older.title and newer.title and older.title != newer.title:
            newer.title_change = (older.title, newer.title)
    result.reverse()
    return result


def remove_text(revision):
    """Blank a saved version, keeping who edited it and when so the history still adds up."""
    revision.content = ""
    revision.title = ""
    revision.save(update_fields=["content", "title"])
