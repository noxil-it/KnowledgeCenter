"""Gemeinsames für die Diagramme, die die Vorlagen selbst zeichnen (siehe docs/ENTWICKLUNG.md, „Diagramme“)."""


def curve(points: list[tuple[float, float]]) -> str:
    """Glatte Kurve durch die Punkte als SVG-Pfad ohne Anfang (C x1,y1 x2,y2 x,y …); leer bei weniger als zwei
    Punkten. Die Steigungen sind so begrenzt, dass die Kurve zwischen zwei Punkten nie über sie hinausschießt: Sie
    zeigt nichts, was nicht gemessen ist (keine Verfügbarkeit über 100 %, kein Rücklauf, der wieder sinkt)."""
    if len(points) < 2:
        return ""
    slopes = [(b[1] - a[1]) / (b[0] - a[0]) for a, b in zip(points, points[1:], strict=False)]
    bends = [slopes[0]]
    for before, after in zip(slopes, slopes[1:], strict=False):
        if before * after <= 0:
            bends.append(0.0)
        else:
            limit = 3 * min(abs(before), abs(after))
            bends.append(max(-limit, min(limit, (before + after) / 2)))
    bends.append(slopes[-1])
    parts = []
    for (a, b), m0, m1 in zip(zip(points, points[1:], strict=False), bends, bends[1:], strict=False):
        third = (b[0] - a[0]) / 3
        parts.append(f"C{a[0] + third:.2f},{a[1] + m0 * third:.2f} {b[0] - third:.2f},{b[1] - m1 * third:.2f} {b[0]:.2f},{b[1]:.2f}")
    return " ".join(parts)
