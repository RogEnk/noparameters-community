from django.conf import settings
from django.db import models
from django.urls import reverse
from django.utils import timezone
from django.utils.text import slugify


class Forum(models.Model):
    """A board or category. Top-level forums with ``is_category`` group others."""

    parent = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.CASCADE, related_name="children"
    )
    name = models.CharField(max_length=255)
    slug = models.SlugField(max_length=255, blank=True)
    description = models.TextField(blank=True)
    is_category = models.BooleanField(default=False)
    sort_order = models.PositiveIntegerField(default=0)
    icon = models.ImageField(upload_to="forum-icons/", blank=True, max_length=500)
    allow_negative_reactions = models.BooleanField(
        default=False, help_text="Offer negative reactions such as Dislike on posts here.",
    )
    separate_reputation = models.BooleanField(
        "reputation counts only here", default=False,
        help_text="Reactions here build a separate reputation bar shown only in this forum, "
                  "and don't change members' site-wide reputation.",
    )
    # Denormalised counters, kept up to date when posting and after imports.
    topic_count = models.PositiveIntegerField(default=0)
    post_count = models.PositiveIntegerField(default=0)
    last_post = models.ForeignKey(
        "Post", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    ipb_id = models.PositiveIntegerField(null=True, blank=True, unique=True)
    # Members who folded this category away on the forum index (guests use a cookie).
    collapsed_by = models.ManyToManyField(
        settings.AUTH_USER_MODEL, blank=True, editable=False, related_name="collapsed_forums"
    )

    class Meta:
        ordering = ["sort_order", "name"]

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.name)[:255] or "forum"
        super().save(*args, **kwargs)

    def get_absolute_url(self):
        return reverse("forums:forum", args=[self.pk, self.slug])


class ForumPermission(models.Model):
    """What one member group may do in one forum. No row means no access."""

    forum = models.ForeignKey(Forum, on_delete=models.CASCADE, related_name="permissions")
    group = models.ForeignKey(
        "accounts.MemberGroup", on_delete=models.CASCADE, related_name="forum_permissions"
    )
    can_view = models.BooleanField(default=True, help_text="See the forum in lists.")
    can_read = models.BooleanField(default=True, help_text="Open and read topics.")
    can_start_topics = models.BooleanField(default=False)
    can_reply = models.BooleanField(default=False)
    can_upload = models.BooleanField(default=False)
    can_download = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["forum", "group"], name="unique_forum_group")
        ]

    def __str__(self):
        return f"{self.group} in {self.forum}"


class Topic(models.Model):
    forum = models.ForeignKey(Forum, on_delete=models.CASCADE, related_name="topics")
    title = models.CharField(max_length=255)
    slug = models.SlugField(max_length=255, blank=True)
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="topics",
    )
    # Kept so posts by deleted or guest members still show a name.
    author_name = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    last_post_at = models.DateTimeField(default=timezone.now, db_index=True)
    is_pinned = models.BooleanField(default=False)
    is_locked = models.BooleanField(default=False)
    is_hidden = models.BooleanField(default=False)
    view_count = models.PositiveIntegerField(default=0)
    reply_count = models.PositiveIntegerField(default=0)
    ipb_id = models.PositiveIntegerField(null=True, blank=True, unique=True)

    class Meta:
        ordering = ["-is_pinned", "-last_post_at"]
        indexes = [models.Index(fields=["forum", "-is_pinned", "-last_post_at"])]

    def __str__(self):
        return self.title

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.title)[:255] or "topic"
        if self.author and not self.author_name:
            self.author_name = self.author.username
        super().save(*args, **kwargs)

    def get_absolute_url(self):
        return reverse("forums:topic", args=[self.pk, self.slug])


class Post(models.Model):
    topic = models.ForeignKey(Topic, on_delete=models.CASCADE, related_name="posts")
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="posts",
    )
    author_name = models.CharField(max_length=255, blank=True)
    # Sanitised HTML. IPB 4 stores posts as HTML, so imports keep that format.
    content = models.TextField()
    created_at = models.DateTimeField(default=timezone.now, db_index=True)
    edited_at = models.DateTimeField(null=True, blank=True)
    edited_by_name = models.CharField(max_length=255, blank=True)
    edit_reason = models.CharField(max_length=255, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    is_first_post = models.BooleanField(default=False)
    is_hidden = models.BooleanField(default=False)
    ipb_id = models.PositiveIntegerField(null=True, blank=True, unique=True)

    class Meta:
        ordering = ["created_at", "pk"]
        indexes = [models.Index(fields=["topic", "created_at"])]

    def __str__(self):
        return f"Post {self.pk} in {self.topic}"

    def get_absolute_url(self):
        # The topic view redirects to the right page and anchor.
        return f"{self.topic.get_absolute_url()}?comment={self.pk}"

    def save(self, *args, **kwargs):
        if self.author and not self.author_name:
            self.author_name = self.author.username
        super().save(*args, **kwargs)


class PostRevision(models.Model):
    """A post's text as it was before one edit, with who made the edit, when and why.

    The newest revision's edit produced the post's current text; the oldest
    revision holds the text as first posted (when the history goes back that far:
    IPB may have pruned older edits before the import).
    """

    post = models.ForeignKey(Post, on_delete=models.CASCADE, related_name="revisions")
    content = models.TextField()
    # The topic's title before the edit, for first posts; blank when not known.
    title = models.CharField(max_length=255, blank=True)
    edited_at = models.DateTimeField(default=timezone.now)
    edited_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
    )
    edited_by_name = models.CharField(max_length=255, blank=True)
    reason = models.CharField(max_length=255, blank=True)
    ipb_id = models.PositiveIntegerField(null=True, blank=True, unique=True)

    class Meta:
        ordering = ["edited_at", "pk"]
        indexes = [models.Index(fields=["post", "edited_at"])]

    def __str__(self):
        return f"Edit of post {self.post_id} at {self.edited_at:%Y-%m-%d %H:%M}"


class Attachment(models.Model):
    post = models.ForeignKey(
        Post, null=True, blank=True, on_delete=models.CASCADE, related_name="attachments"
    )
    uploader = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL
    )
    file = models.FileField(upload_to="attachments/%Y/%m/", max_length=500)
    original_name = models.CharField(max_length=255)
    size = models.PositiveBigIntegerField(default=0)
    is_image = models.BooleanField(default=False)
    uploaded_at = models.DateTimeField(default=timezone.now)
    download_count = models.PositiveIntegerField(default=0)
    ipb_id = models.PositiveIntegerField(null=True, blank=True, unique=True)

    def __str__(self):
        return self.original_name


class Reaction(models.Model):
    """A kind of reaction members can give a post, such as Like or Haha."""

    name = models.CharField(max_length=50, unique=True)
    emoji = models.CharField(
        max_length=40,
        help_text="Noto Emoji picture by Unicode code point, e.g. 1f44d for 👍 or 1f602 for 😂. "
                  "The pictures are in apps/chat/emoticons/noto/.",
    )
    position = models.PositiveIntegerField(default=0, help_text="Order in the picker.")
    is_active = models.BooleanField(default=True, help_text="Offer it in the picker. Past reactions still show.")
    is_laugh = models.BooleanField(default=False, help_text="Counts towards the message of the day.")
    value = models.SmallIntegerField(
        default=1, choices=[(1, "Positive (+1)"), (0, "Neutral (0)"), (-1, "Negative (-1)")],
        help_text="What it adds to the post author's reputation.",
    )
    ipb_id = models.PositiveIntegerField(null=True, blank=True, unique=True)

    class Meta:
        ordering = ["position", "pk"]

    def __str__(self):
        return self.name

    @property
    def image_url(self):
        from django.templatetags.static import static

        return static(f"noto/{self.emoji}.png")


class PostReaction(models.Model):
    """One member's reaction to one post. A member gives each post at most one."""

    post = models.ForeignKey(Post, on_delete=models.CASCADE, related_name="reactions")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="post_reactions")
    reaction = models.ForeignKey(Reaction, on_delete=models.CASCADE, related_name="given")
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["post", "user"], name="one_reaction_per_post")]
        indexes = [models.Index(fields=["post", "reaction"])]


class TopicSubscription(models.Model):
    """A member following a topic: new replies are emailed to them."""

    IMMEDIATE, DAILY, WEEKLY = "immediate", "daily", "weekly"
    FREQUENCIES = [
        (IMMEDIATE, "Immediately"),
        (DAILY, "Daily digest"),
        (WEEKLY, "Weekly digest"),
    ]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="topic_subscriptions")
    topic = models.ForeignKey(Topic, on_delete=models.CASCADE, related_name="subscriptions")
    frequency = models.CharField(max_length=10, choices=FREQUENCIES, default=IMMEDIATE)
    created_at = models.DateTimeField(default=timezone.now)
    # Immediate: when the last email went out. Digests: replies up to this
    # time have been sent.
    last_sent_at = models.DateTimeField(null=True, blank=True)
    # When the member last opened the topic. After an immediate email, no more
    # are sent for the topic until they have been back to read it.
    last_seen_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "topic"], name="one_subscription_per_topic")]
        indexes = [models.Index(fields=["topic", "frequency"]), models.Index(fields=["frequency", "user"])]

    def __str__(self):
        return f"{self.user} follows {self.topic} ({self.frequency})"


class Mention(models.Model):
    """Someone wrote @Name for a member, in a post or the chatbox (apps/forums/mentions.py).

    It pops up for the member live, or on their next visit if they weren't on the site.
    """

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="mentions")
    by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+",
    )
    by_name = models.CharField(max_length=150)
    post = models.ForeignKey(Post, null=True, blank=True, on_delete=models.CASCADE, related_name="mentions")
    where = models.CharField(max_length=255, help_text="The topic's title, or 'the chatbox'.")
    url = models.CharField(max_length=500)
    created_at = models.DateTimeField(default=timezone.now)
    seen = models.BooleanField(default=False)

    class Meta:
        indexes = [models.Index(fields=["user", "seen"])]

    def __str__(self):
        return f"{self.by_name} mentioned {self.user} in {self.where}"


class ForumRead(models.Model):
    """Everything posted up to ``read_at`` counts as read for this member (see unread.py).

    One row per member and forum after "Mark forum read", plus one row with no
    forum for "Mark all read". Like IPB's markers, this keeps the table small:
    no row per post.
    """

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="forum_reads")
    forum = models.ForeignKey(Forum, null=True, blank=True, on_delete=models.CASCADE, related_name="reads")
    read_at = models.DateTimeField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "forum"], name="one_forum_read_per_member"),
            models.UniqueConstraint(
                fields=["user"], condition=models.Q(forum__isnull=True), name="one_site_read_per_member",
            ),
        ]

    def __str__(self):
        return f"{self.user} read {self.forum or 'everything'} up to {self.read_at}"


class TopicRead(models.Model):
    """How far a member has read a topic: posts up to ``read_at`` are read.

    Only kept while it says more than the member's forum marker and the unread
    window, so old rows are pruned (``prune_read_markers``).
    """

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="topic_reads")
    topic = models.ForeignKey(Topic, on_delete=models.CASCADE, related_name="reads")
    read_at = models.DateTimeField(db_index=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "topic"], name="one_topic_read_per_member")]

    def __str__(self):
        return f"{self.user} read {self.topic} up to {self.read_at}"


class TopicRedirect(models.Model):
    """A topic that was merged into another one. Its old links lead to the topic it joined."""

    old_topic_id = models.PositiveIntegerField(unique=True)
    topic = models.ForeignKey(Topic, on_delete=models.CASCADE, related_name="redirects")
    created_at = models.DateTimeField(default=timezone.now)

    def __str__(self):
        return f"Topic {self.old_topic_id} → {self.topic}"
