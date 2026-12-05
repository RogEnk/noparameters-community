import json
import time

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncWebsocketConsumer
from django.utils.html import strip_tags

from .mentions import find_mentions
from .models import ChatMessage

GROUP = "chatbox"
HISTORY_SIZE = 50
MAX_LENGTH = 1000
MIN_SECONDS_BETWEEN_MESSAGES = 1.0


class ChatConsumer(AsyncWebsocketConsumer):
    """Realtime chatbox. Everyone may watch; members in a chat group may post."""

    async def connect(self):
        self.last_sent = 0.0
        self.is_mod = await self.check_moderator(self.scope.get("user"))
        await self.channel_layer.group_add(GROUP, self.channel_name)
        await self.accept()
        await self.send(json.dumps({
            "type": "history", "messages": await self.history(), "can_moderate": self.is_mod,
        }))

    async def disconnect(self, code):
        await self.channel_layer.group_discard(GROUP, self.channel_name)

    async def receive(self, text_data=None, bytes_data=None):
        user = self.scope.get("user")
        try:
            data = json.loads(text_data or "{}")
            content = strip_tags(str(data.get("content", ""))).strip()
        except (ValueError, AttributeError):
            return
        if data.get("action") == "delete":
            if self.is_mod and await self.delete(data.get("id")):
                await self.channel_layer.group_send(
                    GROUP, {"type": "chat.deleted", "id": data.get("id")}
                )
            return
        if not await self.may_post(user):
            await self.send(json.dumps({"type": "error", "error": "not_allowed"}))
            return
        if not content:
            return
        now = time.monotonic()
        if now - self.last_sent < MIN_SECONDS_BETWEEN_MESSAGES:
            await self.send(json.dumps({"type": "error", "error": "too_fast"}))
            return
        self.last_sent = now
        message = await self.save(user, content[:MAX_LENGTH])
        await self.channel_layer.group_send(
            GROUP, {"type": "chat.message", "message": message}
        )

    async def chat_message(self, event):
        await self.send(json.dumps({"type": "message", "message": event["message"]}))

    async def chat_deleted(self, event):
        await self.send(json.dumps({"type": "deleted", "id": event["id"]}))

    @database_sync_to_async
    def check_moderator(self, user):
        return bool(user is not None and user.is_authenticated and user.is_forum_moderator)

    @database_sync_to_async
    def delete(self, message_id):
        try:
            return ChatMessage.objects.filter(pk=int(message_id)).update(is_deleted=True) > 0
        except (TypeError, ValueError):
            return False

    @database_sync_to_async
    def may_post(self, user):
        if user is None or not user.is_authenticated:
            return False
        from apps.moderation.penalties import suspended_until

        user._suspended_until = False  # look again: a suspension may start while the chatbox is open
        if not user.is_staff and suspended_until(user):
            return False
        return user.is_superuser or user.in_any_group(can_use_chat=True)

    @database_sync_to_async
    def save(self, user, content):
        from apps.forums.mentions import notify_chat

        message = ChatMessage.objects.create(
            user=user, username=user.username, content=content, mentions=find_mentions(content),
        )
        notify_chat(user, message.mentions)
        return message.as_dict()

    @database_sync_to_async
    def history(self):
        recent = ChatMessage.objects.filter(is_deleted=False).select_related("user")[:HISTORY_SIZE]
        return [m.as_dict() for m in reversed(recent)]
