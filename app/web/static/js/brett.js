// Schwarzes Brett (C-235): spielt die Seiten des Bretts ab – im Reiter, auf der Startseite und auf der Anzeige ohne
// Anmeldung. Eigenes Skript ohne Alpine: Die Anzeige lädt nur das hier.
//
// <div class="brett" data-brett data-src="…/daten" data-leer="Text ohne Seiten"></div>
// Die Antwort von data-src: { version, build, slides: [{ id, seconds, windows: [{ x, y, w, h, kind, … }] }] }.
// Schaltflächen daneben (im selben Elternelement): data-brett-zurueck, data-brett-weiter, data-brett-pause,
// data-brett-vollbild; data-brett-stand bekommt „2 / 5“.
(function () {
  "use strict";
  const POLL_MS = 30000;
  const FADE_MS = 400;
  const calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  function element(tag, className) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    return node;
  }

  // Schrift eines Textfensters so groß wie möglich, ohne dass Text abgeschnitten wird
  function fitText(box) {
    const side = Math.min(box.clientWidth, box.clientHeight);
    if (!side) return;
    let size = Math.max(14, side * 0.11);
    const lowest = Math.max(10, side * 0.025);
    box.style.overflowWrap = "";
    box.style.fontSize = size + "px";
    const over = () => box.scrollHeight > box.clientHeight + 1 || box.scrollWidth > box.clientWidth + 1;
    while (size > lowest && over()) {
      size *= 0.92;
      box.style.fontSize = size + "px";
    }
    if (over()) box.style.overflowWrap = "anywhere"; // ein Wort, das auch klein nicht passt, bricht um
  }

  function start(root) {
    const source = root.dataset.src;
    const bar = root.parentElement;
    const find = (name) => (bar ? bar.querySelector("[data-brett-" + name + "]") : null);
    const stage = element("div", "brett-stage");
    root.appendChild(stage);
    let list = null; // was gerade läuft
    let waiting = null; // neuer Stand, gilt ab dem nächsten Wechsel
    let build = null;
    let index = -1;
    let current = null; // { node, stop() }
    let timer = null;
    let paused = false;

    function status() {
      const mark = find("stand");
      if (mark) mark.textContent = list && list.slides.length ? index + 1 + " / " + list.slides.length : "";
      for (const name of ["zurueck", "weiter", "pause"]) {
        const button = find(name);
        if (button) button.disabled = !list || list.slides.length < (name === "pause" ? 1 : 2);
      }
    }

    function fileWindow(box, win, stops) {
      const layers = [element("img", "brett-page"), element("img", "brett-page")];
      for (const layer of layers) {
        layer.alt = "";
        layer.decoding = "async";
        box.appendChild(layer);
      }
      let page = 0;
      let top = 0;
      const put = (number) => {
        const next = layers[1 - top];
        next.onload = () => {
          // die neue Seite blendet über der alten ein; erst danach geht die alte: kein Abdunkeln dazwischen
          const old = layers[top];
          next.style.zIndex = "2";
          old.style.zIndex = "1";
          next.classList.add("brett-page-on");
          setTimeout(() => old.classList.remove("brett-page-on"), calm ? 0 : FADE_MS);
          top = 1 - top;
        };
        next.src = win.pages[number];
        if (win.pages.length > 1) new Image().src = win.pages[(number + 1) % win.pages.length]; // die nächste schon holen
      };
      put(0);
      if (win.pages.length > 1) {
        const turn = setInterval(() => {
          if (paused) return;
          page = (page + 1) % win.pages.length;
          put(page);
        }, Math.max(1, win.seconds) * 1000);
        stops.push(() => clearInterval(turn));
      }
    }

    function build_slide(slide) {
      const node = element("div", "brett-slide");
      const stops = [];
      const texts = [];
      for (const win of slide.windows) {
        const box = element("div", "brett-window brett-" + win.kind);
        box.style.left = win.x + "%";
        box.style.top = win.y + "%";
        box.style.width = win.w + "%";
        box.style.height = win.h + "%";
        if (win.kind === "datei") {
          fileWindow(box, win, stops);
        } else if (win.kind === "web") {
          const frame = element("iframe", "brett-frame");
          frame.setAttribute("sandbox", "allow-scripts allow-same-origin allow-forms");
          frame.setAttribute("referrerpolicy", "no-referrer");
          frame.setAttribute("loading", "eager");
          frame.title = "";
          frame.src = win.url;
          box.appendChild(frame);
        } else if (win.kind === "text") {
          const text = element("div", "brett-note");
          if (win.title) {
            const heading = element("h2");
            heading.textContent = win.title;
            text.appendChild(heading);
          }
          if (win.body) {
            const body = element("p");
            body.textContent = win.body;
            text.appendChild(body);
          }
          box.appendChild(text);
          texts.push(text);
        }
        node.appendChild(box);
      }
      return {
        node,
        fit: () => texts.forEach(fitText),
        reload: () => node.querySelectorAll("iframe").forEach((frame) => (frame.src = frame.src)),
        stop: () => stops.forEach((stop) => stop()),
      };
    }

    function empty() {
      stage.textContent = "";
      const note = element("p", "brett-leer");
      note.textContent = root.dataset.leer || "";
      stage.appendChild(note);
      current = null;
      index = -1;
      status();
    }

    function show(number) {
      clearTimeout(timer);
      if (waiting) {
        list = waiting;
        waiting = null;
        number = Math.min(Math.max(number, 0), Math.max(0, list.slides.length - 1));
      }
      if (!list || !list.slides.length) {
        empty();
        return;
      }
      const same = current && list.slides.length === 1 && current.id === list.slides[0].id && current.version === list.version;
      index = ((number % list.slides.length) + list.slides.length) % list.slides.length;
      const slide = list.slides[index];
      if (same) {
        current.reload(); // eine einzige Seite bleibt stehen; Webseiten darin laden frisch
      } else {
        const old = current;
        const next = build_slide(slide);
        next.id = slide.id;
        next.version = list.version;
        if (!old) stage.textContent = "";
        stage.appendChild(next.node);
        next.fit();
        requestAnimationFrame(() => next.node.classList.add("brett-slide-on"));
        if (old) {
          // die neue Seite liegt deckend über der alten und blendet ein; danach wird die alte entfernt
          old.stop();
          setTimeout(() => old.node.remove(), calm ? 0 : FADE_MS + 50);
        }
        current = next;
      }
      status();
      if (!paused) timer = setTimeout(() => show(index + 1), Math.max(1, slide.seconds) * 1000);
    }

    async function load() {
      try {
        const response = await fetch(source, { credentials: "same-origin", cache: "no-store", headers: { Accept: "application/json" } });
        if (!response.ok || !(response.headers.get("content-type") || "").includes("json")) return;
        const data = await response.json();
        if (build && data.build && data.build !== build && !document.fullscreenElement) {
          location.reload(); // die Anwendung wurde aktualisiert: Skript und Stile neu holen
          return;
        }
        build = build || data.build;
        if (list && data.version === list.version) return;
        if (waiting && data.version === waiting.version) return;
        waiting = data;
        if (!list || !list.slides.length) show(0); // nichts läuft: gleich zeigen, sonst mit dem nächsten Wechsel
      } catch (error) {
        // Netz weg: Es läuft weiter, was geladen ist
      }
    }

    const wire = (name, action) => {
      const button = find(name);
      if (button) button.addEventListener("click", action);
    };
    wire("zurueck", () => show(index - 1));
    wire("weiter", () => show(index + 1));
    wire("pause", (event) => {
      paused = !paused;
      event.currentTarget.setAttribute("aria-pressed", String(paused));
      root.classList.toggle("brett-paused", paused);
      clearTimeout(timer);
      if (!paused && list && list.slides.length) timer = setTimeout(() => show(index + 1), list.slides[index].seconds * 1000);
    });
    wire("vollbild", () => {
      if (document.fullscreenElement) document.exitFullscreen();
      else if (root.requestFullscreen) root.requestFullscreen();
    });
    window.addEventListener("resize", () => current && current.fit());
    document.addEventListener("fullscreenchange", () => current && current.fit());

    if (root.hasAttribute("data-brett-wach") && "wakeLock" in navigator) {
      // Anzeige: Der Bildschirm soll nicht von selbst dunkel werden
      const awake = () => navigator.wakeLock.request("screen").catch(() => {});
      awake();
      document.addEventListener("visibilitychange", () => document.visibilityState === "visible" && awake());
    }

    load();
    setInterval(load, POLL_MS);
  }

  const begin = () => document.querySelectorAll("[data-brett]").forEach(start);
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", begin);
  else begin();
})();
