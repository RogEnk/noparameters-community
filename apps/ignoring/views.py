from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.utils.http import url_has_allowed_host_and_scheme
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from . import services
from .forms import AddIgnoredForm, IgnoreOptionsForm
from .models import IgnoredMember


def _next(request, fallback="ignoring:list"):
    target = request.POST.get("next", "")
    if target and url_has_allowed_host_and_scheme(
            target, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return redirect(target)
    return redirect(fallback)


@login_required
def ignored_list(request):
    """The members you ignore, what is hidden for each, and a box to add more."""
    form = AddIgnoredForm(request.POST or None, owner=request.user)
    if request.method == "POST" and form.is_valid():
        kinds = {kind: form.cleaned_data[kind] for kind in IgnoredMember.KINDS}
        names = []
        for member in form.cleaned_data["names"]:
            services.ignore(request.user, member, **kinds)
            names.append(member.username)
        messages.success(request, f"You're now ignoring {', '.join(names)}.")
        return redirect("ignoring:list")
    rows = IgnoredMember.objects.filter(owner=request.user).select_related("ignored")
    staff = services._staff_ids({row.ignored_id for row in rows})
    for row in rows:
        row.is_staff_now = row.ignored_id in staff
        row.form = IgnoreOptionsForm(instance=row, prefix=f"m{row.ignored_id}")
    return render(request, "ignoring/list.html", {"form": form, "rows": rows})


@login_required
@require_POST
def ignore_member(request, member_id):
    """The Ignore button on a profile: hide everything of theirs."""
    member = get_object_or_404(get_user_model(), pk=member_id, is_active=True)
    if not services.can_ignore(request.user, member):
        messages.error(request, "Staff can't be ignored." if member.pk != request.user.pk
                       else "You can't ignore yourself.")
        return redirect(member)
    services.ignore(request.user, member)
    messages.success(request, f"You're now ignoring {member.username}. "
                              "You can choose what stays hidden on your Ignored members page.")
    return _next(request)


@login_required
@require_POST
def change(request, member_id):
    row = IgnoredMember.objects.filter(owner=request.user, ignored_id=member_id).select_related("ignored").first()
    if row is None:
        raise Http404
    form = IgnoreOptionsForm(request.POST, instance=row, prefix=f"m{member_id}")
    if form.is_valid():
        form.save()
        messages.success(request, f"Saved what's hidden from {row.ignored.username}.")
    else:
        messages.error(request, " ".join(form.non_field_errors()) or "That couldn't be saved.")
    return redirect("ignoring:list")


@login_required
@require_POST
def stop(request, member_id):
    row = IgnoredMember.objects.filter(owner=request.user, ignored_id=member_id).select_related("ignored").first()
    if row is None:
        raise Http404
    services.stop_ignoring(request.user, member_id)
    messages.success(request, f"You're no longer ignoring {row.ignored.username}.")
    return _next(request)
