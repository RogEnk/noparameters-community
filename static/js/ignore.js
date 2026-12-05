// Posts and messages from ignored members are folded away behind a
// "Show anyway" button. A link straight to one of them shows it.
(function () {
  "use strict";

  function show(id) {
    var target = document.getElementById(id);
    if (!target || !target.hasAttribute("data-ignored")) return false;
    target.hidden = false;
    var stub = document.querySelector('[data-ignored-stub="' + id + '"]');
    if (stub) stub.remove();
    return true;
  }

  document.addEventListener("click", function (event) {
    var button = event.target.closest("[data-show-ignored]");
    if (button) show(button.getAttribute("data-show-ignored"));
  });

  function fromHash() {
    var id = decodeURIComponent(location.hash.slice(1));
    if (id && show(id)) document.getElementById(id).scrollIntoView();
  }
  window.addEventListener("hashchange", fromHash);
  fromHash();
})();
