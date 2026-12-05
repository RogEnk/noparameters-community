// Rich text editor for every textarea.rich-text on the page. The HTML it
// produces is sanitised on the server before it is stored.

// A quote of another post, stored the way IPB 4 stored them (see
// apps/forums/quotes.py). In the editor it is one block: it can be moved past
// or deleted, but not edited (quote just the text you need by selecting it
// before pressing Quote).
(() => {
  if (!window.Quill) return;
  const BlockEmbed = Quill.import("blots/block/embed");
  const ATTRS = ["username", "timestamp", "userid", "contentcommentid", "contentapp"];

  // HTML into an inert document, without anything that could run.
  function safeFragment(html) {
    const doc = document.implementation.createHTMLDocument("");
    doc.body.innerHTML = html || "";
    doc.body.querySelectorAll("script, style, iframe, object, embed, form, input, button").forEach((el) => el.remove());
    doc.body.querySelectorAll("*").forEach((el) => {
      [...el.attributes].forEach((attr) => {
        const name = attr.name.toLowerCase();
        if (name.startsWith("on") || ((name === "href" || name === "src") && /^\s*javascript:/i.test(attr.value))) {
          el.removeAttribute(attr.name);
        }
      });
    });
    const fragment = document.createDocumentFragment();
    [...doc.body.childNodes].forEach((node) => fragment.appendChild(document.adoptNode(node)));
    return fragment;
  }

  class QuoteBlot extends BlockEmbed {
    static create(value) {
      const node = super.create();
      node.setAttribute("data-ipsquote", "");
      ATTRS.forEach((name) => {
        if (value[name] !== undefined && value[name] !== "") node.setAttribute(`data-ipsquote-${name}`, value[name]);
      });
      node.setAttribute("contenteditable", "false");
      const citation = document.createElement("div");
      citation.className = "ipsQuote_citation";
      citation.textContent = `${value.username || "Someone"} said:`;
      const contents = document.createElement("div");
      contents.className = "ipsQuote_contents";
      contents.appendChild(safeFragment(value.html));
      node.append(citation, contents);
      return node;
    }

    static value(node) {
      const value = {};
      ATTRS.forEach((name) => {
        const v = node.getAttribute(`data-ipsquote-${name}`);
        if (v !== null) value[name] = v;
      });
      const contents = node.querySelector(":scope > .ipsQuote_contents");
      if (contents) {
        value.html = contents.innerHTML.trim();
      } else {
        const copy = node.cloneNode(true);
        copy.querySelectorAll(":scope > .ipsQuote_citation").forEach((el) => el.remove());
        value.html = copy.innerHTML.trim();
      }
      return value;
    }
  }
  QuoteBlot.blotName = "ipsquote";
  QuoteBlot.tagName = "BLOCKQUOTE";
  QuoteBlot.className = "ipsQuote";
  Quill.register(QuoteBlot);

  // Older imported quotes have the data but not the class.
  window.DjangoraQuoteHTML = (html) => {
    if (!/data-ipsquote/i.test(html || "")) return html;
    const doc = document.implementation.createHTMLDocument("");
    doc.body.innerHTML = html;
    doc.body.querySelectorAll("blockquote[data-ipsquote], blockquote[data-ipsquote-username]").forEach((el) => {
      el.classList.add("ipsQuote");
    });
    return doc.body.innerHTML;
  };
})();

//
// When the textarea has data-upload-url (the member may attach files in this
// forum), pictures and files can be dropped or pasted into the editor, or
// picked with the picture and paperclip buttons. Each one is uploaded straight
// away; pictures go in as pictures and other files as a download link.
(function () {
  const Uploader = Quill.import("modules/uploader");

  // Quill's own uploader only takes PNG and JPEG and puts them in the post as
  // data, which the server strips. This one sends any file to the forum.
  class ForumUploader extends Uploader {
    upload(range, files) {
      const editor = this.quill.forumUploads;
      if (editor) editor.send(range, Array.from(files));
    }
  }
  Quill.register("modules/uploader", ForumUploader, true);

  const PAPERCLIP =
    '<svg viewBox="0 0 18 18" aria-hidden="true"><path class="ql-stroke" fill="none" ' +
    'd="M12.5 7.5l-5 5a2 2 0 0 1-2.8-2.8l5.6-5.6a3.2 3.2 0 0 1 4.5 4.5l-5.8 5.8a4.4 4.4 0 0 1-6.2-6.2L8 3"/></svg>';

  function sizeLabel(bytes) {
    if (bytes >= 1024 * 1024) return (bytes / (1024 * 1024)).toFixed(1).replace(/\.0$/, "") + " MB";
    if (bytes >= 1024) return Math.round(bytes / 1024) + " KB";
    return bytes + " bytes";
  }

  function extensionOf(name) {
    const dot = name.lastIndexOf(".");
    return dot > 0 ? name.slice(dot + 1).toLowerCase() : "";
  }

  class Uploads {
    constructor(quill, textarea) {
      this.quill = quill;
      this.url = textarea.dataset.uploadUrl;
      this.maxBytes = parseInt(textarea.dataset.uploadMax, 10) || 0;
      this.types = (textarea.dataset.uploadTypes || "").split(/\s+/).filter(Boolean);
      const token = textarea.form.querySelector("[name=csrfmiddlewaretoken]");
      this.csrf = token ? token.value : "";
      this.pending = 0;
      this.status = document.createElement("p");
      this.status.className = "upload-status muted";
      this.status.setAttribute("aria-live", "polite");
      const imageTypes = this.types.filter((t) => ["jpg", "jpeg", "png", "gif", "webp"].includes(t));
      this.hint = "Drag pictures or files here, paste them, or use the paperclip button." +
        (this.maxBytes ? ` Up to ${sizeLabel(this.maxBytes)} each.` : "");
      this.status.textContent = this.hint;
      quill.container.after(this.status);
      this.imageAccept = imageTypes.map((t) => "." + t).join(",");
      this.fileAccept = this.types.map((t) => "." + t).join(",");
      quill.container.addEventListener("dragover", () => quill.container.classList.add("drop-target"));
      ["dragleave", "drop"].forEach((name) =>
        quill.container.addEventListener(name, () => quill.container.classList.remove("drop-target")));
      // Don't post while an upload is still on its way.
      textarea.form.addEventListener("submit", (event) => {
        if (this.pending) {
          event.preventDefault();
          event.stopImmediatePropagation();
          this.show("Please wait for the upload to finish, then post.", true);
        }
      }, true);
    }

    show(text, isError) {
      this.status.textContent = text;
      this.status.classList.toggle("error", Boolean(isError));
    }

    pick(accept) {
      const input = document.createElement("input");
      input.type = "file";
      input.multiple = true;
      if (accept) input.accept = accept;
      input.addEventListener("change", () => {
        this.send(this.quill.getSelection(true), Array.from(input.files));
      });
      input.click();
    }

    check(file) {
      const ext = extensionOf(file.name || "");
      if (!this.types.includes(ext)) {
        return `${file.name}: files of that type can't be attached. Allowed: ${this.types.join(", ")}.`;
      }
      if (this.maxBytes && file.size > this.maxBytes) {
        return `${file.name} is too big. The largest allowed is ${sizeLabel(this.maxBytes)}.`;
      }
      return "";
    }

    send(range, files) {
      let index = range ? range.index : this.quill.getLength();
      const errors = [];
      const jobs = [];
      files.forEach((file) => {
        // Pasted screenshots have no name.
        if (!file.name || file.name === "image.png") {
          const ext = (file.type.split("/")[1] || "png").replace("jpeg", "jpg");
          file = new File([file], `pasted-${Date.now()}.${ext}`, { type: file.type });
        }
        const problem = this.check(file);
        if (problem) errors.push(problem);
        else jobs.push(file);
      });
      if (errors.length) this.show(errors.join(" "), true);
      if (!jobs.length) return;
      this.pending += jobs.length;
      if (!errors.length) this.show(`Uploading ${jobs.length === 1 ? jobs[0].name : jobs.length + " files"}…`);
      // Upload one after another so the files land in the order they were dropped.
      jobs.reduce((previous, file) => previous.then(() => this.uploadOne(file).then((data) => {
        index = this.insert(index, data);
      }).catch((error) => {
        errors.push(error.message);
      }).finally(() => {
        this.pending -= 1;
      })), Promise.resolve()).then(() => {
        if (errors.length) this.show(errors.join(" "), true);
        else this.show(this.hint);
      });
    }

    uploadOne(file) {
      const body = new FormData();
      body.append("file", file);
      return fetch(this.url, {
        method: "POST",
        body,
        credentials: "same-origin",
        headers: { "X-CSRFToken": this.csrf, "X-Requested-With": "fetch" },
      }).then((response) => response.json().catch(() => ({})).then((data) => {
        if (!response.ok || !data.url) {
          const fallback = response.status === 413 ? "is bigger than the server allows" : "couldn't be uploaded";
          throw new Error(data.error ? `${file.name}: ${data.error}` : `${file.name} ${fallback}.`);
        }
        return data;
      }), () => {
        throw new Error(`${file.name} couldn't be uploaded. Check your connection and try again.`);
      });
    }

    insert(index, data) {
      const quill = this.quill;
      if (data.is_image) {
        quill.insertEmbed(index, "image", data.url, "user");
        index += 1;
      } else {
        // Download links start on a line of their own.
        if (index > 0 && quill.getText(index - 1, 1) !== "\n") {
          quill.insertText(index, "\n", "user");
          index += 1;
        }
        const label = `${data.name} (${data.size_label || sizeLabel(data.size)})`;
        quill.insertText(index, label, { link: data.url }, "user");
        index += label.length;
        quill.insertText(index, " ", { link: false }, "user");
        index += 1;
      }
      quill.setSelection(index, 0, "user");
      return index;
    }
  }

  document.addEventListener("DOMContentLoaded", () => {
    document.querySelectorAll("textarea.rich-text").forEach((textarea) => {
      const holder = document.createElement("div");
      holder.className = "editor";
      textarea.after(holder);
      textarea.hidden = true;
      const canUpload = Boolean(textarea.dataset.uploadUrl);
      const quill = new Quill(holder, {
        theme: "snow",
        modules: {
          toolbar: {
            container: [
              [{ header: [2, 3, false] }],
              ["bold", "italic", "underline", "strike"],
              ["blockquote", "code-block", "link", "image"].concat(canUpload ? ["attach"] : []),
              [{ list: "ordered" }, { list: "bullet" }],
              ["clean"],
            ],
            handlers: {
              image() {
                if (quill.forumUploads) {
                  quill.forumUploads.pick(quill.forumUploads.imageAccept);
                  return;
                }
                // No uploads here: a picture from another site, by its address.
                const address = window.prompt("Address of the picture (https://…)");
                if (address && /^https?:\/\//i.test(address.trim())) {
                  const range = quill.getSelection(true);
                  quill.insertEmbed(range.index, "image", address.trim(), "user");
                }
              },
              attach() {
                if (quill.forumUploads) quill.forumUploads.pick(quill.forumUploads.fileAccept);
              },
            },
          },
        },
      });
      if (canUpload) {
        quill.forumUploads = new Uploads(quill, textarea);
        const attach = quill.getModule("toolbar").container.querySelector("button.ql-attach");
        if (attach) {
          attach.innerHTML = PAPERCLIP;
          attach.title = "Attach a file";
          attach.setAttribute("aria-label", "Attach a file");
        }
      }
      textarea.quill = quill;
      if (textarea.value) quill.clipboard.dangerouslyPasteHTML(window.DjangoraQuoteHTML(textarea.value));
      if (window.DjangoraMentions) window.DjangoraMentions.attachQuill(quill);
      if (window.DjangoraDrafts) window.DjangoraDrafts.attach(textarea, quill);
      textarea.form.addEventListener("submit", () => {
        const hasContent = quill.getText().trim() || quill.root.querySelector("img, blockquote");
        textarea.value = hasContent ? quill.root.innerHTML : "";
      });
    });
  });
})();
