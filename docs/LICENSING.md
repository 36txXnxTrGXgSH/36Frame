# Licence et conformité

> Mis à jour le 28/12/2026. Le texte qui fait foi est [LICENSE](../LICENSE). Ce document aide à rester en
> règle ; ce n'est pas un avis juridique.

## 1. Licence de 36Frame

Propriétaire, tous droits réservés, depuis le 28/12/2026.

| | Permis sans demander | Demande un accord écrit |
|---|---|---|
| Versions publiées | les télécharger, les utiliser gratuitement pour soi | les modifier, les redistribuer, les vendre |
| Code source | le lire sur GitHub | le réutiliser, l'adapter, en tirer un autre logiciel |

Le dépôt est public : les conditions de GitHub permettent à ses utilisateurs de le voir et de le dupliquer
(« fork ») sur GitHub. Cela ne leur donne aucun autre droit.

## 2. Historique

| Versions | Licence |
|---|---|
| avant le 28/12/2026 | aucune licence accordée : tous droits réservés par défaut |
| depuis le 28/12/2026 | propriétaire ([LICENSE](../LICENSE)) |

## 3. Composants tiers

Liste complète : [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md).

| Licence | Composants | Compatible avec une licence propriétaire ? | À respecter |
|---|---|---|---|
| LGPL v3 | Qt 6, PySide6, Shiboken6 | oui, sous conditions | bibliothèques en fichiers séparés, remplaçables ; signaler leur usage ; joindre les textes LGPL v3 et GPL v3 ; autoriser l'ingénierie inverse pour les modifier |
| PSF, HPND, BSD, libpng, zlib | Python, Pillow et ses bibliothèques d'images | oui | reproduire les avis |
| GPL 2.0 avec exception | chargeur de PyInstaller | oui, grâce à l'exception | rien de plus |

## 4. Avant chaque version

1. Mettre à jour les versions dans [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md).
2. Refuser toute nouvelle dépendance GPL ou AGPL ; une bibliothèque LGPL doit rester remplaçable par l'utilisateur.
3. Vérifier que Qt et PySide6 restent des fichiers séparés dans la version installée.
4. Joindre `LICENSE` et `THIRD_PARTY_NOTICES.md` à ce qui est distribué (déjà fait par les scripts).
