"""Essai de la vraie fenêtre, hors écran : python tests/essai_pincement.py
(QT_QPA_PLATFORM="offscreen:configfile=ecran.json" lancé depuis tests/, pour un écran de 1920 x 1080)"""
import os, sys, tempfile
TMP = tempfile.mkdtemp(); os.environ["APPDATA"] = TMP; os.environ["LOCALAPPDATA"] = TMP
RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RACINE)
from PySide6.QtCore import QPoint, QRectF
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
app = QApplication(sys.argv)
from frame36.config import Configuration
from frame36.fenetre import Liseuse, TAILLE_MIN_ADAPTATIF
ok = True
def verif(c, t):
    global ok
    print(("OK   " if c else "ECHEC"), t); ok &= bool(c)
dev = QTest.createTouchDevice()
def pincer(w, ecart_debut, ecart_fin, etapes=8):
    cx, cy = w.width() // 2, w.height() // 2
    QTest.touchEvent(w, dev).press(0, QPoint(cx - ecart_debut, cy)).press(1, QPoint(cx + ecart_debut, cy)).commit(); QTest.qWait(15)
    for i in range(1, etapes + 1):
        e = round(ecart_debut + (ecart_fin - ecart_debut) * i / etapes)
        QTest.touchEvent(w, dev).move(0, QPoint(cx - e, cy)).move(1, QPoint(cx + e, cy)).commit(); QTest.qWait(15)
    QTest.touchEvent(w, dev).release(0, QPoint(cx - ecart_fin, cy)).release(1, QPoint(cx + ecart_fin, cy)).commit(); QTest.qWait(100)
def colle():
    dispo = QRectF(f._zone_ecran()); vis = f._image_globale().intersected(dispo); g = f.geometry()
    return abs(g.width() - min(dispo.width(), max(TAILLE_MIN_ADAPTATIF.width(), vis.width()))) <= 1.5 and \
           abs(g.height() - min(dispo.height(), max(TAILLE_MIN_ADAPTATIF.height(), vis.height()))) <= 1.5
c = Configuration(); c.mode_affichage = "adaptatif"
f = Liseuse(c); f.show(); QTest.qWaitForWindowExposed(f)
f.ouvrir(os.path.join(RACINE, "exemples", "paysage-aube.jpg")); QTest.qWait(800)
v = f.vue
f.resize(1000, 563); QTest.qWait(200)
g0, z0, pos0 = f.size(), v.zoom, f.pos()
pincer(v, 60, 180)
print("  ", g0, "->", f.size(), f"zoom {z0:.3f} -> {v.zoom:.3f}")
verif(f.width() > g0.width() and v.zoom > z0 * 1.4 and colle(), "doigts qui s'écartent : image et fenêtre agrandies")
g1, z1 = f.size(), v.zoom
pincer(v, 180, 60)
print("  ", g1, "->", f.size(), f"zoom {z1:.3f} -> {v.zoom:.3f}")
verif(f.width() < g1.width() and v.zoom < z1 / 1.4 and colle(), "doigts qui se rapprochent : image et fenêtre rétrécies")
verif(not f.plein_ecran and f.isVisible(), "pas de clic parasite (ni plein écran, ni fermeture)")
# un doigt : déplace fenêtre + image
p = f.pos()
QTest.touchEvent(v, dev).press(0, QPoint(400, 250)).commit()
for i in range(1, 6):
    QTest.touchEvent(v, dev).move(0, QPoint(400 + 20 * i, 250 + 10 * i)).commit(); QTest.qWait(15)
QTest.touchEvent(v, dev).release(0, QPoint(500, 300)).commit(); QTest.qWait(100)
print("   un doigt :", p, "->", f.pos())
verif(f.pos() != p, "un doigt : la fenêtre se déplace")
# plein écran : pincement = zoom de l'image
f.basculer_plein_ecran(); QTest.qWait(600)
z = v.zoom; pincer(v, 60, 160)
verif(v.zoom > z * 1.4 and f.plein_ecran, f"plein écran : pincement zoome l'image ({z:.3f} -> {v.zoom:.3f})")
f.quitter_plein_ecran(); QTest.qWait(300)
f.definir_epingle(True, True); g = f.geometry(); z = v.zoom
pincer(v, 60, 180)
verif(f.geometry() == g and v.zoom == z, "image figée : le pincement ne fait rien")
print("\nRESULTAT :", "TOUT OK" if ok else "ECHECS")
