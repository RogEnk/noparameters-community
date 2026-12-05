from django import forms
from django.utils.html import strip_tags

from .templatetags.forum_tags import sanitize


class ContentField(forms.CharField):
    """Rich-text HTML from the editor, sanitised before it is stored."""

    widget = forms.Textarea(attrs={"rows": 8, "class": "rich-text"})

    def __init__(self, **kwargs):
        kwargs.setdefault("label", "Message")
        # The editor hides the textarea, so browser 'required' checks can't run.
        kwargs.setdefault("required", False)
        super().__init__(**kwargs)

    def clean(self, value):
        html = sanitize(super().clean(value))
        if not strip_tags(html).strip() and "<img" not in html:
            raise forms.ValidationError("Please write a message.")
        return html


class PostForm(forms.Form):
    content = ContentField()


class TopicForm(forms.Form):
    title = forms.CharField(max_length=255)
    content = ContentField()


def edit_reason_field():
    return forms.CharField(
        max_length=255, required=False, label="Reason for edit",
        help_text="Optional. Shown with the \u201cEdited\u201d note on the post.",
    )


class EditPostForm(PostForm):
    edit_reason = edit_reason_field()


class EditTopicForm(TopicForm):
    edit_reason = edit_reason_field()
