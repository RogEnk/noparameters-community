def open_reports(request):
    """How many reports are waiting, for the Reports link moderators see in the header.

    Forum moderators see only reports of posts in the forums they moderate.
    """
    from apps.forums import permissions

    user = getattr(request, "user", None)
    if not permissions.moderates_any(user):
        return {}

    def count():
        from .services import open_count

        return open_count(user)

    return {"open_report_count": count, "can_see_reports": True}
