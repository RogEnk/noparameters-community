from django import template

from apps.moderation import penalties

register = template.Library()


@register.inclusion_tag("moderation/_profile_panel.html", takes_context=True)
def warning_panel(context, member):
    """Warning points, suspension and Warn button on a profile, for moderators who may warn."""
    user = context.get("user")
    shown = penalties.may_warn_anyone(user) and user.pk != member.pk
    data = {"member": member, "shown": shown}
    if shown:
        until = penalties.suspended_until(member)
        data.update({
            "points": penalties.points(member),
            "count": member.warnings.count(),
            "suspended_until": until,
            "indefinite": penalties.is_indefinite(until),
            "can_warn": penalties.can_warn(user, member),
        })
    return data
