"""PDF : affichage par le moteur intégré à Windows 10/11 (Windows.Data.Pdf), sans rien installer.

Appels directs aux interfaces de Windows (WinRT) avec ctypes. À n'utiliser que depuis des tâches
en arrière-plan : chaque appel attend sa réponse.
"""

from __future__ import annotations

import ctypes
import queue
import threading
import time
from ctypes import POINTER, byref, c_float, c_int, c_int64, c_uint32, c_uint64, c_void_p, c_wchar_p

_MOT_DE_PASSE = 0x8007052B


class _GUID(ctypes.Structure):
    _fields_ = [("a", c_uint32), ("b", ctypes.c_uint16), ("c", ctypes.c_uint16), ("d", ctypes.c_ubyte * 8)]

    def __init__(self, texte: str):
        import uuid
        super().__init__()
        ctypes.memmove(byref(self), uuid.UUID(texte).bytes_le, 16)


class _Taille(ctypes.Structure):
    _fields_ = [("l", c_float), ("h", c_float)]


_STATIQUES = _GUID("433a0b5f-c007-4788-90f2-08143d922599")
_OPTIONS = _GUID("3c98056f-b7cf-4c29-9a04-52d90267f425")
_FLUX = _GUID("905a0fe1-bc53-11df-8c49-001e4fc686da")
_ASYNC = _GUID("00000036-0000-0000-c000-000000000046")
_BMP = _GUID("69be8bb4-d66d-47c8-865a-ed1589433782")      # sortie BMP : rien à compresser, plus rapide


class ErreurPdf(Exception):
    def __init__(self, code: int = 0):
        super().__init__(f"PDF illisible (0x{code & 0xFFFFFFFF:08X})")
        self.mot_de_passe = code & 0xFFFFFFFF == _MOT_DE_PASSE


def _verifier(hr: int):
    if hr < 0:
        raise ErreurPdf(hr)


class _Objet:
    """Pointeur COM : appel d'une méthode par son rang, libération automatique."""
    __slots__ = ("p",)

    def __init__(self, p: c_void_p):
        self.p = p

    def appel(self, rang: int, *args, types=()):
        table = ctypes.cast(self.p, POINTER(POINTER(c_void_p)))[0]
        f = ctypes.WINFUNCTYPE(ctypes.c_long, c_void_p, *types)(table[rang])
        _verifier(f(self.p, *args))

    def en(self, iid: _GUID) -> "_Objet":
        r = c_void_p()
        self.appel(0, byref(iid), byref(r), types=(c_void_p, c_void_p))
        return _Objet(r)

    def __del__(self):
        if self.p:
            table = ctypes.cast(self.p, POINTER(POINTER(c_void_p)))[0]
            ctypes.WINFUNCTYPE(c_uint32, c_void_p)(table[2])(self.p)
            self.p = None


def _systeme():
    return ctypes.WinDLL("combase.dll", winmode=0x800)      # 0x800 : dossier System32 uniquement


_travaux: queue.SimpleQueue = queue.SimpleQueue()
_fil: threading.Thread | None = None
_verrou_fil = threading.Lock()


def _boucle():
    _systeme().RoInitialize(1)
    while True:
        f, sortie, fini = _travaux.get()
        try:
            sortie.append((f(), None))
        except BaseException as e:
            sortie.append((None, e))
        del f
        fini.set()


def _dans_le_fil(f):
    """Tout le travail PDF se fait dans un seul fil, qui vit aussi longtemps que le programme : quand le fil
    qui a ouvert un document se termine, Windows en dessine ensuite les pages sans leurs images (blanches)."""
    global _fil
    with _verrou_fil:
        if _fil is None:
            _fil = threading.Thread(target=_boucle, name="36Frame-pdf", daemon=True)
            _fil.start()
    sortie, fini = [], threading.Event()
    _travaux.put((f, sortie, fini))
    fini.wait()
    resultat, erreur = sortie[0]
    if erreur is not None:
        raise erreur
    return resultat


def _classe(nom: str, iid: _GUID, fabrique: bool) -> _Objet:
    combase = _systeme()
    h, r = c_void_p(), c_void_p()
    _verifier(combase.WindowsCreateString(c_wchar_p(nom), c_uint32(len(nom)), byref(h)))
    try:
        if fabrique:
            _verifier(combase.RoGetActivationFactory(h, byref(iid), byref(r)))
            return _Objet(r)
        _verifier(combase.RoActivateInstance(h, byref(r)))
        return _Objet(r).en(iid)
    finally:
        combase.WindowsDeleteString(h)


def _attendre(operation: _Objet, delai_s: float = 60.0):
    info, etat, limite = operation.en(_ASYNC), c_int(0), time.monotonic() + delai_s
    pause = 0.0005
    while True:
        info.appel(7, byref(etat), types=(c_void_p,))
        if etat.value != 0:
            break
        if time.monotonic() > limite:
            raise ErreurPdf()
        time.sleep(pause)
        pause = min(0.01, pause * 1.5)
    if etat.value != 1:
        code = c_int(0)
        info.appel(8, byref(code), types=(c_void_p,))
        raise ErreurPdf(code.value or -1)


class DocumentPdf:
    def __init__(self, chemin: str):
        _dans_le_fil(lambda: self._ouvrir(chemin))

    def _ouvrir(self, chemin: str):
        shcore = ctypes.WinDLL("shcore.dll", winmode=0x800)
        flux = c_void_p()
        _verifier(shcore.CreateRandomAccessStreamOnFile(c_wchar_p(chemin), 0, byref(_FLUX), byref(flux)))
        flux = _Objet(flux)
        op, doc = c_void_p(), c_void_p()
        _classe("Windows.Data.Pdf.PdfDocument", _STATIQUES, True).appel(
            8, flux.p, byref(op), types=(c_void_p, c_void_p))
        op = _Objet(op)
        _attendre(op)
        op.appel(8, byref(doc), types=(c_void_p,))
        self._doc = _Objet(doc)
        n = c_uint32()
        self._doc.appel(7, byref(n), types=(c_void_p,))
        self.nombre = n.value

    def _page(self, i: int) -> _Objet:
        p = c_void_p()
        self._doc.appel(6, i, byref(p), types=(c_uint32, c_void_p))
        return _Objet(p)

    def taille(self, i: int) -> tuple[float, float]:
        """Largeur et hauteur de la page (1/96 de pouce)."""
        return _dans_le_fil(lambda: self._taille(i))

    def _taille(self, i: int) -> tuple[float, float]:
        t = _Taille()
        self._page(i).appel(10, byref(t), types=(c_void_p,))
        return t.l, t.h

    def rendre(self, i: int, largeur: int, hauteur: int) -> bytes:
        """La page dessinée à cette taille : contenu d'un fichier BMP."""
        return _dans_le_fil(lambda: self._rendre(i, largeur, hauteur))

    def _rendre(self, i: int, largeur: int, hauteur: int) -> bytes:
        ole32 = ctypes.WinDLL("ole32.dll", winmode=0x800)
        shcore = ctypes.WinDLL("shcore.dll", winmode=0x800)
        memoire, flux, action = c_void_p(), c_void_p(), c_void_p()
        _verifier(ole32.CreateStreamOnHGlobal(None, True, byref(memoire)))
        memoire = _Objet(memoire)
        _verifier(shcore.CreateRandomAccessStreamOverStream(memoire.p, 0, byref(_FLUX), byref(flux)))
        flux = _Objet(flux)
        options = _classe("Windows.Data.Pdf.PdfPageRenderOptions", _OPTIONS, False)
        options.appel(9, largeur, types=(c_uint32,))
        options.appel(11, hauteur, types=(c_uint32,))
        options.appel(17, _BMP, types=(_GUID,))
        page = self._page(i)
        page.appel(7, flux.p, options.p, byref(action), types=(c_void_p, c_void_p, c_void_p))
        _attendre(_Objet(action))
        taille = c_uint64()
        memoire.appel(5, 0, 2, byref(taille), types=(c_int64, c_uint32, c_void_p))      # fin
        memoire.appel(5, 0, 0, None, types=(c_int64, c_uint32, c_void_p))               # début
        tampon, lu = ctypes.create_string_buffer(taille.value), c_uint32()
        memoire.appel(3, tampon, c_uint32(taille.value), byref(lu), types=(c_void_p, c_uint32, c_void_p))
        return ctypes.string_at(tampon, lu.value)
