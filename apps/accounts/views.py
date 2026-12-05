import logging

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.templatetags.static import static
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from apps.forums import permissions
from apps.donations.supporters import supporter_ids

from apps.forums.services import client_ip
from apps.ignoring import services as ignoring
from apps.ignoring.models import IgnoredMember
from apps.pages import site_settings

from . import confirmation, members, privacy, ranks
from .forms import DeleteAccountForm, ProfileForm, RegistrationForm, ResendConfirmationForm
from .models import MemberGroup, User
from .themes import COOKIE, THEMES

log = logging.getLogger(__name__)


def register(request):
    if request.user.is_authenticated:
        return redirect("forums:index")
    form = RegistrationForm(request.POST or None, ip=client_ip(request))
    if request.method == "POST" and form.is_valid():
        user = form.save(commit=False)
        user.primary_group = MemberGroup.default_group()
        user.is_active = not site_settings.get().REGISTRATION_EMAIL_CONFIRM
        if not user.is_active:
            try:
                with transaction.atomic():
                    user.save()
                    confirmation.send(request, user)
            except Exception:  # noqa: BLE001
                # Usually outgoing mail (EMAIL_URL) isn't working. Nothing is saved,
                # so the person can simply try again later.
                log.exception("Couldn't send the sign-up confirmation email to %s", user.email)
                form.add_error(None, "Sorry, we couldn't send the confirmation email just now, so your "
                                     "account wasn't created. Please try again later.")
                return render(request, "accounts/register.html", {
                    "form": form, "confirm_email": True,
                }, status=503)
            return redirect("accounts:confirm_sent")
        user.save()
        login(request, user, backend=settings.AUTHENTICATION_BACKENDS[0])
        messages.success(request, f"Welcome, {user.username}!")
        return redirect("forums:index")
    return render(request, "accounts/register.html", {
        "form": form, "confirm_email": site_settings.get().REGISTRATION_EMAIL_CONFIRM,
    })


def confirm_email(request, uidb64, token):
    user = confirmation.user_for(uidb64, token)
    if user is None:
        return render(request, "accounts/message.html", {
            "title": "Link not valid",
            "message": "This confirmation link has expired or was already used. "
                       "You can ask for a new one from the sign-in page.",
        }, status=400)
    user.is_active = True
    user.save(update_fields=["is_active"])
    login(request, user, backend=settings.AUTHENTICATION_BACKENDS[0])
    messages.success(request, f"Your email is confirmed. Welcome, {user.username}!")
    return redirect("forums:index")


def resend_confirmation(request):
    form = ResendConfirmationForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = User.objects.filter(
            email__iexact=form.cleaned_data["email"], is_active=False, last_login__isnull=True
        ).first()
        if user is not None:
            confirmation.send(request, user)
        # Same answer either way, so the form can't be used to find accounts.
        return redirect("accounts:confirm_sent")
    return render(request, "accounts/form_page.html", {
        "form": form, "title": "Resend confirmation email", "button": "Send link",
        "intro": "Enter the email address you signed up with and we'll send a new confirmation link.",
    })


def profile(request, pk, slug=None):
    member = get_object_or_404(User.objects.select_related("primary_group"), pk=pk, is_active=True)
    readable = permissions.forums_where(request.user, "read")
    posts = (
        member.posts.filter(is_hidden=False, topic__is_hidden=False, topic__forum__in=readable)
        .select_related("topic")
        .order_by("-created_at")
    )
    page = Paginator(posts, 20).get_page(request.GET.get("page"))
    ranks.annotate([member])
    return render(request, "accounts/profile.html", {
        "member": member, "page": page,
        "can_ignore": ignoring.can_ignore(request.user, member),
        "is_ignored": request.user.is_authenticated
        and IgnoredMember.objects.filter(owner=request.user, ignored=member).exists(),
        "sandbox_supporter": member.pk in supporter_ids([member.pk]) if member.show_supporter_badge else False,
    })


def member_list(request):
    """Browse and search members, with filters and sorting (see members.py)."""
    if not members.can_view(request.user):
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path())
        raise PermissionDenied("You can't see the member list.")
    picked = members.clean(request.GET)
    page = Paginator(members.search(picked), members.PER_PAGE).get_page(request.GET.get("page"))
    ranks.annotate(page.object_list)
    return render(request, "accounts/member_list.html", {
        "page": page, "picked": picked,
        "filtered": any(picked[k] for k in ("q", "group", "joined", "active", "posts")),
        "groups": members.groups(), "sorts": [(k, label) for k, (label, _) in members.SORTS.items()],
        "joined_choices": [(k, label) for k, (label, _) in members.JOINED.items()],
        "active_choices": [(k, label) for k, (label, _) in members.ACTIVE.items()],
        "posts_choices": list(members.POSTS.items()),
    })


MENTION_LOOKUP_LIMIT = 8


@login_required
def mention_lookup(request):
    """Member names starting with what was typed after an @ (static/js/mentions.js)."""
    typed = request.GET.get("q", "").strip()
    if not typed:
        return JsonResponse({"members": []})
    found = (
        User.objects.filter(is_active=True, username__istartswith=typed)
        .exclude(pk=request.user.pk)
        .order_by("username")[:MENTION_LOOKUP_LIMIT]
    )
    placeholder = static("img/avatar-placeholder.svg")
    return JsonResponse({"members": [
        {"name": u.username, "url": u.get_absolute_url(), "avatar": u.avatar.url if u.avatar else placeholder}
        for u in found
    ]})


def ipb_profile(request, ipb_id, slug=None):
    """Old IPB profile links: /profile/12-name/."""
    member = get_object_or_404(User, ipb_id=ipb_id)
    return redirect(member, permanent=True)


@login_required
def edit_profile(request):
    form = ProfileForm(request.POST or None, request.FILES or None, instance=request.user)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Profile saved.")
        return redirect(request.user)
    return render(request, "accounts/edit_profile.html", {"form": form})


@login_required
def delete_account(request):
    """A member deletes their own account, and the name and IP addresses kept with their posts."""
    user = request.user
    if not privacy.can_erase_self(user):
        return render(request, "accounts/delete_account.html", {"staff": True})
    form = DeleteAccountForm(user, request.POST or None)
    if request.method == "POST" and form.is_valid():
        log.info("Member %s (id %s) deleted their account", user.username, user.pk)
        logout(request)
        privacy.erase_member(user)
        return render(request, "accounts/message.html", {
            "title": "Account deleted",
            "message": "Your account and personal details have been deleted. Thanks for being part of the forum.",
        })
    return render(request, "accounts/delete_account.html", {"form": form})


@require_POST
def set_theme(request):
    """Switch the site theme: saved on the member's profile, or in a cookie for guests."""
    key = request.POST.get("theme", "")
    if key not in THEMES:
        key = ""
    target = request.POST.get("next") or "/"
    if not url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        target = "/"
    response = redirect(target)
    if request.user.is_authenticated:
        request.user.theme = key
        request.user.save(update_fields=["theme"])
    response.set_cookie(COOKIE, key, max_age=365 * 24 * 3600, samesite="Lax", secure=request.is_secure())
    return response


class PasswordResetView(auth_views.PasswordResetView):
    """Django's password reset, sent from the address on the admin's Site settings page."""

    def form_valid(self, form):
        self.from_email = site_settings.get().DEFAULT_FROM_EMAIL
        return super().form_valid(form)
