"""Texterkennung gescannter Seiten: mehrere Bildbereiche gleichzeitig, Tesseract mit einem Rechen-Thread.

Docling ruft Tesseract je Bildbereich zweimal auf (Ausrichtung, dann Text) und arbeitet die Bereiche nacheinander ab.
Hier werden dieselben Aufrufe für alle Bereiche eines Seitenstapels vorab gleichzeitig gerechnet; Docling läuft danach
unverändert und bekommt statt eines neuen Aufrufs das fertige Ergebnis. Zugeordnet wird über den Inhalt der Bilddatei.
Passt einmal nichts (andere Datei, Fehler beim Vorabrechnen), rechnet Docling den Aufruf selbst wie bisher: Am Ergebnis
kann sich dadurch nichts ändern, nur an der Dauer.

Der obere Teil kommt ohne Docling aus (Tests); die Anbindung an Docling steht in tesseract_options.
"""

import hashlib
import logging
import os
import shutil
import subprocess
import tempfile
import threading
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache

log = logging.getLogger("kc.indexer.ocr")

# Im Image liegt Tesseract zusätzlich unter diesem Namen mit OMP_THREAD_LIMIT=1 (indexer/Dockerfile). Mit mehreren
# Rechen-Threads ist Tesseract auf belegten Kernen um ein Vielfaches langsamer, bei gleicher Ausgabe.
TESSERACT_ONE_THREAD = "tesseract-1"


def tesseract_command() -> str:
    return TESSERACT_ONE_THREAD if shutil.which(TESSERACT_ONE_THREAD) else "tesseract"


class ReadAhead:
    """Ergebnisse der Tesseract-Aufrufe eines Seitenstapels, vorab gleichzeitig gerechnet."""

    def __init__(self, jobs: int):
        self._pool = ThreadPoolExecutor(max_workers=max(1, jobs), thread_name_prefix="ocr")
        self._results: dict[tuple[str, str], tuple[bool, object]] = {}
        self._lock = threading.Lock()
        self.hits = 0
        self.misses = 0

    @staticmethod
    def _key(kind: str, path: str) -> tuple[str, str]:
        with open(path, "rb") as handle:
            return kind, hashlib.sha256(handle.read()).hexdigest()

    def _compute(self, kind: str, path: str, call: Callable[[], object]) -> tuple[bool, object]:
        """call() ausführen und Ergebnis oder Fehler von Tesseract unter dem Inhalt der Datei merken."""
        key = self._key(kind, path)
        with self._lock:
            known = self._results.get(key)
        if known is None:
            try:
                known = (True, call())
            except subprocess.CalledProcessError as exc:
                known = (False, exc)
            with self._lock:
                self._results[key] = known
        return known

    def _region(self, image, dpi: float, osd: Callable, recognise: Callable, orientation_of: Callable) -> None:
        """Ein Bildbereich, Schritt für Schritt wie in Docling: speichern, Ausrichtung, wenn nötig drehen, Text."""
        fd, name = tempfile.mkstemp(suffix=".png")
        os.close(fd)
        try:
            image.save(name, dpi=(dpi, dpi))
            ok, found = self._compute("osd", name, lambda: osd(name))
            orientation = orientation_of(found) if ok else 0
            if orientation != 0:
                image = image.rotate(-orientation, expand=True)
                image.save(name, dpi=(dpi, dpi))
            self._compute("text", name, lambda: recognise(name, found if ok else None))
        except Exception:
            # Docling rechnet diesen Bereich dann selbst und meldet den Fehler an der gewohnten Stelle.
            log.debug("Bildbereich nicht vorab erkannt", exc_info=True)
        finally:
            try:
                os.remove(name)
            except OSError:
                pass

    def run(self, images: Iterable, dpi: float, osd: Callable, recognise: Callable, orientation_of: Callable) -> None:
        """Alle Bildbereiche gleichzeitig rechnen; kehrt zurück, wenn alle fertig sind."""
        futures = [self._pool.submit(self._region, image, dpi, osd, recognise, orientation_of) for image in images]
        for future in futures:
            future.result()

    def take(self, kind: str, path: str, call: Callable[[], object]):
        """Das vorab gerechnete Ergebnis zu dieser Bilddatei; fehlt es, call() wie ohne Vorabrechnen."""
        with self._lock:
            known = self._results.get(self._key(kind, path))
            if known is None:
                self.misses += 1
            else:
                self.hits += 1
        if known is None:
            return call()
        ok, value = known
        if not ok:
            raise value
        return value

    def clear(self) -> None:
        with self._lock:
            self._results.clear()


@lru_cache(maxsize=1)
def _parallel_tesseract():
    """Optionen und Modell für Docling, einmal je Prozess angelegt und bei Docling angemeldet."""
    from typing import ClassVar, Literal

    from docling.datamodel.pipeline_options import TesseractCliOcrOptions
    from docling.models.factories import get_ocr_factory
    from docling.models.stages.ocr import tesseract_ocr_cli_model as base

    class ParallelTesseractOptions(TesseractCliOcrOptions):
        kind: ClassVar[Literal["kc_tesseract_parallel"]] = "kc_tesseract_parallel"
        jobs: int = 4  # so viele Bildbereiche gleichzeitig

    class ParallelTesseract(base.TesseractOcrCliModel):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            # Ohne feste Sprachen wählt Docling die Sprache aus der Ausrichtungs-Erkennung: dann wie bisher.
            self._ahead = ReadAhead(self.options.jobs) if self.enabled and not self._auto_script else None

        def __call__(self, conv_res, page_batch):
            pages = list(page_batch)
            if self._ahead is not None:
                self._read_ahead(pages)
            try:
                yield from super().__call__(conv_res, pages)
            finally:
                if self._ahead is not None:
                    self._ahead.clear()

        def _read_ahead(self, pages) -> None:
            try:
                images = []
                for page in pages:
                    if page._backend is None or not page._backend.is_valid():
                        continue
                    for rect in self.get_ocr_rects(page):
                        if rect.area() != 0:
                            images.append(page._backend.get_page_image(scale=self.scale, cropbox=rect))
                self._ahead.run(
                    images, base._POINTS_PER_INCH * self.scale,
                    lambda name: base.TesseractOcrCliModel._perform_osd(self, name),
                    lambda name, osd: base.TesseractOcrCliModel._run_tesseract(self, name, osd),
                    base._parse_orientation,
                )
            except Exception:
                log.warning("Texterkennung läuft für diese Seiten nacheinander", exc_info=True)

        def _perform_osd(self, ifilename):
            if self._ahead is None:
                return super()._perform_osd(ifilename)
            return self._ahead.take("osd", ifilename, lambda: base.TesseractOcrCliModel._perform_osd(self, ifilename))

        def _run_tesseract(self, ifilename, osd):
            if self._ahead is None:
                return super()._run_tesseract(ifilename, osd)
            return self._ahead.take(
                "text", ifilename, lambda: base.TesseractOcrCliModel._run_tesseract(self, ifilename, osd))

        @classmethod
        def get_options_type(cls):
            return ParallelTesseractOptions

    # Die Sammlung, aus der die PDF-Pipeline ihr OCR-Modell holt (ohne fremde Plugins, wie in den Vorgaben). Docling
    # hält sie je Schreibweise des Aufrufs einzeln vor, deshalb beide.
    for factory in (get_ocr_factory(allow_external_plugins=False), get_ocr_factory(False)):
        if ParallelTesseractOptions not in factory.classes:
            factory.register(ParallelTesseract, "knowledgecenter", __name__)
    return ParallelTesseractOptions


def tesseract_options(langs: tuple[str, ...], jobs: int):
    """OCR-Einstellungen für Docling: Tesseract mit einem Rechen-Thread, ab jobs = 2 mehrere Bildbereiche gleichzeitig."""
    from docling.datamodel.pipeline_options import TesseractCliOcrOptions

    if jobs <= 1:
        return TesseractCliOcrOptions(lang=list(langs), tesseract_cmd=tesseract_command())
    return _parallel_tesseract()(lang=list(langs), tesseract_cmd=tesseract_command(), jobs=jobs)
