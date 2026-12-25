"""Livres et bandes dessinées : CBZ, CBR, CB7, CBT, EPUB, FB2, PDF.

Chaque page est désignée par un « chemin virtuel » : <fichier du livre>|<numéro>|<nom de la page>.
Le reste de 36Frame le manipule comme n'importe quelle image (zoom, mosaïque, diaporama…) ; seul
chargement.py passe par ici pour en lire le contenu.

- ZIP (CBZ, EPUB) : lu directement, page par page.
- RAR, 7z, TAR (CBR, CB7, CBT) : par libarchive, fournie avec Windows 10/11 (archiveint.dll). Ces
  formats se lisent dans l'ordre : une tâche de fond les déballe une seule fois dans un fichier
  temporaire effacé à la fermeture, et chaque page est disponible dès qu'elle est passée.
- PDF : moteur de Windows (pdf_windows.py).
- EPUB et FB2 de texte : mis en pages ici (Qt). Rien n'est exécuté ni cherché hors du livre.

Le format est reconnu au contenu, pas à l'extension : beaucoup de « .cbr » sont en fait des ZIP.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import html
import os
import posixpath
import re
import sys
import tempfile
import threading
import weakref
import zipfile
from urllib.parse import unquote
from xml.etree import ElementTree

from PySide6.QtCore import QByteArray, QDataStream, QRectF, QSize, QSizeF, Qt, QUrl
from PySide6.QtGui import (QAbstractTextDocumentLayout, QColor, QFont, QImage, QImageIOHandler, QImageReader, QPainter,
                           QPalette, QTextDocument, QTextOption)

BD = (".cbz", ".cbr", ".cb7", ".cbt")
EXTENSIONS_LIVRES = {*BD, ".epub", ".fb2", ".pdf"}
ARCHIVES = {".zip", ".rar", ".7z", ".tar"}           # ouvertes aussi, mais jamais associées à 36Frame
_OUVRABLES = EXTENSIONS_LIVRES | ARCHIVES
_PAGE = re.compile(r"^(.*\.(?:" + "|".join(e[1:] for e in sorted(_OUVRABLES)) + r"))\|(\d{5,})\|(.*)$", re.I | re.S)

OCTETS_MAX_PAGE = 512 * 1024 ** 2        # une page plus grosse est ignorée (archive piégée)
OCTETS_MAX_TEXTE = 64 * 1024 ** 2        # idem pour un chapitre
OCTETS_MAX_LIVRE = 8 * 1024 ** 3         # déballage RAR / 7z
PAGES_MAX = 50_000


class ErreurLivre(Exception):
    """Message destiné à l'utilisateur."""


# ---------------------------------------------------------------------- chemins virtuels
def est_livre(chemin: str) -> bool:
    return os.path.splitext(chemin)[1].lower() in _OUVRABLES and not est_page(chemin)


def est_page(chemin: str) -> bool:
    return "|" in chemin and _PAGE.match(chemin) is not None


def _decouper(chemin: str) -> tuple[str, int, str]:
    m = _PAGE.match(chemin)
    if m is None:
        raise ValueError(chemin)
    return m[1], int(m[2]), m[3]


def fichier_reel(chemin: str) -> str:
    """Le fichier sur le disque : le livre pour une page, l'image elle-même sinon."""
    return _decouper(chemin)[0] if est_page(chemin) else chemin


def nom_affiche(chemin: str) -> str:
    """« Tome 1 — page 12 » pour une page, le nom du fichier sinon."""
    if not est_page(chemin):
        return os.path.basename(chemin)
    fichier, i, _ = _decouper(chemin)
    return f"{os.path.splitext(os.path.basename(fichier))[0]} — page {i + 1}"


def existe(chemin: str) -> bool:
    return os.path.isfile(fichier_reel(chemin))


# ---------------------------------------------------------------------- images en mémoire
def flux_memoire(donnees: bytes) -> QDataStream:
    """Des octets lisibles par Qt (.device()) ; l'objet rendu doit vivre autant que son lecteur.

    Surtout pas un QBuffer créé ici : Qt l'interroge en tenant un verrou commun à toutes les lectures
    d'images, et chaque appel devrait attendre Python ; si l'autre fil tient Python et attend ce verrou,
    tout se fige. Le tampon interne de QDataStream, lui, ne repasse jamais par Python."""
    return QDataStream(QByteArray(donnees))


def _lecteur(donnees: bytes, nom: str = "") -> QImageReader:
    flux = flux_memoire(donnees)
    r = QImageReader(flux.device())
    r._flux = flux
    r.setAutoTransform(True)
    if nom.lower().endswith(".tga"):        # sans signature : Qt le prendrait pour un autre format
        r.setFormat(QByteArray(b"tga"))
    return r


def _taille_image(donnees: bytes, nom: str) -> QSize:
    r = _lecteur(donnees, nom)
    t = r.size()
    if t.isValid():
        if r.transformation() & QImageIOHandler.Transformation.TransformationRotate90:
            t.transpose()
        return t
    from .chargement import _pil                 # AVIF, PSD…
    pil = _pil()
    if pil is not None:
        import io
        try:
            with pil.open(io.BytesIO(donnees)) as im:
                return QSize(im.width, im.height)
        except Exception:
            pass
    return QSize()


# ---------------------------------------------------------------------- les livres
class Livre:
    """noms : une entrée par page. Les méthodes peuvent être appelées de n'importe quel fil."""

    def __init__(self, chemin: str):
        self.chemin = chemin
        self.noms: list[str] = []
        self._tailles: dict[int, QSize] = {}

    def pages(self) -> list[str]:
        def propre(n):
            return re.sub(r"[\\/|\x00-\x1f]+", " › ", n)
        return [f"{self.chemin}|{i:05d}|{propre(n)}" for i, n in enumerate(self.noms)]

    def octets(self, i: int) -> bytes | None:
        """Le fichier image de la page (None si la page est dessinée par rendre())."""
        return None

    def rendre(self, i: int, hauteur: int | None) -> QImage:
        return QImage()

    def pret(self, i: int) -> bool:
        """La page peut être lue sans attendre."""
        return True

    def complet(self) -> bool:
        return True

    def taille(self, i: int) -> QSize:
        """Dimensions de la page ; invalide si elle n'est pas encore prête (ne bloque jamais)."""
        t = self._tailles.get(i)
        if t is None:
            if not 0 <= i < len(self.noms) or not self.pret(i):
                return QSize()
            t = self._tailles[i] = self._mesurer(i)
        return QSize(t)

    def _mesurer(self, i: int) -> QSize:
        d = self.octets(i)
        return _taille_image(d, self.noms[i]) if d else QSize()


def _pages_images(noms):
    """Garde les images, dans l'ordre de l'Explorateur (« page2 » avant « page10 », dossier par dossier)."""
    from .chargement import EXTENSIONS, _cle_naturelle
    gardes = []
    for cle, nom in noms:
        n = nom.replace("\\", "/")
        morceaux = n.split("/")
        if os.path.splitext(n)[1].lower() in EXTENSIONS and "__MACOSX" not in morceaux \
                and not morceaux[-1].startswith("."):
            gardes.append((cle, n))
    gardes.sort(key=lambda e: ([_cle_naturelle(m) for m in e[1].split("/")[:-1]],
                               _cle_naturelle(os.path.splitext(posixpath.basename(e[1]))[0]), e[1]))
    return gardes[:PAGES_MAX]


class LivreZip(Livre):
    def __init__(self, chemin: str, archive: zipfile.ZipFile, membres: list | None = None):
        super().__init__(chemin)
        self._zip = archive
        if membres is None:
            membres = _pages_images((i, i.filename) for i in archive.infolist() if not i.is_dir())
        self._membres = [m for m, _ in membres]
        self.noms = [n for _, n in membres]
        if any(m.flag_bits & 1 for m in self._membres):
            raise ErreurLivre("Ce livre est protégé par un mot de passe.")

    def octets(self, i: int) -> bytes | None:
        return _lire_membre(self._zip, self._membres[i], OCTETS_MAX_PAGE)

    def _mesurer(self, i: int) -> QSize:
        # l'en-tête suffit presque toujours : inutile de lire une page de 5 Mo pour sa taille
        try:
            with self._zip.open(self._membres[i]) as f:
                r = _lecteur(f.read(65536), self.noms[i])
            t = r.size()
            if t.isValid():
                if r.transformation() & QImageIOHandler.Transformation.TransformationRotate90:
                    t.transpose()
                return t
        except Exception:
            return QSize()
        return super()._mesurer(i)


def _lire_membre(archive: zipfile.ZipFile, info, maxi: int) -> bytes | None:
    try:
        with archive.open(info) as f:
            d = f.read(maxi + 1)            # la taille annoncée peut mentir : on compte vraiment
        return d if len(d) <= maxi else None
    except Exception:                       # page abîmée : les autres restent lisibles
        return None


# ---------------------------------------------------------------------- RAR, 7z, TAR : libarchive
_archive_dll = None
_archive_verrou = threading.Lock()


def _libarchive():
    global _archive_dll
    with _archive_verrou:
        if _archive_dll is None:
            try:
                if sys.platform == "win32":
                    dll = ctypes.WinDLL("archiveint.dll", winmode=0x800)     # System32 uniquement
                else:
                    dll = ctypes.CDLL(ctypes.util.find_library("archive") or "libarchive.so.13")
                p, e, n = ctypes.c_void_p, ctypes.c_int, ctypes.c_size_t
                for nom, retour, args in (
                        ("archive_read_new", p, []), ("archive_read_free", e, [p]),
                        ("archive_read_support_filter_all", e, [p]),
                        ("archive_read_support_format_rar", e, [p]), ("archive_read_support_format_rar5", e, [p]),
                        ("archive_read_support_format_7zip", e, [p]), ("archive_read_support_format_tar", e, [p]),
                        ("archive_read_support_format_zip", e, [p]),
                        ("archive_read_open_filename_w", e, [p, ctypes.c_wchar_p, n]),
                        ("archive_read_open_filename", e, [p, ctypes.c_char_p, n]),
                        ("archive_read_next_header", e, [p, ctypes.POINTER(p)]),
                        ("archive_read_data", ctypes.c_ssize_t, [p, p, n]),
                        ("archive_entry_pathname_w", ctypes.c_wchar_p, [p]),
                        ("archive_entry_pathname", ctypes.c_char_p, [p]),
                        ("archive_entry_filetype", ctypes.c_uint, [p]),
                        ("archive_entry_is_encrypted", e, [p]),
                        ("archive_error_string", ctypes.c_char_p, [p])):
                    f = getattr(dll, nom)
                    f.restype, f.argtypes = retour, args
                _archive_dll = dll
            except (OSError, AttributeError):
                raise ErreurLivre("Ce format demande libarchive, absente de ce système "
                                  "(Windows 10 à jour, ou paquet « libarchive » sous Linux).") from None
        return _archive_dll


class _Archive:
    """Lecture d'une archive du début à la fin."""

    def __init__(self, chemin: str):
        self.a = None
        self.dll = d = _libarchive()
        self.a = d.archive_read_new()
        d.archive_read_support_filter_all(self.a)
        for f in ("rar", "rar5", "7zip", "tar", "zip"):
            getattr(d, "archive_read_support_format_" + f)(self.a)
        if sys.platform == "win32":
            r = d.archive_read_open_filename_w(self.a, chemin, 1 << 18)
        else:
            r = d.archive_read_open_filename(self.a, os.fsencode(chemin), 1 << 18)
        if r != 0:
            raise ErreurLivre(self.message())

    def message(self) -> str:
        t = (self.dll.archive_error_string(self.a) or b"").decode("utf-8", "replace")
        if "ncrypt" in t or "assphrase" in t or "assword" in t:
            return "Ce livre est protégé par un mot de passe."
        return "Fichier abîmé ou format non reconnu."

    def entrees(self):
        """(rang, nom) des fichiers. Une archive coupée s'arrête simplement là ; self.erreur le dit."""
        self.erreur = ""
        e, rang = ctypes.c_void_p(), -1
        while True:
            r = self.dll.archive_read_next_header(self.a, ctypes.byref(e))
            if r == 1:                      # fin normale
                return
            if r < -20:                     # -10 : à réessayer, -20 : simple avertissement
                self.erreur = self.message()
                return
            if r == -10:
                continue
            rang += 1
            if self.dll.archive_entry_filetype(e) not in (0o100000, 0):
                continue
            nom = self.dll.archive_entry_pathname_w(e)
            if not nom:
                nom = (self.dll.archive_entry_pathname(e) or b"").decode("utf-8", "replace")
            if nom:
                if self.dll.archive_entry_is_encrypted(e):
                    self.erreur = "Ce livre est protégé par un mot de passe."
                yield rang, nom

    def donnees(self, tampon):
        """Morceaux du fichier courant ; lève ErreurLivre s'il est abîmé."""
        while True:
            n = self.dll.archive_read_data(self.a, tampon, len(tampon))
            if n == 0:
                return
            if n < 0:
                if n == -10:
                    continue
                raise ErreurLivre(self.message())
            yield memoryview(tampon)[:n]

    def __del__(self):
        if self.a:
            self.dll.archive_read_free(self.a)
            self.a = None


class _Deballage:
    """Partagé entre le livre et la tâche de fond, qui ne retient pas le livre : livre fermé, tâche arrêtée."""

    def __init__(self):
        self.condition = threading.Condition()
        self.places: dict[int, tuple[int, int]] = {}     # rang dans l'archive -> (début, taille)
        self.fini = self.arret = False
        self.fichier = tempfile.TemporaryFile(prefix="36frame-")       # effacé par le système, même en cas d'arrêt brutal

    def arreter(self):
        self.arret = True

    def __del__(self):
        self.fichier.close()

    def executer(self, chemin: str, voulus: set[int]):
        try:
            archive, tampon, fin = _Archive(chemin), ctypes.create_string_buffer(1 << 20), 0
            reste = len(voulus)
            for rang, _ in archive.entrees():
                if self.arret or not reste:
                    return
                if rang not in voulus:
                    continue
                reste -= 1
                debut = fin
                try:
                    for m in archive.donnees(tampon):
                        if self.arret:
                            return
                        if fin - debut + len(m) > OCTETS_MAX_PAGE or fin + len(m) > OCTETS_MAX_LIVRE:
                            raise ErreurLivre("page trop grosse")
                        with self.condition:
                            self.fichier.seek(fin)
                            self.fichier.write(m)
                        fin += len(m)
                except ErreurLivre:              # page abîmée : on garde ce qui a pu être lu
                    pass
                with self.condition:
                    self.places[rang] = (debut, fin - debut)
                    self.condition.notify_all()
        except (ErreurLivre, OSError):           # disque plein, archive déplacée…
            pass
        finally:
            with self.condition:
                self.fini = True
                self.condition.notify_all()

    def lire(self, rang: int) -> bytes | None:
        with self.condition:
            while rang not in self.places and not self.fini and not self.arret:
                self.condition.wait(1.0)
            place = self.places.get(rang)
            if not place or not place[1]:
                return None
            self.fichier.seek(place[0])
            return self.fichier.read(place[1])


class LivreArchive(Livre):
    def __init__(self, chemin: str):
        super().__init__(chemin)
        archive = _Archive(chemin)
        pages = _pages_images(archive.entrees())
        if archive.erreur and ("mot de passe" in archive.erreur or not pages):
            raise ErreurLivre(archive.erreur)
        self._rangs = [r for r, _ in pages]
        self.noms = [n for _, n in pages]
        self._deballage = _Deballage()
        weakref.finalize(self, self._deballage.arreter)
        if pages:
            threading.Thread(target=self._deballage.executer, args=(chemin, set(self._rangs)),
                             name="36Frame-livre", daemon=True).start()

    def pret(self, i: int) -> bool:
        return self._rangs[i] in self._deballage.places or self._deballage.fini

    def complet(self) -> bool:
        return self._deballage.fini

    def octets(self, i: int) -> bytes | None:
        return self._deballage.lire(self._rangs[i])


# ---------------------------------------------------------------------- PDF
class LivrePdf(Livre):
    COTE = 2400                 # plus grand côté d'une page à 100 % (≈ 200 points par pouce en A4)

    def __init__(self, chemin: str):
        super().__init__(chemin)
        if sys.platform != "win32":
            raise ErreurLivre("Les PDF ne sont lus que sous Windows.")
        from .pdf_windows import DocumentPdf, ErreurPdf
        try:
            self._doc = DocumentPdf(chemin)
        except (ErreurPdf, OSError) as e:
            raise ErreurLivre("Ce PDF est protégé par un mot de passe." if getattr(e, "mot_de_passe", False)
                              else "PDF abîmé ou illisible.") from None
        self.noms = [f"page {i + 1}" for i in range(min(self._doc.nombre, PAGES_MAX))]
        for i in range(min(len(self.noms), 400)):       # au-delà : mesurées au besoin
            self._tailles[i] = self._mesurer(i)

    def _mesurer(self, i: int) -> QSize:
        try:
            l, h = self._doc.taille(i)
        except Exception:
            return QSize()
        e = self.COTE / max(l, h, 1)
        return QSize(max(1, round(l * e)), max(1, round(h * e)))

    def rendre(self, i: int, hauteur: int | None) -> QImage:
        t = self.taille(i)
        if not t.isValid():
            return QImage()
        if hauteur and hauteur < t.height():
            t = QSize(max(1, round(t.width() * hauteur / t.height())), hauteur)
        try:
            return QImage.fromData(self._doc.rendre(i, t.width(), t.height()), "BMP")
        except Exception:
            return QImage()


# ---------------------------------------------------------------------- texte : EPUB, FB2
PAGE_L, PAGE_H, MARGE = 1240, 1754, 120
_STYLE = ("p { margin-top: 0; margin-bottom: 10px; } h1, h2, h3 { margin-top: 24px; margin-bottom: 24px; }"
          "a { color: #1b1b1b; text-decoration: none; }")
_BALISES_SEULES = re.compile(r"<(a|p|b|i|em|strong|span|div|title|td|th|li|h[1-6]|small|sup|sub|u)\b([^<>]*?)/>", re.I)


class _Document(QTextDocument):
    """Un chapitre. Ses images viennent uniquement du livre : ni disque, ni réseau."""

    def __init__(self, source, ressource):
        super().__init__()
        self._ressource = ressource
        self._images: dict[str, QImage] = {}
        self.setUndoRedoEnabled(False)
        police = QFont("Georgia")
        police.setStyleHint(QFont.StyleHint.Serif)
        police.setPixelSize(30)
        self.setDefaultFont(police)
        self.setDocumentMargin(MARGE)
        option = QTextOption(Qt.AlignmentFlag.AlignLeft)
        option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.setDefaultTextOption(option)
        self.setDefaultStyleSheet(_STYLE)
        self.setPageSize(QSizeF(PAGE_L, PAGE_H))
        self.setHtml(source)
        self.nombre = max(1, self.pageCount())          # force la mise en pages complète maintenant

    def loadResource(self, genre, url):
        nom = url.toString() if isinstance(url, QUrl) else str(url)
        if nom not in self._images:
            image = QImage()
            d = self._ressource(nom)
            if d:
                r = _lecteur(d, nom)
                t = r.size()
                maxi = QSize(PAGE_L - 2 * MARGE, PAGE_H - 2 * MARGE - 40)
                if t.isValid() and (t.width() > maxi.width() or t.height() > maxi.height()):
                    if r.transformation() & QImageIOHandler.Transformation.TransformationRotate90:
                        maxi.transpose()
                    r.setScaledSize(t.scaled(maxi, Qt.AspectRatioMode.KeepAspectRatio))
                image = r.read()
            self._images[nom] = image
        return self._images[nom]


class LivreTexte(Livre):
    """Chapitres HTML mis en pages : chaque page est dessinée à la demande."""

    def __init__(self, chemin: str, chapitres, ressource):
        super().__init__(chemin)
        self._verrou = threading.Lock()
        self._pages: list[tuple[_Document, int]] = []
        for source in chapitres:
            doc = _Document(source, ressource)
            if doc.isEmpty():
                continue
            self._pages += [(doc, k) for k in range(doc.nombre)]
            if len(self._pages) > PAGES_MAX:
                break
        self.noms = [f"page {i + 1}" for i in range(len(self._pages))]

    def taille(self, i: int) -> QSize:
        return QSize(PAGE_L, PAGE_H) if 0 <= i < len(self.noms) else QSize()

    def rendre(self, i: int, hauteur: int | None) -> QImage:
        e = min(1.0, hauteur / PAGE_H) if hauteur else 1.0
        image = QImage(max(1, round(PAGE_L * e)), max(1, round(PAGE_H * e)), QImage.Format.Format_RGB32)
        image.fill(QColor("#fbf9f4"))
        doc, k = self._pages[i]
        with self._verrou:                      # un QTextDocument ne se dessine que d'un fil à la fois
            p = QPainter(image)
            p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing
                             | QPainter.RenderHint.SmoothPixmapTransform)
            p.scale(e, e)
            p.translate(0, -k * PAGE_H)
            contexte = QAbstractTextDocumentLayout.PaintContext()
            contexte.clip = QRectF(0, k * PAGE_H, PAGE_L, PAGE_H)
            palette = QPalette()                # l'interface est sombre : texte noir imposé
            palette.setColor(QPalette.ColorRole.Text, QColor("#1b1b1b"))
            contexte.palette = palette
            p.setClipRect(contexte.clip)
            doc.documentLayout().draw(p, contexte)
            p.end()
        return image


def _xml(donnees: bytes) -> ElementTree.Element:
    try:
        return ElementTree.fromstring(donnees)
    except (ElementTree.ParseError, ValueError, LookupError):
        raise ErreurLivre("Livre abîmé (structure illisible).") from None


def _nom_local(e) -> str:
    return e.tag.rsplit("}", 1)[-1] if isinstance(e.tag, str) else ""


def _texte_de(donnees: bytes) -> str:
    m = re.match(rb"""\s*<\?xml[^>]*encoding=["']([\w.-]+)""", donnees[:200])
    for codage in ((m[1].decode("ascii"),) if m else ()) + ("utf-8-sig", "cp1252"):
        try:
            return donnees.decode(codage)
        except (UnicodeDecodeError, LookupError):
            continue
    return donnees.decode("utf-8", "replace")


def _corps(source: str) -> str:
    """Le contenu utile d'une page XHTML, sous une forme que Qt comprend."""
    m = re.search(r"<body\b[^>]*>(.*)</body\s*>", source, re.I | re.S)
    s = m[1] if m else re.sub(r"<head\b.*?</head\s*>", "", source, flags=re.I | re.S)
    s = re.sub(r"<(script|style)\b.*?</\1\s*>", "", s, flags=re.I | re.S)
    # couvertures : <svg><image xlink:href="…"/></svg>
    s = re.sub(r"""<image\b[^>]*?href\s*=\s*(["'])(.*?)\1[^>]*>""", r'<img src="\2"/>', s, flags=re.I | re.S)
    s = re.sub(r"</?svg\b[^>]*>|</image\s*>", "", s, flags=re.I)
    s = re.sub(r"<img\b([^>]*)>", lambda k: "<img" + re.sub(
        r"""\s(?:width|height|style)\s*=\s*(["']).*?\1""", "", k[1], flags=re.I | re.S) + ">", s, flags=re.I)
    return _BALISES_SEULES.sub(r"<\1\2></\1>", s)     # <a id="x"/> avalerait la suite du texte


_IMG = re.compile(r"""<img\b[^>]*?\bsrc\s*=\s*(["'])(.*?)\1""", re.I | re.S)


def _ouvrir_epub(chemin: str, archive: zipfile.ZipFile) -> Livre:
    infos = {i.filename: i for i in archive.infolist()}

    def lire(nom: str, maxi=OCTETS_MAX_TEXTE) -> bytes | None:
        return _lire_membre(archive, infos[nom], maxi) if nom in infos else None

    def absolu(base: str, lien: str) -> str:
        return posixpath.normpath(posixpath.join(posixpath.dirname(base), unquote(html.unescape(lien).split("#")[0])))

    racine = _xml(lire("META-INF/container.xml") or b"")
    opf = next((e.get("full-path") for e in racine.iter() if _nom_local(e) == "rootfile"), None)
    paquet = _xml(lire(opf or "") or b"")
    manifeste = {e.get("id"): e for e in paquet.iter() if _nom_local(e) == "item"}
    ordre = []
    for e in paquet.iter():
        if _nom_local(e) == "itemref" and e.get("idref") in manifeste:
            ordre.append(absolu(opf, manifeste[e.get("idref")].get("href") or ""))
    if "META-INF/encryption.xml" in infos:              # polices brouillées : sans gravité ; texte chiffré : DRM
        chiffres = {unquote(e.get("URI") or "") for e in _xml(lire("META-INF/encryption.xml") or b"").iter()
                    if _nom_local(e) == "CipherReference"}
        if chiffres & set(ordre):
            raise ErreurLivre("Ce livre est verrouillé (DRM) : seule l'application du vendeur peut l'ouvrir.")

    chapitres, images, lettres = [], [], 0
    for nom in ordre:
        if os.path.splitext(nom)[1].lower() in (".jpg", ".jpeg", ".png", ".webp", ".gif"):
            images.append(nom)
            continue
        d = lire(nom)
        if not d:
            continue
        s = _corps(_texte_de(d))
        s = _IMG.sub(lambda m: m[0][:m.start(2) - m.start(0)] + html.escape(absolu(nom, m[2])) + m[1], s)
        images += [html.unescape(m[2]) for m in _IMG.finditer(s)]
        lettres += len(re.sub(r"<[^>]*>|\s+|&\w+;", "", s))
        chapitres.append(s)
    images = [n for n in dict.fromkeys(images) if n in infos]
    if images and lettres < 60 * len(images):           # BD ou manga : les planches elles-mêmes
        return LivreZip(chemin, archive, [(infos[n], n) for n in images])
    return LivreTexte(chemin, chapitres, lambda n: lire(n, OCTETS_MAX_PAGE))


_FB2 = {"p": "p", "emphasis": "i", "strong": "b", "sub": "sub", "sup": "sup", "subtitle": "h3", "v": "p",
        "strikethrough": "s", "code": "code", "table": "table", "tr": "tr", "td": "td", "th": "th",
        "text-author": "p", "cite": "blockquote", "epigraph": "blockquote"}


def _ouvrir_fb2(chemin: str, donnees: bytes) -> Livre:
    import base64
    racine = _xml(donnees)
    binaires = {e.get("id"): e for e in racine if _nom_local(e) == "binary"}

    def lien(e) -> str:
        return next((v for k, v in e.attrib.items() if k.endswith("href")), "").lstrip("#")

    def ressource(nom: str) -> bytes | None:
        e = binaires.get(nom)
        try:
            return base64.b64decode(e.text or "") if e is not None else None
        except ValueError:
            return None

    def convertir(e, morceaux: list[str]):
        n = _nom_local(e)
        if n == "image":
            morceaux.append(f'<img src="{html.escape(lien(e))}"/>')
        elif n == "empty-line":
            morceaux.append("<p>&nbsp;</p>")
        else:
            b = "h2" if n == "title" else _FB2.get(n, "")
            morceaux.append(f"<{b}>" if b else "")
            morceaux.append(html.escape(e.text or ""))
            for f in e:
                if n == "title" and _nom_local(f) == "p":       # titre sur plusieurs lignes
                    morceaux.append(html.escape("".join(f.itertext())) + "<br/>")
                else:
                    convertir(f, morceaux)
                morceaux.append(html.escape(f.tail or ""))
            morceaux.append(f"</{b}>" if b else "")

    chapitres: list[str] = []
    couverture = next((e for e in racine.iter() if _nom_local(e) == "coverpage"), None)
    if couverture is not None:
        chapitres.append("".join(f'<img src="{html.escape(lien(e))}"/>' for e in couverture))
    for corps in (e for e in racine if _nom_local(e) == "body"):
        debut: list[str] = []
        for e in corps:
            if _nom_local(e) == "section":
                if debut:
                    chapitres.append("".join(debut))
                    debut = []
                m: list[str] = []
                convertir(e, m)
                chapitres.append("".join(m))
            else:
                convertir(e, debut)
        if debut:
            chapitres.append("".join(debut))
    return LivreTexte(chemin, chapitres, ressource)


# ---------------------------------------------------------------------- ouverture
def _ouvrir(chemin: str) -> Livre:
    try:
        with open(chemin, "rb") as f:
            tete = f.read(1024)
    except OSError:
        raise ErreurLivre("Fichier introuvable ou inaccessible.") from None
    if b"%PDF-" in tete:
        livre = LivrePdf(chemin)
    elif tete.startswith(b"PK"):
        livre = _ouvrir_zip(chemin)
    elif b"<FictionBook" in tete or (chemin.lower().endswith(".fb2") and tete.lstrip(b"\xef\xbb\xbf\xff\xfe \r\n")[:1] == b"<"):
        if os.path.getsize(chemin) > OCTETS_MAX_PAGE:
            raise ErreurLivre("Livre trop gros.")
        with open(chemin, "rb") as f:
            livre = _ouvrir_fb2(chemin, f.read())
    else:
        livre = LivreArchive(chemin)
    if not livre.noms:
        raise ErreurLivre("Aucune page à afficher dans ce fichier.")
    return livre


def _ouvrir_zip(chemin: str) -> Livre:
    try:
        archive = zipfile.ZipFile(chemin)
    except (zipfile.BadZipFile, OSError, NotImplementedError, ValueError):
        return LivreArchive(chemin)             # table abîmée : libarchive sait lire sans elle
    infos = archive.infolist()
    noms = {i.filename for i in infos}
    if "META-INF/container.xml" in noms:
        return _ouvrir_epub(chemin, archive)
    if any(i.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED) for i in infos):
        return LivreArchive(chemin)             # LZMA, bzip2, zstd… : libarchive les connaît
    livre = LivreZip(chemin, archive)
    if not livre.noms:                          # « livre.fb2.zip »
        fb2 = next((i for i in infos if i.filename.lower().endswith(".fb2")), None)
        if fb2 is not None:
            return _ouvrir_fb2(chemin, _lire_membre(archive, fb2, OCTETS_MAX_PAGE) or b"")
    return livre


# Livres ouverts : une seule copie par fichier. Chaque fenêtre retient le sien ; « _recent » évite de
# rouvrir sans cesse celui des pages rangées dans les favoris.
_ouverts: "weakref.WeakValueDictionary[str, Livre]" = weakref.WeakValueDictionary()
_recent: Livre | None = None
_verrou = threading.Lock()
_verrous: dict[str, threading.Lock] = {}


def ouvrir(chemin: str) -> Livre:
    """Le livre, ouvert si besoin (peut prendre du temps : à appeler en arrière-plan). Lève ErreurLivre."""
    global _recent
    cle = os.path.normcase(os.path.abspath(chemin))
    with _verrou:
        attente = _verrous.setdefault(cle, threading.Lock())
    with attente:                               # deux demandes du même livre : une seule ouverture
        with _verrou:
            livre = _ouverts.get(cle)
        if livre is None or livre._date != _date(chemin):
            date = _date(chemin)
            try:
                livre = _ouvrir(chemin)
            except ErreurLivre:
                raise
            except Exception as e:              # fichier piégé ou abîmé d'une façon imprévue
                raise ErreurLivre(f"Livre illisible ({type(e).__name__}).") from None
            livre._date = date
        with _verrou:
            _ouverts[cle] = livre
            _recent = livre
    return livre


def _date(chemin: str):
    try:
        s = os.stat(chemin)
        return s.st_mtime_ns, s.st_size
    except OSError:
        return None


def deja_ouvert(chemin: str) -> Livre | None:
    """Le livre d'une page s'il est déjà ouvert (immédiat : utilisable par l'interface)."""
    return _ouverts.get(os.path.normcase(os.path.abspath(fichier_reel(chemin))))


def liberer():
    """Plus aucune fenêtre ne lit ce livre : son fichier est rendu (il peut être déplacé, supprimé)."""
    global _recent
    _recent = None


# ---------------------------------------------------------------------- pour chargement.py
def taille_page(chemin: str) -> QSize:
    """Sans attendre : invalide si le livre n'est pas ouvert ou la page pas encore déballée."""
    livre = deja_ouvert(chemin)
    return livre.taille(_decouper(chemin)[1]) if livre is not None else QSize()


def page_prete(chemin: str) -> bool:
    livre, i = deja_ouvert(chemin), _decouper(chemin)[1]
    return livre is not None and i < len(livre.noms) and livre.pret(i)


def octets_page(chemin: str) -> bytes | None:
    fichier, i, _ = _decouper(chemin)
    try:
        livre = ouvrir(fichier)
    except ErreurLivre:
        return None
    return livre.octets(i) if i < len(livre.noms) else None


def rendre_page(chemin: str, hauteur: int | None) -> QImage:
    fichier, i, _ = _decouper(chemin)
    try:
        livre = ouvrir(fichier)
    except ErreurLivre:
        return QImage()
    return livre.rendre(i, hauteur) if i < len(livre.noms) else QImage()


# ---------------------------------------------------------------------- partage d'une page
_dossier_export: tempfile.TemporaryDirectory | None = None


def exporter(chemin: str) -> str:
    """Un vrai fichier image pour une page (copier, envoyer, ouvrir avec…), effacé à la fermeture de 36Frame."""
    global _dossier_export
    if not est_page(chemin):
        return chemin
    if _dossier_export is None:
        _dossier_export = tempfile.TemporaryDirectory(prefix="36frame-pages-", ignore_cleanup_errors=True)
    nom = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", nom_affiche(chemin))[:120]
    donnees = octets_page(chemin)
    if donnees is None:
        cible = os.path.join(_dossier_export.name, nom + ".png")
        if not os.path.exists(cible) and not rendre_page(chemin, None).save(cible, "PNG"):
            raise OSError("page illisible")
        return cible
    ext = os.path.splitext(_decouper(chemin)[2])[1].lower()        # toujours une extension d'image
    cible = os.path.join(_dossier_export.name, nom + ext)
    if not os.path.exists(cible):
        with open(cible, "wb") as f:
            f.write(donnees)
    return cible

