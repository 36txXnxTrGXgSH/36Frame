"""Essai de la vraie fenêtre, hors écran : python tests/essai_suivi.py
(QT_QPA_PLATFORM="offscreen:configfile=ecran.json" lancé depuis tests/, pour un écran de 1920 x 1080)"""
"""La fenêtre suit toujours l'image (molette), sauf Ctrl+molette et Ctrl+glisser."""
import os, sys, tempfile
TMP = tempfile.mkdtemp(); os.environ["APPDATA"] = TMP; os.environ["LOCALAPPDATA"] = TMP
RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RACINE)
from PySide6.QtCore import QPointF, QPoint, QRectF, Qt, QEvent, QTimer
from PySide6.QtGui import QMouseEvent, QWheelEvent
from PySide6.QtWidgets import QApplication
app = QApplication(sys.argv)
from frame36.config import Configuration
from frame36.fenetre import Liseuse, TAILLE_MIN_ADAPTATIF

ok = True
def verif(c, t):
    global ok
    print(("OK   " if c else "ECHEC"), t); ok &= bool(c)
def attendre(ms=300):
    t = QTimer(); t.setSingleShot(True); t.start(ms)
    while t.isActive(): app.processEvents()
def molette(w, delta, pos=None, ctrl=False):
    pos = pos or QPointF(w.width() / 2, w.height() / 2)
    mods = Qt.KeyboardModifier.ControlModifier if ctrl else Qt.KeyboardModifier.NoModifier
    app.sendEvent(w, QWheelEvent(pos, w.mapToGlobal(pos), QPoint(), QPoint(0, delta), Qt.MouseButton.NoButton,
                                 mods, Qt.ScrollPhase.NoScrollPhase, False))
def glisser(w, depart, delta, ctrl=False):
    mods = Qt.KeyboardModifier.ControlModifier if ctrl else Qt.KeyboardModifier.NoModifier
    def ev(t, p, b, bs):
        return QMouseEvent(t, p, w.mapToGlobal(p), b, bs, mods)
    app.sendEvent(w, ev(QEvent.Type.MouseButtonPress, depart, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton))
    for i in range(1, 6):
        # position locale recalculée : la fenêtre a pu bouger entre deux pas
        g = w.mapToGlobal(QPoint(0, 0))
        p_glob = QPointF(depart_glob) + delta * (i / 5)
        p = p_glob - QPointF(g)
        app.sendEvent(w, QMouseEvent(QEvent.Type.MouseMove, p, p_glob, Qt.MouseButton.NoButton,
                                     Qt.MouseButton.LeftButton, mods))
    app.sendEvent(w, ev(QEvent.Type.MouseButtonRelease, p, Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton))

c = Configuration(); c.mode_affichage = "adaptatif"
f = Liseuse(c); f.show()
f.ouvrir(os.path.join(RACINE, "exemples", "paysage-aube.jpg")); attendre(800)
v = f.vue
dispo = QRectF(f._zone_ecran())

def colle(texte):
    img = f._image_globale(); vis = img.intersected(dispo); g = QRectF(f.geometry())
    attendu_l = max(TAILLE_MIN_ADAPTATIF.width(), vis.width()); attendu_h = max(TAILLE_MIN_ADAPTATIF.height(), vis.height())
    bon = abs(g.width() - min(attendu_l, dispo.width())) <= 1.5 and abs(g.height() - min(attendu_h, dispo.height())) <= 1.5
    if vis.width() >= TAILLE_MIN_ADAPTATIF.width() and vis.height() >= TAILLE_MIN_ADAPTATIF.height():
        bon = bon and abs(g.left() - vis.left()) <= 1.5 and abs(g.top() - vis.top()) <= 1.5
    return bon, f"{texte} : zoom {v.zoom*100:.0f}% image {img.width():.0f}x{img.height():.0f} fenêtre {g.width():.0f}x{g.height():.0f}"

erreurs = []
for k in range(14):                                 # zoom avant bien au-delà de l'écran
    molette(v, 120, QPointF(v.width() * 0.3, v.height() * 0.6)); attendre(30)
    b, t = colle(f"zoom + {k+1}")
    if not b: erreurs.append(t)
print("  ", colle("après zoom avant")[1])
verif(not erreurs, "molette avant : la fenêtre suit l'image à chaque cran (même hors écran)" + ("\n   " + "\n   ".join(erreurs) if erreurs else ""))
erreurs = []
for k in range(25):                                 # dézoom jusqu'à petite image
    molette(v, -120, QPointF(v.width() * 0.6, v.height() * 0.4)); attendre(30)
    b, t = colle(f"zoom - {k+1}")
    if not b: erreurs.append(t)
print("  ", colle("après dézoom")[1])
verif(not erreurs, "molette arrière : la fenêtre suit l'image à chaque cran" + ("\n   " + "\n   ".join(erreurs) if erreurs else ""))

# taille normale puis Ctrl+molette
for k in range(8):
    molette(v, 120); attendre(30)
g = f.geometry(); z = v.zoom
molette(v, 120, ctrl=True); attendre(400); molette(v, 120, ctrl=True); attendre(400)
verif(f.geometry() == g and v.zoom > z, "Ctrl+molette : image seule, fenêtre inchangée")
molette(v, -120); attendre(50)
verif(colle("re-collage")[0], "molette après Ctrl+molette : la fenêtre se recolle à l'image")

# Ctrl+glisser : l'image sort de la fenêtre, la fenêtre ne bouge pas
for k in range(3):
    molette(v, -120); attendre(30)
g = f.geometry()
depart = QPointF(v.width() / 2, v.height() / 2); depart_glob = v.mapToGlobal(depart)
glisser(v, depart, QPointF(-500, 0), ctrl=True); attendre(100)
r = v.rect_image()
verif(f.geometry() == g and r.left() < 0, f"Ctrl+glisser : image sortie de la fenêtre (gauche {r.left():.0f}), fenêtre immobile")

# image plus grande que l'écran : glisser déplace fenêtre + image ensemble
for k in range(10):
    molette(v, 120); attendre(30)
img0 = f._image_globale()
depart = QPointF(v.width() / 2, v.height() / 2); depart_glob = v.mapToGlobal(depart)
glisser(v, depart, QPointF(300, 150)); attendre(100)
img1 = f._image_globale()
d = img1.topLeft() - img0.topLeft()
verif(abs(d.x() - 300) < 2 and abs(d.y() - 150) < 2 and colle("glisser")[0],
      f"glisser une image qui déborde : image et fenêtre bougent ensemble ({d.x():.0f}, {d.y():.0f})")

# sortie du plein écran
f.basculer_plein_ecran(); attendre(600)
v.zoomer(0.5); attendre(600)
avant = f._image_globale()
f.quitter_plein_ecran(); attendre(400)
apres = f._image_globale()
verif(abs(avant.width() - apres.width()) < 1 and abs(avant.left() - apres.left()) < 1.5 and colle("plein écran")[0],
      "sortie du plein écran : fenêtre = image, même place")
print("\nRESULTAT :", "TOUT OK" if ok else "ECHECS")
f.close()
