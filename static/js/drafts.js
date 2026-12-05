// Draft autosave for posts, replies and private messages.
//
// A form with data-draft="<member id>" keeps what is typed in its editor (and
// its title or To box) in this browser's local storage, a moment after each
// change. Coming back to the page brings the draft back, with a button to
// throw it away. Drafts are kept for DRAFT_DAYS and never leave the browser.
//
// Sending the form marks the draft as sent rather than deleting it, so a post
// the server turns back (the form shown again with its error, which the page
// marks with data-draft-bound) still has its draft. Otherwise the next time
// the form is shown, or after SENT_KEEP_MS, the sent draft is deleted.
//
// This script is on every page. Drafts belong to the member signed in
// (data-member); another member's drafts, or any draft once nobody is signed
// in, are deleted, for shared computers.
(function () {
  "use strict";
  var PREFIX = "djangora-draft:";
  var DRAFT_DAYS = 30;
  var SAVE_AFTER_MS = 800;
  var SENT_KEEP_MS = 5 * 60000;
  var script = document.currentScript;
  var member = script ? script.getAttribute("data-member") || "" : null;

  function storage() {
    try {
      var s = window.localStorage;
      s.setItem(PREFIX + "test", "1");
      s.removeItem(PREFIX + "test");
      return s;
    } catch (e) {
      return null; // private browsing or storage turned off
    }
  }
  var store = storage();

  function keys(prefix) {
    var found = [];
    if (!store) return found;
    for (var i = 0; i < store.length; i++) {
      var key = store.key(i);
      if (key && key.indexOf(prefix) === 0) found.push(key);
    }
    return found;
  }

  function read(key) {
    try {
      var draft = JSON.parse(store.getItem(key) || "null");
      return draft && typeof draft === "object" ? draft : null;
    } catch (e) {
      return null;
    }
  }

  // Old drafts, sent ones and other members' are thrown away.
  function sweep() {
    var now = Date.now();
    var oldest = now - DRAFT_DAYS * 86400000;
    var mine = member ? PREFIX + member + ":" : null;
    keys(PREFIX).forEach(function (key) {
      var draft = read(key);
      if (!draft || !(draft.saved > oldest) || (draft.sent && draft.sent < now - SENT_KEEP_MS) ||
          (member !== null && (!mine || key.indexOf(mine) !== 0))) {
        store.removeItem(key);
      }
    });
  }

  function clearMember(memberId) {
    keys(PREFIX + memberId + ":").forEach(function (key) { store.removeItem(key); });
  }

  function timeLabel(stamp) {
    var when = new Date(stamp);
    var sameDay = when.toDateString() === new Date().toDateString();
    return sameDay
      ? when.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })
      : when.toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
  }

  // The title, To and other one-line boxes saved with the editor (not polls).
  function fieldsOf(form) {
    return Array.prototype.filter.call(form.querySelectorAll("input[type=text][name], input:not([type])[name]"),
      function (input) { return input.name.indexOf("poll") !== 0; });
  }

  function isEmpty(quill) {
    return !quill.getText().trim() && !quill.root.querySelector("img, blockquote");
  }

  function attach(textarea, quill) {
    var form = textarea.form;
    if (!store || !form || !form.dataset.draft) return;
    var path = new URL(form.action || location.href, location.href).pathname;
    var key = PREFIX + form.dataset.draft + ":" + path + ":" + (textarea.name || "content");
    var fields = fieldsOf(form);
    var original = {
      html: isEmpty(quill) ? "" : quill.root.innerHTML,
      fields: fields.map(function (input) { return input.value; }),
    };
    var timer = null;
    var restoring = false;

    var status = document.createElement("p");
    status.className = "draft-status muted";
    status.setAttribute("aria-live", "polite");
    var submit = form.querySelector("button[type=submit], button:not([type])");
    if (submit && submit.parentNode === form) form.insertBefore(status, submit);
    else form.appendChild(status);

    function show(text, withDiscard) {
      status.textContent = text;
      if (withDiscard) {
        var discard = document.createElement("button");
        discard.type = "button";
        discard.className = "link";
        discard.textContent = "Discard draft";
        discard.addEventListener("click", function () {
          store.removeItem(key);
          restoring = true;
          if (original.html) quill.clipboard.dangerouslyPasteHTML(window.DjangoraQuoteHTML(original.html));
          else quill.setText("");
          fields.forEach(function (input, i) { input.value = original.fields[i]; });
          restoring = false;
          show("Draft discarded.");
        });
        status.append(" ", discard);
      }
    }

    function current() {
      return {
        html: isEmpty(quill) ? "" : quill.root.innerHTML,
        fields: fields.map(function (input) { return input.value; }),
      };
    }

    function unchanged(state) {
      return state.html === original.html && state.fields.every(function (v, i) { return v === original.fields[i]; });
    }

    function save() {
      timer = null;
      var state = current();
      if (unchanged(state)) {
        store.removeItem(key);
        status.textContent = "";
        return;
      }
      state.saved = Date.now();
      try {
        store.setItem(key, JSON.stringify(state));
        show("Draft saved " + timeLabel(state.saved) + ".", true);
      } catch (e) {
        status.textContent = ""; // storage full: carry on without a draft
      }
    }

    function changed() {
      if (restoring) return;
      if (timer) clearTimeout(timer);
      timer = setTimeout(save, SAVE_AFTER_MS);
    }

    // Bring back a draft left on this page earlier.
    var draft = read(key);
    if (draft && draft.sent) {
      if ("draftBound" in form.dataset) {
        // Turned back by the server and shown again: keep the draft.
        delete draft.sent;
        store.setItem(key, JSON.stringify(draft));
        show("Draft kept.", true);
      } else {
        store.removeItem(key); // what was sent went through
      }
      draft = null;
    }
    if (draft && !unchanged({ html: draft.html || "", fields: fields.map(function (_, i) {
      return (draft.fields || [])[i] !== undefined ? draft.fields[i] : original.fields[i];
    }) })) {
      restoring = true;
      if (draft.html) quill.clipboard.dangerouslyPasteHTML(window.DjangoraQuoteHTML(draft.html));
      else quill.setText("");
      fields.forEach(function (input, i) {
        if (draft.fields && typeof draft.fields[i] === "string") input.value = draft.fields[i];
      });
      restoring = false;
      show("Restored your unsent draft from " + timeLabel(draft.saved) + ".", true);
    }

    quill.on("text-change", changed);
    fields.forEach(function (input) { input.addEventListener("input", changed); });
    // Sent: marked, and deleted once the post has gone through (see the top).
    // An upload still on its way stops the submit before this runs.
    form.addEventListener("submit", function (event) {
      if (event.defaultPrevented) return;
      if (timer) clearTimeout(timer);
      var state = current();
      if (unchanged(state)) {
        store.removeItem(key);
        return;
      }
      state.saved = Date.now();
      state.sent = state.saved;
      try { store.setItem(key, JSON.stringify(state)); } catch (e) { store.removeItem(key); }
    });
  }

  if (store) {
    sweep();
    // Signing out clears this member's drafts, for shared computers.
    document.addEventListener("submit", function (event) {
      var memberId = event.target.dataset && event.target.dataset.clearDrafts;
      if (memberId) clearMember(memberId);
    });
  }

  window.DjangoraDrafts = { attach: attach };
})();
