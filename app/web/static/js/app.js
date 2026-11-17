// Verhalten der Oberfläche. Alpine wird danach geladen und findet die Komponenten über alpine:init.

/** Liest einen Ereignisstrom (SSE) aus fetch() und ruft onEvent(name, daten) je Ereignis auf. */
async function readEventStream(response, onEvent) {
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let end;
    while ((end = buffer.indexOf("\n\n")) >= 0) {
      const block = buffer.slice(0, end);
      buffer = buffer.slice(end + 2);
      let name = "message";
      let data = "";
      for (const line of block.split("\n")) {
        if (line.startsWith("event: ")) name = line.slice(7);
        else if (line.startsWith("data: ")) data += line.slice(6);
      }
      if (data) onEvent(name, JSON.parse(data));
    }
  }
}

/** Zerlegt den Antworttext in Textstücke, Quellenverweise [n] und fett gesetzte Stellen (**so**). */
function splitAnswer(text) {
  return text
    .split(/(\[\d{1,2}\]|\*\*[^*\n]+\*\*)/)
    .filter((part) => part !== "")
    .map((part) => {
      const cite = /^\[(\d{1,2})\]$/.exec(part);
      if (cite) return { cite: Number(cite[1]), bold: false, text: part };
      const bold = /^\*\*([^*\n]+)\*\*$/.exec(part);
      return bold ? { cite: null, bold: true, text: bold[1] } : { cite: null, bold: false, text: part };
    });
}

function csrfHeaders() {
  return {
    "Content-Type": "application/json",
    "X-CSRF-Token": document.querySelector('meta[name="csrf-token"]').content,
  };
}

// Seitenleiste: den gewählten Eintrag in den sichtbaren Teil holen (bei vielen Reitern rollt die Leiste)
document.addEventListener("DOMContentLoaded", () => {
  const current = document.querySelector('nav[aria-label="Hauptnavigation"] [aria-current="page"]');
  if (current) current.scrollIntoView({ block: "nearest" });
});

document.addEventListener("alpine:init", () => {
  // Verwaltung: Verbindung mit den eingegebenen Werten prüfen, ohne zu speichern
  Alpine.data("kcSettingsTest", (url) => ({
    busy: false,
    checks: [],
    async run(form) {
      this.busy = true;
      this.checks = [];
      try {
        const response = await fetch(url, {
          method: "POST",
          headers: { "X-CSRF-Token": document.querySelector('meta[name="csrf-token"]').content },
          body: new FormData(form),
        });
        const data = await response.json();
        this.checks = response.ok ? data.checks : [{ label: "Prüfung", ok: false, message: data.detail || "fehlgeschlagen" }];
      } catch (error) {
        this.checks = [{ label: "Prüfung", ok: false, message: "Keine Antwort von der Anwendung." }];
      } finally {
        this.busy = false;
      }
    },
  }));

  // Verwaltung: Einrichtung von Microsoft 365 verfolgen, solange der Gerätecode gilt
  Alpine.data("kcM365Setup", (url, flow) => ({
    flow,
    init() {
      if (this.active()) this.poll();
    },
    active() {
      return this.flow && (this.flow.state === "warten" || this.flow.state === "arbeitet");
    },
    async poll() {
      while (this.active()) {
        await new Promise((resolve) => setTimeout(resolve, 3000));
        try {
          const response = await fetch(url, { headers: { Accept: "application/json" } });
          if (response.ok) this.flow = await response.json();
        } catch (error) {
          // Netz kurz weg: beim nächsten Durchlauf wieder versuchen
        }
      }
      if (this.flow && this.flow.state === "fertig") window.location.reload();
    },
  }));

  // Text in die Zwischenablage, z. B. den Pfad einer Datei auf dem Dateiserver
  Alpine.data("kcCopy", () => ({
    done: false,
    async copy() {
      const value = this.$refs.value.textContent.trim();
      try {
        await navigator.clipboard.writeText(value);
      } catch (error) {
        // ohne HTTPS gibt es keine Zwischenablage: Text markieren, Strg+C bleibt
        const range = document.createRange();
        range.selectNodeContents(this.$refs.value);
        window.getSelection().removeAllRanges();
        window.getSelection().addRange(range);
        return;
      }
      this.done = true;
      setTimeout(() => (this.done = false), 2000);
    },
  }));

  // Telefonliste: Suche über die geladenen Zeilen, Details zum gewählten Eintrag
  Alpine.data("kcPhones", (selected, q) => ({
    sel: selected,
    q,
    byId: {},
    init() {
      for (const row of JSON.parse(document.getElementById("phone-data").textContent)) this.byId[row.id] = row;
    },
    get cur() {
      return this.byId[this.sel] || {};
    },
    get words() {
      return this.q
        .toLowerCase()
        .split(/\s+/)
        .map((word) => (/^[\d+()\/-]+$/.test(word) ? word.replace(/\D/g, "") : word))
        .filter(Boolean);
    },
    match(id) {
      const text = this.byId[id] ? this.byId[id].text : "";
      return this.words.every((word) => text.includes(word));
    },
    get none() {
      const rows = Object.values(this.byId);
      return rows.length > 0 && !rows.some((row) => this.match(row.id));
    },
  }));

  // Verwaltung › Telefonliste: Vorschau der Durchwahl für die gewählte Länge
  Alpine.data("kcExtension", (n, state = {}) => ({
    ...state,
    n,
    ext(number) {
      const digits = String(number || "").replace(/\D/g, "");
      return digits ? digits.slice(-Math.max(1, Math.min(6, Number(this.n) || 3))) : "–";
    },
  }));

  // Formulare: Fragen und Empfänger im Baukasten zusammenstellen; gespeichert wird beides als JSON
  Alpine.data("kcFormBuilder", (questions, recipients, choices, kindLabels) => ({
    questions: [],
    recipients,
    choices,
    kind: "alle",
    value: "",
    serial: 0,
    init() {
      this.questions = questions.map((q) => this.prepared(q));
    },
    prepared(q) {
      return { ...q, key: ++this.serial, options: q.options.map((text) => ({ text })) };
    },
    hasOptions(q) {
      return q.kind === "auswahl" || q.kind === "mehrfach";
    },
    add(kind) {
      const options = kind === "auswahl" || kind === "mehrfach" ? ["", ""] : [];
      this.questions.push(this.prepared({ kind, label: "", required: false, other: false, options }));
      // der Knopf gibt den Fokus sofort ab: Sonst legt ein Leerzeichen beim Lostippen noch eine Frage an
      if (document.activeElement) document.activeElement.blur();
      this.$nextTick(() => {
        const fields = this.$root.querySelectorAll("[data-frage]");
        if (fields.length) fields[fields.length - 1].focus();
      });
    },
    copy(index) {
      const q = this.questions[index];
      this.questions.splice(index + 1, 0, this.prepared({ ...q, options: q.options.map((o) => o.text) }));
    },
    move(index, step) {
      const target = index + step;
      if (target < 0 || target >= this.questions.length) return;
      const [q] = this.questions.splice(index, 1);
      this.questions.splice(target, 0, q);
    },
    setKind(q) {
      if (this.hasOptions(q) && !q.options.length) q.options = [{ text: "" }, { text: "" }];
    },
    number(index) {
      return this.questions.slice(0, index + 1).filter((q) => q.kind !== "abschnitt").length;
    },
    get questionsJson() {
      return JSON.stringify(
        this.questions.map((q) => ({
          kind: q.kind,
          label: q.label,
          required: q.required,
          other: q.other,
          options: this.hasOptions(q) ? q.options.map((o) => o.text) : [],
        })),
      );
    },
    addRecipient() {
      const value = this.kind === "alle" ? "" : String(this.value).trim();
      if (this.kind !== "alle" && !value) return;
      if (this.recipients.some((r) => r.kind === this.kind && r.value === value)) return;
      const user = this.kind === "benutzer" ? this.choices.benutzer.find((u) => u.id === value) : null;
      const label = this.kind === "alle" ? "Alle" : `${kindLabels[this.kind]}: ${user ? user.name : value}`;
      this.recipients.push({ kind: this.kind, value, label });
      this.value = "";
    },
    get recipientsJson() {
      return JSON.stringify(this.recipients.map(({ kind, value }) => ({ kind, value })));
    },
  }));

  // Zielgruppe zusammenstellen (Rechte eines Bereichs); gespeichert wird sie als JSON
  Alpine.data("kcAudience", (entries, choices, kindLabels) => ({
    entries,
    choices,
    kind: "alle",
    value: "",
    add() {
      const value = this.kind === "alle" ? "" : String(this.value).trim();
      if (this.kind !== "alle" && !value) return;
      if (this.entries.some((e) => e.kind === this.kind && e.value === value)) return;
      const user = this.kind === "benutzer" ? this.choices.benutzer.find((u) => u.id === value) : null;
      const label = this.kind === "alle" ? "Alle" : `${kindLabels[this.kind]}: ${user ? user.name : value}`;
      this.entries.push({ kind: this.kind, value, label });
      this.value = "";
    },
    get json() {
      return JSON.stringify(this.entries.map(({ kind, value }) => ({ kind, value })));
    },
  }));

  // Startseite im Bearbeiten-Modus: Felder ziehen, umsetzen, hinzufügen und entfernen; gespeichert wird JSON.
  // Die Felder bleiben die vom Server gelieferten Elemente und werden nur zwischen den Zonen umgehängt.
  Alpine.data("kcStart", (layout, widgets, open) => {
    const zones = ["oben", "haupt", "seite"];
    const items = {}; // Schlüssel -> Element; bewusst nicht reaktiv
    let last = null; // Zeiger beim letzten Umsetzen: erst nach etwas Weg wieder umsetzen (kein Hin-und-her-Springen)
    return {
      layout,
      widgets,
      edit: open,
      menu: null,
      dragging: null,
      init() {
        this.$el.querySelectorAll(".start-item").forEach((el) => {
          items[el.dataset.key] = el;
        });
        this.$watch("edit", () => this.place());
        this.place();
      },
      zoneOf(key) {
        return zones.find((zone) => this.layout[zone].includes(key)) || null;
      },
      // Blöcke (Nachrichten, Telefonliste …) passen nicht in die Kartenreihe
      allowed(key, zone) {
        return !(zone === "oben" && this.widgets[key].kind === "block");
      },
      // Felder einer Zone, die diese Person sieht; die übrigen bleiben unangetastet in der Anordnung
      shown(zone) {
        return this.layout[zone].filter((key) => items[key]);
      },
      free(zone) {
        const placed = zones.flatMap((z) => this.layout[z]);
        return Object.keys(this.widgets).filter((key) => items[key] && !placed.includes(key) && this.allowed(key, zone));
      },
      // Elemente nach der Anordnung einhängen; die Zahl je Zone steuert das Raster (Kachelgrößen folgen von selbst)
      place() {
        const root = this.$root;
        const placed = [];
        for (const [zone, name] of [["oben", "top"], ["haupt", "main"], ["seite", "side"]]) {
          const box = root.querySelector(`[data-zone="${zone}"]`);
          const keys = this.shown(zone);
          for (const key of keys) box.insertBefore(items[key], box.querySelector(".start-add"));
          placed.push(...keys);
          root.dataset[name] = keys.filter((key) => this.edit || !items[key].hasAttribute("data-empty")).length;
        }
        const pool = root.querySelector(".start-pool");
        for (const [key, el] of Object.entries(items)) {
          if (!placed.includes(key)) pool.appendChild(el);
          el.draggable = this.edit;
        }
        root.classList.toggle("start-editing", this.edit);
      },
      // index: Platz unter den sichtbaren Feldern der Zone (ohne das Feld selbst)
      moveTo(key, zone, index) {
        for (const z of zones) this.layout[z] = this.layout[z].filter((k) => k !== key);
        const before = this.shown(zone)[index];
        this.layout[zone].splice(before ? this.layout[zone].indexOf(before) : this.layout[zone].length, 0, key);
        this.place();
      },
      // wohin ein Schritt führt: innerhalb der Zone, sonst an den Rand der nächsten Zone, die das Feld aufnimmt
      target(key, dir) {
        const zone = this.zoneOf(key);
        if (!zone) return null;
        const at = this.shown(zone).indexOf(key) + dir;
        if (at >= 0 && at < this.shown(zone).length) return [zone, at];
        for (let z = zones.indexOf(zone) + dir; z >= 0 && z < zones.length; z += dir) {
          if (this.allowed(key, zones[z])) return [zones[z], dir > 0 ? 0 : this.shown(zones[z]).length];
        }
        return null;
      },
      canStep(key, dir) {
        return this.target(key, dir) !== null;
      },
      arrow(key, dir) {
        return this.zoneOf(key) === "oben" ? (dir < 0 ? "←" : "→") : dir < 0 ? "↑" : "↓";
      },
      step(key, dir, event) {
        const target = this.target(key, dir);
        if (!target) return;
        this.moveTo(key, ...target);
        const button = event.currentTarget;
        // das Umhängen nimmt den Fokus: zurück auf die Taste (ist sie jetzt gesperrt, auf die nächste des Feldes)
        requestAnimationFrame(() => (button.disabled ? items[key].querySelector(".start-btn:not(:disabled)") : button)?.focus());
      },
      remove(key) {
        for (const z of zones) this.layout[z] = this.layout[z].filter((k) => k !== key);
        this.place();
      },
      add(zone, key) {
        if (!this.free(zone).includes(key)) return;
        this.layout[zone].push(key);
        this.menu = null;
        this.place();
      },
      dragStart(event) {
        const el = this.edit && event.target.closest ? event.target.closest(".start-item") : null;
        if (!el) return;
        this.dragging = el.dataset.key;
        this.menu = null;
        event.dataTransfer.effectAllowed = "move";
        event.dataTransfer.setData("text/plain", this.dragging);
        requestAnimationFrame(() => el.classList.add("start-dragging")); // erst danach: das Zugbild bleibt deckend
      },
      dragOver(event) {
        const box = this.dragging && event.target.closest ? event.target.closest(".start-zone") : null;
        if (!box || !this.allowed(this.dragging, box.dataset.zone)) return;
        event.preventDefault();
        event.dataTransfer.dropEffect = "move";
        const { clientX: x, clientY: y } = event;
        if (last && Math.hypot(x - last.x, y - last.y) < 12) return;
        const zone = box.dataset.zone;
        const keys = this.shown(zone).filter((key) => key !== this.dragging);
        let index = keys.length;
        for (let i = 0; i < keys.length; i += 1) {
          const r = items[keys[i]].getBoundingClientRect();
          // Kartenreihe: zeilenweise von links nach rechts; Spalten: von oben nach unten
          const before = zone === "oben" ? y < r.top || (y <= r.bottom && x < r.left + r.width / 2) : y < r.top + r.height / 2;
          if (before) {
            index = i;
            break;
          }
        }
        if (this.zoneOf(this.dragging) === zone && this.shown(zone).indexOf(this.dragging) === index) return;
        this.moveTo(this.dragging, zone, index);
        last = { x, y };
      },
      dragEnd() {
        if (this.dragging && items[this.dragging]) items[this.dragging].classList.remove("start-dragging");
        this.dragging = null;
        last = null;
      },
      get json() {
        return JSON.stringify(this.layout);
      },
    };
  });

  Alpine.data("kcTheme", () => ({
    dark: window.nkcTheme.current() === "dark",
    toggle() {
      this.dark = window.nkcTheme.toggle() === "dark";
    },
  }));

  Alpine.data("kcSearch", (sources, ai) => ({
    sources,
    ai,
    // ?frage=… (z. B. „KI fragen“ im Organigramm) stellt die Frage gleich
    init() {
      const asked = new URLSearchParams(window.location.search).get("frage");
      if (asked) {
        this.question = asked.slice(0, 500);
        this.$nextTick(() => this.submit());
      }
    },
    active: [],
    question: "",
    lastQuestion: "",
    phase: "idle", // idle | searching | answering | done
    hits: [],
    showAllHits: false,
    elapsed: 0,
    searched: false,
    error: "",
    degraded: [],
    // Antwort der KI
    message: "",
    answer: "",
    answerError: "",
    answerSources: [],
    queuePosition: 0,
    queryId: null,
    feedback: 0,
    uncited: false,
    timings: {},
    controller: null,

    get busy() {
      return this.phase === "searching" || this.phase === "answering";
    },
    /** Neben einer KI-Antwort zeigt die Liste zuerst die besten sechs Treffer. */
    get shownHits() {
      return this.ai.llm ? 6 : this.hits.length;
    },
    get visibleHits() {
      return this.showAllHits ? this.hits : this.hits.slice(0, this.shownHits);
    },
    get segments() {
      return splitAnswer(this.answer);
    },
    get documentCount() {
      return new Set(this.answerSources.map((s) => s.document_id)).size;
    },
    sourceByNumber(n) {
      return this.answerSources.find((s) => s.n === n);
    },
    // Microsoft 365 in der Quelle, PDF auf der Seite des Treffers, sonst die Datei (entscheidet der Server)
    openUrl(documentId, page) {
      return `/dokumente/${documentId}/ansehen${page ? "?seite=" + page : ""}`;
    },
    toggle(id) {
      this.active = this.active.includes(id) ? this.active.filter((x) => x !== id) : [...this.active, id];
      this.rerun();
    },
    rerun() {
      if (this.searched && this.lastQuestion && !this.busy) this.run(this.lastQuestion);
    },
    submit() {
      const question = this.question.trim();
      if (question && !this.busy) this.run(question);
    },
    stop() {
      if (this.controller) this.controller.abort();
      this.phase = "done";
    },

    async run(question) {
      if (this.controller) this.controller.abort();
      this.controller = new AbortController();
      Object.assign(this, {
        phase: "searching", lastQuestion: question, error: "", degraded: [], showAllHits: false, message: "", answer: "",
        answerError: "", answerSources: [], queuePosition: 0, queryId: null, feedback: 0, uncited: false, timings: {},
      });
      try {
        const response = await fetch("/api/search", {
          method: "POST",
          headers: csrfHeaders(),
          body: JSON.stringify({ question, source_ids: this.active }),
          signal: this.controller.signal,
        });
        if (response.status === 401) {
          window.location.href = "/anmelden";
          return;
        }
        if (!response.ok) throw new Error((await response.json().catch(() => ({}))).detail || "Die Suche ist fehlgeschlagen.");
        const result = await response.json();
        this.hits = result.hits;
        this.elapsed = result.t_search_ms + result.t_rerank_ms;
        this.degraded = result.degraded;
        this.queryId = result.query_id;
        this.searched = true;
        if (!this.ai.llm) return;
        if (!result.answerable) {
          this.message = result.message || "";
          return;
        }
        await this.streamAnswer(question, result);
      } catch (err) {
        if (err.name === "AbortError") return;
        if (this.searched) this.answerError = "Die KI-Antwort konnte nicht erzeugt werden.";
        else {
          this.hits = [];
          this.error = typeof err.message === "string" && err.message ? err.message : "Die Suche ist fehlgeschlagen.";
        }
      } finally {
        this.phase = "done";
        this.searched = true;
      }
    },

    async streamAnswer(question, result) {
      this.phase = "answering";
      const response = await fetch("/api/answer", {
        method: "POST",
        headers: csrfHeaders(),
        body: JSON.stringify({ question, chunk_ids: result.context_chunk_ids, query_id: result.query_id }),
        signal: this.controller.signal,
      });
      if (!response.ok) throw new Error("answer");
      await readEventStream(response, (name, data) => {
        if (name === "queue") this.queuePosition = data.position;
        else if (name === "sources") {
          this.queuePosition = 0;
          this.answerSources = data.sources;
        } else if (name === "token") this.answer += data.text;
        else if (name === "done") {
          this.uncited = data.uncited;
          this.timings = { first: data.t_first_token_ms, total: data.t_total_ms };
        } else if (name === "error") this.answerError = data.message;
      });
    },

    async sendFeedback(value) {
      if (!this.queryId || this.feedback) return;
      const response = await fetch("/api/feedback", {
        method: "POST",
        headers: csrfHeaders(),
        body: JSON.stringify({ query_id: this.queryId, value }),
      });
      if (response.ok) this.feedback = value;
    },

    seconds(ms) {
      return ms == null ? "–" : (ms / 1000).toFixed(ms < 10000 ? 2 : 1).replace(".", ",") + " s";
    },
    formatDate(value) {
      return new Date(value).toLocaleDateString("de-DE", { day: "2-digit", month: "2-digit", year: "numeric" });
    },
    badgeClass(ext) {
      return { pdf: "badge-pdf", xlsx: "badge-sheet", docx: "badge-doc", pptx: "badge-slide", prozess: "badge-process", seite: "badge-process" }[ext] || "";
    },
  }));
});
