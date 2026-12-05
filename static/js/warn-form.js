// Warning form: picking a ready-made reason fills in its points and penalties.
(function () {
  "use strict";
  const form = document.getElementById("warn-form");
  const data = document.getElementById("warn-reasons");
  if (!form || !data) return;
  const reasons = JSON.parse(data.textContent);
  const field = (name) => form.elements.namedItem(name);
  field("reason").addEventListener("change", function () {
    const r = reasons[this.value];
    if (!r) return;
    field("reason_text").value = r.name;
    field("points").value = r.points;
    field("expire_days").value = r.expire === null ? "" : r.expire;
    const suspend = field("suspend");
    const match = Array.from(suspend.options).find((o) => o.value === String(r.suspend));
    suspend.value = match ? match.value : "0";
    field("suspend_days").value = !match && r.suspend ? r.suspend : "";
    field("moderate_days").value = r.moderate || 0;
    if (r.note && !field("note_member").value.trim()) field("note_member").value = r.note;
  });
})();
