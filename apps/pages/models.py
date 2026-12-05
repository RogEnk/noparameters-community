from django.core.validators import FileExtensionValidator
from django.db import models
from django.urls import reverse


class Page(models.Model):
    """A page of the website outside the forum, such as the welcome page."""

    title = models.CharField(max_length=255)
    slug = models.SlugField(max_length=100, unique=True)
    content = models.TextField(blank=True, help_text="Shown below the title.")
    is_home = models.BooleanField(
        default=False, help_text="Show this page at the site root. Only one page can be home."
    )
    show_in_nav = models.BooleanField(default=False, help_text="Link to it in the site header.")
    sort_order = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)
    ipb_id = models.PositiveIntegerField(null=True, blank=True, unique=True)

    class Meta:
        ordering = ["sort_order", "title"]

    def __str__(self):
        return self.title

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if self.is_home:
            Page.objects.exclude(pk=self.pk).filter(is_home=True).update(is_home=False)

    def get_absolute_url(self):
        return reverse("pages:home") if self.is_home else reverse("pages:page", args=[self.slug])


class Banner(models.Model):
    """A picture across the top of every page, in place of the site name or logo."""

    image = models.ImageField(upload_to="banners/", max_length=500)
    alt_text = models.CharField(
        max_length=255, blank=True, help_text="Describes the picture for screen readers."
    )
    link = models.CharField(
        max_length=500, blank=True, help_text="Where a click goes. Leave empty for the home page."
    )
    is_active = models.BooleanField(
        default=True, help_text="Show this banner. Only one banner is shown at a time."
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-is_active", "-updated_at"]

    def __str__(self):
        return self.alt_text or self.image.name

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if self.is_active:
            Banner.objects.exclude(pk=self.pk).filter(is_active=True).update(is_active=False)


class SidebarBlock(models.Model):
    """A box in the front page's right-hand column, such as a voice-server viewer or a Discord widget."""

    HTML = "html"
    BIRTHDAYS_TODAY = "birthdays_today"
    BIRTHDAYS_MONTH = "birthdays_month"
    UPCOMING_EVENTS = "upcoming_events"
    MOTD = "motd"
    QUOTE_OF_DAY = "quote_of_day"
    JOKE_OF_DAY = "joke_of_day"
    DAILY = {QUOTE_OF_DAY: "quote", JOKE_OF_DAY: "joke"}
    KINDS = [
        (HTML, "Your own HTML"),
        (BIRTHDAYS_TODAY, "Birthdays today"),
        (BIRTHDAYS_MONTH, "Birthdays this month"),
        (UPCOMING_EVENTS, "Upcoming events"),
        (MOTD, "Message of the day"),
        (QUOTE_OF_DAY, "Quote of the day"),
        (JOKE_OF_DAY, "Joke of the day"),
    ]

    title = models.CharField(max_length=100)
    kind = models.CharField(
        max_length=30, choices=KINDS, default=HTML,
        help_text="What the block shows. Only \"Your own HTML\" uses the HTML box.",
    )
    html = models.TextField(
        "HTML", blank=True,
        help_text="Shown as written, so it can hold iframes and scripts. Only paste code you trust.",
    )
    height = models.PositiveIntegerField(
        null=True, blank=True,
        help_text="Height in pixels for the content. Needed for iframes sized at 100%. Empty: fit the content.",
    )
    position = models.PositiveIntegerField(default=0, help_text="Lower numbers show first.")
    is_active = models.BooleanField(default=True, help_text="Show this block.")
    groups = models.ManyToManyField(
        "accounts.MemberGroup", blank=True, related_name="sidebar_blocks",
        help_text="Only members of these groups see the block. None selected: everyone, guests included. "
                  "Pick the Guests group to show it to visitors who aren't signed in.",
    )

    class Meta:
        ordering = ["position", "title"]

    @classmethod
    def visible_to(cls, user):
        """Active blocks this visitor may see. Admins see them all."""
        from apps.forums.permissions import groups_for, is_unrestricted

        blocks = cls.objects.filter(is_active=True)
        if is_unrestricted(user):
            return blocks
        groups = [g.pk for g in groups_for(user)]
        return blocks.filter(models.Q(groups__isnull=True) | models.Q(groups__in=groups)).distinct()

    def __str__(self):
        return self.title

    def clean(self):
        from django.core.exceptions import ValidationError

        if self.kind == self.HTML and not self.html.strip():
            raise ValidationError({"html": "Paste the HTML to show, or pick another kind of block."})


class MotdQuote(models.Model):
    """A funny line from the forum, shown as the message of the day."""

    text = models.TextField(help_text="What's shown. Keep it short: a line or two reads best.")
    author_name = models.CharField(max_length=255, blank=True, help_text="Shown under the quote.")
    post = models.OneToOneField(
        "forums.Post", null=True, blank=True, on_delete=models.SET_NULL, related_name="motd_quote",
        help_text="The post it came from. The quote links to it, and only shows to people who can read it.",
    )
    laughs = models.PositiveIntegerField(default=0, help_text="Laugh reactions on the post in IPB.")
    is_active = models.BooleanField(default=True, help_text="Include it in the daily rotation.")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-laughs", "-created_at"]
        verbose_name = "message of the day"
        verbose_name_plural = "messages of the day"

    def __str__(self):
        return self.text[:60]


class Favicon(models.Model):
    """The small icon browsers show in the tab and bookmarks."""

    icon = models.FileField(
        upload_to="favicons/", max_length=500,
        validators=[FileExtensionValidator(["ico", "png", "svg", "gif", "jpg", "jpeg", "webp"])],
        help_text="A .ico, .png or .svg file. Square images of 32x32 pixels or more work best.",
    )
    is_active = models.BooleanField(
        default=True, help_text="Use this icon. Only one icon is used at a time."
    )
    updated_at = models.DateTimeField(auto_now=True)

    TYPES = {
        "ico": "image/x-icon", "png": "image/png", "svg": "image/svg+xml", "gif": "image/gif",
        "jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp",
    }

    class Meta:
        ordering = ["-is_active", "-updated_at"]

    def __str__(self):
        return self.icon.name.rsplit("/", 1)[-1]

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if self.is_active:
            Favicon.objects.exclude(pk=self.pk).filter(is_active=True).update(is_active=False)

    @property
    def content_type(self):
        return self.TYPES.get(self.icon.name.rsplit(".", 1)[-1].lower(), "image/x-icon")

    @property
    def url(self):
        """The file's address, changed on each save so browsers drop a cached old icon."""
        return f"{self.icon.url}?v={int(self.updated_at.timestamp())}"


class SiteSettings(models.Model):
    """Settings an admin can change without shell access (one row, see site_settings.py).

    An empty field means "use the default". A variable set in .env always wins,
    and the admin page shows that field as locked.
    """

    site_name = models.CharField(
        max_length=100, blank=True, null=True, help_text="Shown in the header, page titles and emails."
    )
    site_logo = models.CharField(
        max_length=500, blank=True, null=True,
        help_text="Header logo: a full address (https://...), or a path under the media folder such as "
                  "site/logo.png. Empty shows the site name as text.",
    )
    show_powered_by = models.BooleanField(
        null=True, verbose_name="show \"Powered by Djangora\"", help_text="The credit in the site footer."
    )
    time_zone = models.CharField(
        max_length=64, blank=True, null=True, help_text="Times on the site and when digests go out."
    )
    site_url = models.CharField(
        max_length=200, blank=True, null=True, verbose_name="site address",
        help_text="Used for links in emails, e.g. https://example.com (no path; the forum's own path is added).",
    )
    default_from_email = models.CharField(
        max_length=254, blank=True, null=True, verbose_name="emails come from",
        help_text="The From line of emails, e.g. My Forum &lt;noreply@example.com&gt;. The mail server must allow it.",
    )
    topic_emails = models.CharField(
        max_length=10, blank=True, null=True, verbose_name="member emails",
        choices=[("all", "All members"), ("staff", "Only staff (for testing)"), ("off", "Off")],
        help_text="Topic follow emails, private message emails and digests.",
    )
    digest_hour = models.PositiveSmallIntegerField(
        null=True, blank=True, choices=[(h, f"{h:02d}:00") for h in range(24)],
        help_text="Daily digests go out at this hour (site time zone). Needs the hourly digest job.",
    )
    digest_weekday = models.PositiveSmallIntegerField(
        null=True, blank=True,
        choices=list(enumerate(["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"])),
        help_text="Weekly digests go out on this day.",
    )
    unread_days = models.PositiveSmallIntegerField(
        null=True, blank=True, verbose_name="unread window (days)",
        help_text="Posts older than this always count as read, so Unread content stays short. Default 30.",
    )
    new_member_approval_posts = models.PositiveSmallIntegerField(
        null=True, blank=True, verbose_name="approve new members' first posts",
        help_text="A new member's posts wait for a moderator until this many have been approved. "
                  "0 turns it off. Moderators find them under Approval in the header.",
    )
    registration_email_confirm = models.BooleanField(
        null=True, verbose_name="confirm sign-ups by email",
        help_text="New accounts stay inactive until the emailed link is clicked.",
    )
    stopforumspam = models.BooleanField(
        null=True, verbose_name="check Stop Forum Spam",
        help_text="Look up the sign-up's IP and (hashed) email at stopforumspam.com.",
    )
    stopforumspam_min_confidence = models.FloatField(
        null=True, blank=True, verbose_name="Stop Forum Spam confidence",
        help_text="Refuse sign-ups listed with at least this confidence (0 to 100).",
    )
    stopforumspam_timeout = models.FloatField(
        null=True, blank=True, verbose_name="Stop Forum Spam timeout",
        help_text="Seconds to wait for stopforumspam.com before letting the sign-up through.",
    )
    block_disposable_email = models.BooleanField(
        null=True, verbose_name="block throwaway email services",
    )
    blocked_email_domains = models.TextField(
        blank=True, null=True, help_text="More email domains to refuse, one per line (e.g. spam.example).",
    )
    registration_min_seconds = models.PositiveSmallIntegerField(
        null=True, blank=True, verbose_name="minimum seconds on the sign-up form",
        help_text="Bots fill in forms instantly; people take longer than this.",
    )
    attachment_max_mb = models.PositiveIntegerField(
        null=True, blank=True, verbose_name="largest file (MB)",
        help_text="The biggest file a member can attach to a post. The web server may have its own limit too.",
    )
    attachment_file_types = models.TextField(
        blank=True, null=True, verbose_name="allowed file types",
        help_text="File extensions members may attach, separated by spaces, e.g. jpg png pdf zip. "
                  "Web page and script types (html, svg, js, php and so on) are always refused.",
    )
    attachment_image_max_px = models.PositiveIntegerField(
        null=True, blank=True, verbose_name="shrink photos to (pixels)",
        help_text="Photos wider or taller than this are made smaller, and their hidden details "
                  "(such as GPS location) are removed. 0 keeps them as uploaded.",
    )
    ipb_prefix = models.CharField(
        max_length=50, blank=True, null=True, verbose_name="IPB table prefix",
        help_text="For imports: sql_tbl_prefix in IPB's conf_global.php, e.g. ipb_.",
    )
    old_urls = models.TextField(
        blank=True, null=True, verbose_name="old forum addresses",
        help_text="For imports: the old forum's addresses, one per line, so links to it inside posts "
                  "point at the new forum (e.g. https://example.com/forums).",
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "site settings"
        verbose_name_plural = "site settings"

    def __str__(self):
        return "Site settings"

    def save(self, *args, **kwargs):
        from . import site_settings

        self.pk = 1
        super().save(*args, **kwargs)
        site_settings.clear_cache()
