"""Essai de la vraie fenêtre, hors écran : python tests/essai_v11.py
(QT_QPA_PLATFORM="offscreen:configfile=ecran.json" lancé depuis tests/, pour un écran de 1920 x 1080)"""
"""Tests v1.1 : molette / Ctrl+molette, tactile (plein écran + Mosaïque Dossier), épingle figée,
sortie de plein écran, menu clic droit, impression (aperçu hors écran)."""
import os, sys, tempfile
TMP = tempfile.mkdtemp()
os.environ["APPDATA"] = TMP
os.environ["LOCALAPPDATA"] = TMP
RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RACINE)

from PySide6.QtCore import QPointF, QPoint, Qt, QEvent, QTimer
from PySide6.QtGui import QMouseEvent, QWheelEvent, QPointingDevice, QImage
from PySide6.QtWidgets import QApplication

app = QApplication(sys.argv)
from frame36.config import Configuration
from frame36.fenetre import Liseuse

EX = os.path.join(RACINE, "exemples")
ok = True
def verif(cond, texte):
    global ok
    print(("OK   " if cond else "ECHEC"), texte)
    ok &= bool(cond)

def attendre(ms=400):
    t = QTimer(); t.setSingleShot(True); t.start(ms)
    while t.isActive():
        app.processEvents()

def molette(w, delta, ctrl=False):
    pos = QPointF(w.width() / 2, w.height() / 2)
    mods = Qt.KeyboardModifier.ControlModifier if ctrl else Qt.KeyboardModifier.NoModifier
    e = QWheelEvent(pos, w.mapToGlobal(pos), QPoint(), QPoint(0, delta), Qt.MouseButton.NoButton, mods,
                    Qt.ScrollPhase.NoScrollPhase, False)
    app.sendEvent(w, e)

def toucher(w, depart, arrivee, etapes=5):
    """Glissé au doigt (événements souris synthétisés par le système, comme sous Windows)."""
    src = Qt.MouseEventSource.MouseEventSynthesizedBySystem
    def ev(t, p, boutons):
        e = QMouseEvent(t, p, w.mapToGlobal(p), Qt.MouseButton.LeftButton, boutons,
                        Qt.KeyboardModifier.NoModifier)
        return e
    # QMouseEvent n'expose pas setSource : on passe par le constructeur avec device tactile
    dev = QPointingDevice.primaryPointingDevice()
    for d in QPointingDevice.devices():
        if d.type() == QPointingDevice.DeviceType.TouchScreen:
            dev = d
    def ev2(t, p, bouton, boutons):
        return QMouseEvent(t, p, p, w.mapToGlobal(p), bouton, boutons, Qt.KeyboardModifier.NoModifier, src, dev)
    app.sendEvent(w, ev2(QEvent.Type.MouseButtonPress, depart, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton))
    for i in range(1, etapes + 1):
        p = depart + (arrivee - depart) * (i / etapes)
        app.sendEvent(w, ev2(QEvent.Type.MouseMove, p, Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton))
    app.sendEvent(w, ev2(QEvent.Type.MouseButtonRelease, arrivee, Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton))

c = Configuration()
c.mode_affichage = "adaptatif"
f = Liseuse(c)
f.show()
f.ouvrir(os.path.join(EX, "paysage-aube.jpg"))
attendre(800)
v = f.vue
print("index", f.index, "/", len(f.chemins), "taille", f.size())

# 1) molette = fenêtre + image ; Ctrl+molette = image seule
f.resize(900, 600); attendre(300)
avant = f.size(); z = v.zoom
molette(v, -120); attendre(500)
verif(f.size() != avant, f"molette : la fenêtre suit ({avant.width()}x{avant.height()} -> {f.width()}x{f.height()})")
avant = f.size(); z = v.zoom
molette(v, 120, ctrl=True); attendre(500)
verif(f.size() == avant and v.zoom > z, f"Ctrl+molette : image seule (zoom {z:.3f} -> {v.zoom:.3f}, fenêtre inchangée)")

# 2) menu clic droit
noms = [a.text() for a in f._menu_options().actions()]
verif(any("Taille d'origine" in n for n in noms), "menu : Taille d'origine / ajuster")
verif(any("Ajuster la fenêtre" in n for n in noms), "menu : Ajuster la fenêtre à la taille de l'image")
imp = [a for a in f._menu_options().actions() if a.menu() and a.text() == "Imprimer"]
verif(imp and len(imp[0].menu().actions()) == 3, "menu Imprimer : aperçu / imprimer / mise en page")

# 3) plein écran : balayage tactile
f.basculer_plein_ecran(); attendre(700)
i0 = f.index
milieu = QPointF(v.width() / 2, v.height() / 2)
toucher(v, milieu, milieu + QPointF(-250, 10)); attendre(500)
verif(f.index == i0 + 1, f"plein écran, balayage à gauche : image suivante ({i0} -> {f.index})")
toucher(v, milieu, milieu + QPointF(250, -10)); attendre(500)
verif(f.index == i0, f"plein écran, balayage à droite : image précédente (-> {f.index})")

# 4) sortie du plein écran : la fenêtre a la taille de l'image affichée
r = v.rect_image(); taille_img = r.size()
f.quitter_plein_ecran(); attendre(600)
print("   image en plein écran", taille_img, "fenêtre après", f.size())
verif(abs(f.width() - min(taille_img.width(), f._zone_ecran().width())) <= 2
      and abs(f.height() - min(taille_img.height(), f._zone_ecran().height())) <= 2,
      "sortie du plein écran : fenêtre = taille de l'image")

# 5) épingle : normal -> épinglée -> figée -> normal
f.basculer_epingle(); verif(f.epinglee and not f.fige, "épingle 1 : premier plan")
f.basculer_epingle(); verif(f.epinglee and f.fige and v.fige, "épingle 2 : figée")
avant, z, g = f.size(), v.zoom, f.geometry()
molette(v, 120); molette(v, 120, ctrl=True); attendre(400)
f.zoom_ensemble(1.25); f.un_un(); f.ajuster_fenetre(); attendre(300)
verif(f.geometry() == g and abs(v.zoom - z) < 1e-6, "figée : ni zoom ni redimensionnement")
verif(not f.barre.zoom_plus.isEnabled(), "figée : boutons de zoom grisés")
f.basculer_epingle(); verif(not f.epinglee and not f.fige and not v.fige, "épingle 3 : retirée")

# 6) Mosaïque Dossier : balayage
f.mosaique_dossier(); attendre(800)
m = f._mosaique_dossier
m.changer_rangees(-10); attendre(300)       # une image par rangée : il y a de quoi défiler
m.aller_a(0, anime=False)
mil = QPointF(m.width() / 2, m.height() / 2)
toucher(m, mil, mil + QPointF(-260, 0)); attendre(900)
verif(m.defilement > 50, f"Mosaïque : balayage à gauche = en avant (défilement {m.defilement:.0f})")
p1 = m.defilement
toucher(m, mil, mil + QPointF(260, 0)); attendre(900)
verif(m.defilement < p1, f"Mosaïque : balayage à droite = en arrière ({p1:.0f} -> {m.defilement:.0f})")
verif(m.isVisible(), "Mosaïque : un balayage n'ouvre pas d'image")
m.close(); attendre(200)

# 7) impression : rendu dans un PDF (même code que l'aperçu)
from PySide6.QtPrintSupport import QPrinter
from frame36 import impression
for mode in ("ajuster", "reel", "remplir"):
    c.impression_mode = mode
    pr = QPrinter(QPrinter.PrinterMode.HighResolution)
    pr.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
    sortie = os.path.join(TMP, f"essai-{mode}.pdf")
    pr.setOutputFileName(sortie)
    impression._preparer(pr, v.image, c, "essai")
    impression.dessiner(pr, v.image, c)
    verif(os.path.getsize(sortie) > 2000, f"impression « {mode} » : PDF {os.path.getsize(sortie)//1024} Ko")
from PySide6.QtCore import QRectF
zone = QRectF(0, 0, 1000, 1000)
img = QImage(400, 200, QImage.Format.Format_RGB32)
verif(impression.rectangle_image(img, zone, 600, "ajuster", True) == QRectF(0, 250, 1000, 500), "calcul ajuster")
verif(impression.rectangle_image(img, zone, 600, "remplir", True).height() == 1000, "calcul remplir")

print("\nRESULTAT :", "TOUT OK" if ok else "ECHECS")
f.close()
