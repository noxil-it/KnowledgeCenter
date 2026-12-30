// Verhalten der Oberfläche. Alpine wird danach geladen und findet die Komponenten über alpine:init.

// Seiten mit <meta name="kc-fresh"> (Startseite, Nachrichten): stellt der Browser sie beim Zurückgehen aus seinem
// Speicher wieder her, neu laden, damit z. B. eben geöffnete Nachrichten nicht mehr als neu dastehen
window.addEventListener("pageshow", (event) => {
  if (event.persisted && document.querySelector('meta[name="kc-fresh"]')) location.reload();
});

// Seitenleiste einklappen (C-239): Der Knopf oben in der Leiste schaltet zwischen breit und nur Symbolen um; der
// Browser merkt sich die Wahl, das Skript im <head> setzt sie beim nächsten Laden vor dem ersten Zeichnen.
(() => {
  const root = document.documentElement;
  const desktop = window.matchMedia("(width >= 48rem)");
  const narrow = () => root.dataset.side === "schmal";
  let tip = null;
  const hideTip = () => {
    if (tip) tip.hidden = true;
  };
  const sync = () => {
    for (const button of document.querySelectorAll("[data-side-toggle]")) button.setAttribute("aria-expanded", String(!narrow()));
  };
  const set = (on) => {
    root.classList.add("side-moving"); // nur jetzt gleitet die Breite (input.css)
    if (on) root.dataset.side = "schmal";
    else delete root.dataset.side;
    try {
      localStorage.setItem("kc-side", on ? "schmal" : "breit");
    } catch (error) {
      /* privater Modus: Wahl gilt nur für diese Seite */
    }
    sync();
    hideTip();
    setTimeout(() => root.classList.remove("side-moving"), 220);
  };
  sync();
  document.addEventListener("click", (event) => {
    if (event.target.closest("[data-side-toggle]")) {
      set(!narrow());
      return;
    }
    // eingeklappt: Ein Punkt mit Unterpunkten (Verwaltung, Organisation) klappt die Leiste auf und zeigt sie
    const summary = event.target.closest(".side summary");
    if (summary && narrow() && desktop.matches && !event.target.closest("a")) {
      event.preventDefault();
      summary.parentElement.open = true;
      set(false);
    }
  });
  // eingeklappt steht der Name eines Punkts beim Überfahren und beim Erreichen mit der Tastatur daneben
  const showTip = (item) => {
    const label = item.querySelector(".side-label");
    if (!label || !narrow() || !desktop.matches) return hideTip();
    if (!tip) {
      tip = document.createElement("div");
      tip.className = "side-tip";
      tip.setAttribute("aria-hidden", "true");
      document.body.appendChild(tip);
    }
    const box = item.getBoundingClientRect();
    tip.textContent = label.textContent.trim();
    tip.style.left = `${box.right + 14}px`;
    tip.style.top = `${box.top + box.height / 2}px`;
    tip.hidden = false;
  };
  const over = (event) => {
    const item = event.target instanceof Element ? event.target.closest(".side-item") : null;
    if (item) showTip(item);
    else hideTip();
  };
  document.addEventListener("mouseover", over);
  document.addEventListener("focusin", over);
  document.addEventListener("scroll", hideTip, true);
})();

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

// Englische Oberfläche: Texte, die dieses Skript selbst einsetzt. base.html legt ihre Übersetzungen in
// window.kcTexte ab (Katalog: JS in app/i18n_en_programm.py); ohne Eintrag bleibt der Text deutsch.
function kcText(text) {
  return (window.kcTexte && window.kcTexte[text]) || text;
}

/** Öffnet ein Fenster (<dialog>) so, dass es von seinem Auslöser her aufgeht (C-197): Der Ursprung der Animation
 *  aus input.css liegt auf der Mitte des Knopfs, der es geöffnet hat. Ohne Auslöser geht es aus seiner Mitte auf. */
function kcOpenDialog(dialog, trigger) {
  dialog.style.transformOrigin = "";
  dialog.showModal();
  if (!trigger || !trigger.isConnected) return;
  dialog.style.animation = "none"; // erst ohne laufende Animation messen
  const box = dialog.getBoundingClientRect();
  const from = trigger.getBoundingClientRect();
  dialog.style.transformOrigin =
    `${from.left + from.width / 2 - box.left}px ${from.top + from.height / 2 - box.top}px`;
  void dialog.offsetWidth; // damit die Animation danach von vorn beginnt
  dialog.style.animation = "";
}

// Seitenleiste: den gewählten Eintrag in den sichtbaren Teil holen (bei vielen Reitern rollt die Leiste)
document.addEventListener("DOMContentLoaded", () => {
  const current = document.querySelector('nav[data-hauptnavigation] [aria-current="page"]');
  if (current) current.scrollIntoView({ block: "nearest" });
});

// Vorschlagslisten (überall gleich): Ein Feld mit data-suggest="<id einer datalist>" zeigt die passenden Einträge
// in einer eigenen Liste statt in der des Browsers. Die Einträge stehen als <option value> in der datalist, eine
// zweite Zeile (z. B. E-Mail) in label; gesucht wird in beidem. Gewählt wird mit der Maus oder mit Pfeiltasten und
// Enter; ein freier Wert bleibt möglich. Eine Auswahl meldet sich am Feld mit input und change, wie eine Eingabe.
// Meint ein Eintrag mehr als seinen Text (eine Person, von der es zwei gleichen Namens geben kann), trägt die option
// data-id und das Feld data-suggest-id="<Name eines Felds im selben Formular>": Die Nummer des gewählten Eintrags
// geht dort mit; wer danach weitertippt, wählt neu.
// data-suggest-pick macht das Feld zur reinen Auswahl (C-165): Beim Hineingehen ist der Inhalt markiert und die
// ganze Liste offen, Lostippen ersetzt ihn und filtert, Enter nimmt den ersten Treffer. Wer das Feld verlässt, ohne
// gewählt zu haben, bekommt den vorigen Wert zurück; change meldet sich nur bei einer Auswahl.
(() => {
  const LIMIT = 50;
  const FIELD = "input[data-suggest]";
  const PICK = "input[data-suggest][data-suggest-pick]";
  let held = null; // Feld mit reiner Auswahl, das den Fokus hat: { input, value, id } vom letzten gültigen Stand
  let field = null; // das Feld, dessen Liste offen ist
  let items = [];
  let active = -1;
  let choosing = false;
  const box = document.createElement("ul");
  box.id = "kc-vorschlaege";
  box.className = "suggest";
  box.hidden = true;
  box.setAttribute("role", "listbox");
  box.setAttribute("aria-label", kcText("Vorschläge"));

  function options(input) {
    const list = document.getElementById(input.dataset.suggest);
    if (!list) return [];
    return [...list.options].filter((o) => o.value)
      .map((o) => ({ value: o.value, label: o.getAttribute("label") || "", id: o.dataset.id || "" }));
  }

  function idField(input) {
    return input.dataset.suggestId && input.form ? input.form.elements[input.dataset.suggestId] : null;
  }

  function remember(input, id) {
    const target = idField(input);
    if (target) target.value = id;
  }

  function hide() {
    box.hidden = true;
    if (field) {
      field.setAttribute("aria-expanded", "false");
      field.removeAttribute("aria-activedescendant");
    }
    field = null;
  }

  function place() {
    if (!field) return;
    if (!field.isConnected) return hide();
    const host = field.closest("dialog") || document.body; // ein offener Dialog liegt über allem anderen
    if (box.parentNode !== host) host.append(box);
    const rect = field.getBoundingClientRect();
    const width = Math.min(Math.max(rect.width, items.some((item) => item.label) ? 384 : 256), window.innerWidth - 16);
    const below = window.innerHeight - rect.bottom - 12;
    const above = rect.top - 12;
    const up = below < 160 && above > below;
    box.style.width = width + "px";
    box.style.left = Math.max(8, Math.min(rect.left, window.innerWidth - 8 - width)) + "px";
    box.style.maxHeight = Math.max(96, Math.min(288, up ? above : below)) + "px";
    box.style.top = up ? "" : rect.bottom + 4 + "px";
    box.style.bottom = up ? window.innerHeight - rect.top + 4 + "px" : "";
    box.toggleAttribute("data-up", up);
  }

  function mark(index) {
    active = index;
    box.querySelectorAll('[role="option"]').forEach((row, i) => {
      row.classList.toggle("suggest-on", i === active);
      row.setAttribute("aria-selected", (i === active).toString());
      if (i === active) row.scrollIntoView({ block: "nearest" });
    });
    if (active >= 0) field.setAttribute("aria-activedescendant", "kc-vorschlag-" + active);
    else field.removeAttribute("aria-activedescendant");
  }

  // all: alle Einträge zeigen, auch wenn schon etwas im Feld steht (Pfeil nach unten)
  function show(input, all = false) {
    const words = all ? [] : input.value.toLowerCase().split(/\s+/).filter(Boolean);
    const found = options(input).filter((item) => {
      const text = (item.value + " " + item.label).toLowerCase();
      return words.every((word) => text.includes(word));
    });
    // nichts zu zeigen: kein Treffer, oder nur der Wert, der schon dasteht
    if (!found.length || (found.length === 1 && found[0].value === input.value)) return hide();
    if (field && field !== input) hide();
    field = input;
    items = found.slice(0, LIMIT);
    box.replaceChildren(...items.map((item, index) => {
      const row = document.createElement("li");
      row.id = "kc-vorschlag-" + index;
      row.className = "suggest-option";
      row.dataset.index = index;
      row.setAttribute("role", "option");
      const value = document.createElement("span");
      value.className = "suggest-value";
      value.textContent = item.value;
      row.append(value);
      if (item.label) {
        const label = document.createElement("span");
        label.className = "suggest-label";
        label.textContent = item.label;
        row.append(label);
      }
      return row;
    }));
    if (found.length > LIMIT) {
      const note = document.createElement("li");
      note.className = "suggest-note";
      note.textContent = kcText("Weitere Treffer: bitte genauer eingeben.");
      box.append(note);
    }
    field.setAttribute("role", "combobox");
    field.setAttribute("aria-autocomplete", "list");
    field.setAttribute("aria-controls", box.id);
    field.setAttribute("aria-expanded", "true");
    box.hidden = false;
    place();
    mark(-1);
  }

  function choose(item) {
    const input = field;
    hide();
    choosing = true;
    input.value = item.value;
    input.dispatchEvent(new Event("input", { bubbles: true }));
    input.dispatchEvent(new Event("change", { bubbles: true }));
    choosing = false;
    remember(input, item.id);
    if (held && held.input === input) held = { input, value: item.value, id: item.id };
  }

  document.addEventListener("focusin", (event) => {
    if (!event.target.matches(FIELD)) return;
    const input = event.target;
    input.setAttribute("autocomplete", "off"); // sonst legt der Browser frühere Eingaben darüber
    if (!input.matches(PICK)) return show(input);
    const target = idField(input);
    held = { input, value: input.value, id: target ? target.value : "" };
    // nach dem Klick, der den Fokus bringt: Er setzt sonst die Marke und hebt die Markierung auf
    setTimeout(() => { if (held && held.input === input && input.value === held.value) input.select(); }, 0);
    show(input, true);
  });
  document.addEventListener("input", (event) => {
    const input = event.target;
    if (choosing || !input.matches(FIELD)) return;
    remember(input, "");
    show(input);
    if (input.matches(PICK) && field === input && items.length) mark(0); // Enter nimmt den ersten Treffer
  });
  document.addEventListener("click", (event) => {
    const input = event.target;
    if (input === field || !input.matches(FIELD)) return;
    show(input, Boolean(held && held.input === input && input.value === held.value)); // Klick ins Feld, das schon den Fokus hat
  });
  document.addEventListener("focusout", (event) => {
    const input = event.target;
    if (input === field) hide();
    if (!held || held.input !== input) return;
    if (input.value !== held.value) { // getippt, aber nichts gewählt: zurück zum vorigen Stand
      input.value = held.value;
      remember(input, held.id);
    }
    held = null;
  });
  // reine Auswahl: Eine getippte, nicht gewählte Eingabe ist keine Änderung
  document.addEventListener("change", (event) => {
    if (!choosing && event.target instanceof Element && event.target.matches(PICK)) event.stopImmediatePropagation();
  }, true);
  // vor den Tasten des Felds selbst: Enter wählt den markierten Vorschlag, statt hinzuzufügen oder zu speichern
  document.addEventListener("keydown", (event) => {
    const input = event.target;
    if (!(input instanceof Element) || !input.matches(FIELD)) return;
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      if (field !== input) show(input, true);
      if (field !== input) return;
      event.preventDefault();
      const step = event.key === "ArrowDown" ? 1 : -1;
      mark(active < 0 ? (step > 0 ? 0 : items.length - 1) : (active + step + items.length) % items.length);
    } else if (event.key === "Enter" && field === input && active >= 0) {
      event.preventDefault();
      event.stopPropagation();
      choose(items[active]);
    } else if (event.key === "Escape" && field === input) {
      event.preventDefault();
      event.stopPropagation();
      hide();
    }
  }, true);
  box.addEventListener("mousedown", (event) => {
    event.preventDefault(); // das Feld behält den Fokus
    const row = event.target.closest('[role="option"]');
    if (row) choose(items[Number(row.dataset.index)]);
  });
  box.addEventListener("mousemove", (event) => {
    const row = event.target.closest('[role="option"]');
    if (row && Number(row.dataset.index) !== active) mark(Number(row.dataset.index));
  });
  window.addEventListener("scroll", (event) => { if (event.target !== box) place(); }, true);
  window.addEventListener("resize", place);
})();

// Auswahlfelder (überall gleich): Ein <select> klappt nicht die Liste des Browsers auf, sondern eine eigene im Stil
// der Vorschlagslisten. Das <select> bleibt das Feld (Wert, Pflichtfeld, x-model, change); ersetzt wird nur die
// aufgeklappte Liste. Die Einträge werden bei jedem Öffnen aus dem Feld gelesen, auch Gruppen (<optgroup>) und
// solche, die Alpine erst später einsetzt. Geöffnet wird mit Klick, Leertaste oder Pfeiltaste; Pfeile, Pos1/Ende und
// Buchstaben bewegen die Marke, Enter oder Klick wählt, Esc schließt. Mit dem Finger bleibt die Auswahl des Geräts;
// data-native am Feld lässt es ganz beim Browser.
(() => {
  const FIELD = "select:not([multiple]):not([data-native])";
  let field = null; // das Feld, dessen Liste offen ist
  let items = []; // { option, row, off }
  let active = -1;
  let typed = "";
  let typedAt = 0;
  let finger = false;
  const box = document.createElement("ul");
  box.id = "kc-auswahl";
  box.className = "suggest select-list";
  box.hidden = true;
  box.setAttribute("role", "listbox");

  const usable = (el) => el instanceof HTMLSelectElement && el.matches(FIELD) && el.size <= 1 && !el.disabled;

  function close() {
    box.hidden = true;
    if (field) {
      field.removeAttribute("aria-expanded");
      field.removeAttribute("aria-controls");
      field.removeAttribute("aria-activedescendant");
    }
    field = null;
    items = [];
    active = -1;
    typed = "";
  }

  function place() {
    if (!field) return;
    const rect = field.getBoundingClientRect();
    if (!field.isConnected || (!rect.width && !rect.height)) return close(); // entfernt oder ausgeblendet
    const host = field.closest("dialog") || document.body; // ein offener Dialog liegt über allem anderen
    if (box.parentNode !== host) host.append(box);
    const room = window.innerWidth - 16;
    const below = window.innerHeight - rect.bottom - 12;
    const above = rect.top - 12;
    const up = below < 200 && above > below;
    box.style.minWidth = Math.min(rect.width, room) + "px";
    box.style.maxWidth = Math.min(Math.max(rect.width, 448), room) + "px";
    box.style.maxHeight = Math.max(96, Math.min(352, up ? above : below)) + "px";
    box.style.top = up ? "" : rect.bottom + 4 + "px";
    box.style.bottom = up ? window.innerHeight - rect.top + 4 + "px" : "";
    box.toggleAttribute("data-up", up);
    box.style.left = "0px"; // erst die eigene Breite finden, dann am Feld ausrichten
    box.style.left = Math.max(8, Math.min(rect.left, window.innerWidth - 8 - box.offsetWidth)) + "px";
  }

  function mark(index) {
    active = index;
    items.forEach((item, i) => item.row.classList.toggle("suggest-on", i === active));
    if (active < 0) return field.removeAttribute("aria-activedescendant");
    items[active].row.scrollIntoView({ block: "nearest" });
    field.setAttribute("aria-activedescendant", items[active].row.id);
  }

  // nächster wählbarer Eintrag ab from in Richtung step (ohne Umlauf)
  function next(from, step) {
    for (let i = from; i >= 0 && i < items.length; i += step) if (!items[i].off) return i;
    return -1;
  }

  function open(select) {
    if (field) close();
    field = select;
    const rows = [];
    const add = (option) => {
      if (option.hidden) return;
      const off = option.disabled || (option.parentElement instanceof HTMLOptGroupElement && option.parentElement.disabled);
      const row = document.createElement("li");
      row.id = "kc-auswahl-" + items.length;
      row.className = "suggest-option";
      row.dataset.index = items.length;
      row.setAttribute("role", "option");
      row.setAttribute("aria-selected", option.selected.toString());
      if (off) row.setAttribute("aria-disabled", "true");
      const text = document.createElement("span");
      text.className = "suggest-value";
      text.textContent = option.label || " ";
      row.append(text);
      items.push({ option, row, off });
      rows.push(row);
    };
    for (const child of select.children) {
      if (child instanceof HTMLOptionElement) add(child);
      if (!(child instanceof HTMLOptGroupElement)) continue;
      const head = document.createElement("li");
      head.className = "suggest-group";
      head.setAttribute("role", "presentation");
      head.textContent = child.label;
      rows.push(head);
      for (const option of child.children) if (option instanceof HTMLOptionElement) add(option);
    }
    box.replaceChildren(...rows);
    field.setAttribute("aria-controls", box.id);
    field.setAttribute("aria-expanded", "true");
    box.hidden = false;
    place();
    if (!field) return;
    const chosen = items.findIndex((item) => item.option.selected && !item.off);
    mark(chosen >= 0 ? chosen : next(0, 1));
  }

  function choose(item) {
    const select = field;
    if (!item || item.off) return;
    close();
    if (item.option.selected) return;
    item.option.selected = true;
    select.dispatchEvent(new Event("input", { bubbles: true }));
    select.dispatchEvent(new Event("change", { bubbles: true }));
  }

  // Buchstaben springen zum Eintrag, der so beginnt (derselbe Buchstabe mehrmals: der nächste davon); ab zwei
  // Zeichen zählt auch eine Stelle mitten im Text
  function seek(char) {
    const now = Date.now();
    typed = now - typedAt > 800 ? char : typed + char;
    typedAt = now;
    const same = [...typed].every((c) => c === typed[0]);
    const word = same ? typed[0] : typed;
    const start = same ? active + 1 : Math.max(active, 0);
    const order = items.map((_, i) => (start + i) % items.length).filter((i) => !items[i].off);
    const text = (i) => items[i].option.label.toLowerCase();
    let hit = order.find((i) => text(i).startsWith(word));
    if (hit === undefined && word.length > 1) hit = order.find((i) => text(i).includes(word));
    if (hit !== undefined) mark(hit);
  }

  document.addEventListener("pointerdown", (event) => { finger = event.pointerType !== "mouse"; }, true);
  document.addEventListener("mousedown", (event) => {
    const target = event.target instanceof Element ? event.target : null;
    if (target && box.contains(target)) return;
    const select = target && target.closest("select");
    if (!usable(select) || finger || event.button !== 0) {
      if (field && select !== field) close();
      return;
    }
    event.preventDefault(); // der Browser klappt seine Liste nicht auf
    select.focus();
    if (field === select) close();
    else open(select);
  }, true);
  document.addEventListener("focusout", (event) => {
    if (event.target === field) close();
  });
  document.addEventListener("keydown", (event) => {
    const select = event.target;
    if (!usable(select) || event.ctrlKey || event.metaKey) return;
    const key = event.key;
    if (field !== select) {
      if (key === " " || key === "ArrowDown" || key === "ArrowUp" || key === "F4") {
        event.preventDefault();
        open(select);
      }
      return;
    }
    if (key === "Tab") return close();
    event.preventDefault();
    event.stopPropagation(); // Esc schließt nur die Liste, nicht den Dialog darum
    if (key === "ArrowDown" || key === "ArrowUp") {
      const step = key === "ArrowDown" ? 1 : -1;
      const hit = next(active + step, step);
      if (hit >= 0) mark(hit);
    } else if (key === "Home" || key === "PageUp") mark(next(0, 1));
    else if (key === "End" || key === "PageDown") mark(next(items.length - 1, -1));
    else if (key === "Enter" || (key === " " && Date.now() - typedAt > 800)) {
      if (active >= 0) choose(items[active]);
      else close();
    } else if (key === "Escape" || key === "F4") close();
    else if (key.length === 1 && !event.altKey) seek(key.toLowerCase());
  }, true);
  box.addEventListener("mousedown", (event) => {
    event.preventDefault(); // das Feld behält den Fokus
    const row = event.target.closest('[role="option"]');
    if (row) choose(items[Number(row.dataset.index)]);
  });
  box.addEventListener("mousemove", (event) => {
    const row = event.target.closest('[role="option"]');
    if (row && Number(row.dataset.index) !== active && !items[Number(row.dataset.index)].off) mark(Number(row.dataset.index));
  });
  window.addEventListener("scroll", (event) => { if (event.target !== box) place(); }, true);
  window.addEventListener("resize", place);
})();

// Rückfragen (überall gleich, C-195): Ein Absende-Knopf oder ein Formular mit data-frage="…" fragt vor dem Absenden
// in einem eigenen Fenster nach, nicht im Dialog des Browsers. Überschrift ist der Fragesatz, der Rest steht darunter;
// der Knopf zum Bestätigen trägt die Beschriftung des auslösenden Knopfs. data-halten: Der Knopf muss gedrückt
// gehalten werden (Unumkehrbares, bei dem mehr verschwindet als der Eintrag selbst). data-fragefeld="<Feld>" nimmt
// zum Wert dieses Felds die Frage aus data-frage-<wert>, sonst data-frage. Aus einem Skript: kcConfirm(text, {…});
// origin nennt dort das Element, von dem her das Fenster aufgeht.
(() => {
  const HOLD_MS = 1200;
  const DANGER = /\/(loeschen|entfernen|zuruecksetzen)\/?(\?|$)/;
  let dialog = null;
  let settle = null;

  // Zerlegt in Sätze. Getrennt wird nach einem Fragezeichen und nach Punkt oder Ausrufezeichen hinter einem Wort ab
  // fünf Zeichen: Abkürzungen (Dr., z. B., bzw.) und Zahlen mit Punkt bleiben im Satz.
  function sentences(text) {
    const parts = [];
    const cut = /((?:[^\s.!?]{5,}[.!])|\?)\s+/g;
    let start = 0;
    let hit;
    while ((hit = cut.exec(text))) {
      parts.push(text.slice(start, hit.index + hit[1].length));
      start = cut.lastIndex;
    }
    parts.push(text.slice(start));
    return parts.map((part) => part.trim()).filter(Boolean);
  }

  function build() {
    dialog = document.createElement("dialog");
    dialog.className = "confirm-dialog";
    dialog.setAttribute("aria-labelledby", "kc-frage-titel");
    dialog.innerHTML =
      '<h2 id="kc-frage-titel" class="confirm-title"></h2><p id="kc-frage-text" class="confirm-text"></p>' +
      '<p class="confirm-hint" data-hint></p><div class="confirm-actions">' +
      '<button type="button" class="btn btn-quiet" data-no></button>' +
      '<button type="button" class="btn" data-yes><span class="hold-fill" aria-hidden="true"></span><span data-label></span></button></div>';
    dialog.addEventListener("click", (event) => { if (event.target === dialog) dialog.close(); });
    dialog.addEventListener("close", () => {
      const done = settle;
      settle = null;
      if (done) done(dialog.returnValue === "ja");
    });
    dialog.querySelector("[data-no]").addEventListener("click", () => dialog.close());
    document.body.append(dialog);
  }

  /** Fragt nach; liefert ein Versprechen mit true (bestätigt) oder false. */
  function ask(text, { label = "", danger = false, hold = false, origin = null } = {}) {
    if (!dialog) build();
    if (dialog.open) dialog.close();
    const parts = sentences(text);
    const at = parts.findIndex((part) => part.endsWith("?"));
    const title = at >= 0 ? parts.splice(at, 1)[0] : parts.shift() || "";
    const rest = dialog.querySelector("#kc-frage-text");
    dialog.querySelector("#kc-frage-titel").textContent = title;
    rest.textContent = parts.join(" ");
    rest.hidden = !parts.length;
    dialog.querySelector("[data-no]").textContent = kcText("Abbrechen");
    // der Knopf entsteht je Frage neu: so hängt nichts von der vorigen an ihm
    const old = dialog.querySelector("[data-yes]");
    const yes = old.cloneNode(true);
    old.replaceWith(yes);
    yes.className = "btn " + (danger || hold ? "btn-danger" : "btn-primary") + (hold ? " hold" : "");
    yes.querySelector("[data-label]").textContent = label || kcText("Bestätigen");
    const hint = dialog.querySelector("[data-hint]");
    hint.textContent = hold ? kcText("Zum Bestätigen gedrückt halten.") : "";
    hint.hidden = !hold;
    const agree = () => dialog.close("ja");
    if (!hold) yes.addEventListener("click", agree);
    else {
      let timer = null;
      let byKey = false;
      let asked = false;
      const start = () => {
        if (timer) return;
        yes.classList.add("hold-on");
        timer = setTimeout(agree, HOLD_MS);
      };
      const stop = () => {
        clearTimeout(timer);
        timer = null;
        yes.classList.remove("hold-on");
      };
      yes.style.setProperty("--hold", HOLD_MS + "ms");
      yes.addEventListener("pointerdown", (event) => { if (event.button === 0) start(); });
      for (const name of ["pointerup", "pointerleave", "pointercancel", "blur"]) yes.addEventListener(name, stop);
      yes.addEventListener("contextmenu", (event) => event.preventDefault()); // langes Tippen öffnet sonst ein Menü
      yes.addEventListener("keydown", (event) => {
        if (event.key !== " " && event.key !== "Enter") return;
        event.preventDefault();
        byKey = true;
        if (!event.repeat) start();
      });
      yes.addEventListener("keyup", (event) => {
        if (event.key !== " " && event.key !== "Enter") return;
        event.preventDefault();
        stop();
        setTimeout(() => { byKey = false; });
      });
      // Ein Klick ohne Zeiger und ohne Taste kommt von einer Bedienhilfe: Sie kann nicht halten, zweimal auslösen genügt.
      yes.addEventListener("click", (event) => {
        if (event.detail !== 0 || byKey) return;
        if (asked) return agree();
        asked = true;
        hint.textContent = kcText("Zum Bestätigen noch einmal auslösen.");
      });
    }
    dialog.returnValue = "";
    kcOpenDialog(dialog, origin);
    return new Promise((resolve) => { settle = resolve; });
  }
  window.kcConfirm = ask;

  function question(form, submitter) {
    const source = [submitter, form].find((el) => el && el.dataset.frage !== undefined);
    if (!source) return null;
    let text = source.dataset.frage;
    const by = source.dataset.fragefeld && form.elements[source.dataset.fragefeld];
    if (by && by.value) text = source.getAttribute("data-frage-" + by.value) || text;
    if (!text) return null;
    let label = submitter ? submitter.textContent.trim() : "";
    if (label.length < 3 && submitter) label = submitter.getAttribute("aria-label") || submitter.title || "";
    if (label.length > 32) label = "";
    const target = (submitter && submitter.getAttribute("formaction")) || form.getAttribute("action") || "";
    return {
      text,
      label,
      origin: submitter,
      hold: source.hasAttribute("data-halten"),
      danger: DANGER.test(target) || Boolean(submitter && (submitter.classList.contains("btn-danger") || submitter.classList.contains("btn-remove"))),
    };
  }

  // Vor allen anderen (Einfangphase): Erst nach dem Ja läuft das Absenden mit allem weiter, was am Formular hängt.
  document.addEventListener("submit", (event) => {
    const form = event.target;
    if (!(form instanceof HTMLFormElement) || form.kcBestaetigt) return;
    const found = question(form, event.submitter);
    if (!found) return;
    event.preventDefault();
    event.stopImmediatePropagation();
    const submitter = event.submitter;
    ask(found.text, found).then((yes) => {
      if (!yes || !form.isConnected) return;
      form.kcBestaetigt = true;
      try {
        if (submitter && submitter.isConnected && !submitter.disabled) form.requestSubmit(submitter);
        else form.requestSubmit();
      } finally {
        form.kcBestaetigt = false;
      }
    });
  }, true);
})();

// Knöpfe mit Laufanzeige (überall gleich, C-196): Ist ein Formular mit method="post" abgesendet, zeigt sein Knopf
// einen Laufbalken (.btn-busy), bis die nächste Seite da ist, und ein zweiter Klick sendet nicht noch einmal. Der
// Balken erscheint erst nach einem Augenblick: Was sofort antwortet, flackert nicht. Der Knopf wird dabei nicht
// gesperrt (disabled): Sein Name und seine Adresse (formaction) gingen sonst nicht mit. Ein Formular, dessen Antwort
// die Seite nicht verlässt (Datei zum Herunterladen), bekommt data-ohne-lauf.
(() => {
  const SHOW_MS = 350;
  const FREE_MS = 120000; // danach gilt der Versuch als verloren, das Formular lässt sich wieder absenden
  const running = new Map();

  function free(form) {
    const state = running.get(form);
    if (!state) return;
    clearTimeout(state.show);
    clearTimeout(state.end);
    if (state.button) {
      state.button.classList.remove("btn-busy");
      state.button.removeAttribute("aria-busy");
    }
    running.delete(form);
  }

  // nach allem, was am Formular hängt: Hat dort jemand das Absenden angehalten, läuft nichts
  document.addEventListener("submit", (event) => {
    const form = event.target;
    if (!(form instanceof HTMLFormElement) || event.defaultPrevented) return;
    const button = event.submitter || form.querySelector('button[type="submit"]');
    const own = (name) => (event.submitter && event.submitter.getAttribute("form" + name)) || form.getAttribute(name) || "";
    if (own("method").toLowerCase() !== "post" || !["", "_self"].includes(own("target"))) return;
    if (form.hasAttribute("data-ohne-lauf")) return;
    if (running.has(form)) return event.preventDefault();
    const state = { button, end: setTimeout(() => free(form), FREE_MS) };
    if (button) {
      button.setAttribute("aria-busy", "true");
      state.show = setTimeout(() => button.classList.add("btn-busy"), SHOW_MS);
    }
    running.set(form, state);
  });
  // „Zurück“ holt die Seite aus dem Speicher des Browsers: Dort liefe der Knopf sonst weiter
  window.addEventListener("pageshow", (event) => {
    if (event.persisted) [...running.keys()].forEach(free);
  });
})();

// Datumsfelder (C-206). Aus <input type="date"> wird ein Textfeld in der Schreibweise der Anwendung (TT.MM.JJJJ) mit
// eigenem Kalender statt dem des Browsers; den Wert für den Server (JJJJ-MM-TT) trägt ein verstecktes Feld mit dem
// Namen. type="datetime-local" bekommt daneben ein Feld für die Uhrzeit, type="time" wird ein Textfeld (HH:MM).
// Ohne Skript bleiben die Felder des Browsers. Später eingefügte Felder werden von selbst umgestellt.
(() => {
  const lang = document.documentElement.lang || "de";
  const pad = (n) => String(n).padStart(2, "0");
  const toIso = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
  const show = (d) => `${pad(d.getDate())}.${pad(d.getMonth() + 1)}.${d.getFullYear()}`;
  const make = (y, m, d) => {
    const date = new Date(y, m - 1, d);
    return y > 999 && date.getFullYear() === y && date.getMonth() === m - 1 && date.getDate() === d ? date : null;
  };
  const fromIso = (text) => {
    const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(text || "");
    return m ? make(Number(m[1]), Number(m[2]), Number(m[3])) : null;
  };
  const today = () => {
    const now = new Date();
    return new Date(now.getFullYear(), now.getMonth(), now.getDate());
  };
  // 17.12.2026, 17.12.26, 17.12. (dieses Jahr), 17/12/2026, 2026-12-17
  function parseDate(text) {
    const t = text.trim();
    if (/^\d{4}-\d{1,2}-\d{1,2}$/.test(t)) {
      const [y, m, d] = t.split("-").map(Number);
      return make(y, m, d);
    }
    const m = /^(\d{1,2})[./\-\s](\d{1,2})(?:[./\-\s](\d{2}|\d{4}))?\.?$/.exec(t);
    if (!m) return null;
    const year = m[3] ? (m[3].length === 2 ? 2000 + Number(m[3]) : Number(m[3])) : new Date().getFullYear();
    return make(year, Number(m[2]), Number(m[1]));
  }
  // 7, 07, 7:30, 07.30, 730, 1930
  function parseTime(text) {
    const m = /^(\d{1,2})(?:[:.\s]?(\d{2}))?$/.exec(text.trim());
    if (!m || Number(m[1]) > 23 || Number(m[2] || 0) > 59) return null;
    return `${pad(Number(m[1]))}:${m[2] || "00"}`;
  }

  const state = new WeakMap(); // Textfeld -> { hidden, time }
  const limits = (input) => ({ min: fromIso(input.dataset.min), max: fromIso(input.dataset.max) });

  // Prüft die Eingabe und setzt den Wert für den Server. tidy: die Eingabe in die einheitliche Schreibweise bringen
  function check(input, tidy) {
    const { hidden, time } = state.get(input);
    const text = input.value.trim();
    let message = "";
    let iso = "";
    if (text) {
      const date = parseDate(text);
      const { min, max } = limits(input);
      if (!date) message = kcText("Bitte ein Datum eingeben, z. B. 17.12.2026.");
      else if (min && date < min) message = `${kcText("Frühestens")} ${show(min)}.`;
      else if (max && date > max) message = `${kcText("Spätestens")} ${show(max)}.`;
      else {
        iso = toIso(date);
        if (tidy) input.value = show(date);
      }
    } else if (tidy) input.value = "";
    input.setCustomValidity(message);
    if (!time) {
      hidden.value = iso;
      return;
    }
    const clock = time.value.trim() ? parseTime(time.value) : "";
    time.required = Boolean(text) || input.required;
    time.setCustomValidity(clock === null ? kcText("Bitte eine Uhrzeit eingeben, z. B. 07:30.") : "");
    if (clock && tidy) time.value = clock;
    hidden.value = iso && clock ? `${iso}T${clock}` : "";
  }

  // ---- Kalender: einer für alle Felder
  const cal = document.createElement("div");
  cal.id = "kc-kalender";
  cal.className = "calendar";
  cal.hidden = true;
  cal.setAttribute("role", "dialog");
  cal.setAttribute("aria-label", kcText("Datum wählen"));
  const monthName = new Intl.DateTimeFormat(lang, { month: "long", year: "numeric" });
  const weekName = new Intl.DateTimeFormat(lang, { weekday: "short" });
  const fullName = new Intl.DateTimeFormat(lang, { dateStyle: "full" });
  let field = null; // das Feld, zu dem der Kalender offen ist
  let cursor = null; // der Tag, auf dem die Tastatur steht
  let view = null; // erster Tag des gezeigten Monats

  const el = (tag, cls, text) => {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined) node.textContent = text;
    if (tag === "button") node.type = "button";
    return node;
  };
  const allowed = (date) => {
    const { min, max } = limits(field);
    return !(min && date < min) && !(max && date > max);
  };

  function render(focus) {
    const chosen = parseDate(field.value);
    const now = today();
    const first = new Date(view.getFullYear(), view.getMonth(), 1);
    const offset = (first.getDay() + 6) % 7; // die Woche beginnt am Montag
    const head = el("div", "cal-head");
    const back = el("button", "cal-nav", "‹");
    back.setAttribute("aria-label", kcText("Vorheriger Monat"));
    back.dataset.step = "-1";
    const next = el("button", "cal-nav", "›");
    next.setAttribute("aria-label", kcText("Nächster Monat"));
    next.dataset.step = "1";
    const title = el("p", "cal-title", monthName.format(first));
    title.setAttribute("aria-live", "polite");
    head.append(back, title, next);
    const grid = el("div", "cal-grid");
    for (let i = 0; i < 7; i += 1) {
      const name = el("span", "cal-week", weekName.format(new Date(2024, 0, 1 + i)).replace(".", "")); // 01.01.2024: Montag
      name.setAttribute("aria-hidden", "true");
      grid.append(name);
    }
    for (let i = 0; i < 42; i += 1) {
      const date = new Date(first.getFullYear(), first.getMonth(), 1 - offset + i);
      const day = el("button", "cal-day", String(date.getDate()));
      day.dataset.iso = toIso(date);
      day.setAttribute("aria-label", fullName.format(date));
      if (date.getMonth() !== first.getMonth()) day.classList.add("cal-out");
      if (date.getTime() === now.getTime()) day.classList.add("cal-today");
      if (chosen && date.getTime() === chosen.getTime()) {
        day.classList.add("cal-on");
        day.setAttribute("aria-pressed", "true");
      }
      day.disabled = !allowed(date);
      day.tabIndex = date.getTime() === cursor.getTime() ? 0 : -1;
      grid.append(day);
    }
    const foot = el("div", "cal-foot");
    const jump = el("button", "cal-link", kcText("Heute"));
    jump.dataset.iso = toIso(now);
    jump.disabled = !allowed(now);
    foot.append(jump);
    if (!field.required) {
      const clear = el("button", "cal-link", kcText("Leeren"));
      clear.dataset.clear = "1";
      foot.append(clear);
    }
    cal.replaceChildren(head, grid, foot);
    if (focus) cal.querySelector('.cal-day[tabindex="0"]')?.focus();
  }

  function place() {
    if (!field) return;
    if (!field.isConnected) return close();
    const rect = field.getBoundingClientRect();
    const width = cal.offsetWidth;
    const height = cal.offsetHeight;
    const below = window.innerHeight - rect.bottom - 12;
    const above = rect.top - 12;
    const up = below < height && above > below;
    cal.style.left = Math.max(8, Math.min(rect.left, window.innerWidth - 8 - width)) + "px";
    cal.style.top = up ? "" : rect.bottom + 4 + "px";
    cal.style.bottom = up ? window.innerHeight - rect.top + 4 + "px" : "";
    cal.toggleAttribute("data-up", up);
  }

  function open(input, focus) {
    if (input.disabled || input.readOnly) return;
    if (field === input && !focus) return;
    field = input;
    cursor = parseDate(input.value) || today();
    view = new Date(cursor.getFullYear(), cursor.getMonth(), 1);
    const host = input.closest("dialog") || document.body; // ein offener Dialog liegt über allem anderen
    if (cal.parentNode !== host) host.append(cal);
    render(false);
    cal.hidden = false;
    input.setAttribute("aria-expanded", "true");
    place();
    if (focus) cal.querySelector('.cal-day[tabindex="0"]')?.focus();
  }

  function close(back) {
    if (!field) return;
    const input = field;
    field = null;
    cal.hidden = true;
    input.setAttribute("aria-expanded", "false");
    if (back) input.focus();
  }

  function pick(text) {
    const input = field;
    input.value = text;
    check(input, true);
    close(true);
    input.dispatchEvent(new Event("change", { bubbles: true }));
  }

  // den Zeiger der Tastatur setzen; liegt der Tag in einem anderen Monat, wechselt die Ansicht mit
  function move(date) {
    cursor = date;
    view = new Date(date.getFullYear(), date.getMonth(), 1);
    render(true);
  }

  cal.addEventListener("click", (event) => {
    const target = event.target.closest("button");
    if (!target || !field) return;
    if (target.dataset.step) {
      view = new Date(view.getFullYear(), view.getMonth() + Number(target.dataset.step), 1);
      cursor = new Date(view);
      render(false);
      cal.querySelector(`.cal-nav[data-step="${target.dataset.step}"]`).focus();
    } else if (target.dataset.clear) pick("");
    else if (target.dataset.iso) pick(show(fromIso(target.dataset.iso)));
  });
  cal.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      return close(true);
    }
    if (!event.target.classList.contains("cal-day")) return;
    const days = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 }[event.key];
    const weekday = (cursor.getDay() + 6) % 7;
    let to = null;
    if (days) to = new Date(cursor.getFullYear(), cursor.getMonth(), cursor.getDate() + days);
    else if (event.key === "Home") to = new Date(cursor.getFullYear(), cursor.getMonth(), cursor.getDate() - weekday);
    else if (event.key === "End") to = new Date(cursor.getFullYear(), cursor.getMonth(), cursor.getDate() + 6 - weekday);
    else if (event.key === "PageUp" || event.key === "PageDown") {
      const month = cursor.getMonth() + (event.key === "PageUp" ? -1 : 1);
      const last = new Date(cursor.getFullYear(), month + 1, 0).getDate(); // der 31. bleibt im Zielmonat (30., 28.)
      to = new Date(cursor.getFullYear(), month, Math.min(cursor.getDate(), last));
    }
    if (!to) return;
    event.preventDefault();
    move(to);
  });
  document.addEventListener("pointerdown", (event) => {
    if (field && !cal.contains(event.target) && event.target !== field) close();
  }, true);
  document.addEventListener("focusin", (event) => {
    if (field && !cal.contains(event.target) && event.target !== field) close();
  });
  window.addEventListener("resize", place);
  window.addEventListener("scroll", (event) => { if (event.target !== cal) place(); }, true);

  // ---- Felder umstellen
  function enhance(input) {
    const withTime = input.type === "datetime-local";
    const start = input.getAttribute("value") || input.value || "";
    const hidden = document.createElement("input");
    hidden.type = "hidden";
    hidden.name = input.name;
    for (const edge of ["min", "max"]) {
      if (input.getAttribute(edge)) input.dataset[edge] = input.getAttribute(edge);
      input.removeAttribute(edge);
    }
    input.removeAttribute("name");
    input.type = "text";
    input.classList.add("date-input");
    input.placeholder = kcText("TT.MM.JJJJ");
    input.maxLength = 10;
    input.size = 12;
    input.autocomplete = "off";
    input.setAttribute("inputmode", "numeric");
    input.setAttribute("aria-haspopup", "dialog");
    input.setAttribute("aria-expanded", "false");
    const date = fromIso(start);
    input.value = date ? show(date) : "";
    let time = null;
    if (withTime) {
      time = el("input", "input time-input");
      time.placeholder = kcText("HH:MM");
      time.maxLength = 5;
      time.autocomplete = "off";
      time.setAttribute("inputmode", "numeric");
      time.setAttribute("aria-label", kcText("Uhrzeit"));
      time.value = (/T(\d{2}:\d{2})/.exec(start) || [])[1] || "";
      const row = el("div", "date-row");
      input.before(row);
      row.append(input, time);
      row.after(hidden);
      time.addEventListener("input", () => check(input, false));
      time.addEventListener("change", () => check(input, true));
    } else input.after(hidden);
    state.set(input, { hidden, time });
    check(input, false);
    input.addEventListener("input", () => {
      check(input, false);
      const typed = parseDate(input.value);
      if (field === input && typed) {
        cursor = typed;
        view = new Date(typed.getFullYear(), typed.getMonth(), 1);
        render(false);
      }
    });
    input.addEventListener("change", () => check(input, true));
    input.addEventListener("click", () => open(input, false));
    input.addEventListener("keydown", (event) => {
      if (event.key === "ArrowDown") {
        event.preventDefault();
        open(input, true);
      } else if (event.key === "Escape" && field === input) {
        event.preventDefault();
        event.stopPropagation();
        close();
      }
    });
  }

  function enhanceTime(input) {
    input.type = "text";
    input.classList.add("time-input");
    input.placeholder = kcText("HH:MM");
    input.maxLength = 5;
    input.autocomplete = "off";
    input.setAttribute("inputmode", "numeric");
    const tidy = (write) => {
      const clock = input.value.trim() ? parseTime(input.value) : "";
      input.setCustomValidity(clock === null ? kcText("Bitte eine Uhrzeit eingeben, z. B. 07:30.") : "");
      if (clock && write) input.value = clock;
    };
    input.addEventListener("input", () => tidy(false));
    input.addEventListener("change", () => tidy(true));
  }

  function scan(root) {
    const found = root.matches?.("input") ? [root] : [...root.querySelectorAll('input[type="date"], input[type="datetime-local"], input[type="time"]')];
    for (const input of found) {
      if (input.type === "time") enhanceTime(input);
      else if (input.type === "date" || input.type === "datetime-local") enhance(input);
    }
  }
  window.kcDatumsfelder = scan;
  document.addEventListener("DOMContentLoaded", () => {
    scan(document);
    new MutationObserver((list) => {
      for (const change of list) for (const node of change.addedNodes) if (node.nodeType === 1 && !cal.contains(node)) scan(node);
    }).observe(document.body, { childList: true, subtree: true });
  });
})();

// Haken nach dem Bestätigen (C-201). Ein Formular mit data-haken merkt beim Absenden vor, dass auf der nächsten
// Seite der Haken einmal gezeichnet wird: jeder .tick der Seite, dazu einer vor der Erfolgsmeldung. Ohne den Vermerk
// stehen die Haken still (was beim Laden schon dasteht, bewegt sich nicht).
(() => {
  const KEY = "kcHaken";
  const FRESH_MS = 15000; // älter: die Bestätigung kam nie an, der Vermerk verfällt
  const NS = "http://www.w3.org/2000/svg";
  const tick = () => {
    const svg = document.createElementNS(NS, "svg");
    svg.setAttribute("class", "tick");
    svg.setAttribute("viewBox", "0 0 16 16");
    svg.setAttribute("aria-hidden", "true");
    const path = document.createElementNS(NS, "path");
    path.setAttribute("d", "M3 8.5l3.2 3.2L13 4.8");
    path.setAttribute("pathLength", "1");
    svg.append(path);
    return svg;
  };
  document.addEventListener("submit", (event) => {
    const marked = event.target.closest?.("[data-haken]") || event.submitter?.closest("[data-haken]");
    if (!marked || event.defaultPrevented) return;
    try {
      sessionStorage.setItem(KEY, String(Date.now()));
    } catch {
      // ohne Speicher steht der Haken still
    }
  });
  document.addEventListener("DOMContentLoaded", () => {
    let noted = 0;
    try {
      noted = Number(sessionStorage.getItem(KEY)) || 0;
      sessionStorage.removeItem(KEY);
    } catch {
      return;
    }
    if (Date.now() - noted > FRESH_MS) return;
    const notice = document.querySelector(".notice-ok");
    if (notice && !notice.querySelector(".tick")) notice.prepend(tick(), " ");
    document.querySelectorAll(".tick:not(.tick-still)").forEach((el) => el.classList.add("tick-draw"));
  });
})();

// Vergleich einer Antwort mit dem Wert einer Bedingung, wie app/conditions.py (met, ohne Zahlenvergleich bei
// „ist“): ohne Groß und Klein, ohne doppelte Leerzeichen; leer erfüllt nur „ist nicht“ und „ist Nein“
const KC_ISO_DAY = /^\d{4}-\d{2}-\d{2}$/;

// Der Wert eines Datumsfelds für den Server (JJJJ-MM-TT): Das eigene Datumsfeld (C-206) zeigt TT.MM.JJJJ und führt
// ihn in einem versteckten Feld gleich dahinter; ohne Umstellung trägt ihn das Feld selbst.
function kcDateValue(input) {
  const next = input.nextElementSibling;
  return next && next.type === "hidden" ? next.value : input.value;
}

function kcMet(actual, op, value) {
  const fold = (text) => String(text ?? "").toUpperCase().toLowerCase();
  const norm = (text) => fold(text).split(/\s+/).filter(Boolean).join(" ");
  if (op === "ja" || op === "nein") return (actual === "ja") === (op === "ja");
  if (Array.isArray(actual)) {
    return ["ist", "nicht", "enthaelt"].includes(op) && actual.some((v) => norm(v) === norm(value)) === (op !== "nicht");
  }
  if (op === "ab" || op === "unter") {
    // ein Datum (JJJJ-MM-TT) vergleicht nach Tagen: So geschrieben ordnen sie sich wie Text
    if (KC_ISO_DAY.test(actual) && KC_ISO_DAY.test(value)) return (actual >= value) === (op === "ab");
    return actual !== "" && !Number.isNaN(Number(actual)) && (Number(actual) >= Number(value)) === (op === "ab");
  }
  if (op === "enthaelt") return fold(actual).includes(fold(value));
  return (norm(actual) === norm(value)) === (op === "ist");
}

document.addEventListener("alpine:init", () => {
  // Verwaltung: Verbindung mit den eingegebenen Werten prüfen, ohne zu speichern
  // Verwaltung › Übersicht: Stand der verbundenen Dienste nachladen (die Seite wartet nicht auf die Prüfungen);
  // ready: der Server hatte schon einen frischen Stand eingesetzt
  Alpine.data("kcServices", (url, ready) => ({
    busy: !ready,
    failed: false,
    init() {
      if (!ready) this.load(false);
    },
    async load(fresh) {
      this.busy = true;
      this.failed = false;
      try {
        const response = await fetch(url + (fresh ? "?neu=1" : ""), { headers: { Accept: "text/html" } });
        if (!response.ok) throw new Error(String(response.status));
        const body = this.$refs.body;
        body.innerHTML = await response.text();
        body.classList.remove("reveal"); // der Stand blendet ein, statt den Platzhalter hart zu ersetzen
        void body.offsetWidth;
        body.classList.add("reveal");
      } catch (error) {
        this.failed = true;
      } finally {
        this.busy = false;
      }
    },
  }));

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
        this.checks = response.ok ? data.checks : [{ label: kcText("Prüfung"), ok: false, message: data.detail || kcText("fehlgeschlagen") }];
      } catch (error) {
        this.checks = [{ label: kcText("Prüfung"), ok: false, message: kcText("Keine Antwort von der Anwendung.") }];
      } finally {
        this.busy = false;
      }
    },
  }));

  // Verwaltung: E-Mail-Vorlage bearbeiten (C-100). Platzhalter an der Schreibmarke einfügen; die Vorschau mit
  // Beispielwerten rechnet der Server nach jeder Eingabe neu, damit sie dem Versand genau entspricht.
  // Verwaltung › E-Mail-Vorlagen: Text direkt in der Mail bearbeiten (C-173). Die Mail steht in einem Rahmen ohne
  // Skripte (app/mailhtml.py, editor); gelesen wird daraus nur Text mit Auszeichnung (**fett**, *kursiv*, „- “),
  // nie HTML. Darunter der Schluss für alle E-Mails (C-174), als reiner Text bearbeitbar (plaintext-only).
  Alpine.data("kcMailTemplate", (url) => ({
    error: "",
    last: null, // zuletzt gewähltes Feld: der Betreff oder (null) die Mail
    timer: null,
    round: 0,
    mode: "edit",
    doc() {
      return this.$refs.editor.contentDocument;
    },
    root() {
      return this.doc()?.getElementById("kc-edit");
    },
    footerRoot() {
      return this.doc()?.getElementById("kc-footer");
    },
    setup() {
      const doc = this.doc();
      const root = this.root();
      if (!root) return;
      doc.execCommand("defaultParagraphSeparator", false, "p");
      doc.execCommand("styleWithCSS", false, false);
      root.addEventListener("input", () => this.changed());
      root.addEventListener("focus", () => { this.last = null; });
      root.addEventListener("paste", (event) => { // nur Text, nie fremdes HTML
        event.preventDefault();
        doc.execCommand("insertText", false, event.clipboardData.getData("text/plain"));
      });
      root.addEventListener("drop", (event) => event.preventDefault());
      const footer = this.footerRoot();
      if (footer) { // Platzhalter und Formatierung gehen in den Text, nicht in den Schluss
        footer.addEventListener("input", () => {
          if (!footer.innerText.trim()) footer.textContent = ""; // leer: Hinweis „Kein Schluss“ zeigen
          this.changed();
        });
        footer.addEventListener("focus", () => { this.last = null; });
        footer.addEventListener("drop", (event) => event.preventDefault());
      }
      this.fit(this.$refs.editor);
    },
    show(mode) {
      this.mode = mode;
      this.$nextTick(() => this.fit(mode === "edit" ? this.$refs.editor : this.$refs.outHtml));
    },
    focusEditor() {
      const doc = this.doc();
      const root = this.root();
      this.$refs.editor.contentWindow.focus();
      const selection = doc.getSelection();
      if (!selection.rangeCount || !root.contains(selection.anchorNode)) {
        root.focus();
        const range = doc.createRange();
        range.selectNodeContents(root.lastElementChild || root);
        range.collapse(false);
        selection.removeAllRanges();
        selection.addRange(range);
      }
    },
    format(command) {
      if (!this.root()) return;
      this.focusEditor();
      this.doc().execCommand(command, false, null);
      this.changed();
    },
    insert(name) {
      const match = /^\{([A-Za-z_]+)\}$/.exec(name);
      if (!match) return;
      if (this.last || !this.root()) { // im Betreff wie bisher als Text
        const field = this.last || this.$refs.subject;
        const start = field.selectionStart ?? field.value.length;
        field.setRangeText(name, start, field.selectionEnd ?? start, "end");
        field.focus();
        this.changed();
        return;
      }
      // Marke selbst einsetzen: execCommand("insertHTML") macht daraus in Chrome mal Text, mal einen Absatz
      this.focusEditor();
      const doc = this.doc();
      const selection = doc.getSelection();
      const range = selection.getRangeAt(0);
      range.deleteContents();
      const chip = doc.createElement("span");
      chip.className = "kc-ph";
      chip.contentEditable = "false";
      chip.dataset.ph = match[1];
      chip.textContent = name;
      const caret = doc.createTextNode("\u200b"); // dahinter Platz für die Schreibmarke
      range.insertNode(caret);
      range.insertNode(chip);
      range.setStartAfter(caret);
      range.collapse(true);
      selection.removeAllRanges();
      selection.addRange(range);
      this.changed();
    },
    blocks() {
      // Inhalt der Mail als Blöcke: [Element oder null, Text mit Auszeichnung]
      const escape = (value) => value.replace(/\\/g, "\\\\").replace(/\*/g, "\\*");
      const wrap = (value, mark) => value.split("\n").map((line) => {
        const core = line.trim();
        return core ? `${line.match(/^\s*/)[0]}${mark}${core}${mark}${line.match(/\s*$/)[0]}` : line;
      }).join("\n");
      const list = (element) => [...element.children].filter((item) => item.tagName === "LI")
        .map((item) => inline(item).replace(/\s*\n\s*/g, " ").trim()).filter(Boolean)
        .map((line) => `\u0001${line}`).join("\n"); // Zeile einer Liste; wird unten zu „- “
      const inline = (node) => {
        let out = "";
        for (const child of node.childNodes) {
          if (child.nodeType === Node.TEXT_NODE) out += escape(child.nodeValue.replace(/\u00a0/g, " ").replace(/\u200b/g, ""));
          else if (child.nodeType !== Node.ELEMENT_NODE) continue;
          else if (child.dataset.ph) out += `{${child.dataset.ph}}`;
          else if (child.tagName === "BR") out += "\n";
          else if (child.tagName === "B" || child.tagName === "STRONG") out += wrap(inline(child), "**");
          else if (child.tagName === "I" || child.tagName === "EM") out += wrap(inline(child), "*");
          else if (child.tagName === "UL" || child.tagName === "OL") out += `\n${list(child)}\n`;
          else if (["P", "DIV", "LI", "H1", "H2", "H3", "BLOCKQUOTE"].includes(child.tagName)) out += `\n${inline(child)}\n`;
          else out += inline(child);
        }
        return out;
      };
      // getipptes „- “ am Zeilenanfang bleibt Text (\-), nur Listen werden Aufzählung
      const tidy = (value) => value.split("\n").map((line) => line.replace(/\s+$/, ""))
        .map((line) => (line.startsWith("- ") ? `\\${line}` : line).replace(/^\s*\u0001/, "- "))
        .join("\n").replace(/\n{2,}/g, "\n").trim();
      // Blöcke einsammeln; Chrome schachtelt beim Bearbeiten auch Listen und Absätze in einen Absatz (<p><ul>…</ul><p>)
      const BLOCKS = ["P", "DIV", "UL", "OL", "H1", "H2", "H3", "BLOCKQUOTE"];
      const isBlock = (node) => node.nodeType === Node.ELEMENT_NODE && BLOCKS.includes(node.tagName);
      const out = [];
      const add = (element, value) => { if (tidy(value)) out.push([element, tidy(value)]); };
      const collect = (container) => {
        let loose = [];
        const flush = () => { if (loose.length) add(null, inline({ childNodes: loose })); loose = []; };
        for (const child of container.childNodes) {
          if (!isBlock(child)) { loose.push(child); continue; }
          flush();
          if (child.tagName === "UL" || child.tagName === "OL") add(child, list(child));
          else if ([...child.childNodes].some(isBlock)) collect(child);
          else add(child, inline(child));
        }
        flush();
      };
      collect(this.root());
      return out;
    },
    sync() {
      if (!this.root()) return;
      this.$refs.body.value = this.blocks().map(([, value]) => value).join("\n\n");
      const footer = this.footerRoot();
      if (footer) this.$refs.footer.value = footer.innerText.replace(/\u200b/g, "").replace(/\u00a0/g, " ")
        .split("\n").map((line) => line.trim()).filter(Boolean).join("\n");
    },
    changed() {
      this.sync();
      this.fit(this.$refs.editor);
      clearTimeout(this.timer);
      this.timer = setTimeout(() => this.refresh(), 300);
    },
    async refresh() {
      const round = ++this.round;
      let data = null;
      try {
        const response = await fetch(url, {
          method: "POST",
          headers: { "X-CSRF-Token": document.querySelector('meta[name="csrf-token"]').content },
          body: new FormData(this.$refs.form),
        });
        data = await response.json();
        if (!response.ok) data = { error: data.detail || kcText("Keine Antwort von der Anwendung.") };
      } catch (error) {
        data = { error: kcText("Keine Antwort von der Anwendung.") };
      }
      if (round !== this.round) return; // eine neuere Eingabe ist schon unterwegs
      this.error = data.error || "";
      if (!data.error) {
        this.$refs.outSubject.textContent = data.subject;
        this.$refs.outHtml.srcdoc = data.html; // die E-Mail, wie sie hinausgeht (C-172)
        // Überschrift und Schaltfläche zeigen sich schon beim Schreiben (Rollen aus app/mailhtml.py, roles)
        if (this.root()) this.blocks().forEach(([element], index) => {
          if (!element) return;
          element.classList.toggle("kc-h", data.roles[index] === "h");
          element.classList.toggle("kc-btn", data.roles[index] === "btn");
        });
      }
    },
    fit(frame) {
      // Rahmen so hoch wie die E-Mail; lesbar, weil der Rahmen dieselbe Herkunft hat (ohne Skripte in der E-Mail)
      // (die Höhe des Inhalts; scrollHeight des Dokuments ist nie kleiner als der Rahmen)
      const body = frame?.contentDocument?.body;
      if (body && frame.offsetParent) frame.style.height = `${Math.ceil(body.getBoundingClientRect().height) + 2}px`;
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

  // Bereiche: Dokument zum Verknüpfen suchen und wählen. Beim Tippen holt das Feld Vorschläge (nur was man selbst
  // finden darf); gewählt wird mit der Maus oder mit Pfeiltasten und Enter. Die Nummer des gewählten Dokuments geht
  // als document_id mit; wer danach weitertippt, wählt neu.
  Alpine.data("kcDocPick", (url) => ({
    q: "",
    items: [],
    more: false,
    empty: false,
    open: false,
    active: -1,
    chosen: null,
    timer: null,
    seq: 0,
    typed() {
      this.chosen = null;
      clearTimeout(this.timer);
      const q = this.q.trim();
      if (q.length < 2) {
        this.items = [];
        this.more = this.empty = this.open = false;
        return;
      }
      this.timer = setTimeout(() => this.load(q), 180);
    },
    async load(q) {
      const mine = ++this.seq;
      try {
        const response = await fetch(url + (url.includes("?") ? "&" : "?") + "q=" + encodeURIComponent(q), { headers: { Accept: "application/json" } });
        if (!response.ok) return;
        const data = await response.json();
        if (mine !== this.seq) return; // eine neuere Eingabe ist schon unterwegs
        this.items = data.items || [];
        this.more = Boolean(data.more);
        this.empty = this.items.length === 0;
        this.active = this.items.length ? 0 : -1;
        this.open = true;
      } catch (error) {
        // ohne Vorschläge gilt der eingegebene Name
      }
    },
    move(step) {
      if (!this.items.length) return;
      this.open = true;
      this.active = (this.active + step + this.items.length) % this.items.length;
      this.$nextTick(() => {
        const row = this.$root.querySelector('[role="option"][aria-selected="true"]');
        if (row) row.scrollIntoView({ block: "nearest" });
      });
    },
    enter(event) {
      if (this.open && this.active >= 0 && !this.chosen) {
        event.preventDefault(); // Enter wählt den markierten Vorschlag; ein zweites Enter verknüpft
        this.choose(this.items[this.active]);
      }
    },
    choose(item) {
      this.chosen = item;
      this.q = item.filename;
      this.open = false;
    },
  }));

  // Verwaltung › Design: Vorschau der Farben. Die Schrift auf der Schaltfläche folgt der Regel aus app/design.py:
  // dunkel, wenn weiße Schrift auf der Farbe nicht lesbar wäre.
  Alpine.data("kcDesign", (accent, button, sidebar) => ({
    accent,
    button,
    sidebar,
    get fill() {
      return /^#[0-9a-f]{6}$/i.test(this.button) ? this.button : this.accent;
    },
    get onFill() {
      const [r, g, b] = [1, 3, 5]
        .map((at) => parseInt(this.fill.slice(at, at + 2), 16) / 255)
        .map((c) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
      return 1.05 / (0.2126 * r + 0.7152 * g + 0.0722 * b + 0.05) < 3 ? "#0f172a" : "#ffffff";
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

  // Passkeys und Sicherheitsschlüssel (WebAuthn): Aufgabe vom Server holen, den Schlüssel fragen, seine Antwort im
  // Formular absenden. Der Server liefert Binärwerte als base64url; der Browser will sie als Bytes.
  Alpine.data("kcPasskey", () => ({
    available: Boolean(window.isSecureContext && window.PublicKeyCredential && navigator.credentials),
    busy: false,
    error: "", // abbruch, vorhanden, adresse, fehler: die Seite zeigt den passenden Satz
    async run(kind, url, body = {}) {
      const bytes = (text) => Uint8Array.from(atob(text.replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0));
      const text = (buffer) =>
        btoa(String.fromCharCode(...new Uint8Array(buffer))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
      const token = document.querySelector('meta[name="csrf-token"]');
      this.error = "";
      this.busy = true;
      try {
        const response = await fetch(url, {
          method: "POST",
          headers: { "Content-Type": "application/json", ...(token ? { "X-CSRF-Token": token.content } : {}) },
          body: JSON.stringify(body),
        });
        if (!response.ok) {
          // der Server nennt den Grund, wenn er die Aufgabe nicht herausgibt: kennwort, gesperrt
          const why = await response.json().catch(() => ({}));
          const refused = new Error("server");
          refused.name = `server-${why.grund || ""}`;
          throw refused;
        }
        const options = await response.json();
        options.challenge = bytes(options.challenge);
        if (options.user) options.user.id = bytes(options.user.id);
        for (const list of [options.excludeCredentials, options.allowCredentials])
          for (const item of list || []) item.id = bytes(item.id);
        const found =
          kind === "create"
            ? await navigator.credentials.create({ publicKey: options })
            : await navigator.credentials.get({ publicKey: options });
        const answer = found.response;
        const fields = { clientDataJSON: text(answer.clientDataJSON) };
        if (kind === "create") {
          fields.attestationObject = text(answer.attestationObject);
          fields.transports = answer.getTransports ? answer.getTransports() : [];
        } else {
          fields.authenticatorData = text(answer.authenticatorData);
          fields.signature = text(answer.signature);
          if (answer.userHandle) fields.userHandle = text(answer.userHandle);
        }
        this.$refs.credential.value = JSON.stringify({
          id: found.id,
          rawId: text(found.rawId),
          type: found.type,
          response: fields,
          authenticatorAttachment: found.authenticatorAttachment || null,
          clientExtensionResults: found.getClientExtensionResults ? found.getClientExtensionResults() : {},
        });
        this.$refs.form.submit();
      } catch (problem) {
        const kinds = {
          NotAllowedError: "abbruch",
          AbortError: "abbruch",
          InvalidStateError: "vorhanden",
          SecurityError: "adresse",
          "server-kennwort": "kennwort",
          "server-gesperrt": "gesperrt",
        };
        this.error = kinds[problem.name] || "fehler";
        this.busy = false;
      }
    },
  }));

  // Benutzerliste (Verwaltung): Suche und Filter nach Quelle über die Zeilen der Seite. Beides steht in der Adresse,
  // damit die Liste nach dem Speichern einer Zeile so gefiltert zurückkommt (_users_back in admin_pages.py).
  Alpine.data("kcUsers", (q, source) => {
    let rows = [];
    return {
      q,
      source,
      shown: 0,
      total: 0,
      init() {
        rows = [...this.$root.querySelectorAll("[data-konto]")];
        this.total = rows.length;
        this.$watch("q", () => this.update());
        this.$watch("source", () => this.update());
        this.update();
      },
      get words() {
        return this.q.toLowerCase().split(/\s+/).filter(Boolean);
      },
      show(row) {
        const text = row.dataset.text;
        return (!this.source || row.dataset.quelle === this.source) && this.words.every((word) => text.includes(word));
      },
      update() {
        this.shown = rows.filter((row) => this.show(row)).length;
        const url = new URL(window.location.href);
        for (const [key, value] of [["q", this.q.trim()], ["quelle", this.source]]) {
          if (value) url.searchParams.set(key, value);
          else url.searchParams.delete(key);
        }
        window.history.replaceState(window.history.state, "", url);
      },
    };
  });

  // Telefonliste: Suche über die geladenen Zeilen, Details zum gewählten Eintrag
  // live: Stand der Liste (stamp) und ob ein Abgleich läuft. Die Seite fragt nach und lädt Kopfzeile und Liste neu,
  // sobald sich der Stand ändert: nach einem Abgleich oder wenn jemand einen Eintrag von Hand ändert.
  Alpine.data("kcPhones", (selected, q, live = {}) => ({
    sel: selected,
    q,
    byId: {},
    order: [],
    running: Boolean(live.running),
    stamp: live.stamp,
    // Status aus Teams je Eintrag: { Nummer: { s: Art, t: Text } }; leer, wenn abgeschaltet
    pres: {},
    presAt: 0,
    init() {
      this.load();
      if (!this.match(this.sel)) this.pickFirst();
      this.$watch("q", () => this.pickFirst());
      if (this.stamp !== undefined) this.watch();
      if (live.presence) this.watchPresence();
    },
    // Der Status wechselt oft und wird nirgends gespeichert: nachfragen, solange die Seite zu sehen ist
    watchPresence() {
      const due = () => !document.hidden && Date.now() - this.presAt >= 55000;
      this.loadPresence();
      setInterval(() => due() && this.loadPresence(), 60000);
      document.addEventListener("visibilitychange", () => due() && this.loadPresence());
    },
    async loadPresence() {
      this.presAt = Date.now();
      try {
        const answer = await fetch("/telefonliste/status", { headers: { Accept: "application/json" } });
        if (answer.ok) this.pres = (await answer.json()).status || {};
      } catch (e) {
        /* keine Verbindung: beim nächsten Mal wieder */
      }
    },
    presKind(id) {
      const kinds = {
        frei: "presence-frei",
        abwesend: "presence-abwesend",
        beschaeftigt: "presence-beschaeftigt",
        nicht_stoeren: "presence-nicht-stoeren",
        offline: "presence-offline",
      };
      return (this.pres[id] && kinds[this.pres[id].s]) || "";
    },
    presText(id) {
      return this.pres[id] ? this.pres[id].t : "";
    },
    // beim Suchen ist der erste Treffer gewählt (in der Reihenfolge der Liste)
    pickFirst() {
      if (!this.words.length) return;
      const hit = this.order.find((id) => this.match(id));
      if (hit !== undefined) this.sel = hit;
    },
    load() {
      const rows = {};
      const order = [];
      for (const row of JSON.parse(document.getElementById("phone-data").textContent)) {
        rows[row.id] = row;
        order.push(row.id);
      }
      this.byId = rows;
      this.order = order;
      if (!(this.sel in rows)) this.sel = Number(Object.keys(rows)[0]) || null;
    },
    watch() {
      setTimeout(
        async () => {
          if (!document.hidden) await this.check();
          this.watch();
        },
        this.running ? 3000 : 30000,
      );
    },
    async check() {
      try {
        const answer = await fetch("/telefonliste/stand", { headers: { Accept: "application/json" } });
        if (!answer.ok) return;
        const state = await answer.json();
        if (state.stamp !== this.stamp) await this.refresh();
        this.stamp = state.stamp;
        this.running = state.running;
      } catch (e) {
        /* keine Verbindung: beim nächsten Mal wieder */
      }
    },
    // Kopfzeile, Liste und Daten aus der neu geladenen Seite übernehmen; Suche und Auswahl bleiben
    async refresh() {
      const url = new URL(window.location.href);
      if (this.sel) url.searchParams.set("eintrag", this.sel);
      const answer = await fetch(url, { headers: { Accept: "text/html" } });
      if (!answer.ok) return;
      const page = new DOMParser().parseFromString(await answer.text(), "text/html");
      for (const id of ["phone-status", "phone-data", "phone-list"]) {
        const fresh = page.getElementById(id);
        const old = document.getElementById(id);
        if (fresh && old) old.replaceWith(fresh);
      }
      this.load();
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

  // Verwaltung › Telefonliste: Spalten der Liste wählen und ordnen. Gewählte stehen in ihrer Reihenfolge oben;
  // entspricht die Auswahl der Vorgabe, bleibt die Einstellung leer.
  Alpine.data("kcColumns", (all, chosen, standard) => ({
    items: [
      ...chosen.map((key) => ({ ...all.find((c) => c.key === key), on: true })),
      ...all.filter((c) => !chosen.includes(c.key)).map((c) => ({ ...c, on: false })),
    ],
    get value() {
      const keys = this.items.filter((c) => c.on || c.key === "name").map((c) => c.key).join(",");
      return keys === standard.join(",") ? "" : keys;
    },
    move(index, step) {
      const target = index + step;
      if (target < 0 || target >= this.items.length) return;
      const [item] = this.items.splice(index, 1);
      this.items.splice(target, 0, item);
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

  // Dateneigentümer: Suche über die geladenen Orte (je Ort ein Block mit dem Suchtext in data-text)
  Alpine.data("kcOwners", (q) => ({
    q,
    get words() {
      return this.q
        .toLowerCase()
        .split(/\s+/)
        .map((word) => (/^[\d+()\/-]+$/.test(word) ? word.replace(/\D/g, "") : word))
        .filter(Boolean);
    },
    hit(el) {
      const text = el.dataset.text || "";
      return this.words.every((word) => text.includes(word));
    },
    get none() {
      const rows = [...this.$root.querySelectorAll("[data-text]")];
      return rows.length > 0 && !rows.some((el) => this.hit(el));
    },
  }));

  // Dateneigentümer eintragen: Zeilen für die Personen. Das Namensfeld hat die Vorschlagsliste (data-suggest); hier
  // steht nur, was eine Wahl auslöst.
  // Organisationseinheiten des Verzeichnisses als Baum zum Ankreuzen (Anbindungen › Berechtigungsgruppen).
  // source: id des <script> mit den Einheiten (dn, key, name, depth, parent, children), chosen: gewählte (key),
  // switchId: id des Kästchens „Untergeordnete einschließen“. Mit ihm gilt eine gewählte Einheit für alles
  // darunter: Die untergeordneten sind angekreuzt, gesperrt und werden nicht mitgeschickt.
  Alpine.data("kcUnitTree", (source, chosen, switchId) => ({
    units: [],
    byKey: {},
    picked: {},
    open: {},
    subtree: true,
    init() {
      this.units = JSON.parse(document.getElementById(source).textContent);
      for (const unit of this.units) this.byKey[unit.key] = unit;
      for (const key of chosen) {
        this.picked[key] = true;
        for (let up = this.byKey[key]; up && up.parent; up = this.byKey[up.parent]) this.open[up.parent] = true;
      }
      const roots = this.units.filter((unit) => !unit.parent);
      if (roots.length === 1) this.open[roots[0].key] = true;
      const box = document.getElementById(switchId);
      if (box) {
        this.subtree = box.checked;
        box.addEventListener("change", () => (this.subtree = box.checked));
      }
    },
    visible() {
      return this.units.filter((unit) => {
        for (let up = unit.parent; up; up = this.byKey[up].parent) if (!this.open[up]) return false;
        return true;
      });
    },
    // eine übergeordnete Einheit ist gewählt und schließt diese ein
    inherited(unit) {
      if (!this.subtree) return false;
      for (let up = unit.parent; up; up = this.byKey[up].parent) if (this.picked[up]) return true;
      return false;
    },
    // so viele untergeordnete Einheiten sind selbst gewählt (damit ein zugeklappter Zweig sie nicht versteckt)
    below(unit) {
      return this.units.filter((other) => {
        if (!this.picked[other.key]) return false;
        for (let up = other.parent; up; up = this.byKey[up].parent) if (up === unit.key) return true;
        return false;
      }).length;
    },
  }));

  // Gruppen im Antrag (Berechtigungsanträge › Neuer Antrag): Suche über alle Gruppen und Zähler der gewählten.
  // Die Gruppen stehen in aufklappbaren Organisationseinheiten ([data-node]); beim Suchen klappen die mit Treffer
  // auf, die ohne verschwinden, danach steht alles wie zuvor. Jede Einheit nennt, wie viele darin gewählt sind.
  // Kopf des Berechtigungsantrags (C-164): Jede Wahl (neuer Benutzer, andere Person, Art, „Rechte wie“) lädt die
  // Gruppen darunter neu, damit dort nie die Liste einer anderen Person steht. Die Angaben zur neuen Person ändern
  // die Liste nicht und laden nichts.
  Alpine.data("kcRequestHead", (art, neu) => ({
    art,
    neu, // "1": neuer Benutzer, "": vorhandener
    get isNew() {
      return this.neu === "1";
    },
    reload() {
      // erst danach: Die Vorschlagsliste trägt die Nummer der Person nach change ein, Alpine sperrt die Felder
      setTimeout(() => this.$root.submit(), 0);
    },
  }));

  Alpine.data("kcGroupPick", () => ({
    q: "",
    picked: 0,
    // Neuer Benutzer: Die Angaben stehen im Kopf und gehen so mit, wie sie beim Absenden dort stehen
    carry(event) {
      const head = document.getElementById("pa-kopf");
      for (const hidden of this.$root.querySelectorAll("input[data-from]")) {
        const source = head && head.elements[hidden.dataset.from];
        if (!source) continue;
        if (source instanceof RadioNodeList) hidden.value = source.value; // Ja oder Nein
        else if (source.type === "checkbox") hidden.value = source.checked ? "1" : "";
        else if (!source.reportValidity()) return event.preventDefault();
        else hidden.value = source.value;
      }
    },
    init() {
      this.count();
      this.$watch("q", () => this.filter());
    },
    filter() {
      const needle = this.q.trim().toLowerCase();
      for (const label of this.$root.querySelectorAll("label[data-text]")) {
        label.style.display = !needle || label.dataset.text.includes(needle) ? "" : "none";
      }
      for (const node of this.$root.querySelectorAll("[data-node]")) {
        const hit = [...node.querySelectorAll("label[data-text]")].some((label) => label.style.display !== "none");
        node.style.display = hit ? "" : "none";
        if (node.tagName !== "DETAILS") continue;
        if (needle) {
          if (node.dataset.was === undefined) node.dataset.was = node.open ? "1" : "";
          node.open = true;
        } else if (node.dataset.was !== undefined) {
          node.open = node.dataset.was === "1";
          delete node.dataset.was;
        }
      }
    },
    count() {
      this.picked = this.$root.querySelectorAll("input[name=gruppe]:checked").length;
      for (const node of this.$root.querySelectorAll("details[data-node]")) {
        const mark = node.querySelector(":scope > summary [data-picked]");
        const n = node.querySelectorAll("input[name=gruppe]:checked").length;
        mark.hidden = !n;
        mark.querySelector("[data-n]").textContent = n;
      }
    },
  }));

  // Antrag stellen, Frageart „Person“ (C-260): meldet der Seite, wer gewählt ist (kc-person), damit eine Auswahl aus
  // dem Verzeichnis darunter die Gruppen dieser Person lädt. neu: "1" für eine Person, die es noch nicht gibt.
  // bereich: das Verzeichnis, wenn es erst im Antrag gewählt wird (C-294; leer: steht an der Frage fest); owns: je
  // Verzeichnis die antragstellende Person als Vorgabe ({id, name}). Mit dem Verzeichnis wechselt die Liste.
  Alpine.data("kcFormPerson", (question, bereich = "", owns = {}) => ({
    neu: "",
    bereich,
    init() {
      this.tell();
    },
    area() {
      const own = owns[this.bereich] || { id: "", name: "" };
      const name = this.$root.querySelector("input[data-suggest]");
      const field = this.$root.querySelector("input[data-person]");
      if (name) name.value = own.name;
      if (field) field.value = own.id;
      this.tell();
    },
    tell() {
      // erst danach: Die Vorschlagsliste trägt die Nummer der Person nach change ein
      setTimeout(() => {
        const field = this.$root.querySelector("input[data-person]");
        window.dispatchEvent(new CustomEvent("kc-person", {
          detail: { question, id: field ? field.value : "", neu: this.neu, bereich: this.bereich },
        }));
      }, 0);
    },
  }));

  // Antrag stellen, „Auswahl mit Zuständigen“ aus dem Verzeichnis (C-260): lädt die Gruppen, die sich für die Person
  // wählen lassen, als Stück der Seite (url) und lädt neu, wenn die Person oder die Art wechselt. question: Nummer
  // der Frage „Person“, auf die sich die Auswahl bezieht (0: die antragstellende Person). Suche und Zähler wie in
  // kcGroupPick.
  Alpine.data("kcFormItems", (url, question) => ({
    art: "einzeln",
    picked: 0,
    who: { id: "", neu: "", bereich: "" },
    turn: 0,
    init() {
      if (!question) this.load();
    },
    person(detail) {
      if (!question || detail.question !== question) return;
      // mit dem Verzeichnis wechselt auch, wessen Rechte sich übernehmen lassen (C-294)
      if (detail.bereich !== this.who.bereich) {
        for (const field of this.$root.querySelectorAll("input[data-wie], input[data-wie-name]")) field.value = "";
      }
      this.who = { id: detail.id, neu: detail.neu, bereich: detail.bereich || "" };
      this.load();
    },
    later() {
      setTimeout(() => this.load(), 0);
    },
    async load() {
      const box = this.$refs.box;
      if (!box) return;
      const wie = this.$root.querySelector("input[data-wie]");
      const params = new URLSearchParams({
        person: this.who.id, neu: this.who.neu, art: this.art, wie: wie ? wie.value : "", bereich: this.who.bereich,
      });
      const turn = ++this.turn;
      let html = "";
      try {
        const response = await fetch(`${url}?${params}`, { credentials: "same-origin" });
        if (response.ok) html = await response.text();
      } catch (error) {
        html = "";
      }
      if (turn !== this.turn) return; // inzwischen wurde neu gewählt
      if (html) box.innerHTML = html;
      else box.textContent = kcText("Die Auswahl ließ sich nicht laden.");
      this.count();
    },
    search(event) {
      if (!event.target.matches("[data-search]")) return;
      const needle = event.target.value.trim().toLowerCase();
      for (const label of this.$root.querySelectorAll("label[data-text]")) {
        label.style.display = !needle || label.dataset.text.includes(needle) ? "" : "none";
      }
      for (const node of this.$root.querySelectorAll("[data-node]")) {
        const hit = [...node.querySelectorAll("label[data-text]")].some((label) => label.style.display !== "none");
        node.style.display = hit ? "" : "none";
        if (node.tagName !== "DETAILS") continue;
        if (needle) {
          if (node.dataset.was === undefined) node.dataset.was = node.open ? "1" : "";
          node.open = true;
        } else if (node.dataset.was !== undefined) {
          node.open = node.dataset.was === "1";
          delete node.dataset.was;
        }
      }
    },
    count() {
      this.picked = this.$root.querySelectorAll("input[data-pick]:checked").length;
      for (const node of this.$root.querySelectorAll("details[data-node]")) {
        const mark = node.querySelector(":scope > summary [data-picked]");
        const n = node.querySelectorAll("input[data-pick]:checked").length;
        mark.hidden = !n;
        mark.querySelector("[data-n]").textContent = n;
      }
    },
  }));

  // Antrag stellen, „Auswahl mit Zuständigen“ aus einem Katalog (C-266): Suche über die Einträge und Zähler der
  // gewählten. Die Einträge stehen fertig auf der Seite; eine Rubrik ohne Treffer verschwindet mit.
  // Führt der Katalog Preise und Mengen (C-267): Das Feld für die Menge (data-qty) steht nur an gewählten
  // Einträgen; total ist die Summe aus Menge × Preis (data-price, in Cent) über alles Gewählte, leer ohne Preis.
  Alpine.data("kcCatalogPick", (currency = "") => ({
    picked: 0,
    total: "",
    init() {
      this.count();  // nach „Zurück“ stehen die Haken noch
    },
    count() {
      let picked = 0;
      let cents = 0;
      let priced = false;
      for (const row of this.$root.querySelectorAll("[data-text]")) {
        const box = row.querySelector("input[data-pick]");
        const amount = row.querySelector("input[data-qty]");
        if (amount) {
          amount.hidden = !box.checked;
          amount.disabled = !box.checked;
        }
        if (!box.checked) continue;
        picked += 1;
        if (box.dataset.price === undefined) continue;
        const most = amount ? Number(amount.max) : 1;
        const wanted = amount ? Math.min(Math.max(Math.floor(Number(amount.value)) || 1, 1), most) : 1;
        cents += wanted * Number(box.dataset.price);
        priced = true;
      }
      this.picked = picked;
      const number = new Intl.NumberFormat(document.documentElement.lang || "de",
        { minimumFractionDigits: 2, maximumFractionDigits: 2 });
      this.total = priced ? `${number.format(cents / 100)}\u00a0${currency}`.trim() : "";
    },
    typed(event) {
      if (event.target.matches("[data-qty]")) this.count();
      if (!event.target.matches("[data-search]")) return;
      const needle = event.target.value.trim().toLowerCase();
      for (const row of this.$root.querySelectorAll("[data-text]")) {
        row.style.display = !needle || row.dataset.text.includes(needle) ? "" : "none";
      }
      for (const node of this.$root.querySelectorAll("[data-node]")) {
        node.style.display = [...node.querySelectorAll("[data-text]")].some((row) => row.style.display !== "none") ? "" : "none";
      }
    },
  }));

  // Katalog pflegen (C-266): die Einträge als Zeilen. entries: {id, name, category, description, owner, active,
  // price (wie getippt), max (Höchstmenge, leer: ohne eigene), image (Nummer des Bilds)}, users: {id, name} der
  // Konten zur Wahl, limit: so viele Einträge fasst ein Katalog, shop: {prices, quantities, images} – was der Katalog
  // führt (C-267, C-268), catalog: seine Nummer. Die Liste der Konten steht nur an der Zeile, deren Feld „Zuständig“
  // gerade offen ist (open): Sonst trüge jede Zeile alle Konten.
  Alpine.data("kcCatalog", (entries, users, limit, kinds = { all: [], once: [], names: {} }, catalog = 0, fields = []) => ({
    entries: [],
    // die Felder des Katalogs (C-272): key nennt das Feld in den Werten der Einträge (f<Nummer>, neu: n<Zähler>).
    // Preis, Menge und Bild sind Felder eigener Art (C-278, kinds.once): je höchstens eines, ihre Werte stehen in
    // eigenen Angaben des Eintrags (price, max, image)
    fields: fields.map((f) => ({ ...f })),
    users,
    limit,
    problem: "",
    serial: 0,
    open: null,
    pasting: false,
    pasted: "",
    pastedCategory: "",
    init() {
      this.entries = entries.map((e) => this.prepared(e));
    },
    prepared(e) {
      return { id: null, name: "", category: "", description: "", owner: "", active: true, price: "", max: "", image: null,
        busy: false, ...e, values: { ...(e.values || {}) }, key: ++this.serial };
    },
    has(kind) {
      return this.fields.some((f) => f.kind === kind);
    },
    get prices() {
      return this.has("preis");
    },
    get quantities() {
      return this.has("menge");
    },
    get images() {
      return this.has("bild");
    },
    once(f) {
      return kinds.once.includes(f.kind);
    },
    // die eigenen Felder: Ihre Werte stehen als weitere Felder an jedem Eintrag
    get ownFields() {
      return this.fields.filter((f) => !this.once(f));
    },
    // die Arten, die dieses Feld haben kann: Preis, Menge und Bild nur, solange kein anderes Feld sie hat
    kindsFor(f) {
      return kinds.all.filter(([key]) => !kinds.once.includes(key) || key === f.kind || !this.has(key));
    },
    // wie die Angabe am Eintrag heißt: wie ihr Feld
    nameOf(kind) {
      const found = this.fields.find((f) => f.kind === kind);
      return (found && found.name.trim()) || kinds.names[kind] || "";
    },
    addField() {
      this.fields.push({ id: null, key: `n${++this.serial}`, name: "", kind: "text", options: "", shown: true });
      this.$nextTick(() => {
        const names = this.$root.querySelectorAll("[data-feld]");
        if (names.length) names[names.length - 1].focus();
      });
    },
    moveField(index, step) {
      const target = index + step;
      if (target < 0 || target >= this.fields.length) return;
      const [f] = this.fields.splice(index, 1);
      this.fields.splice(target, 0, f);
    },
    // eine andere Art: Die bisherigen Werte passen nicht mehr. Preis, Menge und Bild stehen immer im Antrag und
    // heißen ohne eigenen Namen wie ihre Art
    resetField(f) {
      for (const e of this.entries) delete e.values[f.key];
      if (!this.once(f)) return;
      f.options = "";
      f.shown = true;
      if (!f.name.trim()) f.name = kinds.names[f.kind];
    },
    optionsOf(f) {
      return [...new Set(String(f.options).split(/[,;\n]/).map((o) => o.replace(/\s+/g, " ").trim()).filter(Boolean))];
    },
    get fieldsJson() {
      return JSON.stringify(this.fields.map(({ id, key, name, kind, options, shown }) => ({ id, key, name, kind, options, shown })));
    },
    // mit zwei oder drei zugeschalteten Spalten braucht eine Zeile mehr Breite, bevor alles in einer Reihe steht
    get roomy() {
      return this.prices + this.quantities + this.images >= 2;
    },
    // die Spalten einer Zeile, wenn sie in einer Reihe stehen: nur, was der Katalog führt
    get cols() {
      return [this.images ? "5rem" : "", "minmax(0,1.3fr)", "minmax(0,0.9fr)", "minmax(0,1.5fr)", this.prices ? "6.5rem" : "",
        this.quantities ? "6rem" : "", "minmax(0,1.1fr)", "4.5rem", "7rem"].filter(Boolean).join(" ");
    },
    // Ein Bild steht in der Auswahl klein: Vor dem Hochladen wird es auf höchstens 640 Pixel Kante verkleinert.
    // Geht das nicht (Browser, Bildart), geht die Datei, wie sie ist; zu große weist der Server ab.
    async shrink(file) {
      if (file.type === "image/gif" || typeof createImageBitmap !== "function") return file;
      try {
        const bitmap = await createImageBitmap(file);
        const scale = Math.min(1, 640 / Math.max(bitmap.width, bitmap.height));
        const draw = (kind, quality, background) => new Promise((resolve) => {
          const canvas = document.createElement("canvas");
          canvas.width = Math.max(1, Math.round(bitmap.width * scale));
          canvas.height = Math.max(1, Math.round(bitmap.height * scale));
          const context = canvas.getContext("2d");
          if (background) {
            context.fillStyle = background;
            context.fillRect(0, 0, canvas.width, canvas.height);
          }
          context.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
          canvas.toBlob(resolve, kind, quality);
        });
        // WebP behält durchsichtige Flächen; kann der Browser es nicht schreiben, kommt PNG zurück – ist das zu groß, JPEG
        let blob = await draw("image/webp", 0.88, "");
        if (!blob || blob.size > 900 * 1024) blob = await draw("image/jpeg", 0.86, "#fff");
        return blob || file;
      } catch (error) {
        return file;
      }
    },
    async upload(e, event) {
      const file = event.target.files[0];
      event.target.value = "";
      if (!file || e.busy) return;
      e.busy = true;
      this.problem = "";
      try {
        const body = new FormData();
        body.append("bild", await this.shrink(file), file.name);
        const response = await fetch(`/antraege/kataloge/${catalog}/bild`, {
          method: "POST", body,
          headers: { "X-CSRF-Token": document.querySelector('meta[name="csrf-token"]').content, Accept: "application/json" },
        });
        const answer = await response.json().catch(() => ({}));
        if (response.ok && answer.id) e.image = answer.id;
        else this.problem = typeof answer.error === "string" && answer.error ? answer.error : kcText("Das Bild ließ sich nicht hochladen.");
      } catch (error) {
        this.problem = kcText("Das Bild ließ sich nicht hochladen.");
      }
      e.busy = false;
    },
    get full() {
      return this.entries.length >= this.limit;
    },
    // Rubriken, die es im Katalog schon gibt: Vorschläge am Feld „Rubrik“
    get categories() {
      return [...new Set(this.entries.map((e) => e.category.trim()).filter(Boolean))].sort((a, b) => a.localeCompare(b));
    },
    ownerName(e) {
      const found = this.users.find((u) => u.id === e.owner);
      return found ? found.name : "";
    },
    add() {
      if (this.full) return;
      // die Rubrik des letzten Eintrags gilt meist auch für den nächsten
      const last = this.entries[this.entries.length - 1];
      this.entries.push(this.prepared({ category: last ? last.category : "" }));
      if (document.activeElement) document.activeElement.blur();
      this.$nextTick(() => {
        const fields = this.$root.querySelectorAll("[data-eintrag]");
        if (fields.length) fields[fields.length - 1].focus();
      });
    },
    move(index, step) {
      const target = index + step;
      if (target < 0 || target >= this.entries.length) return;
      const [e] = this.entries.splice(index, 1);
      this.entries.splice(target, 0, e);
    },
    // je Zeile des eingefügten Texts ein Eintrag; was es in der Rubrik schon gibt, kommt nicht doppelt
    paste() {
      const category = this.pastedCategory.trim();
      const known = new Set(this.entries.map((e) => `${e.name.trim().toLowerCase()}|${e.category.trim().toLowerCase()}`));
      for (const line of this.pasted.split("\n")) {
        const name = line.replace(/\s+/g, " ").trim();
        const mark = `${name.toLowerCase()}|${category.toLowerCase()}`;
        if (!name || known.has(mark) || this.full) continue;
        known.add(mark);
        this.entries.push(this.prepared({ name, category }));
      }
      this.pasted = "";
      this.pasting = false;
    },
    get entriesJson() {
      return JSON.stringify(this.entries.map(({ id, name, category, description, owner, active, price, max, image, values }) => (
        { id, name, category, description, owner, active, price, max, image, values })));
    },
  }));

  // Paare in zwei Feldern je Zeile (Anbindungen › Berechtigungsgruppen › Anzeigename). raw: gespeicherte Zeilen
  // „von => nach“. Wer mehrere Zeilen einfügt (so geschrieben oder zwei Spalten aus einer Tabelle), bekommt je
  // Zeile ein Paar.
  Alpine.data("kcPairs", (raw) => ({
    rows: [],
    init() {
      this.rows = this.parse(raw || "");
      if (!this.rows.length) this.add();
    },
    parse(text) {
      const found = [];
      for (const line of text.split(/\r?\n/)) {
        if (!line.trim()) continue;
        const cut = line.includes("\t") ? "\t" : "=>";
        const at = line.indexOf(cut);
        found.push(at < 0 ? { old: line.trim(), shown: "" }
          : { old: line.slice(0, at).trim(), shown: line.slice(at + cut.length).trim() });
      }
      return found;
    },
    add() {
      this.rows.push({ old: "", shown: "" });
    },
    remove(index) {
      this.rows.splice(index, 1);
      if (!this.rows.length) this.add();
    },
    paste(event, index) {
      const text = (event.clipboardData || window.clipboardData).getData("text");
      if (!/[\n\t]|=>/.test(text.trim())) return;  // ein einzelner Wert: wie gewohnt ins Feld
      const found = this.parse(text);
      if (!found.length) return;
      event.preventDefault();
      const empty = !this.rows[index].old && !this.rows[index].shown;
      this.rows.splice(empty ? index : index + 1, empty ? 1 : 0, ...found);
    },
  }));

  // Angaben zu einem neuen Benutzer (Anbindungen › Berechtigungsgruppen, C-167). raw: gespeicherte Zeilen
  // „Bezeichnung | Art | pflicht“.
  Alpine.data("kcFieldRows", (raw) => ({
    rows: [],
    init() {
      this.rows = (raw || "").split(/\r?\n/).filter((line) => line.trim()).map((line) => {
        const [label, kind, need] = line.split("|").map((part) => part.trim());
        return { label, kind: (kind || "text").toLowerCase(), required: (need || "").toLowerCase() === "pflicht" };
      });
    },
    move(index, step) {
      const to = index + step;
      if (to < 0 || to >= this.rows.length) return;
      this.rows.splice(to, 0, this.rows.splice(index, 1)[0]);
    },
  }));

  Alpine.data("kcOwnerForm", (owners, kind, max) => ({
    kind,
    max,
    // in der Reihenfolge ihres Rangs (oben der 1. Dateneigentümer); synced: Besitzer aus Microsoft 365, nur umstellbar
    owners: owners.length ? owners : [{ id: "", name: "", email: "", phone: "", synced: false }],
    people: {},
    init() {
      for (const person of JSON.parse(document.getElementById("owner-people").textContent))
        this.people[person.name.toLowerCase()] = person;
      for (const owner of this.owners) owner.person = this.people[owner.name.trim().toLowerCase()] || null;
    },
    byHand() {
      return this.owners.filter((owner) => !owner.synced).length;
    },
    add() {
      if (this.byHand() < this.max) this.owners.push({ id: "", name: "", email: "", phone: "", synced: false });
    },
    remove(index) {
      if (this.owners[index].synced) return;
      this.owners.splice(index, 1);
      if (!this.owners.length) this.add();
    },
    move(index, step) {
      const target = index + step;
      if (target < 0 || target >= this.owners.length) return;
      const [owner] = this.owners.splice(index, 1);
      this.owners.splice(target, 0, owner);
    },
    // Name gewählt oder geändert. Passt er zu einer Person, bringt sie ihre E-Mail und ihr Telefon mit, auch wenn
    // dort schon etwas stand. Sonst gehen die Angaben der Person davor nicht auf den neuen Namen über; selbst
    // Eingetragenes bleibt stehen.
    pick(owner) {
      if (owner.synced) return;
      const person = this.people[owner.name.trim().toLowerCase()];
      if (person) {
        owner.name = person.name;
        owner.email = person.email;
        owner.phone = person.phone;
      } else if (owner.person) {
        if (owner.email === owner.person.email) owner.email = "";
        if (owner.phone === owner.person.phone) owner.phone = "";
      }
      owner.person = person || null;
    },
  }));

  // Formulare: Fragen und Empfänger im Baukasten zusammenstellen; gespeichert wird beides als JSON
  // Schwarzes Brett (C-234): eine Seite bearbeiten – Fenster anordnen (verschieben, an der Ecke ziehen, mit den
  // Pfeiltasten; Umschalt ändert die Größe) und je Fenster den Inhalt festlegen. Alles geht mit einem Speichern ab:
  // die Fenster als JSON im Feld „windows“, Dateien in eigenen Feldern (file_<Schlüssel>).
  Alpine.data("kcBoardSlide", (config) => ({
    windows: [],
    layouts: config.layouts,
    limits: config.limits,
    seconds: config.seconds,
    selected: 0,
    serial: 0,
    hint: "",
    held: null,
    poll: null,
    blocked: "",
    texts: {
      window: kcText("Fenster"), content: kcText("Inhalt"), page: kcText("Seite"), pages: kcText("Seiten"),
      file: kcText("Datei"), atLeast: kcText("mindestens"),
    },
    // Was der Editor je Fenster zusätzlich führt: saved = die Datei, die beim Laden im Fenster steckte
    extra(win) {
      return {
        saved: win.file_id || null, sending: null, over: false, problem: "", picking: false, grid: null, gridSheet: "",
        gridMore: false, gridEmpty: false, picked: "",
      };
    },
    init() {
      this.windows = config.windows.map((win) => ({ ...win, key: ++this.serial, ...this.extra(win) }));
      // braucht ein Dokument länger, als die Seite steht, wächst ihre Dauer mit
      this.$watch("need", () => this.raise());
      this.watch();
    },
    blank(rect) {
      const win = {
        id: null, key: ++this.serial, kind: "leer", url: "", title: "", body: "", page_seconds: this.limits.page_default,
        ...this.noFile(), ...rect,
      };
      return { ...win, ...this.extra(win) };
    },
    noFile() {
      return { file_id: null, name: "", ext: "", size: 0, state: "", error: "", pages: 0, sheets: [], sheet: "", cell_range: "", revision: 0 };
    },
    filled(win) {
      return win.kind !== "leer";
    },
    isSheet(win) {
      return config.sheetExts.includes(win.ext);
    },
    summary(win) {
      if (win.kind === "datei") return win.name || this.texts.file;
      if (win.kind === "web") return win.url || kcText("Webseite");
      if (win.kind === "text") return win.title || win.body || kcText("Text");
      return "";
    },
    // Kanten rasten auf 5 % und auf Drittel
    snap(value) {
      const marks = [33.33, 66.67];
      for (let mark = 0; mark <= 100; mark += 5) marks.push(mark);
      return marks.reduce((best, mark) => (Math.abs(mark - value) < Math.abs(best - value) ? mark : best), 0);
    },
    applyLayout(number) {
      const rects = this.layouts[number].rects;
      const used = this.windows.filter((win) => this.filled(win)).length;
      if (used > rects.length) {
        this.hint = kcText("Diese Aufteilung hat weniger Fenster, als belegt sind.");
        return;
      }
      this.hint = "";
      const list = [...this.windows];
      while (list.length > rects.length) {
        // überzählige leere Fenster gehen, von hinten
        const spare = list.map((win) => this.filled(win)).lastIndexOf(false);
        list.splice(spare, 1);
      }
      rects.forEach(([x, y, w, h], index) => {
        if (list[index]) Object.assign(list[index], { x, y, w, h });
        else list.push(this.blank({ x, y, w, h }));
      });
      this.windows = list;
      this.selected = Math.min(this.selected, list.length - 1);
    },
    addWindow() {
      if (this.windows.length >= this.limits.windows) return;
      this.windows.push(this.blank({ x: 30, y: 30, w: 40, h: 40 }));
      this.selected = this.windows.length - 1;
    },
    removeWindow(index) {
      if (this.windows.length < 2) return;
      this.windows.splice(index, 1);
      this.selected = Math.min(this.selected, this.windows.length - 1);
    },
    grab(event, index, mode) {
      if (event.button) return;
      const win = this.windows[index];
      this.selected = index;
      this.held = { index, mode, startX: event.clientX, startY: event.clientY, x: win.x, y: win.y, w: win.w, h: win.h };
      this.$refs.plan.setPointerCapture(event.pointerId);
      event.preventDefault();
    },
    drag(event) {
      const held = this.held;
      if (!held) return;
      const area = this.$refs.plan.getBoundingClientRect();
      const dx = ((event.clientX - held.startX) / area.width) * 100;
      const dy = ((event.clientY - held.startY) / area.height) * 100;
      const win = this.windows[held.index];
      const side = this.limits.side;
      if (held.mode === "move") {
        win.x = Math.min(Math.max(0, this.snap(held.x + dx)), 100 - win.w);
        win.y = Math.min(Math.max(0, this.snap(held.y + dy)), 100 - win.h);
      } else {
        win.w = Math.max(side, Math.min(100, this.snap(held.x + held.w + dx)) - win.x);
        win.h = Math.max(side, Math.min(100, this.snap(held.y + held.h + dy)) - win.y);
      }
      this.tidy(win);
    },
    drop(event) {
      if (!this.held) return;
      this.held = null;
      if (this.$refs.plan.hasPointerCapture(event.pointerId)) this.$refs.plan.releasePointerCapture(event.pointerId);
    },
    nudge(event, index) {
      const steps = { ArrowLeft: [-5, 0], ArrowRight: [5, 0], ArrowUp: [0, -5], ArrowDown: [0, 5] };
      const step = steps[event.key];
      if (!step) return;
      event.preventDefault();
      const win = this.windows[index];
      const side = this.limits.side;
      if (event.shiftKey) {
        win.w = Math.max(side, Math.min(100 - win.x, win.w + step[0]));
        win.h = Math.max(side, Math.min(100 - win.y, win.h + step[1]));
      } else {
        win.x = Math.max(0, Math.min(100 - win.w, win.x + step[0]));
        win.y = Math.max(0, Math.min(100 - win.h, win.y + step[1]));
      }
      this.tidy(win);
    },
    tidy(win) {
      for (const side of ["x", "y", "w", "h"]) win[side] = Math.round(win[side] * 100) / 100;
    },
    // --- Dateien: hochgeladen wird sofort; ins Fenster kommt die Datei mit dem Speichern der Seite ---
    pending(win) {
      return Boolean(win.file_id) && win.file_id !== win.saved;
    },
    image(win, page, small) {
      return `/brett/bild/${win.file_id}/${win.revision}/${page}${small ? "?klein=1" : ""}`;
    },
    shownPages(win) {
      return Math.min(win.pages || 0, this.limits.thumbs);
    },
    size(win) {
      const bytes = win.size || 0;
      const format = (value, digits) => new Intl.NumberFormat(document.documentElement.lang || "de", { maximumFractionDigits: digits }).format(value);
      return bytes >= 1 << 20 ? `${format(bytes / (1 << 20), 1)} MB` : `${format(Math.max(1, Math.round(bytes / 1024)), 0)} KB`;
    },
    pick(win) {
      document.getElementById("b-datei-" + win.key).click();
    },
    chosen(event, win) {
      const file = event.target.files[0];
      event.target.value = ""; // dieselbe Datei lässt sich danach noch einmal wählen
      if (file) this.upload(win, file);
    },
    dropped(event, win) {
      win.over = false;
      const file = event.dataTransfer && event.dataTransfer.files[0];
      if (!file) return;
      win.kind = "datei";
      this.upload(win, file);
    },
    upload(win, file) {
      const ext = file.name.includes(".") ? file.name.split(".").pop().toLowerCase() : "";
      win.problem = "";
      if (!config.exts.includes(ext)) {
        win.problem = kcText("Diese Art von Datei zeigt das Brett nicht.");
        return;
      }
      if (file.size > config.maxMb * (1 << 20)) {
        win.problem = kcText("Die Datei ist zu groß.");
        return;
      }
      if (win.sending) win.sending.request.abort();
      const request = new XMLHttpRequest();
      const data = new FormData();
      data.append("file", file);
      if (this.pending(win)) data.append("ersetzt", win.file_id);
      win.sending = { name: file.name, ext, percent: 0, request };
      this.blocked = "";
      request.upload.onprogress = (event) => {
        if (win.sending && event.lengthComputable) win.sending.percent = Math.round((event.loaded / event.total) * 100);
      };
      request.onload = () => {
        win.sending = null;
        let answer = null;
        try {
          answer = JSON.parse(request.responseText);
        } catch (error) {
          answer = null;
        }
        if (request.status === 200 && answer && answer.file_id) this.setFile(win, answer);
        else win.problem = (answer && answer.error) || kcText("Das Hochladen ist fehlgeschlagen.");
      };
      request.onerror = () => {
        win.sending = null;
        win.problem = kcText("Das Hochladen ist fehlgeschlagen.");
      };
      request.onabort = () => {
        win.sending = null;
      };
      request.open("POST", "/brett/datei");
      request.setRequestHeader("X-CSRF-Token", document.querySelector('meta[name="csrf-token"]').content);
      request.setRequestHeader("Accept", "application/json");
      request.send(data);
    },
    cancel(win) {
      if (win.sending) win.sending.request.abort();
    },
    setFile(win, entry) {
      Object.assign(win, entry, { problem: "", grid: null, picked: "" });
      if (win.picking) this.showGrid(win, win.gridSheet);
      this.watch();
    },
    clearFile(win) {
      if (this.pending(win)) this.post(`/brett/datei/${win.file_id}/verwerfen`, {});
      Object.assign(win, this.noFile(), { problem: "", picking: false, grid: null, picked: "" });
    },
    async post(url, fields) {
      const body = new URLSearchParams(fields);
      const response = await fetch(url, {
        method: "POST", body,
        headers: { "X-CSRF-Token": document.querySelector('meta[name="csrf-token"]').content, Accept: "application/json" },
      });
      let answer = null;
      try {
        answer = await response.json();
      } catch (error) {
        answer = null;
      }
      return { ok: response.ok, answer };
    },
    // Anderes Blatt, anderer Bereich: Der Server legt dafür eine eigene Datei an und wandelt sie gleich um; die
    // Vorschau zeigt das Ergebnis, am Brett ändert sich erst mit dem Speichern etwas.
    async part(win) {
      const range = win.cell_range.trim().toUpperCase().replace(/[$\s]/g, "");
      win.problem = "";
      if (range && !/^[A-Z]{1,3}[1-9][0-9]{0,6}:[A-Z]{1,3}[1-9][0-9]{0,6}$/.test(range)) {
        win.problem = kcText("Der Bereich hat die Form A1:F20.");
        return;
      }
      win.cell_range = range;
      if (range && !win.sheet && win.sheets.length) win.sheet = win.sheets[0]; // ein Bereich gehört zu einem Blatt
      const fields = { sheet: win.sheet, cell_range: range };
      if (this.pending(win)) fields.ersetzt = win.file_id;
      const asked = win.file_id;
      try {
        const { ok, answer } = await this.post(`/brett/datei/${win.file_id}/ausschnitt`, fields);
        if (win.file_id !== asked) return; // inzwischen eine andere Datei
        if (ok && answer && answer.file_id) this.setFile(win, answer);
        else win.problem = (answer && answer.error) || kcText("Das Hochladen ist fehlgeschlagen.");
      } catch (error) {
        win.problem = kcText("Das Hochladen ist fehlgeschlagen.");
      }
    },
    sheetPicked(win) {
      win.cell_range = ""; // der Bereich galt für das bisherige Blatt
      win.picked = "";
      if (win.picking && win.sheet) this.showGrid(win, win.sheet);
      this.part(win);
    },
    // --- Bereich mit der Maus markieren ---
    column(number) {
      let name = "";
      for (let rest = number + 1; rest > 0; rest = Math.floor((rest - 1) / 26)) name = String.fromCharCode(65 + ((rest - 1) % 26)) + name;
      return name;
    },
    columnNumber(name) {
      return [...name].reduce((total, letter) => total * 26 + letter.charCodeAt(0) - 64, 0) - 1;
    },
    async toggleGrid(win) {
      win.picking = !win.picking;
      if (win.picking) await this.showGrid(win, win.sheet || win.sheets[0] || "");
    },
    async showGrid(win, name) {
      win.gridSheet = name;
      if (!win.grid) {
        try {
          const response = await fetch(`/brett/datei/${win.file_id}/zellen`, { headers: { Accept: "application/json" } });
          win.grid = response.ok ? (await response.json()).sheets : [];
        } catch (error) {
          win.grid = [];
        }
      }
      const sheet = win.grid.find((entry) => entry.name === name);
      const box = document.getElementById("b-raster-" + win.key);
      box.replaceChildren();
      win.gridMore = Boolean(sheet && sheet.more);
      win.gridEmpty = !sheet || !sheet.rows.length;
      win.picked = name === win.sheet ? win.cell_range : "";
      if (win.gridEmpty) return;
      const width = Math.max(...sheet.rows.map((row) => row.length));
      const table = document.createElement("table");
      const head = table.createTHead().insertRow();
      head.appendChild(document.createElement("th"));
      for (let c = 0; c < width; c += 1) head.appendChild(Object.assign(document.createElement("th"), { textContent: this.column(c) }));
      const body = table.createTBody();
      sheet.rows.forEach((row, r) => {
        const line = body.insertRow();
        line.appendChild(Object.assign(document.createElement("th"), { textContent: String(r + 1) }));
        for (let c = 0; c < width; c += 1) {
          const cell = line.insertCell();
          cell.textContent = row[c] || "";
          cell.dataset.r = r;
          cell.dataset.c = c;
        }
      });
      box.appendChild(table);
      let from = null;
      const paint = (to) => {
        const [r1, r2] = [Math.min(from.r, to.r), Math.max(from.r, to.r)];
        const [c1, c2] = [Math.min(from.c, to.c), Math.max(from.c, to.c)];
        for (const cell of body.querySelectorAll("td")) {
          const on = cell.dataset.r >= r1 && cell.dataset.r <= r2 && cell.dataset.c >= c1 && cell.dataset.c <= c2;
          cell.classList.toggle("on", on);
        }
        win.picked = `${this.column(c1)}${r1 + 1}:${this.column(c2)}${r2 + 1}`;
      };
      const at = (event) => {
        const cell = document.elementFromPoint(event.clientX, event.clientY);
        return cell && cell.tagName === "TD" && body.contains(cell) ? { r: Number(cell.dataset.r), c: Number(cell.dataset.c) } : null;
      };
      table.onpointerdown = (event) => {
        const start = at(event);
        if (!start || event.button) return;
        event.preventDefault();
        from = start;
        table.setPointerCapture(event.pointerId);
        paint(start);
      };
      table.onpointermove = (event) => {
        const now = from && table.hasPointerCapture(event.pointerId) ? at(event) : null;
        if (now) paint(now);
      };
      table.onpointerup = (event) => {
        if (table.hasPointerCapture(event.pointerId)) table.releasePointerCapture(event.pointerId);
      };
      // der gespeicherte Bereich ist gleich markiert
      const known = /^([A-Z]+)([0-9]+):([A-Z]+)([0-9]+)$/.exec(win.picked);
      if (known) {
        from = { r: Number(known[2]) - 1, c: this.columnNumber(known[1]) };
        paint({ r: Number(known[4]) - 1, c: this.columnNumber(known[3]) });
      }
    },
    applyGrid(win) {
      win.sheet = win.gridSheet;
      win.cell_range = win.picked;
      win.picking = false;
      this.part(win);
    },
    wholeSheet(win) {
      win.sheet = win.gridSheet;
      win.cell_range = "";
      win.picking = false;
      this.part(win);
    },
    // Speichern erst, wenn jede Datei oben ist und kein Fenster „Datei“ leer bleibt
    check(event) {
      if (event.submitter && event.submitter.hasAttribute("formaction")) return; // „Seite löschen“
      const number = (win) => this.windows.indexOf(win) + 1;
      const sending = this.windows.find((win) => win.kind === "datei" && win.sending);
      const empty = this.windows.find((win) => win.kind === "datei" && !win.file_id && !win.sending);
      this.blocked = "";
      if (sending) this.blocked = `${this.texts.window} ${number(sending)}: ${kcText("Die Datei wird noch hochgeladen.")}`;
      else if (empty) this.blocked = `${this.texts.window} ${number(empty)}: ${kcText("Bitte eine Datei wählen.")}`;
      if (this.blocked) {
        event.preventDefault();
        event.stopImmediatePropagation();
        this.selected = number(sending || empty) - 1;
      }
    },
    // So lange muss die Seite mindestens stehen: Sekunden je Seite mal Seiten des längsten Dokuments
    get needWindow() {
      let best = null;
      for (const win of this.windows) {
        if (win.kind !== "datei" || win.pages < 2) continue;
        const total = (Number(win.page_seconds) || 0) * win.pages;
        if (!best || total > best.total) best = { total, win };
      }
      return best;
    },
    get need() {
      return this.needWindow ? this.needWindow.total : 0;
    },
    get needText() {
      const found = this.needWindow;
      return found ? `${found.win.pages} ${this.texts.pages} × ${found.win.page_seconds} s` : "";
    },
    raise() {
      if (this.need && this.seconds < this.need) this.seconds = this.need;
    },
    get windowsJson() {
      return JSON.stringify(
        this.windows.map((win) => ({
          id: win.id, x: win.x, y: win.y, w: win.w, h: win.h, kind: win.kind, url: win.url, title: win.title, body: win.body,
          page_seconds: win.page_seconds, sheet: win.sheet, cell_range: win.cell_range, file: win.file_id,
        })),
      );
    },
    // Solange eine Datei umgewandelt wird, nach ihrem Stand fragen (Seitenzahl, Blätter, Fehler)
    watch() {
      const busy = () => this.windows.filter((win) => win.file_id && (win.state === "wartet" || win.state === "laeuft"));
      if (this.poll || !busy().length) return;
      this.poll = setInterval(async () => {
        const ids = busy().map((win) => win.file_id);
        if (!ids.length) {
          clearInterval(this.poll);
          this.poll = null;
          return;
        }
        try {
          const response = await fetch("/brett/datei/stand?ids=" + ids.join(","), { headers: { Accept: "application/json" } });
          if (!response.ok) return;
          for (const now of (await response.json()).files) {
            for (const win of this.windows.filter((entry) => entry.file_id === now.file_id)) {
              Object.assign(win, { state: now.state, error: now.error, pages: now.pages, sheets: now.sheets, revision: now.revision });
              if (now.state === "fertig" && win.picking) {
                win.grid = null;
                this.showGrid(win, win.gridSheet || win.sheet || now.sheets[0] || "");
              }
            }
          }
        } catch (error) {
          // nächster Versuch mit dem nächsten Takt
        }
      }, 1500);
    },
  }));

  // steps: der Ablauf eines Antragsformulars (C-259, C-261–C-264), je Schritt kind, title, seine Einstellungen,
  // parties (zuständig) und inform (erfährt das Ergebnis), jeder Eintrag mit who, who_value und people
  // ({Gesellschaft: Konto}, "0": alle übrigen). Fragen der Arten „Person“ und „Auswahl mit Zuständigen“ (C-260)
  // tragen source, allow_new, like; in einer eigenen Liste hat jede Option ihr zuständiges Konto (owner).
  // priced: die Kataloge mit Preisen, {Nummer: Währung} – nur mit ihnen kann ein Schritt ab einer Summe gelten (C-269).
  // Fragen, die nur erscheinen, wenn Fragen davor passend beantwortet sind (C-276, C-277). An der Frage steht
  // data-zeigen = {match, rules: [{q: Feld der anderen Frage, kind, op, value}]}; ihre Felder liegen in einem <fieldset
  // data-zeigen-feld>, das mit ausgeschaltet wird: So gehen sie nicht mit und sind keine Pflicht. Der Server
  // rechnet genauso (forms.shown).
  Alpine.data("kcFormShow", () => ({
    init() {
      this.apply();
    },
    answer(rule) {
      // eine Frage, die selbst nicht erscheint, ist nicht beantwortet
      if (rule.kind === "person") { // ob eine neue Person genannt ist (C-293)
        const neu = this.$root.querySelector(`[name="${rule.q}_neu"]:checked:not(:disabled)`);
        return neu && neu.value === "1" ? "ja" : "nein";
      }
      const fields = [...this.$root.querySelectorAll(`[name="${rule.q}"]`)].filter((f) => !f.matches(":disabled"));
      if (rule.kind === "text" || rule.kind === "datum") return fields.length ? fields[0].value.trim() : "";
      const picked = fields.filter((f) => f.checked).map((f) => f.value);
      return rule.kind === "mehrfach" ? picked : picked[0] || "";
    },
    apply() {
      for (const box of this.$root.querySelectorAll("[data-zeigen]")) {
        // eine Gruppe ({match, rules}) zählt wie eine Bedingung, mit ihrer eigenen Verknüpfung (C-284)
        const holds = (set) => {
          const met = set.rules.map((rule) => {
            if (rule.rules) return holds(rule);
            // eine Bedingung auf eine Frage, die selbst nicht erscheint, trifft nicht zu
            const asked = this.$root.querySelector(`[name="${rule.q}"]`);
            const gone = asked && asked.closest("[data-zeigen]") && asked.closest("[data-zeigen]").hidden;
            return !gone && kcMet(this.answer(rule), rule.op, rule.value);
          });
          return set.match === "eine" ? met.some(Boolean) : met.every(Boolean);
        };
        const shown = holds(JSON.parse(box.dataset.zeigen));
        if (box.hidden !== shown) continue;
        const inner = box.querySelector("[data-zeigen-feld]");
        if (inner) inner.disabled = !shown;
        box.hidden = !shown;
      }
    },
  }));

  // Einsicht je Antragsformular (C-287): Einträge wie bei „Senden an“; choices kommt aus dem Baukasten darüber
  Alpine.data("kcViewers", (entries, kindLabels) => ({
    entries,
    kind: "gruppe",
    value: "",
    add() {
      const value = String(this.value).trim();
      if (!value || this.entries.some((r) => r.kind === this.kind && r.value === value)) return;
      const user = this.kind === "benutzer" ? this.choices.benutzer.find((u) => u.id === value) : null;
      this.entries.push({ kind: this.kind, value, label: `${kindLabels[this.kind]}: ${user ? user.name : value}` });
      this.value = "";
    },
    get json() {
      return JSON.stringify(this.entries.map(({ kind, value }) => ({ kind, value })));
    },
  }));

  Alpine.data("kcFormBuilder", (questions, recipients, choices, kindLabels, steps = [], priced = {}) => ({
    questions: [],
    steps: [],
    recipients,
    choices,
    kind: "alle",
    value: "",
    serial: 0,
    init() {
      this.questions = questions.map((q) => this.prepared(q));
      // „erscheint, wenn“ (C-276, C-277): Gespeichert ist die Stelle der anderen Frage; hier hängt jede Bedingung
      // an der Frage selbst (k<key>) und wandert mit
      this.questions.forEach((q, index) => {
        const show = questions[index].show;
        if (!show) return;
        q.shows = "wenn";
        q.show_match = show.match;
        const one = (c) => {
          const asked = this.questions[c.on - 1];
          return { on: asked ? `k${asked.key}` : "", op: c.op, value: c.value, key: ++this.serial };
        };
        // ein Eintrag mit conditions ist eine Gruppe (C-284)
        q.show_rules = show.conditions.map((c) => (c.conditions
          ? { group: true, match: c.match, conditions: c.conditions.map(one), key: ++this.serial } : one(c)));
      });
      this.steps = steps.map((s) => ({
        ...s,
        remind_days: String(s.remind_days || 0),
        due_days: String(s.due_days || 0),
        due_action: s.due_action || "",
        applies: s.applies || "immer",
        match: s.match || "alle",
        // Zustände einer Umsetzung (C-288)
        stages: (s.stages || []).map((st) => ({ name: st.name, ready: !!st.ready, notice: st.notice || "", key: ++this.serial })),
        // frage:<Stelle> wird frage:k<key>: So bleibt die Bedingung an ihrer Frage, wenn Fragen wandern (C-274);
        // ein Eintrag mit conditions ist eine Gruppe (C-284)
        conditions: (s.conditions || []).map((c) => (c.conditions
          ? { group: true, match: c.match, key: ++this.serial,
            conditions: c.conditions.map((g) => ({ ...g, on: this.askedOn(g.on), key: ++this.serial })) }
          : { ...c, on: this.askedOn(c.on), key: ++this.serial })),
        parties: (s.parties || []).map((p) => this.party(p)),
        inform: (s.inform || []).map((p) => this.party(p)),
        key: ++this.serial,
      }));
    },
    party(p) {
      return { who: p.who, who_value: p.who_value || "", people: { ...(p.people || {}) }, key: ++this.serial };
    },
    prepared(q) {
      const owners = q.owners || [];
      return {
        body: "", source: "", allow_new: false, informed: false, like: false, shows: "immer", show_match: "alle",
        ...q, key: ++this.serial,
        // beim Duplizieren eigene Zeilen: Sonst teilten sich beide Fragen dieselben Bedingungen
        show_rules: (q.show_rules || []).map((c) => ({ ...c, key: ++this.serial,
          ...(c.group ? { conditions: c.conditions.map((g) => ({ ...g, key: ++this.serial })) } : {}) })),
        options: q.options.map((text, i) => ({ text, owner: owners[i] || "" })),
      };
    },
    hasOptions(q) {
      return q.kind === "auswahl" || q.kind === "mehrfach" || (q.kind === "eintraege" && q.source === "liste");
    },
    // preset: die Datengrundlage, mit der eine „Auswahl mit Zuständigen“ beginnt (katalog:<Nummer>, C-271)
    add(kind, preset = "") {
      const source = preset || (kind === "person" ? "konten" : kind === "eintraege" ? "liste" : "");
      const listed = kind === "auswahl" || kind === "mehrfach" || (kind === "eintraege" && source === "liste");
      const options = listed ? ["", ""] : [];
      this.questions.push(this.prepared({ kind, label: "", required: false, other: false, options, source }));
      // der Knopf gibt den Fokus sofort ab: Sonst legt ein Leerzeichen beim Lostippen noch eine Frage an
      if (document.activeElement) document.activeElement.blur();
      this.$nextTick(() => {
        // nur die Felder der Fragen: Auch Knöpfe mit Rückfrage tragen data-frage („Löschen“), B-85
        const fields = this.$root.querySelectorAll("input[data-frage]");
        if (fields.length) fields[fields.length - 1].focus();
      });
    },
    copy(index) {
      const q = this.questions[index];
      this.questions.splice(index + 1, 0, this.prepared({
        ...q, options: q.options.map((o) => o.text), owners: q.options.map((o) => o.owner),
      }));
    },
    move(index, step) {
      const target = index + step;
      if (target < 0 || target >= this.questions.length) return;
      const [q] = this.questions.splice(index, 1);
      this.questions.splice(target, 0, q);
    },
    // Datengrundlagen aus dem Verzeichnis (app/formpicks.py: CHOSEN)
    directories: ["ad", "m365", "verzeichnis", "beide"],
    setKind(q) {
      // „verzeichnis“: Active Directory oder Microsoft 365, die Wahl fällt im Antrag (C-294); „beide“: beide
      // zugleich (C-299)
      if (q.kind === "person" && !["konten", ...this.directories].includes(q.source)) q.source = "konten";
      // ein Katalog steht als katalog:<Nummer> da (C-266)
      if (q.kind === "eintraege" && !["liste", ...this.directories].includes(q.source) && !q.source.startsWith("katalog:")) q.source = "liste";
      if (this.hasOptions(q) && !q.options.length) q.options = [{ text: "", owner: "" }, { text: "", owner: "" }];
    },
    addStep(kind) {
      // die Vorgabe, wer zuständig ist; eine Rückfrage geht immer an die antragstellende Person
      const who = { genehmigung: "fuehrungskraft", umsetzung: "gruppe", kenntnisnahme: "gruppe" }[kind];
      this.steps.push({
        kind, title: "", hint: "", need: "einer", button_ok: "", button_no: "", note_required: false,
        remind_days: "0", due_days: "0", due_action: "", applies: "immer", match: "alle", conditions: [], stages: [],
        can_withdraw: false,
        parties: who ? [this.party({ who })] : [], inform: [],
        key: ++this.serial,
      });
    },
    // noch ein Eintrag „Zuständig“ (z) oder „Ergebnis geht auch an“ (i)
    addParty(step, list) {
      (list === "i" ? step.inform : step.parties).push(this.party({ who: "gruppe" }));
    },
    moveStep(index, step) {
      const target = index + step;
      if (target < 0 || target >= this.steps.length) return;
      const [s] = this.steps.splice(index, 1);
      this.steps.splice(target, 0, s);
    },
    // die Fragen „Auswahl mit Zuständigen“: Von ihren Einträgen kommen die „Zuständigen aus der Auswahl“
    get entryQuestions() {
      return this.questions.filter((q) => q.kind === "eintraege");
    },
    // die Namen dieser Fragen: „Welche Software“, „Welche Gruppen“ – directory: nur die mit Gruppen aus dem
    // Verzeichnis (über sie entscheiden die Dateneigentümer), sonst nur die mit eigener Liste oder Katalog
    entryNames(directory) {
      return this.entryQuestions.filter((q) => this.directories.includes(q.source) === directory)
        .map((q) => `„${q.label.trim() || kcText("Frage")}“`).join(", ");
    },
    // wie die Wahl am Schritt heißt: „Dateneigentümer“ für Gruppen aus dem Verzeichnis, für eine eigene Liste
    // oder einen Katalog „Zuständige aus „Welche Software““ (C-265)
    get entryLabel() {
      const listed = this.entryNames(false) ? `${kcText("Zuständige aus")} ${this.entryNames(false)}` : "";
      if (this.entryNames(true)) return listed ? `${kcText("Dateneigentümer")}, ${listed}` : kcText("Dateneigentümer");
      return listed || kcText("Zuständige aus der Auswahl");
    },
    // die Währung der Summe eines Antrags: die der Kataloge mit Preisen, aus denen das Formular fragt; leer bei
    // mehreren Währungen, null ohne einen solchen Katalog (dann hat kein Antrag eine Summe)
    get sumCurrency() {
      const found = this.usedCatalogs.map((id) => priced[id].currency).filter((currency) => currency !== null);
      if (!found.length) return null;
      return new Set(found).size === 1 ? found[0] : "";
    },
    // die Kataloge, aus denen das Formular fragt (ihre Nummern)
    get usedCatalogs() {
      return [...new Set(this.questions
        .filter((q) => q.kind === "eintraege" && String(q.source).startsWith("katalog:"))
        .map((q) => q.source.slice(8)))].filter((id) => priced[id]);
    },
    // wonach eine Bedingung am Schritt fragen kann (C-273): die Summe des Antrags, die Angaben eines Eintrags und
    // die eigenen Felder der Kataloge des Formulars. art: betrag, zahl, text, auswahl, mehrfach, janein, datum
    get subjects() {
      const used = this.usedCatalogs;
      const found = [{ on: "summe", label: kcText("Summe des Antrags"), art: "betrag" }];
      if (this.entryQuestions.length) found.push({ on: "eintrag", label: kcText("Bezeichnung"), art: "text" });
      if (used.length) found.push({ on: "rubrik", label: kcText("Rubrik"), art: "text" });
      if (this.sumCurrency !== null) found.push({ on: "preis", label: kcText("Einzelpreis"), art: "betrag" });
      if (used.length) found.push({ on: "menge", label: kcText("Menge"), art: "zahl" });
      for (const id of used) {
        for (const f of priced[id].fields) {
          found.push({ on: `feld:${f.id}`, label: used.length > 1 ? `${f.name} (${priced[id].name})` : f.name,
            art: f.kind, options: f.options });
        }
      }
      // die antragstellende Person: Abteilung, Standort, Gruppen (C-275), Funktion, Vorgesetzte, Firma (C-283);
      // ohne bekannte Werte als Text. Bei Gruppen und Vorgesetzten zählt, ob der Wert darunter ist
      const who = kcText("Antragstellende Person");
      for (const [key, label, many] of [["abteilung", kcText("Abteilung"), false], ["standort", kcText("Standort"), false],
        ["gruppe", kcText("Gruppe"), true], ["funktion", kcText("Funktion"), false],
        ["vorgesetzte", kcText("Vorgesetzte"), true], ["firma", kcText("Firma"), false]]) {
        const options = choices[key] || [];
        found.push({ on: `person:${key}`, label: `${who}: ${label}`, options,
          art: !options.length && key !== "gruppe" ? "text" : many ? "mehrfach" : "auswahl" });
      }
      // die Antworten auf andere Fragen des Formulars (C-274)
      // … und auf eine Frage „Person“, die eine neue Person nennen kann: ob sie neu ist (C-293)
      const arts = { auswahl: "auswahl", mehrfach: "mehrfach", janein: "janein", bewertung: "zahl", text: "text",
        datum: "datum", person: "neu" };
      for (const q of this.questions) {
        if (!arts[q.kind] || !q.label.trim() || (q.kind === "person" && !q.allow_new)) continue;
        found.push({ on: `frage:k${q.key}`, label: `${kcText("Antwort")}: ${q.label.trim()}`, art: arts[q.kind],
          options: (q.options || []).map((o) => o.text.trim()).filter(Boolean) });
      }
      return found;
    },
    askedOn(on) {
      const q = String(on).startsWith("frage:") ? this.questions[Number(on.slice(6)) - 1] : null;
      return q ? `frage:k${q.key}` : on;
    },
    // so wird sie gespeichert: mit der Stelle der Frage im Formular (0: Die Frage gibt es nicht mehr)
    storedOn(on) {
      if (!String(on).startsWith("frage:k")) return on;
      return `frage:${this.questions.findIndex((q) => `frage:k${q.key}` === on) + 1}`;
    },
    // fragt eine Bedingung nach etwas, das das Formular nicht (mehr) hat, bleibt sie sichtbar stehen
    subject(c) {
      if (String(c.on).startsWith("frage:") && !this.subjects.some((x) => x.on === c.on)) {
        return { on: c.on, art: "text", label: kcText("Frage fehlt im Formular"), missing: true };
      }
      return this.subjects.find((x) => x.on === c.on) || { on: c.on, art: c.on === "preis" ? "betrag" : "text",
        label: { eintrag: kcText("Bezeichnung"), rubrik: kcText("Rubrik"), preis: kcText("Einzelpreis"),
          menge: kcText("Menge") }[c.on] || kcText("Feld fehlt im Formular"),
        missing: true };
    },
    subjectsFor(c) {
      return this.subject(c).missing ? [this.subject(c), ...this.subjects] : this.subjects;
    },
    opsOf(c) {
      return { betrag: ["ab", "unter"], zahl: ["ab", "unter", "ist"], text: ["ist", "nicht", "enthaelt"],
        auswahl: ["ist", "nicht"], mehrfach: ["enthaelt", "nicht"], janein: ["ja", "nein"], neu: ["ja", "nein"],
        datum: ["ab", "unter", "ist"] }[this.subject(c).art];
    },
    opLabel(op, c) {
      if (c && c.on === "person:gruppe") return op === "nicht" ? kcText("ist nicht in") : kcText("ist in");
      const art = c ? c.art || this.subject(c).art : "";
      if (art === "datum") return { ab: kcText("ab dem"), unter: kcText("vor dem"), ist: kcText("ist am") }[op];
      if (art === "neu") return { ja: kcText("ist eine neue Person"), nein: kcText("ist keine neue Person") }[op];
      if (op === "nicht" && art === "mehrfach") return kcText("enthält nicht");
      return { ist: kcText("ist"), nicht: kcText("ist nicht"), enthaelt: kcText("enthält"), ab: kcText("ab"),
        unter: kcText("unter"), ja: kcText("ist Ja"), nein: kcText("ist Nein") }[op];
    },
    // nach der Wahl, wonach gefragt wird: Vergleich und Wert passen zur Art
    pickSubject(c) {
      if (!this.opsOf(c).includes(c.op)) c.op = this.opsOf(c)[0];
      // von Datum zu Datum bleibt der Tag stehen: Das Feld zeigt ihn weiter
      if (!(this.subject(c).art === "datum" && KC_ISO_DAY.test(c.value))) c.value = "";
    },
    // noch eine Bedingung: am Schritt oder in einer Gruppe (beide tragen conditions)
    addCondition(s) {
      const all = this.subjects;
      const first = all.find((x) => x.on.startsWith("feld:")) || all.find((x) => x.on === "rubrik") || all[0];
      const c = { on: first.on, op: "", value: "", key: ++this.serial };
      this.pickSubject(c);
      s.conditions.push(c);
    },
    // eine Gruppe von Bedingungen mit eigener Verknüpfung (C-284): „… und (B oder C)“
    addGroup(s) {
      const group = { group: true, match: s.match === "eine" ? "alle" : "eine", conditions: [], key: ++this.serial };
      this.addCondition(group);
      this.addCondition(group);
      s.conditions.push(group);
    },
    // eine Bedingung aus einer Gruppe nehmen; die leere Gruppe geht mit
    dropIn(list, group, position) {
      group.conditions.splice(position, 1);
      if (!group.conditions.length) list.splice(list.indexOf(group), 1);
    },
    // alle einzelnen Bedingungen einer Liste, auch die in Gruppen
    leaves(list) {
      return list.flatMap((c) => (c.group ? c.conditions : [c]));
    },
    // „wenn“ beginnt mit einer Bedingung
    applied(s) {
      if (s.applies === "wenn" && !s.conditions.length) this.addCondition(s);
    },
    needsPrices(s) {
      return s.applies !== "immer" && this.sumCurrency === null && this.leaves(s.conditions).some((c) => ["summe", "preis"].includes(c.on));
    },
    get stepsJson() {
      const clean = (list) => list.map(({ who, who_value, people }) => ({ who, who_value, people }));
      const one = ({ on, op, value }) => ({ on: this.storedOn(on), op, value });
      return JSON.stringify(this.steps.map((s) => ({
        kind: s.kind, title: s.title, hint: s.hint, need: s.need, button_ok: s.button_ok, button_no: s.button_no,
        note_required: s.note_required, remind_days: s.remind_days, due_days: s.due_days, due_action: s.due_action,
        applies: s.applies, match: s.match, can_withdraw: !!s.can_withdraw,
        stages: s.stages.map(({ name, ready, notice }) => ({ name, ready, notice })),
        conditions: s.conditions.map((c) => (c.group ? { match: c.match, conditions: c.conditions.map(one) } : one(c))),
        parties: clean(s.parties), inform: clean(s.inform),
      })));
    },
    number(index) {
      return this.questions.slice(0, index + 1).filter((q) => q.kind !== "abschnitt").length;
    },
    // wovon abhängen kann, ob die Frage an dieser Stelle erscheint (C-276): die Antworten auf die Fragen davor.
    // Je Frage bis zu sechs Bedingungen (show_rules), verknüpft über show_match (C-277)
    showSubjects(index) {
      const arts = { auswahl: "auswahl", mehrfach: "mehrfach", janein: "janein", bewertung: "wert", text: "text",
        datum: "datum", person: "neu" };
      const asks = (q) => arts[q.kind] && q.label.trim() && (q.kind !== "person" || q.allow_new);
      return this.questions.slice(0, index).filter(asks).map((q) => ({
        on: `k${q.key}`, label: q.label.trim(), art: arts[q.kind],
        options: q.kind === "bewertung" ? ["1", "2", "3", "4", "5"] : (q.options || []).map((o) => o.text.trim()).filter(Boolean),
      }));
    },
    showSubject(c, index) {
      return this.showSubjects(index).find((x) => x.on === c.on) || { on: "", art: "text", options: [] };
    },
    showOps(c, index) {
      return { auswahl: ["ist", "nicht"], mehrfach: ["enthaelt", "nicht"], janein: ["ja", "nein"],
        wert: ["ab", "unter", "ist"], text: ["ist", "nicht", "enthaelt"], neu: ["ja", "nein"],
        datum: ["ab", "unter", "ist"] }[this.showSubject(c, index).art];
    },
    showOpLabel(op, c, index) {
      return this.opLabel(op, { on: "", art: this.showSubject(c, index).art });
    },
    // nach der Wahl der Frage: Vergleich und Wert passen zu ihrer Art
    pickShow(c, index) {
      c.op = this.showOps(c, index)[0];
      if (!(this.showSubject(c, index).art === "datum" && KC_ISO_DAY.test(c.value))) c.value = "";
    },
    // noch eine Bedingung, an der Frage oder in einer ihrer Gruppen; als Vorgabe die Frage direkt davor
    addShow(q, index, group = null) {
      const c = { on: (this.showSubjects(index).at(-1) || { on: "" }).on, op: "", value: "", key: ++this.serial };
      this.pickShow(c, index);
      (group ? group.conditions : q.show_rules).push(c);
    },
    // eine Gruppe von Bedingungen mit eigener Verknüpfung (C-284)
    addShowGroup(q, index) {
      const group = { group: true, match: q.show_match === "eine" ? "alle" : "eine", conditions: [], key: ++this.serial };
      this.addShow(q, index, group);
      this.addShow(q, index, group);
      q.show_rules.push(group);
    },
    dropShowIn(q, group, position) {
      group.conditions.splice(position, 1);
      if (!group.conditions.length) this.dropShow(q, q.show_rules.indexOf(group));
    },
    // „wenn“ beginnt mit einer Bedingung
    showToggled(q, index) {
      if (q.shows === "wenn" && !q.show_rules.length) this.addShow(q, index);
    },
    // ohne Bedingung erscheint die Frage wieder immer
    dropShow(q, position) {
      q.show_rules.splice(position, 1);
      if (!q.show_rules.length) q.shows = "immer";
    },
    storedShow(q) {
      if (q.shows !== "wenn") return null;
      const one = (c) => ({ on: this.questions.findIndex((x) => `k${x.key}` === c.on) + 1, op: c.op, value: c.value });
      return { match: q.show_match,
        conditions: q.show_rules.map((c) => (c.group ? { match: c.match, conditions: c.conditions.map(one) } : one(c))) };
    },
    get questionsJson() {
      return JSON.stringify(
        this.questions.map((q) => ({
          kind: q.kind,
          label: q.label,
          required: q.required,
          other: q.other,
          options: this.hasOptions(q) ? q.options.map((o) => o.text) : [],
          body: q.kind === "kenntnis" ? q.body : "",
          source: q.source,
          allow_new: q.allow_new,
          informed: q.informed,
          like: q.like,
          owners: q.kind === "eintraege" && this.hasOptions(q) ? q.options.map((o) => o.owner) : [],
          show: this.storedShow(q),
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
    const GLIDE_MS = 160; // so lange gleiten die Felder an ihren neuen Platz
    const still = window.matchMedia("(prefers-reduced-motion: reduce)");
    const gliding = new WeakMap(); // Element -> laufende Bewegung
    let settled = 0; // bis dahin gleiten Felder: so lange wird beim Ziehen nicht neu gemessen
    // Wo die sichtbaren Felder gerade stehen (mitten im Gleiten: wo man sie sieht)
    const spots = () => new Map(Object.values(items).filter((el) => el.offsetParent).map((el) => [el, el.getBoundingClientRect()]));
    // Nach dem Umhängen: jedes Feld gleitet von seinem alten Platz an den neuen, statt zu springen
    const glide = (before) => {
      for (const el of before.keys()) gliding.get(el)?.cancel();
      if (still.matches) return;
      for (const [el, from] of before) {
        if (!el.offsetParent) continue; // liegt jetzt im Vorrat
        const to = el.getBoundingClientRect();
        const dx = from.left - to.left;
        const dy = from.top - to.top;
        if (Math.abs(dx) < 1 && Math.abs(dy) < 1) continue;
        gliding.set(el, el.animate([{ transform: `translate(${dx}px, ${dy}px)` }, { transform: "none" }], { duration: GLIDE_MS, easing: "ease-out" }));
        settled = performance.now() + GLIDE_MS;
      }
    };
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
      // Elemente nach der Anordnung einhängen; die Zahl je Zone steuert das Raster (Kachelgrößen folgen von selbst).
      // moved: ein Feld wurde umgesetzt, hinzugefügt oder entfernt, die übrigen gleiten an ihren neuen Platz
      place(moved = false) {
        const root = this.$root;
        const before = moved ? spots() : null;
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
        if (before) glide(before);
      },
      // index: Platz unter den sichtbaren Feldern der Zone (ohne das Feld selbst)
      moveTo(key, zone, index) {
        for (const z of zones) this.layout[z] = this.layout[z].filter((k) => k !== key);
        const before = this.shown(zone)[index];
        this.layout[zone].splice(before ? this.layout[zone].indexOf(before) : this.layout[zone].length, 0, key);
        this.place(true);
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
        this.place(true);
      },
      add(zone, key) {
        if (!this.free(zone).includes(key)) return;
        this.layout[zone].push(key);
        this.menu = null;
        this.place(true);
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
        if (performance.now() < settled) return; // die Felder gleiten noch: ihre Plätze stimmen erst danach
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

  // Organigramm: das ganze Diagramm in einem Ausschnitt. Zoom (Knöpfe, Strg/Cmd + Mausrad, Zwei-Finger-Geste),
  // Verschieben (ziehen oder rollen), Einpassen, Auf- und Zuklappen der Knoten, Vollbild, Druck auf eine Seite.
  // options: focus (der gewählte Knoten, leer: keiner), mode (Zahl der Ebenen bzw. "edit": dafür gilt der gemerkte Klappzustand),
  // detail (unter dem Diagramm steht ein Steckbrief).
  Alpine.data("kcOrgChart", (options) => {
    const MIN = 0.25; // kleinste und größte Zoomstufe
    const MAX = 2;
    const READABLE = 0.7; // kleiner wird nicht eingepasst
    const PRINT_READABLE = 0.6; // kleiner wird A4 nicht empfohlen
    const PAD = 24; // Rand um das Diagramm im Ausschnitt
    const PAPER = { a4: [277, 190], a3: [400, 277] }; // bedruckbare Fläche quer in mm (Rand 10 mm)
    const PRINT_HEAD = 120; // Platz für die Überschrift auf der Druckseite in px
    const FOCUS = ".org-box-on, .org-company-on, .org-stelle-on, .org-position-on";
    const AUTO_FROM = 2; // so viele Ebenen stehen immer offen, auch wenn sie nicht in den Ausschnitt passen
    const SNAP = 16; // so nah am Abgang des Kastens rückt ein Kind genau darunter (align)
    const clamp = (z) => Math.min(MAX, Math.max(MIN, z));
    const read = (area, key) => {
      try {
        return JSON.parse(window[area].getItem(key));
      } catch (e) {
        return null; // gesperrter Speicher oder unlesbarer Wert
      }
    };
    const write = (area, key, value) => {
      try {
        if (value === null) window[area].removeItem(key);
        else window[area].setItem(key, JSON.stringify(value));
      } catch (e) {
        /* privater Modus: gilt nur für diese Seite */
      }
    };
    let pane, chart, sizer;
    let detail = null; // Steckbrief des gewählten Knotens, wenn es einen gibt
    const size = { w: 0, h: 0 }; // natürliche Größe des Diagramms
    const offset = { x: PAD, y: PAD }; // wo es im Rollbereich liegt
    let opened = {}; // vom Benutzer auf- oder zugeklappt: Schlüssel -> offen
    let foldable = []; // Knoten, die autoLevels() auf- und zuklappt (alle ab der zweiten Ebene)
    let drag = null;
    let pinch = null;
    let dragged = false; // der letzte Mausklick war ein Ziehen
    let touched = false; // der Benutzer hat den Ausschnitt schon selbst verändert
    let chosen = null; // für diesen Druck gewähltes Papier

    return {
      zoom: 1,
      full: false,
      fitted: true, // folgt dem Fenster („Einpassen“), sonst gilt die gewählte Stufe
      best: "a4",
      details: true, // der Steckbrief des gewählten Knotens ist offen (Fenster über dem Diagramm)
      levels: Number(options.mode) || 1, // so viele Ebenen sind zu sehen
      depth: options.depth || 1, // so viele hat der Ausschnitt

      init() {
        pane = this.$refs.pane;
        chart = this.$refs.chart;
        sizer = this.$refs.sizer;
        this.full = Boolean(chart) && read("sessionStorage", "kc-org-full") === 1; // ohne Diagramm kein Vollbild
        document.documentElement.style.overflow = this.full ? "hidden" : "";
        if (!chart) return;
        if (options.detail) detail = this.$el.querySelector(".org-detail");
        // wer das Organigramm über einen Verweis verlässt, kommt später nicht im Vollbild zurück
        document.addEventListener("click", (e) => {
          const link = e.target.closest("a[href]");
          if (link && !link.getAttribute("href").startsWith("/organigramm")) write("sessionStorage", "kc-org-full", null);
        });
        // wer einen Knoten wählt oder die Ebenen ändert, sieht das Diagramm danach so, wie der Server es zeigt:
        // eigene Klappzustände gelten dafür nicht mehr (außer beim Bearbeiten)
        document.addEventListener("click", (e) => {
          if (!e.target.closest('a[href^="/organigramm"]') || options.mode === "edit") return;
          opened = {};
          this.saveOpen();
        });
        this.resize();
        const saved = read("localStorage", "kc-org-zoom");
        const kept = read("sessionStorage", "kc-org-view"); // Klick im Diagramm: der Kasten bleibt, wo er war
        write("sessionStorage", "kc-org-view", null);
        this.fitted = typeof saved !== "number";
        if (!this.fitted) this.zoom = clamp(saved);
        // erst die Ebenen nach dem Platz, dann was der Benutzer in dieser Ansicht selbst auf- oder zugeklappt hat
        foldable = [...chart.querySelectorAll("li[data-key]")].filter((li) => Number(li.dataset.depth) >= AUTO_FROM);
        this.autoLevels();
        this.restoreOpen();
        this.measure();
        let focus = options.focus ? chart.querySelector(FOCUS) : null;
        if (focus && !focus.offsetParent) focus = null; // liegt in einem eingeklappten Zweig („Ebenen“)
        if (kept && focus) {
          this.zoom = clamp(kept.z);
          this.apply();
          const box = focus.getBoundingClientRect();
          const view = pane.getBoundingClientRect();
          pane.scrollLeft += box.left - view.left - kept.x;
          pane.scrollTop += box.top - view.top - kept.y;
          touched = true;
        } else {
          if (this.fitted) this.fit();
          else {
            this.zoom = clamp(saved);
            this.apply();
            this.showRoot();
          }
          if (focus) {
            this.center(focus);
            focus.classList.add("org-flash");
          }
        }
        pane.classList.add("org-ready");

        new ResizeObserver(() => {
          this.measure();
          if (this.fitted && !touched) {
            this.fit();
            if (focus) this.center(focus);
          } else this.apply();
        }).observe(chart);
        window.addEventListener("resize", () => {
          this.resize();
          this.autoLevels();
          if (this.fitted) this.fit();
          else this.apply();
        });
        pane.addEventListener("wheel", (e) => this.onWheel(e), { passive: false });
        pane.addEventListener("pointerdown", (e) => this.onPointerDown(e));
        pane.addEventListener("pointermove", (e) => this.onPointerMove(e));
        pane.addEventListener("pointerup", () => this.onPointerUp());
        pane.addEventListener("pointercancel", () => this.onPointerUp());
        pane.addEventListener("click", (e) => this.onClick(e), true);
        pane.addEventListener("dragstart", (e) => e.preventDefault()); // Verweise nicht als Symbol wegziehen
        pane.addEventListener("touchstart", (e) => this.onTouch(e), { passive: false });
        pane.addEventListener("touchmove", (e) => this.onTouch(e), { passive: false });
        pane.addEventListener("touchend", (e) => this.onTouch(e));
        pane.addEventListener("touchcancel", (e) => this.onTouch(e));
        // Safari auf dem Mac meldet die Zwei-Finger-Geste des Touchpads so
        pane.addEventListener("gesturestart", (e) => {
          e.preventDefault();
          pinch = { z: this.zoom };
        });
        pane.addEventListener("gesturechange", (e) => {
          e.preventDefault();
          if (pinch) this.zoomAt(pinch.z * e.scale, e.clientX, e.clientY);
        });
        pane.addEventListener("gestureend", () => {
          pinch = null;
        });
        window.addEventListener("beforeprint", () => this.preparePrint(chosen || this.bestPaper()));
        window.addEventListener("afterprint", () => {
          chosen = null;
        });
      },

      // --- Größe und Lage ---------------------------------------------------------------------------------
      measure() {
        this.align();
        size.w = chart.offsetWidth;
        size.h = chart.offsetHeight;
      },
      // Die Linie vom Kasten nach unten sitzt in der Mitte seiner Kinder, die Linie zu einem Kind in dessen Mitte.
      // Sind die Geschwister ungleich breit, liegen beide oft nur wenige Pixel auseinander: ein kleiner Versatz, der
      // wie ein Fehler aussieht. Liegt ein Kind so nah (SNAP), bekommt die Reihe auf einer Seite so viel Rand, dass
      // es genau unter dem Kasten steht. Gerechnet wird von unten nach oben aus den gemessenen Breiten, damit der
      // Browser das Diagramm nur einmal neu setzt.
      align() {
        const lists = [...chart.querySelectorAll("ul ul:not(.org-stack)")];
        for (const ul of lists) ul.style.paddingLeft = ul.style.paddingRight = "";
        const z = chart.getBoundingClientRect().width / chart.offsetWidth || 1;
        const width = (el) => el.getBoundingClientRect().width / z;
        const grown = new Map(); // Liste -> ihre Breite mit dem Rand
        const pads = [];
        for (const ul of lists.reverse()) {
          if (!ul.offsetParent) continue; // eingeklappt
          const items = [...ul.children];
          const widths = items.map((li) => {
            const own = width(li);
            const below = li.querySelector(":scope > ul");
            if (!below || !grown.has(below)) return own;
            const style = getComputedStyle(li);
            return Math.max(own, grown.get(below) + parseFloat(style.paddingLeft) + parseFloat(style.paddingRight));
          });
          const total = widths.reduce((sum, w) => sum + w, 0);
          let shift = 0;
          // Spalten einer Liste (.org-stackcol) hängen links an ihrer Linie, nicht in der Mitte
          if (items.length > 1 && !items.some((li) => li.classList.contains("org-stackcol"))) {
            let left = 0;
            let nearest = Infinity;
            for (const w of widths) {
              const off = total / 2 - (left + w / 2);
              if (Math.abs(off) < Math.abs(nearest)) nearest = off;
              left += w;
            }
            if (Math.abs(nearest) > 0.5 && Math.abs(nearest) <= SNAP) shift = nearest;
          }
          if (shift) pads.push([ul, shift > 0 ? "paddingLeft" : "paddingRight", 2 * Math.abs(shift)]);
          grown.set(ul, total + 2 * Math.abs(shift));
        }
        for (const [ul, side, pad] of pads) ul.style[side] = pad + "px";
      },
      // Höhe des Ausschnitts: bis zum unteren Fensterrand; steht der Steckbrief darunter, bleibt er in Sicht
      resize() {
        if (this.full) {
          // die Höhe ergibt sich aus dem Fenster; der Steckbrief liegt oben rechts über dem Ausschnitt
          if (detail) {
            detail.style.setProperty("--org-popup-top", pane.getBoundingClientRect().top + 12 + "px");
            detail.style.setProperty("--org-popup-h", pane.clientHeight - 24 + "px");
          }
          return;
        }
        const top = pane.getBoundingClientRect().top + window.scrollY;
        let height = window.innerHeight - top - 24;
        // schmal steht der Steckbrief unter dem Diagramm und soll in Sicht bleiben
        if (options.detail && window.innerWidth < 1024) height = Math.min(height, window.innerHeight * 0.6);
        height = Math.max(height, Math.min(360, window.innerHeight * 0.7));
        pane.style.setProperty("--org-pane-h", height + "px");
        if (detail) {
          // breit liegt er als Fenster über dem Diagramm: oben rechts im Ausschnitt, höchstens so hoch wie dieser
          const top = pane.getBoundingClientRect().top - detail.parentElement.getBoundingClientRect().top;
          detail.style.setProperty("--org-popup-top", top + 12 + "px");
          detail.style.setProperty("--org-popup-h", height - 24 + "px");
        }
      },
      // Breite, die das offene Fenster des Steckbriefs rechts verdeckt; das Diagramm bleibt daneben, wenn Platz ist
      covered() {
        if (!detail || !this.details || getComputedStyle(detail).position === "static") return 0;
        const width = detail.offsetWidth + 24;
        return pane.clientWidth - width >= 480 ? width : 0;
      },
      toggleDetails() {
        this.details = !this.details;
        this.$nextTick(() => {
          this.autoLevels();
          if (this.fitted) this.fit();
          else this.apply();
        });
      },
      apply() {
        const z = this.zoom;
        const covered = this.covered();
        offset.x = Math.max(PAD, (pane.clientWidth - covered - size.w * z) / 2); // passt es hinein, steht es mittig
        sizer.style.setProperty("--org-w", size.w * z + 2 * PAD + covered + "px");
        sizer.style.setProperty("--org-h", size.h * z + 2 * PAD + "px");
        chart.style.setProperty("--org-t", `translate(${offset.x}px, ${offset.y}px) scale(${z})`);
        chart.style.setProperty("--org-lw", Math.min(3, Math.max(1, 1 / z)) + "px"); // Linien bleiben sichtbar
      },
      // Zoomstufe setzen; der Punkt unter (clientX, clientY) bleibt, wo er ist (sonst die Mitte des Ausschnitts)
      zoomAt(z, clientX, clientY) {
        const view = pane.getBoundingClientRect();
        const px = clientX === undefined ? pane.clientWidth / 2 : clientX - view.left;
        const py = clientY === undefined ? pane.clientHeight / 2 : clientY - view.top;
        const x = (pane.scrollLeft + px - offset.x) / this.zoom;
        const y = (pane.scrollTop + py - offset.y) / this.zoom;
        this.zoom = clamp(z);
        this.fitted = false;
        touched = true;
        this.apply();
        pane.scrollLeft = x * this.zoom + offset.x - px;
        pane.scrollTop = y * this.zoom + offset.y - py;
        write("localStorage", "kc-org-zoom", Math.round(this.zoom * 100) / 100);
      },
      zoomBy(factor) {
        this.zoomAt(this.zoom * factor);
      },
      actual() {
        this.zoomAt(1);
      },
      // so groß, dass alles hineinpasst; wäre das zu klein zum Lesen, steht die Spitze oben in der Mitte
      fit() {
        this.measure();
        const width = pane.clientWidth - this.covered() - 2 * PAD;
        const z = Math.min(width / size.w, (pane.clientHeight - 2 * PAD) / size.h, 1);
        this.zoom = clamp(Math.max(z, READABLE));
        this.fitted = true;
        touched = false;
        this.apply();
        this.showRoot();
        write("localStorage", "kc-org-zoom", "fit");
      },
      showRoot() {
        const root = chart.querySelector("a");
        pane.scrollTop = 0;
        if (root) this.center(root, false);
      },
      center(el, vertical = true) {
        const box = el.getBoundingClientRect();
        const view = pane.getBoundingClientRect();
        pane.scrollLeft += box.left + box.width / 2 - view.left - (pane.clientWidth - this.covered()) / 2;
        if (vertical) pane.scrollTop += box.top + box.height / 2 - view.top - pane.clientHeight / 2;
      },
      // Vollbild gilt für die Sitzung: Ein Klick auf einen Knoten, den Pfad oder die Ebenen lädt die Seite neu und
      // soll es nicht beenden (base: das kleine Skript an der Bühne setzt es schon vor dem Zeichnen).
      toggleFull() {
        this.full = !this.full;
        write("sessionStorage", "kc-org-full", this.full ? 1 : null);
        document.documentElement.style.overflow = this.full ? "hidden" : "";
        this.$nextTick(() => {
          this.resize();
          this.autoLevels();
          if (this.fitted) this.fit();
          else this.apply();
        });
      },

      // --- Auf- und Zuklappen -----------------------------------------------------------------------------
      setOpen(li, open) {
        li.classList.toggle("org-closed", !open);
        const button = li.querySelector(":scope > .org-toggle");
        if (button) button.setAttribute("aria-expanded", open.toString());
      },
      // Der Klappzustand der Sitzung: was der Benutzer auf- oder zugeklappt hat, gilt weiter, solange Auswahl und
      // Zahl der Ebenen gleich bleiben (beim Bearbeiten, wo der ganze Aufbau stehen bleibt, auch über die Auswahl hinweg)
      saveOpen() {
        write("sessionStorage", "kc-org-open", { mode: options.mode, map: opened, focus: options.focus });
      },
      restoreOpen() {
        const saved = read("sessionStorage", "kc-org-open") || {};
        const same = saved.mode === options.mode && (saved.focus === options.focus || options.mode === "edit");
        opened = same && saved.map ? saved.map : {};
        for (const li of chart.querySelectorAll("li[data-key]")) {
          if (li.dataset.key in opened) this.setOpen(li, opened[li.dataset.key]);
        }
        this.saveOpen();
        this.countLevels();
      },
      // so viele Ebenen sind gerade zu sehen: das zeigt „Ebenen“, und von dort gehen − und +
      countLevels() {
        let deepest = 1;
        for (const li of chart.querySelectorAll("li[data-depth]")) {
          if (li.offsetParent) deepest = Math.max(deepest, Number(li.dataset.depth));
        }
        this.levels = deepest;
      },
      levelUrl(levels) {
        return options.levelUrl.replace("EBENEN", Math.max(1, levels));
      },
      // Ohne gewählte Zahl (options.auto) klappt das Diagramm so viele Ebenen auf, wie in den Ausschnitt passen:
      // beim Einpassen noch lesbar verkleinert, sonst in der gewählten Zoomstufe; mindestens AUTO_FROM. Das gilt
      // für jeden Ausschnitt, auch für eine gewählte Abteilung. Wer selbst auf- oder zuklappt oder die Ebenen
      // wählt, behält seine Ansicht.
      autoLevels() {
        if (!options.auto || !foldable.length || Object.keys(opened).length) return;
        const z = this.fitted ? READABLE : this.zoom;
        const width = pane.clientWidth - this.covered() - 2 * PAD;
        const height = pane.clientHeight - 2 * PAD;
        const show = (levels) => {
          for (const li of foldable) this.setOpen(li, Number(li.dataset.depth) < levels);
        };
        let best = Math.min(AUTO_FROM, this.depth);
        for (let levels = best + 1; levels <= this.depth; levels++) {
          show(levels);
          if (chart.offsetWidth * z > width || chart.offsetHeight * z > height) break;
          best = levels;
        }
        show(best);
        this.countLevels();
        this.measure();
      },
      toggle(button) {
        const li = button.closest("li");
        const before = button.getBoundingClientRect();
        const open = li.classList.contains("org-closed");
        this.setOpen(li, open);
        opened[li.dataset.key] = open;
        this.saveOpen();
        this.countLevels();
        touched = true;
        this.measure();
        this.apply();
        const after = button.getBoundingClientRect(); // der Knopf bleibt unter dem Zeiger
        pane.scrollLeft += after.left - before.left;
        pane.scrollTop += after.top - before.top;
      },

      // --- Maus, Rad, Finger ------------------------------------------------------------------------------
      onWheel(e) {
        if (!e.ctrlKey && !e.metaKey) return; // ohne Taste rollt der Ausschnitt
        e.preventDefault();
        const delta = e.deltaY * (e.deltaMode === 1 ? 33 : 1);
        this.zoomAt(this.zoom * Math.exp(-delta * 0.002), e.clientX, e.clientY);
      },
      onPointerDown(e) {
        if (e.pointerType !== "mouse" || e.button !== 0 || e.target.closest("button")) return;
        if (e.target === pane && (e.offsetX > pane.clientWidth || e.offsetY > pane.clientHeight)) return; // Rollbalken
        drag = { x: e.clientX, y: e.clientY, left: pane.scrollLeft, top: pane.scrollTop, moved: false };
        dragged = false;
      },
      onPointerMove(e) {
        if (!drag) return;
        if (!(e.buttons & 1)) return this.onPointerUp();
        const dx = e.clientX - drag.x;
        const dy = e.clientY - drag.y;
        if (!drag.moved) {
          if (Math.hypot(dx, dy) < 5) return; // noch ein Klick
          drag.moved = true;
          touched = true;
          pane.setPointerCapture(e.pointerId);
          pane.classList.add("org-grabbing");
        }
        pane.scrollLeft = drag.left - dx;
        pane.scrollTop = drag.top - dy;
      },
      onPointerUp() {
        if (drag && drag.moved) {
          dragged = true;
          pane.classList.remove("org-grabbing");
          setTimeout(() => {
            dragged = false;
          }, 50);
        }
        drag = null;
      },
      onClick(e) {
        if (dragged) {
          e.preventDefault(); // das Loslassen nach dem Ziehen ist kein Klick auf den Kasten
          e.stopPropagation();
          return;
        }
        const button = e.target.closest("[data-toggle]");
        if (button) return this.toggle(button);
        // beim Bearbeiten bleibt der ganze Aufbau stehen: der angeklickte Kasten soll dann bleiben, wo er ist
        const link = e.target.closest("a[href]");
        if (link && options.mode === "edit") {
          const box = link.getBoundingClientRect();
          const view = pane.getBoundingClientRect();
          write("sessionStorage", "kc-org-view", { z: this.zoom, x: box.left - view.left, y: box.top - view.top });
        }
      },
      // zwei Finger: Abstand ändert die Zoomstufe um die Mitte zwischen den Fingern; ein Finger rollt wie gewohnt
      onTouch(e) {
        if (e.touches.length !== 2) {
          pinch = null;
          return;
        }
        const [a, b] = e.touches;
        const distance = Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY);
        if (e.cancelable) e.preventDefault();
        if (!pinch || e.type === "touchstart") pinch = { z: this.zoom, distance };
        else this.zoomAt((pinch.z * distance) / pinch.distance, (a.clientX + b.clientX) / 2, (a.clientY + b.clientY) / 2);
      },

      // --- Druck: immer das ganze Diagramm, auf eine Seite verkleinert ----------------------------------------
      // Maßstab, mit dem das ganze Diagramm auf eine Seite passt
      printScale(paper) {
        const [width, height] = PAPER[paper].map((mm) => (mm * 96) / 25.4);
        return Math.min(width / size.w, (height - PRINT_HEAD) / size.h, 1);
      },
      bestPaper() {
        this.measure();
        return this.printScale("a4") >= PRINT_READABLE ? "a4" : "a3";
      },
      preparePrint(paper) {
        this.measure();
        const scale = this.printScale(paper);
        sizer.style.setProperty("--org-pw", size.w * scale + "px");
        sizer.style.setProperty("--org-ph", size.h * scale + "px");
        chart.style.setProperty("--org-ps", scale);
        let page = document.getElementById("org-page");
        if (!page) {
          page = document.createElement("style");
          page.id = "org-page";
          document.head.appendChild(page);
        }
        page.textContent = `@page { size: ${paper.toUpperCase()} landscape; margin: 10mm; }`;
      },
      exportPdf(paper) {
        if (!chart) return window.print();
        chosen = paper;
        this.preparePrint(paper);
        window.print();
      },
    };
  });

  // Baum zum Auf- und Zuklappen (<details data-tree-key>): was man öffnet oder schließt, merkt sich der Browser
  // unter name. Einträge mit data-tree-fixed hat der Server geöffnet (Weg zum gewählten Eintrag, Treffer einer
  // Suche); sie sind beim Laden immer offen und zählen nicht als eigene Wahl.
  Alpine.data("kcTree", (name) => ({
    init() {
      let saved = {};
      try {
        saved = JSON.parse(localStorage.getItem(name)) || {};
      } catch (e) {
        /* gesperrter Speicher oder unlesbarer Wert: alles bleibt, wie der Server es zeigt */
      }
      for (const fold of this.$el.querySelectorAll("details[data-tree-key]")) {
        const key = fold.dataset.treeKey;
        if (!fold.hasAttribute("data-tree-fixed") && key in saved) fold.open = Boolean(saved[key]);
        fold.querySelector("summary").setAttribute("aria-expanded", fold.open.toString());
      }
      // „toggle“ steigt nicht auf, deshalb in der Fangphase
      this.$el.addEventListener(
        "toggle",
        (event) => {
          const fold = event.target;
          if (!fold.dataset || !fold.dataset.treeKey) return;
          fold.querySelector("summary").setAttribute("aria-expanded", fold.open.toString());
          if (fold.hasAttribute("data-tree-fixed")) return;
          saved[fold.dataset.treeKey] = fold.open;
          try {
            localStorage.setItem(name, JSON.stringify(saved));
          } catch (e) {
            /* privater Modus: gilt nur für diese Seite */
          }
        },
        true,
      );
    },
  }));

  // Farbmodus: System, Hell oder Dunkel (theme.js)
  // Verlauf des Rücklaufs einer Umfrage (C-240): Der Zeiger sucht den Tag, ein Fadenkreuz und ein Schild nennen
  // seine Zahlen; mit den Pfeiltasten geht es Tag für Tag. Alle Werte stehen auch in der Tabelle der Seite.
  Alpine.data("kcCourse", (days) => ({
    days,
    at: null,
    get day() {
      return this.days[this.at ?? this.days.length - 1];
    },
    move(event) {
      const box = this.$refs.plot.getBoundingClientRect();
      const x = ((event.clientX - box.left) / box.width) * 100;
      let best = 0;
      for (let index = 1; index < this.days.length; index += 1) {
        if (Math.abs(this.days[index].x - x) < Math.abs(this.days[best].x - x)) best = index;
      }
      this.at = best;
    },
    step(by) {
      const from = this.at ?? (by > 0 ? -1 : this.days.length);
      this.at = Math.min(this.days.length - 1, Math.max(0, from + by));
    },
  }));

  // Karte „Umsetzung“ am Antrag (C-289): Zustand je Position; die Zahl am Knopf „Mitteilung senden“ folgt der Wahl
  Alpine.data("kcStages", (items) => ({
    copied: false,
    z: Object.fromEntries(items.map((i) => [i.id, i.stage])),
    get waiting() {
      return items.filter((i) => i.ready.includes(this.z[i.id]) && !(i.told && this.z[i.id] === i.stage)).length;
    },
    get changed() {
      return items.some((i) => this.z[i.id] !== i.stage);
    },
  }));

  Alpine.data("kcTheme", () => ({
    pref: window.nkcTheme.pref(),
    choose(pref) {
      window.nkcTheme.set(pref);
      this.pref = pref;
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
        if (!response.ok) {
          // nur eine Meldung des Servers kommt auf die Seite, nie die Fehlermeldung des Browsers („Failed to fetch“)
          const detail = (await response.json().catch(() => ({}))).detail;
          const failure = new Error(typeof detail === "string" && detail ? detail : kcText("Die Suche ist fehlgeschlagen."));
          failure.fromServer = true;
          throw failure;
        }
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
        if (this.searched) this.answerError = kcText("Die KI-Antwort konnte nicht erzeugt werden.");
        else {
          this.hits = [];
          this.error = err.fromServer ? err.message : kcText("Die Suche ist fehlgeschlagen. Bitte versuchen Sie es noch einmal.");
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
    ownKinds: ["seite", "prozess", "nachricht", "kontakt", "organigramm", "formular", "eigentuemer", "it"],  // Angaben aus dem Produkt: Sie haben einen Titel, keinen Dateinamen
    badgeClass(ext) {
      const file = { pdf: "badge-pdf", xlsx: "badge-sheet", docx: "badge-doc", pptx: "badge-slide" };
      return this.ownKinds.includes(ext) ? "badge-process" : `badge-ext ${file[ext] || ""}`.trim();  // Dateiendung: bleibt groß
    },
    badgeLabel(ext) {  // die Art steht ohne Umlaut in der Datenbank
      return { eigentuemer: "Eigentümer" }[ext] || ext;
    },
  }));
});

// Schnellzugriff (C-220): Strg+K (am Mac ⌘K) oder ein Element mit data-quick-open öffnet das Fenster #kc-quick
// (base.html). Ohne Eingabe stehen dort die Reiter der Seitenleiste; beim Tippen kommen die Treffer von
// /schnellzugriff dazu (Personen, Nachrichten, Termine, Bereiche, Formulare, Dokumente – nur was die Person sehen
// darf). Pfeiltasten wählen, Enter öffnet, Escape schließt.
(() => {
  const dialog = document.getElementById("kc-quick");
  if (!dialog) return;
  const input = dialog.querySelector(".quick-input");
  const list = dialog.querySelector(".quick-list");
  const words = {};
  dialog.querySelectorAll("[data-quick-text]").forEach((part) => { words[part.dataset.quickText] = part.textContent; });
  let pages = null;
  let groups = [];
  let active = 0;
  let timer = 0;
  let serial = 0;

  if (/Mac|iPhone|iPad/.test(navigator.platform || "")) {
    document.querySelectorAll("[data-quick-open] kbd").forEach((kbd) => { kbd.textContent = "⌘K"; });
  }

  // Die Reiter stehen schon in der Seitenleiste: von dort lesen, statt sie ein zweites Mal auszuliefern
  function navPages() {
    if (pages) return pages;
    pages = [];
    const seen = new Set();
    document.querySelectorAll("nav[data-hauptnavigation] a[href]").forEach((link) => {
      if (link.closest(".nav-tree")) return;
      const href = link.getAttribute("href");
      const title = (link.querySelector("span") || link).textContent.trim();
      if (!title || seen.has(href)) return;
      seen.add(href);
      const parent = link.closest("details");
      const above = parent ? parent.querySelector("summary span").textContent.trim() : "";
      pages.push({ title, href, sub: above !== title ? above : "" });
    });
    pages.push({ title: words.account, href: "/konto", sub: "" });
    return pages;
  }

  function items() {
    return Array.from(list.querySelectorAll(".quick-item"));
  }

  function select(index, scroll) {
    const all = items();
    if (!all.length) return;
    active = (index + all.length) % all.length;
    all.forEach((item, i) => item.setAttribute("aria-selected", (i === active).toString()));
    input.setAttribute("aria-activedescendant", all[active].id);
    if (scroll) all[active].scrollIntoView({ block: "nearest" });
  }

  function render() {
    const typed = input.value.trim();
    const parts = typed.toLowerCase().split(/\s+/).filter(Boolean);
    const found = navPages().filter((page) => parts.every((part) => page.title.toLowerCase().includes(part)));
    const shown = [];
    if (found.length) shown.push({ label: words.pages, items: typed ? found.slice(0, 6) : found });
    if (typed.length >= 2) groups.forEach((group) => shown.push(group));
    if (typed && dialog.dataset.search) {
      shown.push({ label: "", items: [{ title: `${words.ask}: „${typed}“`, sub: "",
                                         href: `${dialog.dataset.search}?frage=${encodeURIComponent(typed)}` }] });
    }
    list.textContent = "";
    let number = 0;
    shown.forEach((group) => {
      if (group.label) {
        const head = document.createElement("p");
        head.className = "quick-group";
        head.textContent = group.label;
        list.appendChild(head);
      }
      group.items.forEach((item) => {
        const link = document.createElement("a");
        link.className = "quick-item";
        link.id = `kc-quick-${number}`;
        link.href = item.href;
        link.setAttribute("role", "option");
        const index = number;
        link.addEventListener("mousemove", () => { if (active !== index) select(index, false); });
        const title = document.createElement("span");
        title.className = "quick-title";
        title.textContent = item.title;
        link.appendChild(title);
        if (item.sub) {
          const sub = document.createElement("span");
          sub.className = "quick-sub";
          sub.textContent = item.sub;
          link.appendChild(sub);
        }
        list.appendChild(link);
        number += 1;
      });
    });
    if (!number) {
      const none = document.createElement("p");
      none.className = "quick-none";
      none.textContent = words.none;
      list.appendChild(none);
      input.removeAttribute("aria-activedescendant");
      return;
    }
    select(0, false);
    list.scrollTop = 0;
  }

  function load() {
    const typed = input.value.trim();
    const mine = ++serial; // eine ältere Antwort überschreibt keine neuere
    if (typed.length < 2) return;
    fetch(`/schnellzugriff?q=${encodeURIComponent(typed)}`, { headers: { Accept: "application/json" } })
      .then((response) => (response.ok ? response.json() : { groups: [] }))
      .then((data) => {
        if (mine !== serial || !dialog.open) return;
        groups = data.groups || [];
        render();
      })
      .catch(() => {});
  }

  function open() {
    if (dialog.open) return;
    input.value = "";
    groups = [];
    render();
    dialog.showModal();
    input.focus();
  }

  input.addEventListener("input", () => {
    if (input.value.trim().length < 2) { groups = []; serial += 1; }
    render();
    clearTimeout(timer);
    timer = setTimeout(load, 140);
  });
  input.addEventListener("keydown", (event) => {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      select(active + (event.key === "ArrowDown" ? 1 : -1), true);
    } else if (event.key === "Enter") {
      event.preventDefault();
      const chosen = items()[active];
      if (chosen) window.location.assign(chosen.href);
    }
  });
  document.addEventListener("keydown", (event) => {
    if ((event.ctrlKey || event.metaKey) && !event.altKey && !event.shiftKey && event.key.toLowerCase() === "k") {
      event.preventDefault();
      if (dialog.open) dialog.close(); else open();
    }
  });
  document.addEventListener("click", (event) => {
    if (event.target.closest("[data-quick-open]")) {
      event.preventDefault();
      open();
    } else if (event.target === dialog || event.target.closest("[data-quick-close]")) {
      dialog.close();
    }
  });
})();

// Reiter und Filter (C-251): Wie in der Seitenleiste wandert die Fläche hinter dem gewählten Punkt vom alten zum
// neuen, statt umzuspringen. Gilt für jede Leiste aus Chips (.chip / .chip-on) und für Umschalter (.view-switch),
// ohne dass die Vorlage etwas dazu sagt: Eine Leiste ist das Element, in dem die Punkte nebeneinander stehen.
// - Wechsel auf derselben Seite (Filter, Auswahl im Formular): Ein Punkt verliert die Markierung, ein anderer
//   bekommt sie – die Fläche gleitet zwischen beiden.
// - Wechsel mit Laden einer Seite (Reiter, Filter als Verweis): Beim Verlassen merkt sich die Seite je Leiste, wo
//   der gewählte Punkt stand; die neue Seite lässt die Fläche von dort kommen. Leisten erkennen sich an ihren
//   Beschriftungen wieder, auch wenn die Reiter auf verschiedenen Adressen liegen.
// Sind mehrere Punkte gewählt (Mehrfachauswahl), bewegt sich nichts. Bei „Bewegung reduzieren“ ebenso.
(() => {
  const KEY = "kc-gleiten";
  const ITEM = ".chip, .view-switch";
  const reduce = window.matchMedia("(prefers-reduced-motion: reduce)");
  const main = document.getElementById("inhalt");
  if (!main || !Element.prototype.animate) return;
  const chosen = new WeakMap(); // Leiste → zuletzt gewählter Punkt
  const running = new WeakMap(); // Leiste → Aufräumen der laufenden Bewegung

  const isItem = (el) => el.nodeType === 1 && el.matches(ITEM);
  const isOn = (el) => el.classList.contains("chip-on") || el.classList.contains("view-switch-on");
  const items = (bar) => Array.from(bar.children).filter(isItem);
  // der eine gewählte Punkt der Leiste, sonst nichts (keiner oder mehrere)
  function current(bar) {
    const on = items(bar).filter(isOn);
    return on.length === 1 ? on[0] : null;
  }
  function bars() {
    const found = new Set();
    main.querySelectorAll(ITEM).forEach((el) => found.add(el.parentElement));
    return Array.from(found);
  }
  // Woran sich eine Leiste auf der nächsten Seite wiedererkennt: ihre Beschriftungen ohne Zähler
  function signature(bar) {
    return items(bar).map((el) => el.textContent.replace(/[\d·.,]+/g, "").replace(/\s+/g, " ").trim()).join("|");
  }
  // Platz eines Punkts innerhalb seiner Leiste
  function place(bar, el) {
    const outer = bar.getBoundingClientRect();
    const box = el.getBoundingClientRect();
    return { x: box.left - outer.left - bar.clientLeft + bar.scrollLeft, y: box.top - outer.top - bar.clientTop + bar.scrollTop,
      w: box.width, h: box.height };
  }
  const frame = (p) => ({ left: `${p.x}px`, top: `${p.y}px`, width: `${p.w}px`, height: `${p.h}px` });

  function glide(bar, from, to) {
    if (reduce.matches || !to.isConnected || !bar.offsetParent) return;
    if (running.has(bar)) running.get(bar)();
    const end = place(bar, to);
    if (Math.abs(from.x - end.x) < 1 && Math.abs(from.y - end.y) < 1 && Math.abs(from.w - end.w) < 1) return;
    const off = items(bar).find((el) => el !== to && !isOn(el));
    if (!off) return;
    const on = getComputedStyle(to);
    const plain = getComputedStyle(off);
    const pill = document.createElement("span");
    pill.className = "glide-pill";
    pill.setAttribute("aria-hidden", "true");
    Object.assign(pill.style, frame(end), { borderRadius: on.borderRadius, borderWidth: on.borderTopWidth,
      borderColor: on.borderTopColor, backgroundColor: on.backgroundColor });
    const fixed = getComputedStyle(bar).position === "static";
    if (fixed) bar.style.position = "relative";
    // Bis die Fläche ankommt, sieht das Ziel aus wie die anderen Punkte; seine Schrift ist schon die gewählte
    to.style.backgroundColor = plain.backgroundColor;
    to.style.borderColor = plain.borderTopColor;
    bar.append(pill);
    let over = false;
    const done = () => {
      if (over) return;
      over = true;
      running.delete(bar);
      pill.remove();
      to.style.backgroundColor = "";
      to.style.borderColor = "";
      if (fixed) bar.style.position = "";
      [to, bar].forEach((el) => { if (!el.getAttribute("style")) el.removeAttribute("style"); });
    };
    running.set(bar, done);
    pill.animate([frame(from), frame(end)], { duration: 220, easing: "cubic-bezier(0.3, 0.7, 0.2, 1)" }).finished.then(done, done);
  }

  // Seite geladen: Stand der vorigen Seite holen (nur frisch, nur einmal) und die Fläche von dort kommen lassen
  let before = {};
  try {
    const kept = JSON.parse(sessionStorage.getItem(KEY) || "null");
    sessionStorage.removeItem(KEY);
    if (kept && Date.now() - kept.t < 5000) before = kept.bars || {};
  } catch (e) { /* ohne Speicher springt die Markierung wie bisher */ }
  bars().forEach((bar) => {
    const on = current(bar);
    chosen.set(bar, on);
    const from = on && before[signature(bar)];
    if (!from) return;
    // Kommt der Inhalt der Seite gerade herein (html[data-enter]), bleibt die Leiste dabei stehen
    for (let el = bar; el && el !== main; el = el.parentElement) {
      if (getComputedStyle(el).animationName !== "none") {
        el.style.animation = "none";
        setTimeout(() => { el.style.animation = ""; }, 1100);
      }
    }
    glide(bar, { x: from[0], y: from[1], w: from[2], h: from[3] }, on);
  });
  window.addEventListener("pagehide", () => {
    const kept = {};
    bars().forEach((bar) => {
      const on = current(bar);
      if (!on || !bar.offsetParent) return;
      const p = place(bar, on);
      kept[signature(bar)] = [p.x, p.y, p.w, p.h].map((n) => Math.round(n * 10) / 10);
    });
    try {
      sessionStorage.setItem(KEY, JSON.stringify({ t: Date.now(), bars: kept }));
    } catch (e) { /* siehe oben */ }
  });

  // Auf derselben Seite: Wechselt in einer Leiste der gewählte Punkt, gleitet die Fläche vom alten zum neuen
  let waiting = new Set();
  function settle() {
    const changed = waiting;
    waiting = new Set();
    changed.forEach((bar) => {
      if (!bar.isConnected) return;
      const on = current(bar);
      const was = chosen.get(bar);
      chosen.set(bar, on);
      if (on && was && was !== on && was.isConnected && was.parentElement === bar) glide(bar, place(bar, was), on);
    });
  }
  new MutationObserver((records) => {
    const first = !waiting.size;
    records.forEach((record) => {
      if (record.type === "attributes") {
        if (isItem(record.target)) waiting.add(record.target.parentElement);
      } else {
        // neue Punkte (Leisten, die erst das Skript der Seite füllt): merken, was gewählt ist, ohne Bewegung
        record.addedNodes.forEach((node) => {
          if (node.nodeType !== 1 || node.classList.contains("glide-pill")) return;
          const fresh = isItem(node) ? [node] : Array.from(node.querySelectorAll(ITEM));
          fresh.forEach((el) => { if (!chosen.has(el.parentElement)) chosen.set(el.parentElement, current(el.parentElement)); });
        });
      }
    });
    if (first && waiting.size) requestAnimationFrame(settle);
  }).observe(main, { subtree: true, childList: true, attributes: true, attributeFilter: ["class"] });
})();
