from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from apps.accounts.models import User
from apps.forums import permissions
from apps.forums.models import Post

from . import approval, penalties
from .forms import WarnForm
from .models import PendingPost, Warning, WarningReason

QUEUE_PER_PAGE = 25


def annotate_posts(posts, user, forum):
    """For moderators reading a topic: which posts wait for approval, and where Warn shows."""
    posts = list(posts)
    pending = dict(PendingPost.objects.filter(post__in=[p.pk for p in posts]).values_list("post_id", "pk"))
    may_warn = user.is_forum_moderator or forum.pk in permissions.moderated_forum_ids(user, warn=True)
    for post in posts:
        post.pending_id = pending.get(post.pk)
        author = post.author
        post.can_warn = bool(
            may_warn and author is not None and author.pk != user.pk
            and author.is_active and not (author.is_staff or author.is_superuser)
        )


def _moderators_only(request):
    if not request.user.is_authenticated:
        raise PermissionDenied
    if not permissions.moderates_any(request.user):
        raise PermissionDenied


@login_required
def queue(request):
    """Posts waiting for approval in the forums this moderator looks after."""
    _moderators_only(request)
    if request.method == "POST":
        action = request.POST.get("action", "")
        if action not in ("approve", "reject", "approve_all"):
            raise PermissionDenied
        ids = request.POST.getlist("pending")
        found = list(approval.queue_for(request.user).filter(pk__in=[i for i in ids if i.isdigit()]))
        done = 0
        for pending in found:
            try:
                if action == "reject":
                    approval.reject(pending, request.user)
                else:
                    approval.approve(pending, request.user)
                done += 1
            except ValueError as exc:
                messages.error(request, str(exc))
        if done:
            verb = "Deleted" if action == "reject" else "Approved"
            messages.success(request, f"{verb} {done} post{'s' if done != 1 else ''}.")
        back = request.POST.get("next", "")
        if back.startswith("/") and not back.startswith("//"):
            return redirect(back)
        return redirect("moderation:queue")
    approval.tidy()
    page = Paginator(approval.queue_for(request.user), QUEUE_PER_PAGE).get_page(request.GET.get("page"))
    return render(request, "moderation/queue.html", {
        "page": page,
        "approval_posts": approval.approval_posts(),
    })


def _member(pk):
    return get_object_or_404(User, pk=pk)


@login_required
def warn(request, pk):
    member = _member(pk)
    post = None
    post_id = request.POST.get("post") or request.GET.get("post") or ""
    if post_id.isdigit():
        post = Post.objects.select_related("topic__forum").filter(pk=int(post_id), author=member).first()
    if not penalties.can_warn(request.user, member, post):
        if not penalties.can_be_warned(member) and permissions.moderates_any(request.user):
            messages.error(request, f"{member.username} is staff or a moderator, so can't be warned.")
            return redirect(post.get_absolute_url() if post else member.get_absolute_url())
        raise PermissionDenied
    form = WarnForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        penalties.warn(
            member, request.user, reason=data["reason"], reason_text=data["reason_text"],
            points=data["points"] or 0, expire_days=data["expire_days"], suspend_days=data["suspend_days"],
            indefinite=data["indefinite"], moderate_days=data["moderate_days"],
            note_member=data["note_member"], note_mods=data["note_mods"], post=post,
        )
        messages.success(request, f"{member.username} has been warned and told about it.")
        if post is not None:
            return redirect(post.get_absolute_url())
        return redirect("moderation:member_warnings", member.pk)
    return render(request, "moderation/warn.html", {
        "member": member, "post": post, "form": form,
        "reasons": WarningReason.objects.all(),
        "points": penalties.points(member),
        "suspended_until": penalties.suspended_until(member),
        "recent": member.warnings.all()[:5],
    })


@login_required
def member_warnings(request, pk):
    """A member's warning history, for moderators."""
    member = _member(pk)
    if not penalties.may_warn_anyone(request.user):
        raise PermissionDenied
    warnings = member.warnings.select_related("post__topic", "revoked_by")
    if not request.user.is_forum_moderator:
        # Forum moderators see warnings over posts in their forums, and their own.
        warnings = warnings.filter(
            Q(post__topic__forum_id__in=permissions.moderated_forum_ids(request.user, warn=True))
            | Q(moderator=request.user)
        )
    for warning in warnings:
        warning.can_lift = not warning.is_revoked and _may_lift(request.user, warning)
    return render(request, "moderation/member_warnings.html", {
        "member": member, "warnings": warnings,
        "points": penalties.points(member),
        "suspended_until": penalties.suspended_until(member),
        "indefinite": penalties.is_indefinite(penalties.suspended_until(member)),
        "can_warn": penalties.can_warn(request.user, member),
        "partial": not request.user.is_forum_moderator,
    })


def _may_lift(user, warning):
    return user.is_forum_moderator or warning.moderator_id == user.pk


@login_required
def lift(request, pk):
    if request.method != "POST":
        raise PermissionDenied
    warning = get_object_or_404(Warning.objects.select_related("member"), pk=pk)
    if not _may_lift(request.user, warning):
        raise PermissionDenied
    penalties.lift(warning, request.user)
    messages.success(request, f"Lifted the warning for {warning.member.username}.")
    return redirect("moderation:member_warnings", warning.member_id)


@login_required
def my_warnings(request):
    """The member's own warnings, and the "I understand" button for new ones."""
    if request.method == "POST":
        penalties.acknowledge(request.user)
        back = request.POST.get("next", "")
        if back.startswith("/") and not back.startswith("//"):
            return redirect(back)
        return redirect("moderation:my_warnings")
    warnings = request.user.warnings.select_related("post__topic")
    return render(request, "moderation/my_warnings.html", {
        "warnings": warnings,
        "points": penalties.points(request.user),
        "suspended_until": penalties.suspended_until(request.user),
        "indefinite": penalties.is_indefinite(penalties.suspended_until(request.user)),
        "now": timezone.now(),
    })


def has_pending(posts):
    """True if any of ``posts`` waits for approval (merge and split refuse those)."""
    return PendingPost.objects.filter(post__in=posts).exists()


def approve_instead(request, post):
    """Unhide on a post waiting for approval approves it properly. True if it did."""
    pending = PendingPost.objects.filter(post=post).first() if post is not None else None
    if pending is None:
        return False
    try:
        approval.approve(pending, request.user)
    except ValueError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, "Approved.")
    return True
