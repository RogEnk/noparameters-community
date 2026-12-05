from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render

from apps.forums import permissions
from apps.forums.models import Topic

from . import services
from .forms import PollForm
from .models import Poll


def topic_for(request, pk):
    topic = get_object_or_404(Topic.objects.select_related("forum"), pk=pk)
    if not permissions.can(request.user, "read", topic.forum):
        raise Http404
    if topic.is_hidden and not permissions.moderates(request.user, topic.forum):
        raise Http404
    return topic


def back_to_poll(topic):
    return redirect(f"{topic.get_absolute_url()}#poll")


@login_required
def edit_poll(request, pk):
    """Add a poll to a topic, or edit the one it has."""
    topic = topic_for(request, pk)
    poll = Poll.objects.filter(topic=topic).first()
    allowed = services.can_manage(request.user, topic) if poll else services.can_add(request.user, topic)
    if not allowed:
        raise PermissionDenied
    form = PollForm(request.POST or None, poll=poll, required=True, prefix="poll")
    if request.method == "POST" and form.is_valid():
        services.save_poll(topic, form.cleaned_data, poll=poll)
        messages.success(request, "Poll saved." if poll else "Poll added.")
        return back_to_poll(topic)
    return render(request, "polls/edit.html", {
        "topic": topic, "forum": topic.forum, "poll": poll, "poll_form": form,
        "has_votes": poll is not None and poll.voters.exists(),
    })


@login_required
def vote(request, pk):
    if request.method != "POST":
        raise PermissionDenied
    topic = topic_for(request, pk)
    poll = get_object_or_404(Poll.objects.select_related("topic__forum"), topic=topic)
    picks = {}
    for key in request.POST:
        if key.startswith("q") and key[1:].isdigit():
            picks[int(key[1:])] = request.POST.getlist(key)
    try:
        services.vote(poll, request.user, picks)
    except services.VoteError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, "Thanks, your vote is in.")
    return back_to_poll(topic)


@login_required
def manage(request, pk):
    """Take back your own vote, or (starter and moderators) close, reopen or delete the poll."""
    if request.method != "POST":
        raise PermissionDenied
    topic = topic_for(request, pk)
    poll = get_object_or_404(Poll.objects.select_related("topic__forum"), topic=topic)
    action = request.POST.get("action")
    if action == "withdraw":
        try:
            if services.withdraw(poll, request.user):
                messages.success(request, "Your vote was taken back. You can vote again.")
        except services.VoteError as exc:
            messages.error(request, str(exc))
        return back_to_poll(topic)
    if not services.can_manage(request.user, topic):
        raise PermissionDenied
    if action == "close":
        poll.is_closed = True
        poll.save(update_fields=["is_closed"])
        messages.success(request, "Poll closed.")
    elif action == "reopen":
        poll.is_closed = False
        if poll.close_at and not poll.is_open:
            poll.close_at = None  # reopening a poll past its closing date keeps it open
        poll.save(update_fields=["is_closed", "close_at"])
        messages.success(request, "Poll reopened.")
    elif action == "delete":
        poll.delete()
        messages.success(request, "Poll deleted.")
        return redirect(topic)
    else:
        raise PermissionDenied
    return back_to_poll(topic)
