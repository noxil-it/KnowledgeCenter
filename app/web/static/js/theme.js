// Farbmodus: System (Vorgabe), Hell oder Dunkel. Das kleine Skript im <head> (base.html) setzt ihn vor dem ersten
// Zeichnen. Hier: dem System folgen, solange „System“ gewählt ist, und eine neue Wahl speichern, im Browser für
// den schnellen Start und, wenn jemand angemeldet ist, im Benutzerprofil, damit sie auf jedem Gerät gilt.
(function () {
  var KEY = "kc-theme";
  var root = document.documentElement;
  // Laden einer Seite (C-241): Beim Wechsel auf eine andere Seite kommt der Inhalt einmal Block für Block herein
  // (html[data-enter] in input.css). Nicht beim Neuladen, bei „Zurück“ und wenn die Seite dieselbe bleibt
  // (Speichern, Suchen, Blättern): Dort stünde die Bewegung nur im Weg. Nach einer Sekunde ist das Merkmal wieder
  // weg, damit nichts noch einmal hereinkommt, das später aufklappt.
  try {
    var entry = performance.getEntriesByType("navigation")[0];
    var from = document.referrer ? new URL(document.referrer).pathname : "";
    if ((!entry || entry.type === "navigate") && from !== location.pathname) {
      root.dataset.enter = "1";
      document.addEventListener("DOMContentLoaded", function () {
        setTimeout(function () {
          delete root.dataset.enter;
        }, 1000);
      });
    }
  } catch (e) {
    /* ohne diese Angaben steht die Seite sofort da */
  }
  var system = window.matchMedia("(prefers-color-scheme: dark)");
  function apply(pref) {
    root.dataset.themePref = pref;
    root.dataset.theme = pref === "system" ? (system.matches ? "dark" : "light") : pref;
  }
  // wechselt das System, während die Seite offen ist, wechselt sie mit
  system.addEventListener("change", function () {
    if (root.dataset.themePref === "system") apply("system");
  });

  window.nkcTheme = {
    pref: function () {
      return root.dataset.themePref || "system";
    },
    set: function (pref) {
      if (["system", "light", "dark"].indexOf(pref) < 0) return;
      apply(pref);
      try {
        localStorage.setItem(KEY, pref);
      } catch (e) {
        /* privater Modus: Wahl gilt nur für diese Seite */
      }
      var token = (document.querySelector('meta[name="csrf-token"]') || {}).content;
      if (!token) return; // nicht angemeldet
      fetch("/konto/farbmodus", {
        method: "POST",
        headers: { "X-CSRF-Token": token, "Content-Type": "application/x-www-form-urlencoded" },
        body: "theme=" + pref,
      }).catch(function () {
        /* ohne Verbindung bleibt die Wahl im Browser */
      });
    },
  };
})();
