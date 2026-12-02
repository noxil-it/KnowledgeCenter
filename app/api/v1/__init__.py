"""Schnittstelle für andere Programme unter /api/v1 (Beschreibung für Betreiber und Entwickler: docs/API.md).

Anmeldung nur mit API-Schlüssel (app/apikeys.py, app/auth/deps.py); was ein Schlüssel darf, bestimmt sein Konto.
Jede Route verlangt wie die Seiten der Oberfläche eine Standardgruppe oder ein Recht über `require(...)`.
"""

from app.api.v1 import admin, documents, forms, it, meta, news, org, owners, phones, processes, reviews, spaces

routers = tuple(module.router for module in (meta, news, phones, spaces, forms, owners, it, documents, reviews, org,
                                                processes, admin))
