def moderation(request):
    """The Approval count in moderators' headers, and warnings a member hasn't read yet."""
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {}
    from apps.forums import permissions

    from . import approval, penalties

    context = {}
    if permissions.moderates_any(user):
        context["approval_count"] = lambda: approval.waiting_count(user)
    context["unread_warnings"] = lambda: list(penalties.unread_warnings(user)[:3])

    def suspension():
        until = penalties.suspended_until(user)
        return {"until": until, "indefinite": penalties.is_indefinite(until)} if until else None

    context["suspension"] = suspension
    return context
