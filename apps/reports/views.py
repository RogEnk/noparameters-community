from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from apps.forums import permissions

from . import services
from .forms import ReportForm
from .models import Report, ReportEntry


def moderators_only(view):
    @login_required
    def wrapper(request, *args, **kwargs):
        if not permissions.moderates_any(request.user):
            raise PermissionDenied
        return view(request, *args, **kwargs)

    wrapper.__name__ = view.__name__
    return wrapper


def back_to(kind, item):
    if kind == Report.POST:
        return item.get_absolute_url()
    if kind == Report.MESSAGE:
        return reverse("messaging:conversation", args=[item.conversation_id]) + f"#message-{item.pk}"
    return reverse("forums:index") + "#chatbox"


@login_required
def report_item(request, kind, pk):
    """A member reports a post, private message or chat line. The pop-up form (report.js)
    posts here by fetch and gets JSON back; without JavaScript it's a page of its own."""
    item = services.reportable_item(request.user, kind, pk)
    is_fetch = request.headers.get("X-Requested-With") == "fetch"
    author = services.author_of(kind, item)
    if author is not None and author.pk == request.user.pk:
        error = "You can't report your own message."
        if is_fetch:
            return JsonResponse({"ok": False, "error": error}, status=400)
        messages.error(request, error)
        return redirect(back_to(kind, item))
    if services.already_reported(request.user, kind, item):
        done = "You've already reported this. Moderators will take a look."
        if is_fetch:
            return JsonResponse({"ok": True, "message": done})
        messages.info(request, done)
        return redirect(back_to(kind, item))
    form = ReportForm(request.POST or None)
    if request.method == "POST":
        if form.is_valid():
            services.file_report(request.user, kind, item, form.cleaned_data["reason"], form.cleaned_data["text"])
            done = "Thanks. Your report went to the moderators."
            if is_fetch:
                return JsonResponse({"ok": True, "message": done})
            messages.success(request, done)
            return redirect(back_to(kind, item))
        if is_fetch:
            return JsonResponse({"ok": False, "error": "Pick a reason."}, status=400)
    _, author_name, where, snapshot = services.describe(kind, item)
    template = "reports/_form.html" if is_fetch else "reports/new.html"
    return render(request, template, {"action": request.path,
        "form": form, "kind_label": dict(Report.KINDS)[kind].lower(), "author_name": author_name,
        "where": where, "snapshot": snapshot, "is_chat": kind == Report.CHAT, "back": back_to(kind, item),
    })


QUEUE_PER_PAGE = 30


@moderators_only
def queue(request):
    status = request.GET.get("status", Report.OPEN)
    if status not in (Report.OPEN, Report.CLOSED):
        status = Report.OPEN
    visible = services.visible_reports(request.user)
    reports = (
        visible.filter(status=status)
        .select_related("closed_by")
        .annotate(report_count=Count("entries", filter=Q(entries__kind=ReportEntry.REPORT)))
        .order_by("-updated_at", "-pk")
    )
    page = Paginator(reports, QUEUE_PER_PAGE).get_page(request.GET.get("page"))
    for report in page:
        report.excerpt = services.excerpt(report)
        report.first_entry = report.entries.filter(kind=ReportEntry.REPORT).first()
    return render(request, "reports/queue.html", {
        "page": page, "status": status,
        "open_total": visible.filter(status=Report.OPEN).count(),
    })


@moderators_only
def detail(request, pk):
    report = get_object_or_404(
        services.visible_reports(request.user).select_related("post__topic__forum", "message__conversation", "chat_message"), pk=pk,
    )
    if request.method == "POST":
        action = request.POST.get("action", "")
        if action not in services.ACTIONS:
            raise PermissionDenied
        try:
            services.act(report, request.user, action, request.POST.get("text", ""))
        except ValueError as exc:
            messages.error(request, str(exc))
            return redirect(report)
        if action == "comment":
            messages.success(request, "Comment added.")
            return redirect(report)
        messages.success(request, f"Report #{report.pk}: {services.ACTIONS[action].lower()}.")
        if action == "reopen":
            return redirect(report)
        # On to the next open report, or back to the queue when there are none.
        following = services.visible_reports(request.user).filter(status=Report.OPEN).first()
        return redirect(following or "reports:queue")
    return render(request, "reports/detail.html", {
        "report": report,
        "entries": report.entries.select_related("user"),
        "actions": services.available_actions(report),
        "is_chat": report.kind == Report.CHAT,
    })
