from django.contrib.sitemaps import views as sitemap_views
from django.urls import path, re_path
from django.views.generic import RedirectView

from apps.pages import views as pages_views

from . import views
from .feeds import ForumFeed, LatestTopicsFeed
from .sitemaps import SITEMAPS

app_name = "forums"

# Slugs use <str:...> because imported IPB slugs may contain non-ASCII letters.
urlpatterns = [
    path("", views.index, name="index"),
    path("collapse/", views.collapse_category, name="collapse"),
    path("forum/<int:pk>-<str:slug>/", views.forum_detail, name="forum"),
    path("forum/<int:pk>/", views.forum_detail, name="forum_short"),
    path("topic/<int:pk>-<str:slug>/", views.topic_detail, name="topic"),
    path("topic/<int:pk>/", views.topic_detail, name="topic_short"),
    # IPB 4 friendly URLs. Forum and topic ids are kept on import, so these
    # old links land on the same content.
    path("topic/<int:pk>-<str:slug>/page/<int:page_number>/", views.topic_detail),
    path("forum/<int:pk>-<str:slug>/page/<int:page_number>/", views.forum_detail),
    path("forum/<int:pk>/new-topic/", views.new_topic, name="new_topic"),
    path("topic/<int:pk>/reply/", views.reply, name="reply"),
    path("post/<int:pk>/", views.go_to_post, name="post"),
    path("post/<int:pk>/quote/", views.quote_post, name="quote_post"),
    path("post/<int:pk>/edit/", views.edit_post, name="edit_post"),
    path("post/<int:pk>/history/", views.post_history, name="post_history"),
    path("post/<int:pk>/history/<int:revision_pk>/", views.revision_action, name="revision_action"),
    path("forum/<int:pk>/upload/", views.upload, name="upload"),
    path("attachment/<int:pk>/", views.attachment_file, name="attachment"),
    # IPB's Pages homepage lived at /forums/index.html/; it's now the site root.
    re_path(r"^index\.html/?$", RedirectView.as_view(pattern_name="pages:home", permanent=True)),
    path("topic/<int:pk>/moderate/", views.moderate_topic, name="moderate_topic"),
    path("topic/<int:pk>/merge/", views.merge_topic, name="merge_topic"),
    path("topic/<int:pk>/move-posts/", views.move_posts, name="move_posts"),
    path("post/<int:pk>/moderate/", views.moderate_post, name="moderate_post"),
    path("post/<int:pk>/motd/", views.add_to_motd, name="add_to_motd"),
    path("post/<int:pk>/react/", views.react, name="react"),
    path("topic/<int:pk>/follow/", views.follow_topic, name="follow_topic"),
    path("followed/", views.followed_topics, name="followed"),
    path("unread/", views.unread_content, name="unread"),
    path("mark-read/", views.mark_read, name="mark_read"),
    path("unsubscribe/<str:token>/", views.unsubscribe, name="unsubscribe"),
    # Under the forum's address (not the site root) so the web server proxies it.
    path("motd/another/", pages_views.motd_another, name="motd_another"),
    path("search/", views.search, name="search"),
    path("rss/", LatestTopicsFeed(), name="feed"),
    path("forum/<int:pk>/rss/", ForumFeed(), name="forum_feed"),
    path(
        "sitemap.xml", sitemap_views.index,
        {"sitemaps": SITEMAPS, "sitemap_url_name": "forums:sitemap_section"}, name="sitemap",
    ),
    path(
        "sitemap-<section>.xml", sitemap_views.sitemap, {"sitemaps": SITEMAPS},
        name="sitemap_section",
    ),
    path("ipb/attachment/<int:ipb_id>/", views.ipb_attachment, name="ipb_attachment"),
]
