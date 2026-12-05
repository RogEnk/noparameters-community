from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.templatetags.static import static
from django.db.models import BooleanField, ExpressionWrapper, F, Q
from django.http import Http404, JsonResponse
from django.shortcuts import redirect, render
from django.template.defaultfilters import pluralize
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt

from apps.accounts.models import User
from apps.forums.services import client_ip
from apps.ignoring import services as ignoring
from apps.notifications import services as bell

from . import notifications, services
from .forms import AddMembersForm, MessageForm, NewConversationForm
from .models import Conversation, Participant


def messaging_allowed(view):
    @login_required
    def wrapper(request, *args, **kwargs):
        if not request.user.can_use_messages:
            raise PermissionDenied
        return view(request, *args, **kwargs)

    wrapper.__name__ = view.__name__
    return wrapper


INBOX_ACTIONS = {
    "read": (services.mark_read, "Marked {n} conversation{s} as read."),
    "unread": (services.mark_unread, "Marked {n} conversation{s} as unread."),
    "delete": (services.delete_conversations, "Deleted {n} conversation{s} from your inbox."),
}


def _manage_inbox(request):
    """The inbox's menu: mark selected conversations read or unread, delete them, or delete all."""
    action = request.POST.get("action")
    back = reverse("messaging:inbox")
    if request.POST.get("page", "").isdigit():
        back += f"?page={request.POST['page']}"
    if action == "delete_all":
        count = services.delete_conversations(request.user)
        messages.success(request, f"Deleted all {count} conversation{pluralize(count)} from your inbox."
                         if count else "Your inbox was already empty.")
        return redirect("messaging:inbox")
    if action not in INBOX_ACTIONS:
        return redirect(back)
    ids = [int(pk) for pk in request.POST.getlist("selected") if pk.isdigit()]
    if not ids:
        messages.warning(request, "Tick at least one conversation first.")
        return redirect(back)
    handler, done = INBOX_ACTIONS[action]
    handler(request.user, ids)
    messages.success(request, done.format(n=len(ids), s=pluralize(len(ids))))
    return redirect(back)


@messaging_allowed
def inbox(request):
    if request.method == "POST":
        return _manage_inbox(request)
    rows = (
        Participant.objects.filter(user=request.user, has_left=False)
        .select_related("conversation", "conversation__starter")
        .annotate(
            unread=ExpressionWrapper(
                Q(last_read_at__isnull=True) | Q(last_read_at__lt=F("conversation__last_message_at")),
                output_field=BooleanField(),
            )
        )
        .order_by("-conversation__last_message_at")
    )
    page = Paginator(rows, 30).get_page(request.GET.get("page"))
    return render(request, "messaging/inbox.html", {
        "page": page,
        "email_choices": User.MESSAGE_EMAILS,
    })


def _participant(request, pk):
    participant = (
        Participant.objects.filter(conversation_id=pk, user=request.user)
        .select_related("conversation").first()
    )
    if participant is None:
        raise Http404
    return participant


@messaging_allowed
def conversation(request, pk):
    participant = _participant(request, pk)
    convo = participant.conversation
    can_add = convo.starter_id == request.user.pk
    adding = request.method == "POST" and request.POST.get("action") == "add_members"
    if adding and not can_add:
        raise PermissionDenied
    form = MessageForm(request.POST if request.method == "POST" and not adding else None)
    add_form = AddMembersForm(request.POST if adding else None, conversation=convo, adder=request.user) if can_add else None
    if adding and add_form.is_valid():
        message = services.add_members(
            convo, request.user, add_form.cleaned_data["members"],
            show_earlier=add_form.cleaned_data["show_earlier"], ip=client_ip(request),
        )
        return redirect(f"{request.path}?page=last#message-{message.pk}")
    if form.is_bound and form.is_valid():
        message = services.add_message(convo, request.user, form.cleaned_data["content"], ip=client_ip(request))
        return redirect(f"{request.path}?page=last#message-{message.pk}")
    messages_qs = convo.messages.select_related("author", "author__primary_group")
    # Only what came after they deleted it, or joined without the earlier messages.
    if participant.cleared_at:
        messages_qs = messages_qs.filter(created_at__gt=participant.cleared_at)
    page = Paginator(messages_qs, 20).get_page(request.GET.get("page") or "last")
    Participant.objects.filter(pk=participant.pk).update(last_read_at=timezone.now())
    bell.mark_read(request.user, key=notifications.bell_key(convo))
    others = convo.participants.exclude(pk=request.user.pk)
    hidden = ignoring.ignored_ids(request.user, "messages")
    for message in page:
        message.ignored = message.author_id in hidden
    return render(
        request, "messaging/conversation.html",
        {"convo": convo, "page": page, "form": form, "others": others, "add_form": add_form},
    )


LOOKUP_LIMIT = 8


@messaging_allowed
def member_lookup(request):
    """Member names starting with what was typed, for the To and Add members boxes.

    Only members who can receive messages are suggested.
    """
    typed = request.GET.get("q", "").strip()
    if not typed:
        return JsonResponse({"members": []})
    can_receive = (
        Q(is_superuser=True) | Q(primary_group__can_use_messages=True)
        | Q(secondary_groups__can_use_messages=True)
    )
    found = (
        User.objects.filter(can_receive, is_active=True, username__istartswith=typed)
        .exclude(pk=request.user.pk)
        .distinct()
        .order_by("username")[:LOOKUP_LIMIT]
    )
    placeholder = static("img/avatar-placeholder.svg")
    return JsonResponse({"members": [
        {"name": u.username, "avatar": u.avatar.url if u.avatar else placeholder} for u in found
    ]})


@messaging_allowed
def new_conversation(request):
    initial = {}
    if request.GET.get("to"):
        recipient = User.objects.filter(pk=request.GET["to"]).first()
        if recipient:
            initial["to"] = recipient.username
    form = NewConversationForm(request.POST or None, sender=request.user, initial=initial)
    if request.method == "POST" and form.is_valid():
        convo = services.start_conversation(
            request.user, form.cleaned_data["to"], form.cleaned_data["title"],
            form.cleaned_data["content"], ip=client_ip(request),
        )
        return redirect("messaging:conversation", convo.pk)
    return render(request, "messaging/new.html", {"form": form})


@messaging_allowed
def leave(request, pk):
    if request.method != "POST":
        raise PermissionDenied
    participant = _participant(request, pk)
    participant.has_left = True
    participant.save(update_fields=["has_left"])
    return redirect("messaging:inbox")


@messaging_allowed
def email_settings(request):
    """How new messages are emailed to the member: at once, in a digest, or never."""
    if request.method != "POST":
        return redirect("messaging:inbox")
    frequency = request.POST.get("message_emails", "")
    if frequency in dict(User.MESSAGE_EMAILS):
        notifications.set_frequency(request.user, frequency)
        if frequency == notifications.OFF:
            messages.success(request, "New messages won't be emailed to you.")
        elif not request.user.email:
            messages.warning(request, "Saved, but your profile has no email address to send messages to.")
        elif frequency == notifications.IMMEDIATE:
            messages.success(request, "New messages will be emailed to you right away, "
                             "unless you're on the site to see them pop up.")
        else:
            label = dict(User.MESSAGE_EMAILS)[frequency].lower()
            messages.success(request, f"New messages will come in your {label}.")
    return redirect("messaging:inbox")


@csrf_exempt  # the signed link is the proof; mail apps' one-click unsubscribe POSTs without a CSRF token
def unsubscribe(request, token):
    """Stop message emails from an email link, without signing in."""
    member = notifications.read_token(token)
    if member is None:
        raise Http404
    done = member.message_emails == notifications.OFF
    if request.method == "POST":
        if not done:
            notifications.set_frequency(member, notifications.OFF)
        done = True
    return render(request, "messaging/unsubscribe.html", {"done": done})
