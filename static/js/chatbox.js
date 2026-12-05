// Realtime chatbox: connects to the WebSocket and reconnects if it drops.
(function () {
  const box = document.getElementById("chatbox");
  if (!box) return;
  const log = box.querySelector(".chat-log");
  const form = box.querySelector(".chat-form");
  let socket;
  let retryDelay = 1000;
  let canModerate = false;
  // Members this visitor ignores in the chat: their lines are folded away.
  const ignoredData = document.getElementById("chat-ignored");
  const ignored = new Set(ignoredData ? JSON.parse(ignoredData.textContent) : []);

  // Emoticons: codes such as :) become pictures, and a picker inserts them.
  const emoticonData = document.getElementById("chat-emoticons");
  const emoticons = emoticonData ? JSON.parse(emoticonData.textContent) : [];
  const emoticonByCode = new Map(emoticons.map((e) => [e.code, e]));
  const escapeRe = (text) => text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const emoticonRe = emoticons.length
    ? new RegExp(emoticons.map((e) => e.code).sort((a, b) => b.length - a.length).map(escapeRe).join("|"), "g")
    : null;
  const urlRe = /https?:\/\/[^\s<>"]+[^\s<>".,;:!?)\]'"]/g;
  const youtubeRe = /^https?:\/\/(?:www\.|m\.)?(?:youtube\.com\/(?:watch\?(?:\S*?&)?v=|shorts\/|embed\/)|youtu\.be\/)([A-Za-z0-9_-]{11})(\S*)/;

  function emoticonImage(emoticon) {
    const img = document.createElement("img");
    img.className = "emoticon";
    img.src = emoticon.url;
    img.alt = emoticon.code;
    img.title = emoticon.code;
    return img;
  }

  function addEmoticons(parent, text) {
    if (!emoticonRe) { parent.append(text); return; }
    let last = 0;
    for (const match of text.matchAll(emoticonRe)) {
      parent.append(text.slice(last, match.index), emoticonImage(emoticonByCode.get(match[0])));
      last = match.index + match[0].length;
    }
    parent.append(text.slice(last));
  }

  // @Name for a member the server found in the message becomes a link to their profile.
  function addText(parent, text, mentions) {
    if (!mentions || !mentions.length) { addEmoticons(parent, text); return; }
    const byName = new Map(mentions.map((m) => [m.name.toLowerCase(), m.url]));
    const names = mentions.map((m) => m.name).sort((a, b) => b.length - a.length).map(escapeRe);
    const mentionRe = new RegExp(`(^|[\\s(\\[])@(${names.join("|")})(?![\\p{L}\\p{N}])`, "giu");
    let last = 0;
    for (const match of text.matchAll(mentionRe)) {
      const at = match.index + match[1].length;
      addEmoticons(parent, text.slice(last, at));
      const link = document.createElement("a");
      link.className = "mention";
      link.href = byName.get(match[2].toLowerCase());
      link.textContent = "@" + match[2];
      parent.append(link);
      last = at + 1 + match[2].length;
    }
    addEmoticons(parent, text.slice(last));
  }

  function youtubePlayer(id, rest) {
    const start = parseInt((/[?&](?:t|start)=(\d+)/.exec(rest) || [])[1], 10) || 0;
    const box = document.createElement("div");
    box.className = "yt-lite";
    box.dataset.yt = id;
    box.dataset.start = start;
    const link = document.createElement("a");
    link.href = `https://www.youtube.com/watch?v=${id}${start ? `&t=${start}s` : ""}`;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.setAttribute("aria-label", "Play video");
    const thumb = document.createElement("img");
    thumb.src = `https://i.ytimg.com/vi/${id}/hqdefault.jpg`;
    thumb.alt = "";
    thumb.loading = "lazy";
    const play = document.createElement("span");
    play.className = "yt-play";
    link.append(thumb, play);
    box.append(link);
    return box;
  }

  // Message text with links, emoticons and YouTube players. Built from DOM
  // nodes, never innerHTML, so nobody can inject markup into the chat.
  function addContent(parent, text, mentions) {
    let last = 0;
    const players = [];
    for (const match of text.matchAll(urlRe)) {
      addText(parent, text.slice(last, match.index), mentions);
      const url = match[0];
      const link = document.createElement("a");
      link.href = url;
      link.textContent = url;
      link.target = "_blank";
      link.rel = "noopener noreferrer nofollow";
      parent.append(link);
      const video = youtubeRe.exec(url);
      if (video) players.push(youtubePlayer(video[1], video[2]));
      last = match.index + url.length;
    }
    addText(parent, text.slice(last), mentions);
    parent.append(...players);
  }

  function render(message) {
    const item = document.createElement("li");
    item.dataset.id = message.id;
    const time = new Date(message.created_at);
    const avatar = document.createElement("img");
    avatar.className = "avatar small";
    avatar.alt = "";
    avatar.src = message.avatar || box.dataset.avatarPlaceholder;
    avatar.onerror = () => { avatar.onerror = null; avatar.src = box.dataset.avatarPlaceholder; };
    // The avatar opens the member's profile.
    let face = avatar;
    if (message.profile) {
      face = document.createElement("a");
      face.className = "chat-avatar";
      face.href = message.profile;
      face.title = message.username;
      face.append(avatar);
    }
    const bubble = document.createElement("div");
    bubble.className = "chat-bubble";
    const name = document.createElement("strong");
    name.className = "chat-name";
    name.textContent = message.username;
    bubble.append(name, ": ");
    addContent(bubble, message.content, message.mentions);
    const stamp = document.createElement("span");
    stamp.className = "chat-time";
    stamp.textContent = time.toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
    item.append(face, bubble, stamp);
    if (canModerate) {
      const del = document.createElement("button");
      del.className = "link chat-delete";
      del.textContent = "Delete";
      del.addEventListener("click", () => socket.send(JSON.stringify({ action: "delete", id: message.id })));
      item.append(del);
    }
    // Members can report someone else's line to the moderators (report.js opens the form).
    if (!canModerate && box.dataset.reportUrl && message.username !== box.dataset.me) {
      const report = document.createElement("a");
      report.className = "link chat-report";
      report.href = box.dataset.reportUrl.replace(/\/0\/$/, `/${message.id}/`);
      report.dataset.report = "";
      report.textContent = "Report";
      report.title = "Report this message to the moderators";
      item.append(report);
    }
    if (message.user_id && ignored.has(message.user_id)) foldAway(item, message.username);
    // Newest at the top, under the message box, as on the old forum.
    log.prepend(item);
    while (log.children.length > 100) log.lastElementChild.remove();
    log.scrollTop = 0;
  }

  // A line from an ignored member: only "Message from X (ignored). Show anyway".
  function foldAway(item, username) {
    const parts = [...item.children];
    parts.forEach((el) => { el.hidden = true; });
    item.classList.add("chat-ignored");
    const stub = document.createElement("span");
    stub.className = "chat-ignored-stub muted";
    const name = document.createElement("strong");
    name.textContent = username;
    const show = document.createElement("button");
    show.type = "button";
    show.className = "link";
    show.textContent = "Show anyway";
    show.addEventListener("click", () => {
      parts.forEach((el) => { el.hidden = false; });
      item.classList.remove("chat-ignored");
      stub.remove();
    });
    stub.append("Message from ", name, " (ignored). ", show);
    item.prepend(stub);
  }

  function connect() {
    const scheme = location.protocol === "https:" ? "wss" : "ws";
    socket = new WebSocket(`${scheme}://${location.host}${box.dataset.wsPath}`);
    socket.onopen = () => { retryDelay = 1000; };
    socket.onmessage = (event) => {
      const data = JSON.parse(event.data);
      if (data.type === "history") {
        canModerate = !!data.can_moderate;
        log.replaceChildren();
        data.messages.forEach(render);
      } else if (data.type === "message") render(data.message);
      else if (data.type === "deleted") log.querySelector(`li[data-id="${data.id}"]`)?.remove();
    };
    socket.onclose = () => {
      setTimeout(connect, retryDelay);
      retryDelay = Math.min(retryDelay * 2, 30000);
    };
  }

  const picker = box.querySelector(".chat-smileys");
  const toggle = box.querySelector(".chat-smiley-toggle");
  if (form && picker && toggle) {
    const input = form.elements.content;
    emoticons.filter((e) => e.picker).forEach((emoticon) => {
      const button = document.createElement("button");
      button.type = "button";
      button.title = emoticon.code;
      button.append(emoticonImage(emoticon));
      button.addEventListener("click", () => {
        const at = input.selectionStart ?? input.value.length;
        const end = input.selectionEnd ?? at;
        const before = input.value.slice(0, at);
        const insert = (before && !before.endsWith(" ") ? " " : "") + emoticon.code + " ";
        input.value = before + insert + input.value.slice(end);
        input.focus();
        input.setSelectionRange(at + insert.length, at + insert.length);
      });
      picker.append(button);
    });
    // The smiley button shows and hides the emoticon panel. The choice is kept
    // in a cookie so the page renders the panel the same way on the next visit.
    toggle.addEventListener("click", () => {
      picker.hidden = !picker.hidden;
      toggle.setAttribute("aria-expanded", String(!picker.hidden));
      document.cookie = `chat_smileys=${picker.hidden ? "closed" : "open"}; path=/; max-age=31536000; SameSite=Lax`;
    });
  }

  if (form) {
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      const input = form.elements.content;
      const content = input.value.trim();
      if (!content || !socket || socket.readyState !== WebSocket.OPEN) return;
      socket.send(JSON.stringify({ content }));
      input.value = "";
    });
  }

  connect();
})();
