"""Berechtigungsgruppen in der Verwaltung (C-148): die gelesenen Gruppen, wer über sie entscheidet, Abgleich. Anträge
auf diese Gruppen sind Antragsformulare (app/web/form_pages.py)."""

import logging
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Request

from app import permgroups, syncjobs
from app.auth.deps import csrf_protect, current_session, require
from app.auth.service import Session, User
from app.connections import connection_url
from app.web.common import redirect, render

router = APIRouter(include_in_schema=False)
log = logging.getLogger("kc.permgroups")
GROUPS_PAGE = "/verwaltung/berechtigungsgruppen"
CONNECTION = connection_url("berechtigungsgruppen")
ADMIN = Depends(require("admin"))
# Ansichten der Liste „Gruppen ansehen“. Die erste ist die Vorgabe: was im Antrag unter „Einzelne Rechte“ zur Wahl steht.
GROUP_VIEWS = (("", "Beantragbar"), ("alle", "Alle"), ("auswahl", "Nicht zur Auswahl"), ("begleit", "Wird mit beantragt"),
               ("nie", "Nie beantragbar"), ("offen", "Ohne Eigentümer"), ("konto", "Eigentümer ohne Konto"),
               ("ort", "Ohne Ort"))
GROUP_FILTERS = {
    "": lambda g: not (g["barred"] or g["hidden"] or g["companion"]),
    "alle": lambda g: True,
    "auswahl": lambda g: g["hidden"] and not g["barred"] and not g["companion"],
    "begleit": lambda g: g["companion"] and not g["barred"],
    "nie": lambda g: g["barred"],
    "offen": lambda g: not g["owner_email"] and not g["companion"],  # Begleitgruppen folgen ihrer Gruppe
    "konto": lambda g: bool(g["owner_email"]) and not g["has_account"],
    "ort": lambda g: g["area"] == "ad" and not g["place_id"],  # nur mit dem Schalter „Dateneigentümer“
}
ALWAYS = ("", "alle")  # stehen auch mit 0 Gruppen da


# --- Verwaltung: gelesene Gruppen und wer über sie entscheidet ------------------------------------------

@router.get(GROUPS_PAGE)
async def groups_page(request: Request, art: str = "", bereich: str = "", q: str = "", user: User = ADMIN,
                      session: Session = Depends(current_session)):
    settings = request.app.state.settings
    async with request.app.state.engine.connect() as conn:
        groups = await permgroups.catalog(conn, settings)
        state = await permgroups.sync_state(conn)
    total = len(groups)
    by_module = settings.permreq_owner_source == "modul"
    # Bereich und Suche grenzen ein, worauf die Ansichten zählen
    present = [a for a in permgroups.AREA_LABELS if any(g["area"] == a for g in groups)]
    if bereich not in present or len(present) < 2:
        bereich = ""
    words = q.lower().split()
    if bereich:
        groups = [g for g in groups if g["area"] == bereich]
    if words:
        def text_of(g: dict) -> str:
            return " ".join((g["name"], g["display"], g["description"] or "", g["place"] if by_module else g["path"] or "",
                             g["owner_name"] or "", g["owner_email"] or "")).lower()

        def hit(g: dict) -> bool:
            haystack = text_of(g)
            return all(word in haystack for word in words)

        groups = [g for g in groups if hit(g)]
    chips = [(key, label, n) for key, label in GROUP_VIEWS
             if (key != "ort" or by_module) and ((n := sum(map(GROUP_FILTERS[key], groups))) or key in ALWAYS)]
    if art not in {key for key, _label, _n in chips}:
        art = ""

    def link(view: str, area: str, query: str) -> str:
        args = {key: value for key, value in (("art", view), ("bereich", area), ("q", query)) if value}
        return GROUPS_PAGE + ("?" + urlencode(args) if args else "")

    return render(request, "permgroups.html", {
        "groups": [g for g in groups if GROUP_FILTERS[art](g)], "total": total, "chips": chips, "art": art,
        "q": " ".join(q.split()), "bereich": bereich, "link": link,
        "area_chips": [("", "Beide Bereiche")] + [(a, permgroups.AREA_LABELS[a]) for a in present] if len(present) > 1 else [],
        "state": state, "areas": permgroups.areas(settings), "area_labels": permgroups.AREA_LABELS,
        "by_module": by_module, "connection": CONNECTION,
        "running": syncjobs.running(request.app, permgroups.JOB),
    }, session=session, active="admin-connections")


@router.post(GROUPS_PAGE + "/abgleich", dependencies=[Depends(csrf_protect)])
async def sync_groups(request: Request, user: User = ADMIN):
    """Sofort abgleichen; läuft gerade ein Abgleich, dessen Ende abwarten statt einen zweiten zu starten."""
    back = GROUPS_PAGE if (await request.form()).get("zurueck") == "liste" else CONNECTION
    if not permgroups.areas(request.app.state.settings):
        return redirect(back, error="Für Berechtigungsgruppen ist kein Bereich eingeschaltet.")
    done = await syncjobs.run(request.app, permgroups.JOB)
    if done.status != "ok":
        return redirect(back, error=f"Abgleich fehlgeschlagen: {done.error}")
    counts = done.counts
    return redirect(back, ok=f"Abgeglichen: {counts['ad'] + counts['m365']} Gruppen, {counts['personen']} Personen, "
                             f"{counts['ohne']} Gruppen ohne Eigentümer.")
