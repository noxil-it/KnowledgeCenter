// Farbmodus vor dem ersten Zeichnen setzen: gespeicherte Wahl, sonst Einstellung des Systems.
(function () {
  var KEY = "nkc-theme";
  function systemTheme() {
    return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  }
  function stored() {
    try {
      return localStorage.getItem(KEY);
    } catch (e) {
      return null;
    }
  }
  function apply(theme) {
    document.documentElement.dataset.theme = theme;
  }
  apply(stored() || systemTheme());

  // Folgt dem System, solange der Benutzer nichts gewählt hat
  window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", function () {
    if (!stored()) apply(systemTheme());
  });

  window.nkcTheme = {
    current: function () {
      return document.documentElement.dataset.theme;
    },
    toggle: function () {
      var next = this.current() === "dark" ? "light" : "dark";
      apply(next);
      try {
        localStorage.setItem(KEY, next);
      } catch (e) {
        /* privater Modus: Wahl gilt nur für diese Seite */
      }
      return next;
    },
  };
})();
