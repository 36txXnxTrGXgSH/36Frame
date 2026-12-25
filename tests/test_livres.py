"""Livres et BD : lecture de chaque format, fichiers abîmés, et utilisation dans la vraie fenêtre.

    .venv\\Scripts\\python.exe -m unittest discover -s tests -v

Tous les fichiers d'essai sont fabriqués ici. Les RAR demandent WinRAR (sinon ces essais sont passés).
"""
import atexit
import base64
import gc
import io
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import unittest
import zipfile

TMP = tempfile.mkdtemp(prefix="36frame-essais-")
atexit.register(shutil.rmtree, TMP, True)
os.environ["APPDATA"] = os.environ["LOCALAPPDATA"] = os.environ["XDG_CONFIG_HOME"] = os.environ["XDG_CACHE_HOME"] = TMP
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if sys.platform == "win32":
    os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PIL import Image
from PySide6.QtWidgets import QApplication

app = QApplication.instance() or QApplication([])
from frame36 import chargement, livres
from frame36.config import Configuration
from frame36.fenetre import Liseuse

RAR = r"C:\Program Files\WinRAR\Rar.exe"
TAR = r"C:\Windows\System32\tar.exe"
N = 12
TAILLE = (300, 450)


def couleur(i):
    return (20 + i * 18, 60, 200 - i * 12)


def image(i, fmt="JPEG", taille=TAILLE):
    b = io.BytesIO()
    Image.new("RGB", taille, couleur(i)).save(b, fmt, **({"quality": 95} if fmt == "JPEG" else {}))
    return b.getvalue()


def chemin(nom):
    return os.path.join(TMP, nom)


def pages_sur_disque():
    d = chemin("source")
    if not os.path.isdir(d):
        os.makedirs(os.path.join(d, "tome é 1"))
        for i in range(N):
            with open(os.path.join(d, "tome é 1", f"page{i + 1}.jpg"), "wb") as f:
                f.write(image(i))
        with open(os.path.join(d, "lisez-moi.txt"), "w") as f:
            f.write("rien")
    return d


def cbz(nom, methode=zipfile.ZIP_STORED, extra=()):
    with zipfile.ZipFile(chemin(nom), "w", methode) as z:
        for i in reversed(range(N)):                      # ordre volontairement mélangé
            z.writestr(f"tome é 1/page{i + 1}.jpg", image(i))
        z.writestr("__MACOSX/tome/._page1.jpg", b"x")
        z.writestr("ComicInfo.xml", "<x/>")
        for n, d in extra:
            z.writestr(n, d)
    return chemin(nom)


def rar(nom, *options):
    d = pages_sur_disque()
    if not os.path.exists(chemin(nom)):
        subprocess.run([RAR, "a", "-r", "-idq", *options, chemin(nom), "*"], cwd=d, check=True, timeout=60)
    return chemin(nom)


def epub(nom, chapitres, extra=(), chiffre=None):
    with zipfile.ZipFile(chemin(nom), "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr("META-INF/container.xml",
                   '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
                   '<rootfile full-path="OPS/livre.opf"/></rootfiles></container>')
        items = "".join(f'<item id="c{i}" href="texte/c%20{i}.xhtml" media-type="application/xhtml+xml"/>'
                        for i in range(len(chapitres)))
        z.writestr("OPS/livre.opf", f'<package xmlns="http://www.idpf.org/2007/opf"><manifest>{items}</manifest><spine>'
                   + "".join(f'<itemref idref="c{i}"/>' for i in range(len(chapitres))) + "</spine></package>")
        for i, c in enumerate(chapitres):
            z.writestr(f"OPS/texte/c {i}.xhtml", f'<?xml version="1.0" encoding="utf-8"?><html><head><title/>'
                       f'<style>p{{color:red}}</style></head><body>{c}</body></html>')
        for n, d in extra:
            z.writestr(n, d)
        if chiffre:
            z.writestr("META-INF/encryption.xml", f'<e xmlns:c="x"><c:CipherReference URI="{chiffre}"/></e>')
    return chemin(nom)


def attendre(condition, delai=15.0):
    fin = time.monotonic() + delai
    while not condition():
        app.processEvents()
        time.sleep(0.003)
        if time.monotonic() > fin:
            raise AssertionError("délai dépassé")


def sombre(q):
    """Part de pixels sombres : y a-t-il du texte sur la page ?"""
    q = q.scaledToWidth(300)
    return sum(q.pixelColor(x, y).lightness() < 130 for x in range(0, q.width(), 2) for y in range(0, q.height(), 2))


class Base(unittest.TestCase):
    def verifier_bd(self, fichier, n=N):
        livre = livres.ouvrir(fichier)
        pages = livre.pages()
        self.assertEqual(len(pages), n)
        for i in (n - 1, 0, n // 2):                       # accès dans le désordre
            q = chargement.charger_image(pages[i])
            self.assertEqual((q.width(), q.height()), TAILLE)
            c = q.pixelColor(5, 5)
            self.assertLess(max(abs(a - b) for a, b in zip((c.red(), c.green(), c.blue()), couleur(i))), 6, f"page {i}")
            self.assertEqual(chargement.dimensions(pages[i]).toTuple(), TAILLE)
            self.assertTrue(livres.est_page(pages[i]))
            self.assertEqual(os.path.normcase(livres.fichier_reel(pages[i])), os.path.normcase(fichier))
        self.assertEqual(chargement.charger_apercu(pages[1], 150).height(), 150)
        self.assertEqual(max(chargement.charger_miniature(pages[2]).size().toTuple()), 128)
        return livre

    def erreur(self, fichier, extrait):
        with self.assertRaises(livres.ErreurLivre) as e:
            livres.ouvrir(fichier)
        self.assertIn(extrait, str(e.exception))


class Archives(Base):
    def test_cbz(self):
        self.verifier_bd(cbz("a.cbz"))

    def test_cbz_compresse(self):
        self.verifier_bd(cbz("b.cbz", zipfile.ZIP_DEFLATED))

    def test_cbz_lzma(self):
        self.verifier_bd(cbz("lzma.cbz", zipfile.ZIP_LZMA))

    def test_zip_nomme_cbr(self):
        self.verifier_bd(cbz("faux.cbr"))

    def test_cbt(self):
        with tarfile.open(chemin("a.cbt"), "w") as t:
            t.add(pages_sur_disque(), ".")
        self.verifier_bd(chemin("a.cbt"))

    @unittest.skipUnless(os.path.exists(TAR), "tar de Windows absent")
    def test_cb7(self):
        subprocess.run([TAR, "-cf", chemin("a.7z"), "--format", "7zip", "-C", pages_sur_disque(), "."], check=True)
        os.replace(chemin("a.7z"), chemin("a.cb7"))
        self.verifier_bd(chemin("a.cb7"))

    @unittest.skipUnless(os.path.exists(RAR), "WinRAR absent")
    def test_cbr(self):
        self.verifier_bd(rar("a.cbr"))

    @unittest.skipUnless(os.path.exists(RAR), "WinRAR absent")
    def test_cbr_solide(self):
        self.verifier_bd(rar("solide.cbr", "-s", "-m5"))

    @unittest.skipUnless(os.path.exists(RAR), "WinRAR absent")
    def test_cbr_mot_de_passe(self):
        self.erreur(rar("secret.cbr", "-psecret"), "mot de passe")
        self.erreur(rar("secret2.cbr", "-hpsecret"), "mot de passe")

    @unittest.skipUnless(os.path.exists(RAR), "WinRAR absent")
    def test_cbr_coupe(self):
        with open(rar("a.cbr"), "rb") as f:
            d = f.read()
        with open(chemin("coupe.cbr"), "wb") as f:
            f.write(d[:len(d) // 2])
        livre = livres.ouvrir(chemin("coupe.cbr"))         # le début reste lisible
        self.assertGreater(len(livre.noms), 2)
        self.assertFalse(chargement.charger_image(livre.pages()[0]).isNull())

    def test_abimes(self):
        for nom, d in (("vide.cbz", b""), ("bruit.cbr", os.urandom(5000)), ("tete.cbz", b"PK\x03\x04" + os.urandom(900)),
                       ("x.pdf", b"%PDF-1.7 rien"), ("x.fb2", b"<FictionBook><p>"), ("y.cb7", b"7z\xbc\xaf\x27\x1c" + b"0" * 90)):
            with open(chemin(nom), "wb") as f:
                f.write(d)
            with self.subTest(nom), self.assertRaises(livres.ErreurLivre):
                livres.ouvrir(chemin(nom))
        self.erreur(chemin("absent.cbz"), "introuvable")

    def test_page_abimee(self):
        f = chemin("page.cbz")
        with zipfile.ZipFile(f, "w") as z:
            z.writestr("1.jpg", image(0))
            z.writestr("2.jpg", b"pas une image")
        pages = livres.ouvrir(f).pages()
        self.assertFalse(chargement.charger_image(pages[0]).isNull())
        self.assertTrue(chargement.charger_image(pages[1]).isNull())
        self.assertFalse(chargement.dimensions(pages[1]).isValid())

    def test_sans_image(self):
        with zipfile.ZipFile(chemin("rien.cbz"), "w") as z:
            z.writestr("a.txt", "x")
        self.erreur(chemin("rien.cbz"), "Aucune page")

    def test_formats_de_pages(self):
        gif = io.BytesIO()
        Image.new("RGB", (40, 60), "red").save(gif, "GIF", save_all=True, append_images=[Image.new("RGB", (40, 60), "blue")])
        with zipfile.ZipFile(chemin("mixte.cbz"), "w") as z:
            for n, f in (("1.png", "PNG"), ("2.webp", "WEBP"), ("3.avif", "AVIF"), ("4.tga", "TGA")):
                z.writestr(n, image(3, f))
            z.writestr("5.gif", gif.getvalue())
        pages = livres.ouvrir(chemin("mixte.cbz")).pages()
        for p in pages[:4]:
            with self.subTest(p):
                self.assertEqual(chargement.dimensions(p).toTuple(), TAILLE)
                self.assertEqual(chargement.charger_image(p).size().toTuple(), TAILLE)
        self.assertTrue(chargement.est_anime(pages[4]))
        self.assertFalse(chargement.est_anime(pages[1]))

    def test_simultane(self):
        """Miniatures, mosaïque et affichage lisent le même livre en même temps."""
        image_i = [image(i) for i in range(N)]
        for f in [cbz("multi.cbz", zipfile.ZIP_DEFLATED)] + ([rar("multi.cbr")] if os.path.exists(RAR) else []):
            pages, soucis = livres.ouvrir(f).pages(), []

            def lire(k):
                for j in range(N * 6):
                    i = (j * 5 + k) % N
                    if k % 2:               # tailles et lectures mêlées : s'est déjà figé (verrou de Qt)
                        if livres._taille_image(image_i[i], "x.jpg").toTuple() != TAILLE:
                            soucis.append(-1)
                        continue
                    c = chargement.charger_image(pages[i]).pixelColor(3, 3)
                    if abs(c.red() - couleur(i)[0]) > 5:
                        soucis.append(i)
            fils = [threading.Thread(target=lire, args=(k,)) for k in range(8)]
            for t in fils:
                t.daemon = True
                t.start()
            for t in fils:
                t.join(20)
            self.assertFalse(any(t.is_alive() for t in fils), "lectures figées")
            self.assertEqual(soucis, [])

    def test_fichier_rendu(self):
        for f in [cbz("rendu.cbz")] + ([rar("rendu.cbr")] if os.path.exists(RAR) else []):
            livre = livres.ouvrir(f)
            chargement.charger_image(livre.pages()[-1])
            del livre
            livres.liberer()
            gc.collect()
            os.remove(f)                                   # échouerait si le fichier restait ouvert

    def test_exporter(self):
        page = livres.ouvrir(cbz("exp.cbz")).pages()[4]
        with open(livres.exporter(page), "rb") as f:
            self.assertEqual(f.read(), image(4))


class Textes(Base):
    TEXTE = "<h1>Chapitre</h1>" + "<p>Il était une fois un <i>long</i> texte, répété pour remplir des pages.</p>" * 120

    def test_epub_texte(self):
        f = epub("roman.epub", ['<a id="debut"/>' + self.TEXTE + '<img src="../img/a.png"/>', self.TEXTE],
                 [("OPS/img/a.png", image(2, "PNG", (3000, 2000)))])
        livre = livres.ouvrir(f)
        self.assertGreater(len(livre.noms), 6)
        for p in livre.pages()[:3]:
            q = chargement.charger_image(p)
            self.assertEqual(q.size(), chargement.dimensions(p))
            self.assertGreater(sombre(q), 200)
        self.assertEqual(chargement.charger_apercu(livre.pages()[0], 400).height(), 400)

    def test_epub_rien_hors_du_livre(self):
        """Un livre ne peut lire ni le disque ni le réseau."""
        with open(chemin("prive.png"), "wb") as f:
            f.write(image(1, "PNG"))
        url = "file:///" + chemin("prive.png").replace("\\", "/")
        f = epub("espion.epub", [self.TEXTE + f'<img src="{url}"/><img src="https://exemple.invalid/x.png"/>'
                                 '<img src="../../../../prive.png"/>'])
        livre = livres.ouvrir(f)
        images = [i for d in {d for d, _ in livre._pages} for i in d._images.values()]
        self.assertEqual(len(images), 3)
        self.assertTrue(all(i.isNull() for i in images))

    def test_epub_bd(self):
        f = epub("manga.epub", [f'<svg><image xlink:href="../img/{i}.jpg"/></svg>' for i in range(N)],
                 [(f"OPS/img/{i}.jpg", image(i)) for i in range(N)])
        self.assertIsInstance(self.verifier_bd(f), livres.LivreZip)

    def test_epub_drm(self):
        self.erreur(epub("drm.epub", [self.TEXTE], chiffre="OPS/texte/c%200.xhtml"), "DRM")

    def test_fb2(self):
        s = f"""<?xml version="1.0" encoding="utf-8"?><FictionBook xmlns:l="http://www.w3.org/1999/xlink"><description>
        <title-info><coverpage><image l:href="#c.png"/></coverpage></title-info></description><body>
        <section><title><p>Un</p><p>Deux</p></title>{'<p>Du <strong>texte</strong> &amp; encore.</p>' * 150}</section></body>
        <binary id="c.png">{base64.b64encode(image(1, "PNG")).decode()}</binary></FictionBook>"""
        with open(chemin("a.fb2"), "w", encoding="utf-8") as f:
            f.write(s)
        with zipfile.ZipFile(chemin("b.fb2.zip"), "w") as z:
            z.writestr("a.fb2", s)
        for f in ("a.fb2", "b.fb2.zip"):
            livre = livres.ouvrir(chemin(f))
            self.assertGreater(len(livre.noms), 3)
            self.assertFalse(next(iter(livre._pages[0][0]._images.values())).isNull())       # couverture
            self.assertGreater(sombre(chargement.charger_image(livre.pages()[1])), 200)

    @unittest.skipUnless(sys.platform == "win32", "PDF : Windows seulement")
    def test_pdf(self):
        im = [Image.new("RGB", (595, 842), couleur(i)) for i in range(N)]
        im[0].save(chemin("a.pdf"), save_all=True, append_images=im[1:], resolution=72)
        # ouvert par un fil qui se termine, comme dans l'application : les pages sortaient blanches
        ouverts, resultats = [], {}
        fil = threading.Thread(target=lambda: ouverts.append(livres.ouvrir(chemin("a.pdf"))))
        fil.start()
        fil.join()
        livre = ouverts[0]
        self.assertEqual(len(livre.noms), N)

        def lire(i):
            resultats[i] = chargement.charger_image(livre.pages()[i])
        fils = [threading.Thread(target=lire, args=(i,)) for i in range(N)]
        [t.start() for t in fils]
        [t.join() for t in fils]
        for i, q in resultats.items():
            self.assertEqual(q.size(), chargement.dimensions(livre.pages()[i]))
            self.assertLess(abs(q.pixelColor(50, 50).red() - couleur(i)[0]), 6)


class Fenetre(Base):
    def setUp(self):
        self.f = Liseuse(Configuration())
        self.f.show()

    def tearDown(self):
        self.f.close()
        app.processEvents()

    def ouvrir(self, fichier):
        self.f.ouvrir(fichier)
        attendre(lambda: self.f.vue.image is not None and self.f.livre is not None)

    def test_parcours(self):
        for fichier in [cbz("ui.cbz")] + ([rar("ui.cbr")] if os.path.exists(RAR) else []):
            f = self.f
            f.ouvrir(fichier)
            attendre(lambda: f.vue.image is not None and f._chemin() and f._chemin().lower().startswith(fichier.lower()))
            self.assertIn("page 1", f.barre.nom.text())
            self.assertIn("300 x 450", f.barre.nom.text())
            for _ in range(3):
                f.aller_relatif(1)
            attendre(lambda: f.vue.image is not None and abs(f.vue.image.pixelColor(5, 5).red() - couleur(3)[0]) < 6)
            f.basculer_favori()
            f.mosaique_dossier()
            attendre(lambda: getattr(f, "_mosaique_dossier", None) is not None)
            mos = f._mosaique_dossier
            attendre(lambda: len(mos._cache) >= 4)
            self.assertAlmostEqual(mos.ratios[0], 300 / 450, places=2)
            mos.close()
            f._menu_options()
            f._menu_partage()
            self.assertFalse(f.supprimer())                # jamais le livre entier par erreur
            self.assertTrue(os.path.exists(fichier))

    def test_erreur_garde_l_image(self):
        self.ouvrir(cbz("ok.cbz"))
        with open(chemin("casse.cbz"), "wb") as f:
            f.write(b"PK\x03\x04zzz")
        self.f.ouvrir(chemin("casse.cbz"))
        attendre(lambda: "Impossible" in self.f.toast.text())
        self.assertIsNotNone(self.f.vue.image)

    def test_image_puis_livre(self):
        """Une image ouverte pendant l'ouverture d'un livre garde la main."""
        p = chemin("seule.png")
        with open(p, "wb") as f:
            f.write(image(5, "PNG"))
        self.f.ouvrir(cbz("lent.cbz"))
        self.f.ouvrir(p)
        attendre(lambda: self.f.vue.image is not None)
        for _ in range(60):
            app.processEvents()
            time.sleep(0.005)
        self.assertEqual(self.f._chemin(), p)
        self.assertIsNone(self.f.livre)

    def test_favori_livre_ferme(self):
        page = livres.ouvrir(cbz("fav.cbz")).pages()[6]
        livres.liberer()
        gc.collect()
        self.assertIsNone(livres.deja_ouvert(page))
        self.f.config.favoris = [page]
        self.f.ouvrir_favoris()
        attendre(lambda: self.f.vue.image is not None)
        self.assertIn("300 x 450", self.f.barre.nom.text())

    def test_gif_dans_un_livre(self):
        b = io.BytesIO()
        Image.new("RGB", (400, 300), "red").save(b, "GIF", save_all=True, duration=30,
                                           append_images=[Image.new("RGB", (400, 300), k) for k in ("blue", "green")])
        with zipfile.ZipFile(chemin("anime.cbz"), "w") as z:
            z.writestr("1.gif", b.getvalue())
            z.writestr("2.jpg", image(1))
        self.ouvrir(chemin("anime.cbz"))
        self.assertIsNotNone(self.f.film)
        attendre(lambda: self.f.film.currentFrameNumber() >= 1)
        self.f.aller_relatif(1)
        attendre(lambda: self.f.film is None and self.f.vue.image is not None and self.f.vue.image.width() == 300)

    def test_images_ordinaires(self):
        d = pages_sur_disque()
        self.f.ouvrir(os.path.join(d, "tome é 1", "page10.jpg"))
        attendre(lambda: self.f.vue.image is not None)
        self.assertEqual((len(self.f.chemins), self.f.index), (N, 9))
        self.f.ouvrir(d)
        attendre(lambda: self.f.vue.image is not None and self.f.racines)
        self.assertEqual(len(self.f.chemins), N)


if __name__ == "__main__":
    unittest.main()
