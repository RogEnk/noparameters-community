"""Creating, editing and voting in polls, and adding up the results."""

from collections import defaultdict

from django.db import IntegrityError, transaction
from django.db.models import Count

from apps.forums import permissions

from .models import Choice, Poll, Question, Vote, Voter


class VoteError(ValueError):
    pass


def can_manage(user, topic):
    """The topic's starter (while it isn't locked) and moderators can add, edit or close its poll."""
    if not user.is_authenticated:
        return False
    if permissions.moderates(user, topic.forum_id):
        return True
    return topic.author_id == user.pk and not topic.is_locked and not topic.is_hidden


def can_add(user, topic):
    """Starting a topic with a poll needs the right to start topics in that forum."""
    return can_manage(user, topic) and (
        permissions.moderates(user, topic.forum_id) or permissions.can(user, "start_topics", topic.forum)
    )


def can_vote(user, poll):
    topic = poll.topic
    return (
        user.is_authenticated
        and poll.is_open
        and not topic.is_locked
        and not topic.is_hidden
        and permissions.can(user, "read", topic.forum)
    )


@transaction.atomic
def save_poll(topic, data, poll=None):
    """Create the topic's poll, or update it from the form's cleaned data.

    Editing keeps questions and choices in the same place (and their votes);
    ones taken off the end are deleted with their votes.
    """
    if poll is None:
        poll = Poll(topic=topic)
    poll.title = (data.get("title") or "").strip() or topic.title
    poll.close_at = data.get("close_at")
    poll.public_votes = bool(data.get("public_votes"))
    poll.save()

    existing = list(poll.questions.prefetch_related("choices"))
    for q_pos, q_data in enumerate(data["questions"]):
        if q_pos < len(existing):
            question = existing[q_pos]
            question.text, question.multiple, question.position = q_data["text"], q_data["multiple"], q_pos
            question.save()
            old_choices = list(question.choices.all())
        else:
            question = Question.objects.create(
                poll=poll, text=q_data["text"], multiple=q_data["multiple"], position=q_pos,
            )
            old_choices = []
        for c_pos, text in enumerate(q_data["choices"]):
            if c_pos < len(old_choices):
                choice = old_choices[c_pos]
                if (choice.text, choice.position) != (text, c_pos):
                    choice.text, choice.position = text, c_pos
                    choice.save(update_fields=["text", "position"])
            else:
                Choice.objects.create(question=question, text=text, position=c_pos)
        for choice in old_choices[len(q_data["choices"]):]:
            choice.delete()
    for question in existing[len(data["questions"]):]:
        question.delete()
    # A member whose every pick was removed hasn't voted any more.
    poll.voters.filter(votes__isnull=True).delete()
    return poll


def vote(poll, user, picks):
    """Record a member's vote. ``picks`` maps question id to a list of choice ids.

    Every question needs an answer, and only one unless it allows several.
    """
    if not can_vote(user, poll):
        raise VoteError("This poll isn't open for voting.")
    chosen = []
    for question in poll.questions.prefetch_related("choices"):
        valid = {c.pk: c for c in question.choices.all()}
        ids = [int(i) for i in picks.get(question.pk, []) if str(i).isdigit() and int(i) in valid]
        ids = list(dict.fromkeys(ids))
        if not ids:
            raise VoteError(f"Please answer \"{question.text}\".")
        if len(ids) > 1 and not question.multiple:
            raise VoteError(f"Pick only one answer for \"{question.text}\".")
        chosen.extend(valid[i] for i in ids)
    try:
        with transaction.atomic():
            voter = Voter.objects.create(poll=poll, user=user)
            Vote.objects.bulk_create(Vote(voter=voter, choice=choice) for choice in chosen)
    except IntegrityError:
        raise VoteError("You've already voted in this poll.") from None
    return voter


def withdraw(poll, user):
    """Take back a member's vote so they can vote again. Only while the poll is open."""
    if not can_vote(user, poll):
        raise VoteError("This poll is closed, so votes can't be changed.")
    deleted, _ = Voter.objects.filter(poll=poll, user=user).delete()
    return bool(deleted)


def results(poll, user=None):
    """The poll's questions with vote counts (and voters, when public) on each choice."""
    questions = list(poll.questions.prefetch_related("choices"))
    counts = dict(
        Vote.objects.filter(choice__question__poll=poll)
        .values("choice").annotate(n=Count("pk")).values_list("choice", "n")
    )
    names = defaultdict(list)
    if poll.public_votes:
        rows = (Vote.objects.filter(choice__question__poll=poll)
                .select_related("voter__user").order_by("voter__user__username"))
        for row in rows:
            names[row.choice_id].append(row.voter.user)
    mine = set()
    if user is not None and user.is_authenticated:
        mine = set(Vote.objects.filter(voter__poll=poll, voter__user=user).values_list("choice", flat=True))
    for question in questions:
        question.choice_list = list(question.choices.all())
        for choice in question.choice_list:
            choice.count = counts.get(choice.pk, 0) + choice.extra_votes
            choice.voter_list = names.get(choice.pk, [])
            choice.picked = choice.pk in mine
        question.total = sum(c.count for c in question.choice_list)
        top = max((c.count for c in question.choice_list), default=0)
        for choice in question.choice_list:
            choice.percent = round(100 * choice.count / question.total) if question.total else 0
            choice.is_top = top > 0 and choice.count == top
    return {
        "questions": questions,
        "voter_count": poll.voters.count() + poll.extra_voters,
        "has_voted": bool(mine) or (user is not None and user.is_authenticated
                                    and poll.voters.filter(user=user).exists()),
    }
