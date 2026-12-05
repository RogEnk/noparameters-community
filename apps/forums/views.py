from datetime import timedelta

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import F, Prefetch, Q, Sum
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from apps.accounts import ranks
from apps.addons.models import Addon
from apps.chat.models import Emoticon
from apps.daily import services as daily
from apps.donations.models import Campaign, DonationSettings
from apps.donations.supporters import supporter_ids
from apps.gallery.permissions import visible_images
from apps.ignoring import services as ignoring
from apps.pages import motd
from apps.pages.models import MotdQuote, SidebarBlock
from apps.polls import services as poll_services
from apps.polls.forms import PollForm

from django.template.defaultfilters import filesizeformat
from django.views.decorators.csrf import csrf_exempt

from apps.downloads import sending
from apps.moderation import views as moderation_views
from apps.notifications import services as bell

from . import attachments, collapsed, history, merging, permissions, public, quotes, reactions, services, subscriptions, unread
from .forms import EditPostForm, EditTopicForm, PostForm, TopicForm
from .models import Attachment, Forum, Post, PostRevision, Reaction, Topic, TopicRedirect, TopicSubscription
from .search import SearchForm

TOPICS_PER_PAGE = 30
POSTS_PER_PAGE = 20


ONLINE_WINDOW = timedelta(minutes=15)


def sidebar_blocks(user):
    """Visible sidebar blocks, each with the birthdays or events it shows."""
    from apps.events import calendar_data

    today = calendar_data.today()
    blocks = list(SidebarBlock.visible_to(user))
    for block in blocks:
        if block.kind == SidebarBlock.BIRTHDAYS_TODAY:
            block.members = [(m, m.age_on(today)) for m in calendar_data.birthdays_on(today)]
        elif block.kind == SidebarBlock.BIRTHDAYS_MONTH:
            by_day = calendar_data.birthdays_in_month(today.year, today.month)
            block.days = [(today.replace(day=d), members) for d, members in sorted(by_day.items()) if d >= today.day]
        elif block.kind == SidebarBlock.UPCOMING_EVENTS:
            block.events = calendar_data.upcoming_events()
        elif block.kind == SidebarBlock.MOTD:
            block.quote = motd.quote_for(user, today)
            block.can_refresh = block.quote is not None and motd.can_refresh(user)
        elif block.kind in SidebarBlock.DAILY:
            block.item = daily.pick_for(SidebarBlock.DAILY[block.kind], today)
            block.can_refresh = block.item is not None and motd.can_refresh(user)
    # A message of the day with nothing this visitor may read is left out, and so is an empty daily block.
    return [
        b for b in blocks
        if (b.kind != SidebarBlock.MOTD or b.quote) and (b.kind not in SidebarBlock.DAILY or b.item)
    ]


def index(request):
    visible = permissions.forums_where(request.user, "view")
    rows = Forum.objects.select_related("last_post__topic", "last_post__author").prefetch_related("children")
    categories = visible.filter(parent__isnull=True).prefetch_related(Prefetch("children", queryset=rows))
    visible_ids = set(visible.values_list("pk", flat=True))
    User = get_user_model()
    totals = Forum.objects.filter(pk__in=visible_ids).aggregate(topics=Sum("topic_count"), posts=Sum("post_count"))
    online = User.objects.filter(last_activity__gte=timezone.now() - ONLINE_WINDOW).order_by("username")
    readable_ids = permissions.forums_where(request.user, "read").values_list("pk", flat=True)
    unread_ids = unread.Tracker(request.user).unread_forum_ids(readable_ids) & visible_ids
    return render(
        request,
        "forums/index.html",
        {
            "categories": categories,
            "visible_ids": visible_ids,
            "collapsed_ids": collapsed.collapsed_ids(request),
            "unread_ids": unread_ids,
            "totals": totals,
            "member_count": User.objects.filter(is_active=True).count(),
            "newest_member": User.objects.filter(is_active=True).order_by("-date_joined").first(),
            "online": online,
            "latest_images": (visible_images(request.user).order_by("-created_at")[:4]
                              if Addon.enabled(Addon.GALLERY) else []),
            "emoticons": [e.as_dict() for e in Emoticon.objects.all()],
            # Chatbox lines from these members are folded away (chatbox.js).
            "chat_ignored": sorted(ignoring.ignored_ids(request.user, "chat")),
            # Set by chatbox.js when the emoticon panel is opened or closed.
            "smileys_open": request.COOKIES.get("chat_smileys") == "open",
            "sidebar_blocks": sidebar_blocks(request.user),
            # Sandbox progress is a staff preview; live progress is for everyone.
            "donation_campaign": (
                Campaign.objects.filter(year=timezone.localdate().year).first()
                if DonationSettings.objects.filter(mode=DonationSettings.LIVE, checkout_enabled=True).exists()
                or request.user.is_active and request.user.is_staff else None
            ),
        },
    )


def collapse_category(request):
    """Remember that a category on the index was folded away or opened again."""
    if request.method != "POST":
        raise PermissionDenied
    forum = get_object_or_404(Forum, pk=request.POST.get("forum") or 0)
    if not permissions.can(request.user, "view", forum):
        raise Http404
    if request.headers.get("X-Requested-With") == "fetch":
        response = HttpResponse(status=204)
    else:
        response = redirect("forums:index")
    collapsed.set_collapsed(request, response, forum, request.POST.get("collapsed") == "1")
    return response


def forum_detail(request, pk, slug=None, page_number=None):
    forum = get_object_or_404(Forum, pk=pk)
    if not permissions.can(request.user, "view", forum):
        raise Http404
    topics = forum.topics.filter(is_hidden=False).select_related("author", "poll")
    page = Paginator(topics, TOPICS_PER_PAGE).get_page(page_number or request.GET.get("page"))
    subforums = list(permissions.forums_where(request.user, "view").filter(parent=forum))
    tracker = unread.Tracker(request.user)
    if tracker.active and permissions.can(request.user, "read", forum):
        tracker.annotate(page.object_list)
    if tracker.active and subforums:
        readable = set(permissions.forums_where(request.user, "read").values_list("pk", flat=True))
        unread_subs = tracker.unread_forum_ids(set(unread.descendants(forum)) & readable)
        for sub in subforums:
            sub.is_unread = sub.pk in unread_subs
    return render(
        request,
        "forums/forum.html",
        {
            "forum": forum,
            "page": page,
            "subforums": subforums,
            "can_mark_read": tracker.active,
            "has_feed": public.guest_forums("view").filter(pk=forum.pk).exists(),
            "can_start": request.user.is_authenticated
            and not forum.is_category
            and permissions.can(request.user, "start_topics", forum),
        },
    )


def topic_detail(request, pk, slug=None, page_number=None):
    topic = Topic.objects.select_related("forum").filter(pk=pk).first()
    if topic is None:
        # A topic merged into another: its old links lead there.
        moved = get_object_or_404(TopicRedirect.objects.select_related("topic"), old_topic_id=pk)
        query = request.GET.urlencode()
        return redirect(moved.topic.get_absolute_url() + (f"?{query}" if query else ""), permanent=True)
    if not permissions.can(request.user, "read", topic.forum):
        raise Http404
    is_mod = permissions.moderates(request.user, topic.forum)
    if topic.is_hidden and not is_mod:
        raise Http404
    posts = topic.posts.select_related("author", "author__primary_group")
    if not is_mod:
        posts = posts.filter(is_hidden=False)

    tracker = unread.Tracker(request.user)
    # "Jump to first unread": ?view=getnewpost, or IPB's ?do=getNewComment.
    # Everything read (or a guest) goes to the last post, as in IPB.
    jump = request.GET.get("view") or request.GET.get("do") or ""
    if jump.lower() in ("getnewpost", "getnewcomment", "getlastcomment", "getlastpost"):
        target = None
        if jump.lower() in ("getnewpost", "getnewcomment"):
            target = unread.first_unread_post(tracker, topic, posts)
        target = target or posts.order_by("-created_at", "-pk").first()
        if target:
            before = posts.filter(created_at__lt=target.created_at).count()
            page = before // POSTS_PER_PAGE + 1
            return redirect(f"{topic.get_absolute_url()}?page={page}#post-{target.pk}")

    # Old IPB links to a single post: /topic/12-title/?do=findComment&comment=345
    comment = request.GET.get("comment")
    if comment and comment.isdigit():
        target = posts.filter(pk=int(comment)).first()
        if target:
            before = posts.filter(created_at__lt=target.created_at).count()
            page = before // POSTS_PER_PAGE + 1
            return redirect(f"{topic.get_absolute_url()}?page={page}#post-{target.pk}")
        moved = Post.objects.select_related("topic__forum").filter(pk=int(comment)).exclude(topic=topic).first()
        if moved and permissions.can(request.user, "read", moved.topic.forum) and (
                is_mod or not (moved.is_hidden or moved.topic.is_hidden)):
            # Split or moved into another topic since the link was made.
            return redirect(moved.get_absolute_url())

    page = Paginator(posts, POSTS_PER_PAGE).get_page(page_number or request.GET.get("page"))
    if not request.GET.get("page") and not page_number:
        Topic.objects.filter(pk=topic.pk).update(view_count=F("view_count") + 1)
    edit_counts = history.revision_counts(page) if request.user.is_authenticated else {}
    for post in page:
        post.can_edit = services.can_edit(request.user, post)
        post.edit_count = edit_counts.get(post.pk, 0)
        post.can_view_history = post.edit_count and history.can_view(request.user, post)
    donors = supporter_ids({post.author_id for post in page if post.author_id and post.author.show_supporter_badge})
    hidden_posts = ignoring.ignored_ids(request.user, "posts")
    hidden_signatures = ignoring.ignored_ids(request.user, "signatures")
    for post in page:
        post.sandbox_supporter = post.author_id in donors
        post.ignored = post.author_id in hidden_posts
        post.hide_signature = post.author_id in hidden_signatures
    if is_mod:
        moderation_views.annotate_posts(page, request.user, topic.forum)
    reactions.annotate(page, request.user)
    ranks.annotate((post.author for post in page), forum=topic.forum)
    if tracker.active and page.object_list:
        seen = max(post.created_at for post in page)
        if not page.has_next():
            seen = max(seen, topic.last_post_at)
        unread.mark_topic_read(tracker, topic, seen)
    subscription = None
    if request.user.is_authenticated:
        subscription = TopicSubscription.objects.filter(user=request.user, topic=topic).first()
        if subscription:
            subscriptions.mark_seen(request.user, topic)
        bell.mark_read(request.user, key=subscriptions.bell_key(topic))
    return render(
        request,
        "forums/topic.html",
        {
            "topic": topic,
            "page": page,
            "can_reply": can_reply(request.user, topic),
            "subscription": subscription,
            "follow_choices": TopicSubscription.FREQUENCIES,
            "form": with_uploads(PostForm(), request.user, topic.forum),
            "is_mod": is_mod,
            "move_targets": permissions.moderated_forums(request.user).filter(is_category=False)
            .exclude(pk=topic.forum_id) if is_mod else [],
        },
    )


def readable_post(request, pk):
    """The post if this visitor may read it, else 404."""
    post = get_object_or_404(Post.objects.select_related("topic__forum", "author"), pk=pk)
    is_mod = permissions.moderates(request.user, post.topic.forum)
    if not permissions.can(request.user, "read", post.topic.forum):
        raise Http404
    if (post.topic.is_hidden or post.is_hidden) and not is_mod:
        raise Http404
    return post


def go_to_post(request, pk):
    """A short link to one post, used by the links on quotes."""
    return redirect(readable_post(request, pk).get_absolute_url())


@login_required
def quote_post(request, pk):
    """A post's author and text, for the Quote and multi-quote buttons."""
    return JsonResponse(quotes.quote_data(readable_post(request, pk)))


@login_required
def react(request, pk):
    """Give, change or take back a reaction. Fetch requests get the updated reaction bar."""
    if request.method != "POST":
        raise PermissionDenied
    post = get_object_or_404(Post.objects.select_related("topic__forum"), pk=pk)
    if not permissions.can(request.user, "read", post.topic.forum) or post.topic.is_hidden:
        raise Http404
    if not reactions.can_react(request.user, post):
        raise PermissionDenied
    reaction = get_object_or_404(Reaction, pk=request.POST.get("reaction") or 0, is_active=True)
    if not reactions.allowed(reaction, post.topic.forum):
        raise PermissionDenied
    if reactions.toggle(post, request.user, reaction):
        reactions.notify_author(post, request.user, reaction)
    else:
        reactions.withdraw(post, request.user)
    if request.headers.get("X-Requested-With") == "fetch":
        reactions.annotate([post], request.user)
        return render(request, "forums/_reactions.html", {"post": post})
    return redirect(post.get_absolute_url())


@login_required
def follow_topic(request, pk):
    """Follow a topic, change how often its replies are emailed, or unfollow it."""
    if request.method != "POST":
        raise PermissionDenied
    topic = get_object_or_404(Topic.objects.select_related("forum"), pk=pk, is_hidden=False)
    if not permissions.can(request.user, "read", topic.forum):
        raise Http404
    frequency = request.POST.get("frequency", "")
    if request.POST.get("action") == "unfollow":
        subscriptions.unfollow(request.user, topic)
        messages.success(request, "You've stopped following this topic.")
    elif frequency in dict(TopicSubscription.FREQUENCIES):
        subscriptions.follow(request.user, topic, frequency)
        label = dict(TopicSubscription.FREQUENCIES)[frequency].lower()
        if not request.user.email:
            messages.warning(request, "You're following this topic, but your profile has no email address to send replies to.")
        else:
            messages.success(request, "You're following this topic. New replies will be emailed to you right away."
                             if frequency == TopicSubscription.IMMEDIATE
                             else f"You're following this topic. New replies will come in your {label}.")
    next_url = request.POST.get("next")
    if next_url == "followed":
        return redirect("forums:followed")
    return redirect(topic)


@login_required
def followed_topics(request):
    if request.method == "POST" and request.POST.get("action") == "unfollow_all":
        TopicSubscription.objects.filter(user=request.user).delete()
        messages.success(request, "You've stopped following all topics.")
        return redirect("forums:followed")
    subs = (
        TopicSubscription.objects.filter(user=request.user)
        .select_related("topic__forum")
        .order_by("-topic__last_post_at")
    )
    page = Paginator(subs, TOPICS_PER_PAGE).get_page(request.GET.get("page"))
    unread.Tracker(request.user).annotate(sub.topic for sub in page)
    return render(request, "forums/followed.html", {
        "page": page,
        "follow_choices": TopicSubscription.FREQUENCIES,
    })


@csrf_exempt  # the signed link is the proof; mail apps' one-click unsubscribe POSTs without a CSRF token
def unsubscribe(request, token):
    """Unfollow from an email link, without signing in."""
    found = subscriptions.read_token(token)
    if found is None:
        raise Http404
    kind, target = found
    done = False
    if request.method == "POST":
        if kind == "topic" and target is not None:
            target.delete()
        elif kind == "all" and target is not None:
            TopicSubscription.objects.filter(user=target).delete()
        done = True
    elif target is None:
        done = True  # already unfollowed
    return render(request, "forums/unsubscribe.html", {
        "kind": kind,
        "subscription": target if kind == "topic" else None,
        "done": done,
    })


def can_upload(user, forum):
    return user.is_authenticated and not forum.is_category and permissions.can(user, "upload", forum)


def with_uploads(form, user, forum):
    """Let the form's editor attach images and files, if the member may upload here."""
    if can_upload(user, forum):
        rules = attachments.limits()
        form.fields["content"].widget.attrs.update({
            "data-upload-url": reverse("forums:upload", args=[forum.pk]),
            "data-upload-max": rules["max_bytes"],
            "data-upload-types": " ".join(rules["types"]),
        })
    return form


@login_required
def upload(request, pk):
    """Store an image or file dropped into the editor; the post links it once saved."""
    if request.method != "POST":
        raise PermissionDenied
    forum = get_object_or_404(Forum, pk=pk)
    if not can_upload(request.user, forum):
        return JsonResponse({"error": "You can't attach files in this forum."}, status=403)
    uploaded = request.FILES.get("file")
    if uploaded is None:
        return JsonResponse({"error": "No file arrived. It may be bigger than the server allows."}, status=400)
    try:
        attachment = attachments.save_upload(uploaded, request.user)
    except attachments.UploadError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    data = attachments.as_json(attachment)
    data["size_label"] = filesizeformat(attachment.size)
    return JsonResponse(data)


def attachment_file(request, pk):
    """Download a file attached to a post, if the visitor may download in its forum."""
    attachment = get_object_or_404(Attachment.objects.select_related("post__topic__forum"), pk=pk)
    post = attachment.post
    if post is None:
        # Uploaded but not posted yet: only its uploader can open it.
        if not (request.user.is_authenticated and attachment.uploader_id == request.user.pk):
            raise Http404
    else:
        forum = post.topic.forum
        is_mod = permissions.moderates(request.user, forum)
        if (post.is_hidden or post.topic.is_hidden) and not is_mod:
            raise Http404
        if not permissions.can(request.user, "read", forum):
            raise Http404
        if not permissions.can(request.user, "download", forum):
            raise PermissionDenied
    if not attachment.file:
        raise Http404
    if attachment.is_image:
        return redirect(attachment.file.url)
    Attachment.objects.filter(pk=attachment.pk).update(download_count=F("download_count") + 1)
    # Attachments are small enough for the forum to send itself.
    return sending.send_name(attachment.file.name, attachment.original_name, how=sending.DJANGO)


UNREAD_PER_PAGE = 30


@login_required
def unread_content(request):
    """Topics with posts the member hasn't read, newest activity first."""
    tracker = unread.Tracker(request.user)
    readable = permissions.forums_where(request.user, "read").values_list("pk", flat=True)
    topics = (tracker.unread_topics(readable).select_related("forum", "author")
              .order_by("-last_post_at", "-pk"))
    page = Paginator(topics, UNREAD_PER_PAGE).get_page(request.GET.get("page"))
    for topic in page:
        topic.is_unread = True
    return render(request, "forums/unread.html", {
        "page": page,
        "unread_days": unread.window_days(),
    })


@login_required
def mark_read(request):
    """Mark one forum (with its subforums), or everything, as read."""
    if request.method != "POST":
        raise PermissionDenied
    forum_id = request.POST.get("forum")
    if forum_id:
        forum = get_object_or_404(Forum, pk=forum_id if forum_id.isdigit() else 0)
        if not permissions.can(request.user, "view", forum):
            raise Http404
        unread.mark_forum_read(request.user, forum)
        messages.success(request, f"{forum.name} is marked as read.")
        return redirect(forum)
    unread.mark_all_read(request.user)
    messages.success(request, "Everything is marked as read.")
    if request.POST.get("next") == "unread":
        return redirect("forums:unread")
    return redirect("forums:index")


def can_reply(user, topic):
    if not user.is_authenticated:
        return False
    if topic.is_locked and not permissions.moderates(user, topic.forum):
        return False
    return permissions.can(user, "reply", topic.forum)


@login_required
def new_topic(request, pk):
    forum = get_object_or_404(Forum, pk=pk)
    if forum.is_category or not permissions.can(request.user, "start_topics", forum):
        raise PermissionDenied
    form = with_uploads(TopicForm(request.POST or None), request.user, forum)
    # An optional poll, filled in under "Add a poll".
    poll_form = PollForm(request.POST or None, prefix="poll")
    if request.method == "POST" and form.is_valid() and poll_form.is_valid():
        with transaction.atomic():
            topic = services.create_topic(
                forum, request.user, form.cleaned_data["title"], form.cleaned_data["content"],
                ip=services.client_ip(request),
            )
            if poll_form.has_poll:
                poll_services.save_poll(topic, poll_form.cleaned_data)
        if topic.is_pending:
            messages.info(request, "Thanks! Your topic will appear once a moderator has approved it.")
            return redirect(forum)
        return redirect(topic)
    return render(request, "forums/post_form.html", {
        "form": form, "forum": forum, "title": "Start a new topic", "poll_form": poll_form,
    })


@login_required
def reply(request, pk):
    topic = get_object_or_404(Topic.objects.select_related("forum"), pk=pk, is_hidden=False)
    if not can_reply(request.user, topic):
        raise PermissionDenied
    form = with_uploads(PostForm(request.POST or None), request.user, topic.forum)
    if request.method == "POST" and form.is_valid():
        post = services.create_reply(
            topic, request.user, form.cleaned_data["content"], ip=services.client_ip(request)
        )
        if post.is_pending:
            messages.info(request, "Thanks! Your reply will appear once a moderator has approved it.")
            return redirect(topic)
        return redirect(post.get_absolute_url())
    return render(
        request, "forums/post_form.html",
        {"form": form, "forum": topic.forum, "topic": topic, "title": f"Reply to {topic.title}"},
    )


@login_required
def edit_post(request, pk):
    post = get_object_or_404(Post.objects.select_related("topic__forum"), pk=pk)
    if not services.can_edit(request.user, post):
        raise PermissionDenied
    form_class = EditTopicForm if post.is_first_post else EditPostForm
    initial = {"content": post.content, "title": post.topic.title}
    form = with_uploads(form_class(request.POST or None, initial=initial), request.user, post.topic.forum)
    if request.method == "POST" and form.is_valid():
        if not services.edit_post(post, request.user, form.cleaned_data["content"],
                                  form.cleaned_data.get("title"), reason=form.cleaned_data.get("edit_reason") or ""):
            messages.info(request, "Nothing was changed, so the post wasn't saved.")
        return redirect(post.get_absolute_url())
    return render(
        request, "forums/post_form.html",
        {"form": form, "forum": post.topic.forum, "topic": post.topic, "title": "Edit post"},
    )


@login_required
def post_history(request, pk):
    """Earlier versions of a post, for its author and moderators."""
    post = readable_post(request, pk)
    if not history.can_view(request.user, post):
        raise PermissionDenied
    return render(request, "forums/post_history.html", {
        "post": post, "topic": post.topic, "forum": post.topic.forum,
        "versions": history.versions(post),
        "can_restore": history.can_restore(request.user, post),
        "can_delete": history.can_delete_revision(request.user),
    })


@login_required
def revision_action(request, pk, revision_pk):
    """Restore an earlier version as the post's text, or (moderators) remove a saved version's text."""
    if request.method != "POST":
        raise PermissionDenied
    post = readable_post(request, pk)
    revision = get_object_or_404(PostRevision, pk=revision_pk, post=post)
    action = request.POST.get("action")
    if action == "restore":
        if not history.can_restore(request.user, post) or not revision.content:
            raise PermissionDenied
        if services.edit_post(post, request.user, revision.content, revision.title or None,
                              reason="Restored an earlier version"):
            messages.success(request, "The earlier version is back. The text it replaced is kept in the history.")
        else:
            messages.info(request, "That version is the same as the post's current text.")
        return redirect(post.get_absolute_url())
    if action == "delete":
        if not history.can_delete_revision(request.user):
            raise PermissionDenied
        history.remove_text(revision)
        messages.success(request, "That version's text was removed from the post's history.")
        return redirect("forums:post_history", pk=post.pk)
    raise PermissionDenied


def ipb_attachment(request, ipb_id):
    """Old IPB attachment links (attachment.php?id=N) after import."""
    attachment = get_object_or_404(
        Attachment.objects.select_related("post__topic__forum"), ipb_id=ipb_id
    )
    post = attachment.post
    if post is not None and not permissions.can(request.user, "download", post.topic.forum):
        raise Http404
    if not attachment.file:
        raise Http404
    return redirect(attachment.file.url)


def moderator_required(view):
    """POST only, by a moderator of every forum. Views that act in one forum use
    ``post_only`` and check ``permissions.moderates()`` for that forum."""
    @login_required
    def wrapper(request, *args, **kwargs):
        if request.method != "POST" or not request.user.is_forum_moderator:
            raise PermissionDenied
        return view(request, *args, **kwargs)

    wrapper.__name__ = view.__name__
    return wrapper


def post_only(view):
    @login_required
    def wrapper(request, *args, **kwargs):
        if request.method != "POST":
            raise PermissionDenied
        return view(request, *args, **kwargs)

    wrapper.__name__ = view.__name__
    return wrapper


@post_only
def moderate_topic(request, pk):
    topic = get_object_or_404(Topic.objects.select_related("forum"), pk=pk)
    _moderator(request, topic.forum)
    action = request.POST.get("action")
    if action not in services.TOPIC_ACTIONS:
        raise PermissionDenied
    target = None
    if action == "move":
        target = permissions.moderated_forums(request.user).filter(pk=request.POST.get("forum") or 0).first()
    if action == "unhide" and moderation_views.approve_instead(request, topic.posts.filter(is_first_post=True).first()):
        return redirect(topic)
    try:
        forum = services.moderate_topic(topic, action, target)
    except ValueError as exc:
        messages.error(request, str(exc))
        return redirect(topic)
    messages.success(request, f"Topic {action_label(action)}.")
    return redirect(forum if action == "delete" else topic)


@post_only
def moderate_post(request, pk):
    post = get_object_or_404(Post.objects.select_related("topic__forum"), pk=pk)
    _moderator(request, post.topic.forum)
    action = request.POST.get("action")
    if action not in services.POST_ACTIONS:
        raise PermissionDenied
    if action == "unhide" and moderation_views.approve_instead(request, post):
        return redirect(post.topic)
    try:
        services.moderate_post(post, action)
    except ValueError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, f"Post {action_label(action)}.")
    return redirect(post.topic)


def _moderator(request, forum):
    if not permissions.moderates(request.user, forum):
        raise PermissionDenied


def _post_ids(values):
    ids = []
    for value in values:
        ids.extend(int(v) for v in str(value).split(",") if v.strip().isdigit())
    return ids


@login_required
def merge_topic(request, pk):
    """Merge this topic's posts into another topic, which keeps going."""
    topic = get_object_or_404(Topic.objects.select_related("forum"), pk=pk)
    _moderator(request, topic.forum)
    target_text = request.POST.get("target", request.GET.get("target", ""))
    error = None
    if request.method == "POST":
        target = merging.find_topic(target_text)
        if target is None:
            error = "Couldn't find that topic. Paste its link or its number."
        elif not permissions.moderates(request.user, target.forum_id):
            error = "That topic is in a forum you don't moderate."
        elif moderation_views.has_pending(topic.posts.all()):
            error = "This topic has posts waiting for approval. Approve or delete them first."
        else:
            title = topic.title if request.POST.get("title") == "this" else None
            try:
                merged = merging.merge_topics(topic, target, title=title)
            except ValueError as exc:
                error = str(exc)
            else:
                messages.success(request, f"Merged “{topic.title}” into this topic.")
                return redirect(merged)
    return render(request, "forums/merge.html", {"topic": topic, "target_text": target_text, "error": error})


@login_required
def move_posts(request, pk):
    """Split selected posts into a new topic, or move them into another topic."""
    if request.method != "POST":
        raise PermissionDenied
    topic = get_object_or_404(Topic.objects.select_related("forum"), pk=pk)
    _moderator(request, topic.forum)
    ids = _post_ids(request.POST.getlist("posts"))
    posts = list(topic.posts.filter(pk__in=ids).select_related("author"))
    if not posts:
        messages.error(request, "Select the posts to move first.")
        return redirect(topic)
    if moderation_views.has_pending(posts):
        messages.error(request, "Some of those posts are waiting for approval. Approve or delete them first.")
        return redirect(topic)
    mode = request.POST.get("mode", "new")
    error = None
    if request.POST.get("confirm"):
        target = forum = None
        title = request.POST.get("title", "")
        if mode == "existing":
            target = merging.find_topic(request.POST.get("target"))
            if target is None:
                error = "Couldn't find that topic. Paste its link or its number."
            elif not permissions.moderates(request.user, target.forum_id):
                error = "That topic is in a forum you don't moderate."
        else:
            forum = permissions.moderated_forums(request.user).filter(pk=request.POST.get("forum") or 0).first()
        if error is None:
            try:
                moved_to = merging.move_posts(topic, [p.pk for p in posts], target=target, title=title, forum=forum)
            except ValueError as exc:
                error = str(exc)
            else:
                count = len(posts)
                messages.success(request, f"Moved {count} post{'s' if count != 1 else ''} to this topic.")
                return redirect(moved_to)
    return render(request, "forums/move_posts.html", {
        "topic": topic,
        "posts": posts,
        "post_ids": ",".join(str(p.pk) for p in posts),
        "mode": mode,
        "forums": permissions.moderated_forums(request.user).filter(is_category=False),
        "forum_id": str(request.POST.get("forum") or topic.forum_id),
        "title": request.POST.get("title", ""),
        "target_text": request.POST.get("target", ""),
        "all_posts": len(posts) == topic.posts.count(),
        "error": error,
    })


@moderator_required
def add_to_motd(request, pk):
    """Save a post as a message-of-the-day quote, then open it in the admin to trim."""
    post = get_object_or_404(Post.objects.select_related("topic"), pk=pk)
    quote, created = MotdQuote.objects.get_or_create(
        post=post, defaults={"text": motd.excerpt(post.content), "author_name": post.author_name},
    )
    if request.user.is_staff:
        return redirect("admin:pages_motdquote_change", quote.pk)
    messages.success(request, "Added to the messages of the day." if created else "Already a message of the day.")
    return redirect(post.topic)


def action_label(action):
    return {"pin": "pinned", "unpin": "unpinned", "lock": "locked", "unlock": "unlocked",
            "hide": "hidden", "unhide": "made visible", "move": "moved", "delete": "deleted"}[action]


SEARCH_RESULTS_PER_PAGE = 25


def search(request):
    form = SearchForm(request.GET, request.user)
    page = None
    if form.has_criteria:
        page = Paginator(form.results(), SEARCH_RESULTS_PER_PAGE).get_page(request.GET.get("page"))
    keep = request.GET.copy()
    keep.pop("page", None)
    open_filters = form.is_bound and any(
        request.GET.get(k) for k in ("forum", "author", "after", "before", "show", "titles_only", "sort")
    )
    return render(request, "forums/search.html", {
        "form": form,
        "query": form.cleaned_data.get("q", "") if form.is_valid() else "",
        "page": page,
        "topics": form.is_valid() and form.wants_topics,
        "keep": keep.urlencode(),
        "open_filters": open_filters or not form.is_valid(),
    })
