# Pokepet — Suivi d'installation et de développement

## Architecture finale
- **Base de sprites** : `~/.local/share/pokepet/SpriteCollab` (clone shallow/sparse contenant `sprite/` et `tracker.json`, 2,3 Go).
- **Indexation** : `~/.local/share/pokepet/build_index.py` → `~/.local/share/pokepet/index.json` (2,0 Mo, 3 341 entrées jouables).
- **Module partagé d'index** : `~/.local/share/pokepet/pokepet_index.py`.
- **Moteur Wayland** : `~/.local/share/pokepet/pokepet_engine.py` (Python 3, GTK3, `gtk-layer-shell` multi-écrans plein écran `exclusive_zone=-1` + dirty rects `queue_draw_area` + hotplug, Cairo, Pillow, socket Unix `$XDG_RUNTIME_DIR/pokepet.sock` + `SIGUSR1`, pixel-art `FILTER_NEAREST`, 100 % click-through, marche sur le contour extérieur unifié des écrans ou `--floor-only`, taux shiny `--shiny-rate` + scintillement pixel-art, `--shuffle`, machine à états `WALK`/`IDLE`/`SLEEP`/`ATTACK` + interactions).
- **CLI utilisateur** : `~/.local/bin/pokepet` (`start`, `stop`, `toggle`, `attack`, `random`, `shuffle`, `add`, `remove`, `status`, `search`, `list`).
- **Intégration Hyprland / Rumda** : raccourcis ajoutés dans `~/.config/rumda/common/hypr/keybinds.lua` et `~/.config/rumda/common/hypr/keybinds.conf`.

## État actuel
✅ **Terminé — toutes les phases sont validées et testées en conditions réelles sous Hyprland/Wayland.**

## Checklist des phases

### Phase 1 : Prérequis & téléchargement de l'archive complète
- [x] 1.1 Vérifier les prérequis (`git`, `python3`, `gtk-layer-shell`, `gi`, `cairo`, `PIL`, espace disque `df -h ~`).
- [x] 1.2 Cloner `PMDCollab/SpriteCollab` (sparse checkout `sprite` + `tracker.json`) dans `~/.local/share/pokepet/SpriteCollab`.
- [x] 1.3 Inspecter la structure de `tracker.json`, `sprite/`, `AnimData.xml` et `*-Anim.png`, et documenter le format.

### Phase 2 : Indexation rapide des Pokémon
- [x] 2.1 Créer `~/.local/share/pokepet/build_index.py`.
- [x] 2.2 Exécuter `build_index.py` pour générer `~/.local/share/pokepet/index.json` et vérifier les statistiques.

### Phase 3 : Moteur Wayland / Hyprland (`pokepet_engine.py`)
- [x] 3.1 Implémenter `~/.local/share/pokepet/pokepet_engine.py` (Layer Shell, click-through, gestion mémoire, parser `AnimData.xml`, machine à états, interactions, contrôle à chaud).

### Phase 4 : CLI utilisateur (`~/.local/bin/pokepet`)
- [x] 4.1 Vérifier que `~/.local/bin` est dans `$PATH` et créer `~/.local/bin/pokepet` (exécutable) avec toutes les sous-commandes.

### Phase 5 : Intégration Hyprland / Rumda
- [x] 5.1 Analyser la configuration Hyprland et Lua/Rumda existante.
- [x] 5.2 Ajouter les raccourcis (`pokepet toggle`, `pokepet attack`, `pokepet random`) sans conflit.
- [x] 5.3 Valider la syntaxe de la configuration Hyprland / Rumda.

### Phase 6 : Tests & vérification finale
- [x] 6.1 Vérifier la syntaxe Python (`py_compile`) de tous les scripts.
- [x] 6.2 Tester `pokepet list` et `pokepet search` (`pikachu`, `lucario`, `rayquaza`).
- [x] 6.3 Test réel (`pokepet start pikachu lucario`, `pokepet attack`, `pokepet stop`) et vérification des logs.
- [x] 6.4 Finaliser `PROGRESS.md` et résumer le système.

### Phase 7 : Rotation automatique (`--shuffle` / `pokepet shuffle`)
- [x] 7.1 Ajouter `--shuffle <minutes>` (entier ou décimal, `0` = désactivé) et le timer GLib (`GLib.timeout_add` + annulation systématique via `GLib.source_remove`) dans `pokepet_engine.py`.
- [x] 7.2 Ajouter le contrôle à chaud via socket Unix (`cmd: "shuffle"` + support dans `replace`), l'état `shuffle` dans `status` et la persistance dans `last_state.json` pour `pokepet toggle`.
- [x] 7.3 Ajouter `--shuffle <minutes>` à `pokepet start` / `pokepet random`, la sous-commande `pokepet shuffle <minutes|off>`, et mettre à jour `--help` et `pokepet status` dans `~/.local/bin/pokepet`.
- [x] 7.4 Valider avec `py_compile` et effectuer un test réel court (`pokepet start --count 2 --shuffle 0.05` → `pokepet status` avant/après 3 s → `pokepet shuffle off` → `pokepet stop` → vérification des logs).

### Phase 8 : Support multi-écrans natif & hotplug
- [x] 8.1 Créer une fenêtre `MonitorOverlayWindow` (`gtk-layer-shell`, `GtkLayerShell.set_monitor`, ancrage bas, `exclusive_zone=0`, 100 % click-through) par `Gdk.Monitor` connecté.
- [x] 8.2 Associer `hyprctl monitors -j` (coordonnées/dimensions logiques avec `scale`, `transform` et zones `reserved`) aux `Gdk.Monitor` (avec fallback `monitor.get_geometry()`), trier de gauche à droite et construire la piste continue `[0, total_width]`.
- [x] 8.3 Déplacer les Pokémon et gérer les interactions dans l'espace global `[0, total_width]` avec rendu synchronisé sans coupure aux bordures (`local_x = pet.x - segment.start_x`) sur une boucle d'animation unique.
- [x] 8.4 Gérer le branchement/débranchement à chaud (`monitor-added`/`monitor-removed` avec debounce GLib 250 ms) et le recentrage des Pokémon hors bornes.
- [x] 8.5 Enrichir `pokepet status` (nombre d'écrans, largeur totale de la piste, segments et écran courant de chaque Pokémon).
- [x] 8.6 Valider par `py_compile`, tests unitaires multi-écrans (1920x1080 + 2560x1440) et test réel Hyprland (`hyprctl layers`, `pokepet status`, logs).

### Phase 9 : Taux de Shiny (`--shiny-rate`) & marche sur le contour extérieur unifié
- [x] 9.1 Ajouter la recherche de variante Shiny (`get_shiny_variant`) et le tirage pondéré `--shiny-rate` (défaut `0.1`, 1 chance sur 10) dans `pokepet_index.py` (utilisé par `start`, `random`, `--shuffle` et `add` aléatoire).
- [x] 9.2 Ajouter l'effet pixel-art d'étoiles/scintillement en Cairo sur les Pokémon shiny (~1,5 s à l'apparition puis occasionnellement) et le marqueur `✨` + `shiny_rate` dans `pokepet status`.
- [x] 9.3 Calculer la boucle fermée stricte du contour extérieur de l'union des écrans (`build_union_outer_perimeter` / `PerimeterTrack`, aucune arête interne entre écrans collés, gestion des hauteurs et décalages `y` différents) et ajouter l'option `--floor-only`.
- [x] 9.4 Passer chaque `MonitorOverlayWindow` en plein écran (`TOP+BOTTOM+LEFT+RIGHT`, `exclusive_zone=-1`, click-through) avec rendu optimisé par zones sales (`queue_draw_area`) et matrices Cairo exactes par multiples de 90° (`0°`, `-90°`, `180°`, `+90°`).
- [x] 9.5 Adapter physique curviligne `s`, traversées sol & plafond sans coupure, interactions face-à-face sur le même bord, hotplug et persistance (`shiny_rate`, `floor_only`) dans `last_state.json`.
- [x] 9.6 Valider par `py_compile`, tests unitaires (1 000 tirages shiny + périmètres 2 écrans égaux/différents) et test réel Hyprland (`pokepet start --count 3`, `hyprctl layers`, `pokepet status`, `pokepet attack`, `pokepet stop`, logs).

### Phase 10 : Étoiles Shiny en continu & règle anti-doublon par forme
- [x] 10.1 Maintenir en continu 3 à 5 étoiles pixel-art scintillantes (après l'éclat initial de ~1,5 s) autour de chaque Pokémon shiny, avec pulsation taille/opacité, dérive douce et suivi exact sur les 4 bords et traversées d'écrans.
- [x] 10.2 Étendre `pet_global_bbox` à toutes les particules actives (`sparkles`) pour que `queue_draw_area` efface et redessine proprement toute la zone scintillante sans redessin plein écran.
- [x] 10.3 Implémenter `get_dedup_key(entry)` (`(pokedex_number, normalized_form)` ignorant `Shiny`, `Altcolor`, `Male`, `Female`) et étendre `get_shiny_variant` aux formes spéciales (Mega, Gigantamax, régionales, etc.) dans `pokepet_index.py`.
- [x] 10.4 Ouvrir le pool aléatoire (`pick_random`, `base_only=False` par défaut) aux formes distinctes jouables (1 représentant canonique par `dedup_key`) tout en interdisant les doublons de `dedup_key` partout (`start`, `random`, `--shuffle`, `add`).
- [x] 10.5 Valider via `py_compile`, tests unitaires (clés `Charizard`/`Mega X`/`Gigantamax`, 50 tirages sans doublon, taux shiny 1 000 tirages, particules continues 5 s) et test réel Hyprland (particules > 3 s, séquence `Charizard` + `add` doublons/formes distinctes, `pokepet stop`, zéro erreur dans les logs).

### Phase 11 : Filtre qualité d'animation & animations procédurales de secours
- [x] 11.1 Enrichir `build_index.py` avec le comptage réel de frames (`walk_frames`, `idle_frames`, `has_real_walk`, `has_real_attack`, `real_attack_anims`) et regénérer `index.json` (version 2) sans re-téléchargement.
- [x] 11.2 Assouplir le critère d'éligibilité du pool aléatoire (`pick_random` / `eligible_random_pool` / `get_shiny_variant` dans `pokepet_index.py`) au seul critère **`has_real_walk`** (`walk_frames >= 2`), sans exiger d'attaque native hors `Rotate` (l'attaque procédurale prend le relais), et trier `pokepet search` avec les formes bien animées en priorité.
- [x] 11.3 Implémenter dans `pokepet_engine.py` les animations procédurales de secours alignées sur les 4 bords : pas lourd/sautillement + squash & stretch en `WALK` (si pas de vrai `Walk`), micro-respiration en `IDLE` (si `Idle` 1 frame), élan + secousse en `ATTACK` (si pas d'attaque réelle ou `Rotate` seul), avec prise en compte dans `pet_global_bbox` pour `queue_draw_area`.
- [x] 11.4 Afficher dans `~/.local/bin/pokepet` une note informative lors du lancement/ajout explicite d'une forme sans `Walk` natif et signaler ces formes dans `pokepet search`.
- [x] 11.5 Valider par `py_compile`, tests unitaires (pool aléatoire + animations procédurales) et test réel Hyprland (`pokepet start "Charizard (Gigantamax)"`, `pokepet attack`, `pokepet stop`, zéro erreur dans les logs).

## Journal & Notes techniques

### Phase 1 (Terminée)
- **Prérequis vérifiés** : `git 2.56.1`, `Python 3.14.10`, `gtk3 1:3.24.52-2`, `gtk-layer-shell 0.10.1-1`, `python-gobject 3.58.1-1`, `python-cairo 1.29.2-1`, `python-pillow 13.0.0-1`. `/usr/lib/libgtk-layer-shell.so` présent. 415 Go libres dans `~`.
- **Clone SpriteCollab** : `~/.local/share/pokepet/SpriteCollab` (2,3 Go, 175 605 fichiers dans `sprite/` + `tracker.json`).
- **Format** : `tracker.json` récursif (`subgroups`), `AnimData.xml` (ticks 60 FPS, `<CopyOf>`), sheets 8 directions (row 2 = Droite, row 6 = Gauche) ou 1 direction, origine centrée sur `(FrameWidth // 2, FrameHeight // 2)`.

### Phase 2 (Terminée)
- **Fichiers créés** : `~/.local/share/pokepet/build_index.py`, `~/.local/share/pokepet/index.json` (2,0 Mo).
- **Statistiques** : **984** Pokémon de base (**975** complets walk+attack, **973** avec sleep), **2 357** variantes/formes/shiny, **3 341** entrées jouables (**3 315** complètes).

### Phase 3 (Terminée)
- **Fichiers créés** : `~/.local/share/pokepet/pokepet_index.py`, `~/.local/share/pokepet/pokepet_engine.py`.
- **Détails techniques** :
  - `ctypes.CDLL("libgtk-layer-shell.so", RTLD_GLOBAL)` avant import `Gtk` + `LD_PRELOAD` dans le lanceur CLI.
  - Fenêtre Layer Shell (`OVERLAY`, `exclusive_zone=0`, `KeyboardMode.NONE`), 100 % click-through via `cairo.Region()` vide.
  - Chargement paresseux (lazy) des sprites uniquement pour les Pokémon actifs, conversion Pillow `RGBa` → Cairo `ARGB32` prémultiplié, rendu `cairo.FILTER_NEAREST`.
  - Alignement au sol via `feet_offset` mesuré sur la spritesheet pour éviter tout saut vertical lors des attaques.
  - Machine à états (`WALK`, `IDLE`, `SLEEP`, `ATTACK` + saut/dash de secours) et interactions face-à-face entre Pokémon proches.
  - IPC Unix socket `$XDG_RUNTIME_DIR/pokepet.sock` + `SIGUSR1` / `SIGTERM` / `SIGINT`.

### Phase 4 (Terminée)
- **Fichier créé** : `~/.local/bin/pokepet` (déjà dans `$PATH`, exécutable).

### Phase 5 (Terminée)
- **Fichiers modifiés** : `~/.config/rumda/common/hypr/keybinds.lua` et `~/.config/rumda/common/hypr/keybinds.conf`.
- **Raccourcis ajoutés** :
  - `SUPER + SHIFT + P` → `pokepet toggle`
  - `SUPER + ALT + P` → `pokepet attack`
  - `SUPER + SHIFT + ALT + P` → `pokepet random`
- **Validation** : `luac -p` OK, `hyprctl reload` → `ok`, `hyprctl configerrors` vide, 3 binds vérifiés via `hyprctl binds`.

### Phase 6 (Terminée)
- **Correctifs détectés lors du test réel** :
  1. Remplacé `GLib.unix_signal_add` par `GLibUnix.signal_add` (avec fallback) pour éliminer tout `PyGIDeprecationWarning`.
  2. Retiré `self.set_resizable(False)` sur la fenêtre Layer Shell (et ajouté `set_default_size(1, height)`) afin que Hyprland mappe et étire correctement la surface sur toute la largeur de l'écran.
- **Vérification finale réussie** :
  - `py_compile` OK sur les 4 scripts Python.
  - `pokepet list` et `pokepet search` validés sur `pikachu`, `rayquaza` et `lucario`.
  - Test réel 4s (`pokepet start pikachu lucario` → `pokepet attack` → `pokepet stop`) : surface Layer Shell confirmée dans `hyprctl layers` (`xywh: 1973 780 1867 300, namespace: pokepet`), déplacement réel en `WALK`, déclenchement immédiat en `ATTACK` (`Shoot` et `Double`), arrêt propre et **zéro erreur ni warning** dans `$XDG_RUNTIME_DIR/pokepet.log`.

### Phase 7 — Rotation automatique (`--shuffle`) (Terminée)
- **Moteur (`~/.local/share/pokepet/pokepet_engine.py`)** :
  - Paramètre CLI `--shuffle <minutes>` (flottant `>= 0`, `0` = désactivé) converti en millisecondes pour `GLib.timeout_add`.
  - À chaque échéance (`_on_shuffle_tick`), remplacement des Pokémon actifs par le même nombre de nouveaux Pokémon aléatoires complets (marche + attaque) en excluant les IDs courants (`exclude_ids`), tout en conservant l'échelle (`--scale`) et en libérant les anciens sprites de la RAM (`_prune_unused_packs`).
  - Annulation systématique de l'ancien timer (`GLib.source_remove` via `_cancel_shuffle_timer`) à chaque changement d'intervalle, désactivation ou arrêt (`shutdown`) pour éviter tout empilement.
  - Protocole IPC étendu : commande `{"cmd": "shuffle", "minutes": <float>}`, prise en charge de `"shuffle"` dans `"replace"`, et champ `"shuffle": {"active": bool, "minutes": float}` dans `"status"`.
  - Sauvegarde de `"shuffle"` dans `~/.local/share/pokepet/last_state.json` pour restauration automatique par `pokepet toggle`.
- **CLI (`~/.local/bin/pokepet`)** :
  - Option `--shuffle <minutes>` ajoutée à `pokepet start` et `pokepet random` (ex. `pokepet start --count 3 --shuffle 1`, `pokepet random 2 --shuffle 5`).
  - Nouvelle sous-commande à chaud `pokepet shuffle <minutes|off>` (ex. `pokepet shuffle 1`, `pokepet shuffle 0.5`, `pokepet shuffle off` ou `pokepet shuffle 0`).
  - Mise à jour de `--help`, de `pokepet status` (affichage de `shuffle=actif (...)` ou `shuffle=inactif`), de `pokepet list` et de `pokepet toggle`.
- **Vérification réussie** :
  - `py_compile` OK sur `pokepet_engine.py`, `pokepet_index.py` et `~/.local/bin/pokepet`.
  - Test réel (`pokepet start --count 2 --shuffle 0.05`) : rotations automatiques confirmées toutes les 3 s via `pokepet status` (`Goldeen, Nickit` → `Haunter, Medicham` → `Basculegion, Wyrdeer`), désactivation à chaud validée (`pokepet shuffle off` → `shuffle=inactif`), persistance dans `last_state.json` vérifiée (`0.05` puis `0.0`), arrêt propre (`pokepet stop`) et **zéro erreur ni warning** dans `$XDG_RUNTIME_DIR/pokepet.log`.

### Phase 8 — Multi-écrans natif & hotplug (Terminée)
- **Moteur (`~/.local/share/pokepet/pokepet_engine.py`)** :
  - Séparation en `MonitorOverlayWindow(Gtk.Window)` (une fenêtre transparente, `exclusive_zone=0`, 100 % click-through par `Gdk.Monitor` via `GtkLayerShell.set_monitor`) et contrôleur central `PokepetOverlay` doté d'une **seule boucle d'animation/physique partagée** redessinant toutes les fenêtres de manière synchronisée.
  - Détection via `hyprctl monitors -j` (`parse_hyprland_monitors` tenant compte de `scale`, rotation `transform % 2 == 1` et marges `reserved`), association multi-critères avec `Gdk.Monitor` (`match_gdk_and_hypr_monitors`) et fallback automatique sur `monitor.get_geometry()`.
  - Piste horizontale continue `MonitorTrack` triée de gauche à droite (`0..total_width`) : rebonds uniquement aux extrémités extérieures, interactions dans l'espace global et rendu filtré par boîte englobante (`local_x = pet.x - segment.start_x`, ajusté de `reserved_left` si une barre exclusive décale la surface) pour traverser les bordures sans coupure en conservant `cairo.FILTER_NEAREST` et la hauteur auto-ajustée partagée.
  - Hotplug branché sur `Gdk.Display` (`monitor-added` / `monitor-removed`, debounce `GLib.timeout_add` 250 ms) : reconstruction propre des fenêtres et recentrage (`clamp_pets_to_track`) des Pokémon hors bornes.
  - Réponse IPC `status` enrichie avec `monitor_count`, `total_width`, `monitors` et `monitor` par Pokémon.
- **CLI (`~/.local/bin/pokepet`)** :
  - `pokepet status` affiche le nombre d'écrans actifs, la largeur totale de la piste, les segments de chaque écran et l'écran sur lequel se trouve chaque Pokémon.
- **Vérifications réussies** :
  - `py_compile` OK sur tous les scripts modifiés.
  - Tests unitaires (2 écrans simulés `1920x1080` + `2560x1440`, rotation + scale fractionnaire, fallback GDK) : tri gauche→droite, `total_width = 4480`, sprite à cheval sur `x=1910` visible sur les deux segments (`local_x=1910` et `local_x=-10`) et recentrage après retrait d'un écran validés (script temporaire supprimé après exécution).
  - Test réel Hyprland (`pokepet start --count 2`) : `hyprctl layers` confirme une couche `pokepet` sur chaque écran (`eDP-1`: `0 900 1920 300`, `HDMI-A-2`: `1973 780 1867 300`, même PID), `pokepet status` rapporte `écrans=2 (3840 px)` avec un Pokémon sur `eDP-1` et un sur `HDMI-A-2`, arrêt propre (`pokepet stop`) et **zéro erreur ni warning** dans `$XDG_RUNTIME_DIR/pokepet.log`.

### Phase 9 — Taux de Shiny & Contour extérieur unifié des écrans (Terminée)
- **Index (`~/.local/share/pokepet/pokepet_index.py`)** :
  - Ajout de `DEFAULT_SHINY_RATE = 0.1` et `PokemonIndex.get_shiny_variant(entry, complete_only=True)` (966/975 Pokémon de base complets disposent d'une variante Shiny complète).
  - `pick_random(..., shiny_rate=0.1)` tire d'abord une espèce éligible non-shiny (probabilité équitable entre espèces, exclusion par dex pour éviter les répétitions shiny/normal) puis bascule sur sa variante Shiny selon `shiny_rate` (garantit `0 %` à `0.0` et `100 %` à `1.0`).
- **Moteur (`~/.local/share/pokepet/pokepet_engine.py`)** :
  - **Contour extérieur unifié** : `build_union_outer_perimeter` calcule par compression de coordonnées et tracé de frontière orientée la boucle fermée stricte de l'union des rectangles d'écrans (aucune arête verticale interne entre écrans collés, suivi exact des décrochés extérieurs si hauteurs ou `y` diffèrent). Mode contour actif par défaut ; `--floor-only` limite au sol (boucle ouverte).
  - **Fenêtres plein écran faible CPU** : chaque `MonitorOverlayWindow` couvre tout son écran (`TOP+BOTTOM+LEFT+RIGHT`, `exclusive_zone=-1`, 100 % click-through) et utilise `queue_draw_area` sur l'union des boîtes englobantes précédentes et courantes (incluant particules shiny et animations d'attaque).
  - **Physique & orientation** : déplacement curviligne `s` modulo `perimeter_length`, matrices Cairo exactes (`BOTTOM`: 0°, `RIGHT`: -90°, `TOP`: 180°, `LEFT`: +90°), filtrage `cairo.FILTER_NEAREST`, traversée simultanée sans coupure au sol et au plafond, interactions face-à-face sur un même bord, repositionnement fluide lors du hotplug (`reposition_pets_on_track`).
  - **Effet Shiny** : particules pixel-art `+` en Cairo (`_draw_sparkles`, ~1,5 s à l'apparition puis scintillements occasionnels).
  - **Persistance & IPC** : `shiny_rate` et `floor_only` sauvegardés dans `last_state.json`, supportés dans `replace` et exposés dans `status` (`mode`, `shiny_rate`, `perimeter_length`, `is_shiny`, `edge`/`edge_fr`, `x`, `y`, `monitor`).
- **CLI (`~/.local/bin/pokepet`)** :
  - Nouvelles options `--shiny-rate <0.0..1.0>` (`start`, `random`) et `--floor-only` (`start`), restaurées par `toggle`.
  - `pokepet status` affiche le mode (`périmètre` / `sol`), `shiny_rate`, la longueur du périmètre, le marqueur `✨` pour les Pokémon shiny et le bord actuel (`bas`, `droite`, `haut`, `gauche`) de chaque Pokémon.
- **Vérifications réussies** :
  - `py_compile` OK sur `pokepet_engine.py`, `pokepet_index.py` et `~/.local/bin/pokepet`.
  - Tests unitaires (script temporaire exécuté puis supprimé) : 1 000 tirages `shiny_rate=0.1` → **9,4 %** (94/1000), `0.0` → **0 %**, `1.0` → **100 %** ; 2 écrans `1920x1080` collés → périmètre **9 840 px**, zéro arête interne à `x=1920`, 4 rotations & matrices vérifiées, Pokémon au plafond à cheval sur `x=1920` visible sur les deux écrans aux bonnes coordonnées locales ; 2 écrans `1920x1080` + `2560x1440` et décalage `y` → boucle fermée continue sans arête interne, `--floor-only` et hotplug validés.
  - Test réel Hyprland (`pokepet start --count 3`) : `hyprctl layers` confirme 2 surfaces plein écran `exclusive_zone=-1` (`eDP-1`: `0 0 1920 1200`, `HDMI-A-2`: `1920 0 1920 1080`), `pokepet status` affiche `mode=périmètre`, `shiny_rate=10% (0.1)`, `périmètre 10080 px` et 3 Pokémon répartis sur `bas`, `droite` (`✨ Clamperl (Shiny)`) et `haut`, `pokepet attack` OK, `pokepet stop` OK et **zéro erreur ni warning** dans `$XDG_RUNTIME_DIR/pokepet.log`.

### Phase 10 — Étoiles Shiny en continu & Anti-doublon par forme (Terminée)
- **Étoiles Shiny en continu (`~/.local/share/pokepet/pokepet_engine.py`)** :
  - Éclat initial de ~1,5 s (5–7 étoiles) suivi en permanence d'une boucle continue de **3 à 5 étoiles pixel-art** (doré/jaune pâle/blanc) disposées en aura autour du sprite, pulsant en taille (1×1 → 3×3 → 5×5) et en opacité, dérivant légèrement et se renouvelant tant que le Pokémon shiny reste affiché.
  - `pet_global_bbox` inclut explicitement les coordonnées exactes de chaque particule `SparkleParticle` active (tournées selon le bord courant `BOTTOM`/`RIGHT`/`TOP`/`LEFT`) afin que `queue_draw_area` ne laisse aucune trace résiduelle ni ne déclenche de redessin plein écran.
  - Champ `sparkles` ajouté à la réponse IPC `status`.
- **Déduplication canonique par forme (`~/.local/share/pokepet/pokepet_index.py`, `pokepet_engine.py`, `~/.local/bin/pokepet`)** :
  - `get_dedup_key(entry)` (et `PokemonIndex.get_dedup_key`) calcule `(dex, normalized_form)` en ignorant `shiny`, `altcolor`, `male`, `female` : `Charizard` ≡ `Charizard (Shiny)` ≡ `Charizard (Altcolor)` ; `Charizard (Mega X)` ≡ `Charizard (Mega X Shiny)` ; mais `Charizard`, `Charizard (Mega X)` et `Charizard (Gigantamax)` ont 3 clés distinctes.
  - `get_shiny_variant(entry)` recherche strictement une variante Shiny de même `dedup_key` (gère base, Mega, Gigantamax, formes régionales sans jamais retomber sur une mauvaise forme).
  - `pick_random` tire parmi les 1 488 formes distinctes complètes (1 représentant canonique par `dedup_key`, `base_only=False` par défaut), applique `shiny_rate` par forme tirée, et garantit l'unicité des `dedup_key` (et l'exclusion des `dedup_key` actives sur `--shuffle`, `random` et `add`).
  - `pokepet start` filtre et signale les doublons de forme dans la commande ; `pokepet add` refuse proprement tout doublon de forme déjà affiché et accepte les formes distinctes.
- **Vérifications réussies** :
  - `py_compile` OK sur `pokepet_engine.py`, `pokepet_index.py` et `~/.local/bin/pokepet`.
  - Tests unitaires (script temporaire exécuté puis supprimé) : égalité/distinction des `dedup_key` (`Charizard`, `Mega X`, `Gigantamax`, `Pikachu`), `get_shiny_variant` sur Mega X et Gigantamax, `pick_random(50)` 0 doublon, 1 000 tirages `shiny_rate=0.1` → **10,0 %** (100/1000) / `0.0` → **0 %** / `1.0` → **100 %**, simulation 5 s des particules shiny continues (3–5 étoiles actives couvertes à 100 % par `pet_global_bbox` sur les 4 bords).
  - Tests réels Hyprland :
    - `pokepet start --count 2 --shiny-rate 1.0` (`✨ Gorebyss (Shiny)`, `✨ Bisharp (Shiny)`) : après 4 s, IPC `status` confirme **3** et **4** étoiles actives en continu sur `bas` et `haut`.
    - `pokepet start "Charizard"` → `add "Charizard (Shiny)"` **refusé** (doublon) → `add "Charizard (Mega X)"` **accepté** → `add "Charizard (Mega X Shiny)"` **refusé** (doublon Mega X) → `add "Charizard (Gigantamax)"` **accepté** (3 formes coexistantes dans `pokepet status`) → `start "Charizard" "Charizard (Shiny)"` filtre le doublon proprement → `pokepet stop` OK et **zéro erreur ni warning** dans `$XDG_RUNTIME_DIR/pokepet.log`.

### Phase 11 — Filtre qualité d'animation & animations procédurales (Terminée)
- **Index (`~/.local/share/pokepet/build_index.py`, `index.json` v2, `pokepet_index.py`)** :
  - Scan des headers PNG + `<Durations>` de `AnimData.xml` pour calculer `walk_frames`, `idle_frames`, `has_real_walk` (`walk_frames >= 2`) et `has_real_attack` (attaque autre que `Rotate` seul).
  - Constats sur l'archive complète : 26 entrées sans `Walk`, 1 entrée avec `Walk` à 1 seule frame statique (`Eternatus (Eternamax)`), 52 avec `Idle` statique (1 frame), 28 avec `Rotate` comme unique attaque (`Charizard (Gigantamax)`, `Sceptile (Mega)`, etc.).
  - Pool aléatoire (`pick_random`, utilisé par `start --count`, `random`, `--shuffle` et `add` aléatoire) filtré uniquement sur **`has_real_walk` (`walk_frames >= 2`)** : **1 487 formes distinctes éligibles** (**975** espèces de base, **3 314** entrées avec vrai `Walk`), incluant les formes qui marchent avec attaque procédurale (`Sceptile (Mega)`, `Copperajah`), tout en excluant les formes sans vrai `Walk` multi-frames (`Charizard (Gigantamax)`, `Eternatus (Eternamax)`, `Stunfisk`, `Chimecho (Mega)`, etc.).
  - `pokepet search` trie en priorité les formes bien animées (`✓`, avec mention `[Walk natif — attaque procédurale]` si `Rotate` seul) avant les formes sans `Walk` natif (`~`, annotées `[sans Walk natif — animation procédurale]`), et `pokepet list` affiche la taille exacte du pool aléatoire.
- **Moteur (`~/.local/share/pokepet/pokepet_engine.py`)** :
  - **WALK procédural** (si pas de vrai `Walk` ≥ 2 frames) : sautillement/pas lourd vers l'intérieur de l'écran + léger squash & stretch synchronisé sur la vitesse, ancré aux pieds sur les 4 bords (`BOTTOM`/`RIGHT`/`TOP`/`LEFT`).
  - **IDLE procédural** (si `Idle` à 1 frame) : micro-respiration subtile ancrée aux pieds.
  - **ATTACK procédurale** (si pas d'attaque réelle ou seulement `Rotate`) : recul + élan vers l'avant + petit saut + tremblement rapide.
  - `pet_global_bbox` intègre `x_offset_px`, `y_offset_px`, `proc_scale_x`, `proc_scale_y` pour que `queue_draw_area` ne coupe jamais le sprite et ne laisse aucune trace.
- **CLI (`~/.local/bin/pokepet`)** :
  - Note informative affichée lors d'un `start` ou `add` explicite sur une forme sans `Walk` natif (`Note : <Nom> n'a pas d'animation Walk native (animation procédurale activée).`).
- **Vérifications réussies** :
  - `py_compile` OK sur `build_index.py`, `pokepet_index.py`, `pokepet_engine.py` et `~/.local/bin/pokepet`.
  - Tests unitaires (scripts temporaires supprimés après exécution) : 0 entrée sans vrai `Walk` multi-frames dans `eligible_random_pool()` (**1 487** formes distinctes / **975** espèces de base) ni dans `pick_random()` ; `Sceptile (Mega)` et `Copperajah` inclus (avec leurs variantes Shiny), `Charizard (Gigantamax)`, `Eternatus (Eternamax)` et `Stunfisk` (0 frame `Walk`) exclus ; unicité `dedup_key` et `shiny_rate` (`0.1` / `0.0` / `1.0`) préservés ; animations procédurales `WALK`/`IDLE`/`ATTACK` et expansion `pet_global_bbox` validées.
  - Test réel Hyprland (`pokepet start "Charizard (Gigantamax)"` 3 s → `pokepet attack` → `pokepet stop`) : note procédurale affichée, rendu fluide sans erreur ni warning dans `$XDG_RUNTIME_DIR/pokepet.log`.

### Vague 0 (Roadmap 105) — Fondations modulaires, Docs Obsidian, Config, SQLite WAL, Debug Overlay & Bench (Terminée)
- **Refactorisation modulaire** : package `~/.local/share/pokepet/pokepet/` (`__init__.py`, `config.py`, `storage.py`, `index.py`, `hypr.py`, `physics.py`, `render.py`, `ipc.py`, `engine.py`, `bench.py`, `docs.py`, `cli.py`) avec shims de compatibilité `pokepet_engine.py`, `pokepet_index.py` et `~/.local/bin/pokepet`.
- **#69 Config TOML** : `~/.config/pokepet/config.toml` lu via `tomllib`, généré automatiquement avec commentaires (options réseau/son/météo/intrusives désactivées par défaut).
- **#93 SQLite WAL** : `~/.local/share/pokepet/pokepet.db` en mode WAL (Pokédex, historique, shiny stats, équipes, boîtes PC, favoris, blacklist, amitié, session).
- **#98 `--debug-overlay`** : affichage temps réel du périmètre extérieur, des fenêtres Hyprland détectées, des zones sales `queue_draw_area` et des vecteurs de direction.
- **#64 `pokepet bench`** : benchmark mesuré en réel sous Hyprland (2 Pokémon, 2 écrans : **1,67 % CPU**, **98,5 Mo RSS**, **210,3 `queue_draw_area`/s**, **38 surfaces Cairo**).
- **Docs Obsidian & `pokepet doc`** : génération dans `~/.local/share/pokepet/docs/Pokepet.md` + synchronisation automatique dans le coffre Obsidian actif détecté via `~/.config/obsidian/obsidian.json`.
- **#105 Tests permanents** : `pytest` dans `~/.local/share/pokepet/tests/` (**12/12 PASSED**), `py_compile` OK sur 16 fichiers, test réel Hyprland zéro erreur dans `$XDG_RUNTIME_DIR/pokepet.log`.

### Vague 1 (Roadmap 105) — Index enrichi FR, Fuzzy Search, Menu, Zsh, Kitty, Contrôles à chaud & Session (Terminée)
- **#65 & #89 Index enrichi v3 + custom** : cache officiel PokéAPI (`pokeapi_meta.json`, 1 025 espèces) fusionné dans `index.json` (noms FR/EN, génération, types FR/EN, taille, Vitesse, couleur, légendaire/fabuleux/starter, chaîne d'évolution, `anim_frames`) + scan automatique de `~/.local/share/pokepet/custom/`.
- **#66 Recherche fuzzy FR/EN** : suppression d'accents + `SequenceMatcher` dans `resolve()` et `search()` (`dracofeu` → `Dracaufeu / Charizard`, `pikatchu` → `Pikachu`, `evoli` → `Évoli`).
- **#67 Menu graphique (`pokepet menu`)** : détection auto `fuzzel`/`rofi`/`wofi`/`walker` + raccourci `SUPER + CTRL + P` ajouté dans `keybinds.lua` / `keybinds.conf` (`luac -p` & `hyprctl reload` OK).
- **#68 Autocomplétion Zsh** : `~/.local/share/zsh/site-functions/_pokepet` ajoutée au `$fpath` dans `~/.zshrc` (`zsh -n` OK).
- **#70–#78, #97, #104** : favoris & blacklist (`fav`/`blacklist`/`--favorites-only`), aperçu pixel-art Kitty (`preview.py` dans `search`/`info`), fiche `pokepet info`, contrôles à chaud (`scale`, `speed`, `pause`, `resume`), `history`, `update-sprites`, profils par signature d'écrans (`monitor_profiles`) et sauvegarde/restauration exacte de session (`--restore`).
- **Validation** : `py_compile` OK (19 fichiers), `pytest` **17/17 PASSED**, test réel Hyprland complet (`info`, `start Dracaufeu`, `scale`, `speed`, `pause`, `resume`, `history`, `--restore`, `stop`) avec zéro erreur dans `$XDG_RUNTIME_DIR/pokepet.log`, doc Obsidian synchronisée.

### Vague 2 (Roadmap 105) — Rendu visuel, Polish & Performance (Terminée)
- **#79 & #83 Ombres natives & ancrages fins** : parsing de `<ShadowSize>` et conversion des `*-Shadow.png` de SpriteCollab en ombres sombres translucides + alignement fin via le pixel blanc centre d'ombre.
- **#80, #81, #87, #90, #102 Effets visuels** : aura Méga/Légendaire pulsée, micro-particules élémentaires par type (optionnelles), teinte hex légère (`--tint` / `pokepet tint`), translucidité Spectre en attaque et aux changements de bord, contour sombre 1 px autour des étoiles shiny pour la lisibilité sur fond blanc ou noir.
- **#82, #84, #85, #86, #88 Polish & commandes à chaud** : `--opacity` / `pokepet opacity`, virages lissés dans les coins (150 ms), transitions `EventSleep` → `Sleep` → `Wake`, Z-order déterministe, étiquettes de noms pixel-art temporaires (`pokepet labels [secondes]`).
- **#91, #92, #94, #103 Performance & scaling** : cache LRU borné `ScaledSurfaceCache` des surfaces Cairo pré-scalées, redessin strictement événementiel par écran (`queue_dirty_redraw`), purge explicite des caches (`purge_caches` + test de stabilité sur 20 cycles shuffle) et mapping de coordonnées pour scaling fractionnaire mixte Hyprland.
- **Validation** : `py_compile` OK (22 fichiers), `pytest` **26/26 PASSED**, test réel Hyprland (`start Ectoplasma "Dracaufeu (Mega X)" --opacity 0.85 --tint "#89b4fa"`, `labels`, `opacity`, `tint off`, `bench 2` : 2,50 % CPU / 111,3 Mo RSS, `stop`) avec zéro erreur ni warning dans `$XDG_RUNTIME_DIR/pokepet.log`, doc Obsidian synchronisée.

### Vague 3 (Roadmap 105) — Physique, Fenêtres & Comportements (`#1`–`#15`) (Terminée)
- **Nouveau module `pokepet/behaviors.py` & écouteur Hyprland `HyprEventListener` (`.socket2.sock`)** :
  - **#1–#4 Physique 2D détachée** : marche sur le bord supérieur des fenêtres visibles (`--windows`), sauts paraboliques avec gravité entre fenêtres ou vers le sol, chute avec gravité + rebond squash à l'atterrissage (si fenêtre fermée/déplacée ou lâcher du plafond), et vol libre sinusoïdal pour types Vol et lévitants (`--free-flight`).
  - **#5, #7, #8, #13, #14 Interactions & Mode Duel** : bulle d'exclamation `!` rouge avant interaction/duel, bulles d'émotions pixel-art (`Zzz`, `♥`, `♪`, `?`, colère, sueur), mini-parties de chat et de la souris, mini-combats chorégraphiés (2–3 coups + `Hurt`) et commande `pokepet duel [poke1] [poke2]` avec barres de PV pixel-art, `Faint`/K.O. et relève par un challenger.
  - **#6, #9, #10, #11, #12, #15 Polish comportemental** : rythme jour/nuit (siestes plus fréquentes le soir + `Zzz`), modulation par stat Vitesse Pokédex, échelle proportionnelle bornée (`--real-scale`), animation Poké Ball à l'apparition et rayon rouge de rappel au retrait, particules d'attaque pixel-art adaptées au type (flammes, éclairs, gouttes, feuilles, ondes, etc.) et nuages de poussière aux démarrages/atterrissages.
- **Validation** : `py_compile` OK (24 fichiers), `pytest` **33/33 PASSED**, test réel Hyprland (`start Dracaufeu Pikachu --windows --free-flight --real-scale`, `duel Dracaufeu Pikachu`, `status`, `stop`) avec zéro erreur ni warning dans `$XDG_RUNTIME_DIR/pokepet.log`, doc Obsidian synchronisée.

### Vague 4 (Roadmap 105) — Interactions souris, clavier & Hyprland (`#16`–`#28`, `#59`) (Terminée)
- **Nouveau module `pokepet/interactions.py`** :
  - **#16, #17, #22, #28 Curseur 100 % click-through** : `CursorTracker` léger via `hyprctl cursorpos -j` (polled uniquement si activé), réaction & esquive rapide (`--cursor-reaction`), opacité ~25 % sous 60 px (`--cursor-fade`), mode compagnon (`pokepet follow [on|off]`).
  - **#18, #19 Modes interactifs temporaires sécurisés (5 s)** : `pokepet pet` (hitbox-only cliquable → `Joy` + pluie de cœurs + boost amitié) et `pokepet grab` (saisie souris + lancer avec rebonds physiques sur les bords `ThrowBody`), avec retour automatique garanti 100 % click-through.
  - **#20, #21, #27 Comportements** : signal neutre `pokepet activity` (désactivé par défaut, sans aucun keylogger), cache-cache aux bords (`trigger_peek`), mode gardiens d'angles (`--corners`).
  - **#23, #24, #25, #26, #59 Intégration Hyprland & discrétion** : auto-pause 0 % CPU en plein écran via `.socket2.sock`, mode partage d'écran/Stealth (`pokepet stealth [on|off|auto]` avec détection OBS/wf-recorder/PipeWire), presets par workspace (`[workspaces]`), saut au changement de workspace, et mode Zen / Focus (`pokepet zen [on|off]`, opacité 30 % + vitesse 0.45x).
- **Validation** : `py_compile` OK (26 fichiers), `pytest` **38/38 PASSED**, test réel Hyprland (`start Pikachu Évoli --corners --cursor-fade`, `follow on`, `pet --instant`, `zen on/off`, `stealth on/off`, `stop`) avec zéro erreur ni warning dans `$XDG_RUNTIME_DIR/pokepet.log`, doc Obsidian synchronisée.

### Vague 5 (Roadmap 105) — Mécaniques Pokémon, RPG & Shiny Hunting (`#29`–`#46`, `#76`) (Terminée)
- **Nouveau module `pokepet/rpg.py`** :
  - **#29, #30, #40, #44, #31, #76 Shiny Hunting & Pokédex** : `pokepet dex [--shiny] [--missing]`, `pokepet shiny-stats`, déblocage du Charme Chroma (+5 % shiny dès 50 espèces ou 15 %), Ultra-Shiny « carrés » (1 shiny sur 16), son rétro 8-bit synthétisé en Python via `pw-play` (OFF par défaut) et notification `notify-send` avec miniature PNG (OFF par défaut).
  - **#33, #39, #46 Filtres avancés & météo** : `--gen`, `--type`, `--megas`, `--starters`, `--legendaries`, `--rarity-weights` et biais météo optionnel `--weather` (Open-Meteo sans clé API, cache 30 min, OFF par défaut).
  - **#32, #34–#38, #41–#43, #45 Mécaniques RPG** : évolution dans le temps (`evolution_enabled`, bloquée par `pokepet everstone`), équipes sauvegardées (`pokepet team save/load/list/delete/rotate`), amitié persistante, rencontres sauvages & capture (`pokepet wild` / `pokepet catch` → Boîte PC `pokepet pc list/summon/release/rename`), Méga-Évolution temporaire avec flash arc-en-ciel (`pokepet mega`), baies pixel-art (`pokepet berry`), Œufs Pokémon (`pokepet egg`) et surnoms (`pokepet nickname`).
- **Validation** : `py_compile` OK (28 fichiers), `pytest` **44/44 PASSED**, test réel Hyprland complet (`start Dracaufeu --count 2 --gen 1 --starters`, `nickname`, `everstone`, `mega`, `berry`, `egg`, `wild`, `catch`, `pc list`, `dex`, `shiny-stats`, `team`, `stop`) avec zéro erreur ni warning dans `$XDG_RUNTIME_DIR/pokepet.log`, doc Obsidian synchronisée.

### Vague 6 (Roadmap 105) — Intégration système Arch, Dev & Homelab (`#47`–`#58`, `#60`–`#63`) (Terminée)
- **Nouveau module `pokepet/integrations.py`** :
  - **#47, #48, #55, #60 Système & énergie** : lecture `/proc/stat` + sysfs GPU vérifiant `runtime_status == active` (ne réveille jamais un dGPU en D3cold), réaction batterie/chargeur (`/sys/class/power_supply`), mode éco batterie auto (24 FPS sur batterie, 50 FPS sur secteur) et écoute DBus `logind` `PrepareForSleep` (pause propre avant suspend, reprise fluide au réveil).
  - **#49, #50, #57, #61–#63 Ambiance & Homelab** : danse sur la musique via `playerctl`/MPRIS, écouteur optionnel `Gio.DBus` notifications (OFF par défaut), serveur Webhook HTTP local + bridge MQTT optionnel (`paho-mqtt`, OFF par défaut), teinte nocturne auto après 23h, extraction de palette du wallpaper actuel (Pillow) et animation d'accueil au premier lancement de la journée.
  - **#51–#54, #56, #58 Dev, barre, systemd & Syncthing** : `pokepet celebrate`/`fail` + hook Zsh optionnel (`integrations/pokepet-hook.zsh`), Pomodoro (`pokepet pomo`), sortie JSON `pokepet bar-status` + module Quickshell Rumda (`integrations/PokepetModule.qml`) & Waybar (`waybar-pokepet.jsonc`), service `~/.config/systemd/user/pokepet.service`, module Neovim optionnel `~/.config/nvim/lua/pokepet.lua` et dossier synchronisable `~/.local/share/pokepet/userdata/` (`pokepet userdata`).
- **Validation** : `py_compile` OK (30 fichiers), `pytest` **50/50 PASSED** (0 warning), `zsh -n` OK sur `pokepet-hook.zsh`, test réel Hyprland (`userdata`, `start --shuffle 5`, `pomo 25 5`, `bar-status`, `celebrate`, `fail`, `pomo stop`, `stop`) avec zéro erreur ni warning dans `$XDG_RUNTIME_DIR/pokepet.log`, doc Obsidian synchronisée.

### Vague 7 (Roadmap 105) — Réseau, Packaging & Bonus Natif (`#95`, `#96`, `#99`, `#100`, `#101`) (Terminée)
- **Nouveau module `pokepet/network.py`** (toutes les fonctions réseau désactivées par défaut) :
  - **#99 Mini-API HTTP & Web UI mobile responsive** : `pokepet web start/stop` (`--host`, `--port`, bind `127.0.0.1:8765` par défaut), interface mobile complète (`/`) + `/api/status` & `/api/action`.
  - **#100 Traversée multi-PC (`pokepet link`)** : protocole TCP/JSON signé HMAC-SHA256 (`start`/`stop`/`send`/`status`, compatible LAN/Tailscale) permettant à un Pokémon atteignant `link_edge` de disparaître localement et d'apparaître en temps réel sur le PC pair.
  - **#101 Discord Rich Presence** : client IPC local pur Python (`$XDG_RUNTIME_DIR/discord-ipc-*`), zéro dépendance externe, désactivé par défaut dans `config.toml`.
- **#95 Packaging GitHub & Arch Linux** : `README.md`, `LICENSE` (MIT), `pyproject.toml`, `.gitignore` strict (excluant `SpriteCollab/`, DB SQLite, caches et `userdata/`), et `packaging/arch/PKGBUILD` validé (`bash -n`).
- **#96 Prototype natif C (`~/.local/share/pokepet/native/`)** : `pokepet_native.c` + `Makefile` (`gtk+-3.0` + `gtk-layer-shell-0` + `Cairo`, compilé sans warning avec `gcc -O2 -Wall -Wextra`). Benchmark réel sous Hyprland : **37,1 Mo RSS** (vs ~98–111 Mo RSS pour le moteur Python complet multi-écrans).
- **Validation finale (105 / 105 fonctionnalités terminées)** : `py_compile` OK (32 fichiers), `pytest` **54/54 PASSED** (0 warning), `PKGBUILD` & `pyproject.toml` validés, test réel Hyprland (`web start/stop`, `link start/status/stop`, `pokepet-native` 2 s) zéro erreur ni warning dans `$XDG_RUNTIME_DIR/pokepet.log`, doc Obsidian synchronisée.

### Correctif Hyprland Tiling — Physique des sauts & filtrage `--windows` (Terminée)
- **Désactivation par défaut (`pokepet/config.py`, `~/.config/pokepet/config.toml`, `pokepet/behaviors.py`, `pokepet/engine.py`)** :
  - `walk_on_windows = false` (avec alias `windows`), `screen_jumps = false` (sauts paraboliques / lâchers depuis le plafond traversant l'écran) et `windows_floating_only = true` par défaut dans le code et dans `~/.config/pokepet/config.toml`.
  - Ancrage strict sur le contour extérieur unifié des écrans par défaut via `step_free_bodies()` ; réactions discrètes collées au bord (`trigger_hop_reaction()` réduit à `8 * scale`, `away_facing_on_edge()` dans `pokepet/interactions.py`).
- **Filtrage `--windows` compatible tiling (`pokepet/hypr.py`, `pokepet/behaviors.py`, `pokepet/engine.py`, `pokepet/cli.py`)** :
  - Ajout de `parse_hyprland_clients()`, `is_walkable_window()` et `filter_walkable_windows()` : en mode `--windows`, ignore automatiquement les fenêtres en tiling (`floating == false`), les fenêtres plein écran ou quasi plein écran (`>= 85 %` de largeur ou hauteur d'écran), les fenêtres trop étroites (`< 120 px`) et celles dont le bord supérieur est trop proche du haut de l'écran (`< 48 px`).
  - `find_landing_surface()` et `step_free_bodies()` appliquent ce filtrage ; la désactivation IPC `windows` ré-ancre immédiatement tout Pokémon détaché sur le périmètre.
- **Validation** : `py_compile` OK sur tous les modules et tests, `pytest` **57/57 PASSED**, test réel Hyprland (`pokepet start --count 3` 3 s → `pokepet status` tous sur `bord=bas`/`bord=haut` sans mode fenêtre/chute → `pokepet stop`, zéro erreur/warning dans `$XDG_RUNTIME_DIR/pokepet.log`), doc Obsidian synchronisée (`pokepet doc --sync-only`).

### Configuration par défaut enrichie & toggles CLI `--[no-]*` (Terminée)
- **Valeurs par défaut (`pokepet/config.py`, `~/.config/pokepet/config.toml`)** :
  - Activés par défaut : `free_flight = true`, `real_scale = true`, `shadows = true`, `mega_legendary_aura = true`, `type_particles = true`, `pokeball_fx = true`, `night_tint = true`, `day_night_cycle = true` (bonus de sommeil nocturne modéré à `1.4x`), `cursor_reaction = true`, `cursor_fade = true`, `auto_pause_fullscreen = true`, `stealth_auto = true` (mode `"auto"`), `battery_eco = true`, `music_dance = true`, `evolution_enabled = true`, `wild_encounters = true`, `falling_berries = true`, `shiny_notify = true` (dégradation silencieuse sans `notify-send`) et `windows_floating_only = true`.
  - Conservés `false` par défaut : `walk_on_windows`, `screen_jumps`, `shiny_sound` (`--sound`), `wallpaper_palette`, `weather_enabled`, `typing_reaction`, `web_enabled`, `webhook_enabled`, `mqtt_enabled`, `link_enabled` et `discord_rpc`.
- **Flags CLI réversibles (`pokepet/cli.py`, `pokepet/engine.py`, `pokepet/render.py`, `pokepet/behaviors.py`)** :
  - 19 paires `argparse.BooleanOptionalAction` sur `pokepet start` et `pokepet random` (`--[no-]free-flight`, `--[no-]real-scale`, `--[no-]sound`, `--[no-]shiny-notify`, `--[no-]shadows`, `--[no-]pokeball`, `--[no-]particles`, `--[no-]aura`, `--[no-]music`, `--[no-]cursor-react`, `--[no-]cursor-fade`, `--[no-]fullscreen-pause`, `--[no-]night-tint`, `--[no-]day-night`, `--[no-]evolutions`, `--[no-]wild`, `--[no-]berries`, `--[no-]windows`, `--[no-]screen-jumps`).
  - Priorité CLI sur `config.toml`, persistance complète dans `last_state.json` et restauration sur `pokepet toggle` ; clamping vertical fluide par moniteur en vol libre inter-écrans (`#4`) et padding `queue_draw_area` étendu aux particules ambiantes/poussière/cœurs.
- **Validation** : `py_compile` OK, `pytest` **58/58 PASSED**, test réel Hyprland (`pokepet start "Dracaufeu" "Pikachu"` 3 s → `free-flight=on, real-scale=on`, zéro saut fenêtre tiling → `stop` ; puis `pokepet start "Dracaufeu" --no-free-flight --no-real-scale` → `free-flight=off, real-scale=off` persisté dans `last_state.json` → `stop`), zéro erreur/warning dans `$XDG_RUNTIME_DIR/pokepet.log`, doc Obsidian & `README.md` mis à jour.

### Correctif rendu & notifications — Anti-ghosting badges sauvages & `shiny_notify = false` par défaut (Terminée)
- **Source unique de vérité géométrique (`pokepet/physics.py`, `pokepet/render.py`, `pokepet/engine.py`)** :
  - Ajout des helpers partagés `format_pet_label()`, `measure_monospace_bold_text()` (mesure Cairo monospace bold mise en cache), `owner_monitor_bounds()`, `compute_label_geometry()`, `compute_emotion_bubble_geometry()`, `compute_hp_bar_geometry()` et `compute_pet_global_bbox()`.
  - Extension de `pet_global_bbox()` pour englober strictement (avec marge anti-aliasing/contour `>= 10 px` sur les 4 côtés) le texte/badge `[SAUVAGE]` (y compris `is_wild` lorsque `show_labels=False`), les bulles d'émotions, les barres de PV de duel, les effets Poké Ball, les flashs d'évolution/Méga, toutes les particules actives et le pivot de coin, sur les 4 bords (`BOTTOM`, `RIGHT`, `TOP`, `LEFT`) avec clamping propre dans l'écran propriétaire.
- **Nettoyage garanti des anciennes zones sales (`pokepet/render.py`, `pokepet/engine.py`)** :
  - `MonitorOverlayWindow._on_draw()` efface désormais systématiquement la zone exposée via `cairo.OPERATOR_CLEAR` avant de redessiner et partage `compute_pet_global_bbox()` avec le moteur.
  - `queue_dirty_redraw()` invalide l'union des rectangles N-1 et N (arrondis par excès `floor`/`ceil` dans `_global_to_local_rect()`) lors des déplacements, traversées inter-écrans, disparitions/captures sauvages et extinctions de labels ; nettoyage complet garanti sur `pause`, `shuffle`/`replace`, masquage (`fullscreen`/`stealth`) et `shutdown`.
- **Notifications shiny désactivées par défaut (`pokepet/config.py`, `~/.config/pokepet/config.toml`, `last_state.json`, `pokepet/docs.py`, `README.md`)** :
  - `shiny_notify = false` par défaut dans le code, `config.toml`, `last_state.json` et les sessions SQLite ; `--shiny-notify` reste disponible en opt-in explicite.
  - Ajout également de `[general].count` (défaut `1`) et affichage `sound=on/off` dans `pokepet status`.
- **Validation** : `py_compile` OK, `pytest` **64/64 PASSED** (tests de non-régression dans `tests/test_wild_label_dirty_rects.py` et `tests/test_config_storage_ipc_docs.py`), test réel Hyprland (`pokepet start --count 2 --shiny-rate 1.0` + `pokepet wild` 3 s → `shiny_notify=False`, 3 shinies + 1 sauvage → `pokepet stop`, zéro erreur/warning dans `$XDG_RUNTIME_DIR/pokepet.log`), doc Obsidian (`pokepet doc --sync-only`) & `README.md` mis à jour.


### Port Windows 10/11 — Étape 1/2 : Abstraction cross-platform, chemins Windows & IPC TCP loopback (Terminée)
- **Architecture `pokepet/platform/` (`base.py`, `__init__.py`, `linux/`, `windows/`)** : routeur automatique par `sys.platform` avec imports paresseux/protégés (zéro dépendance GTK/Cairo/fcntl/termios requise sur Windows).
- **Chemins Windows natifs (`pokepet/__init__.py`)** : `%LOCALAPPDATA%\pokepet` (données, SQLite, runtime, logs, `ipc.json`) et `%APPDATA%\pokepet` (`config.toml`), plus auto-détection Obsidian dans `%APPDATA%\obsidian\obsidian.json`.
- **IPC TCP loopback authentifié (`pokepet/ipc.py`)** : `TcpLoopbackIPCServer` sur `127.0.0.1` port éphémère + jeton secret 64 hex dans `ipc.json`.

### Port Windows 10/11 — Étape 2/2 : Moteur PySide6/Win32 complet, System Tray, Autostart & Installeur PowerShell (Terminée)
- **Moteur & Rendu Windows (`pokepet/platform/windows/render.py`, `engine.py`)** :
  - Fenêtre `QWidget` frameless transparente par écran (`Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool`, `WA_TranslucentBackground`) + drapeaux Win32 `WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE` (100 % click-through par-dessus la barre des tâches).
  - Réutilisation directe de toute la logique partagée (`PerimeterTrack`, `physics.py` dont `compute_pet_global_bbox` / `compute_label_geometry` / `compute_emotion_bubble_geometry` / `compute_hp_bar_geometry`, `behaviors.py`, `interactions.py`, `rpg.py`, `index.py`, `storage.py`, `network.py`, `TcpLoopbackIPCServer`).
  - Rendu `QPainter` pixel-art net sans lissage (`ScaledPixmapCache` LRU, ombres `*-Shadow.png`, dirty-rects `update(QRect)` sur union N-1/N, étoiles shiny + contour 1 px + Ultra-Shiny carrés 1/16, aura Méga/Légendaire, particules d'attaque/élémentaires/poussière/cœurs, Poké Ball spawn/rappel, virages lissés 150 ms, vol libre, `real_scale`, opacité, teinte nocturne, bulles d'émotions, `labels`, `[SAUVAGE]`, `--debug-overlay`, `duel`, baies et œufs).
  - Modes temporaires 5 s `pet`/`grab` (retrait/remise sécurisée de `WS_EX_TRANSPARENT`), hotplug écrans (`screenAdded`/`screenRemoved`) et scaling DPI mixte.
- **Intégrations système Windows & Tray/Menu (`pokepet/platform/windows/system.py`, `menu.py`)** :
  - Écrans (`QGuiApplication.screens()` / `EnumDisplayMonitors`), fenêtres flottantes (`EnumWindows` + `GetWindowRect` filtrant plein écran/maximisées/shell), curseur (`GetCursorPos`), auto-pause plein écran (`SHQueryUserNotificationState` + fenêtre premier plan), mode Stealth (`SetWindowDisplayAffinity` `WDA_EXCLUDEFROMCAPTURE`), son 8-bit (`winsound`), toast (`winotify` + fallback PowerShell non bloquant), batterie/mode éco 24/60 FPS (`GetSystemPowerStatus`), CPU (`psutil`/`GetSystemTimes`, sans réveil dGPU), musique optionnelle non bloquante, veille/reprise (`WM_POWERBROADCAST` + saut `dt`).
  - `QSystemTrayIcon` discret (statut, shuffle, Pause, Attaque, Random, Menu rapide, Toggle, Quitter) + popup de recherche rapide FR/EN (`pokepet menu`).
  - Commande cross-platform `pokepet autostart enable|disable|status` (`systemd --user` sur Linux, lanceur silencieux `pythonw.exe` dans `Startup\pokepet.vbs` sur Windows).
- **Packaging, Installeur & Documentation (`pyproject.toml`, `install.ps1`, `uninstall.ps1`, `README.md`, `pokepet/docs.py`, `build_index.py`)** :
  - Entrypoints `pokepet = "pokepet.cli:main"` et `[project.gui-scripts] pokepetw = "pokepet.cli:main_gui"`, extras `windows = ["PySide6>=6.6", "Pillow>=10.0", "psutil>=5.9"]` et `dev = ["pytest>=7.0"]`.
  - Installeur PowerShell `install.ps1` (et `uninstall.ps1`) idempotent sans droits admin avec option `-Autostart` (10 Pokémon, shuffle 2 min, son ON).

### Centre de contrôle PySide6, exécutable PyInstaller & installeur Inno Setup (Terminée)
- **Centre de contrôle & Assistant de premier lancement (`pokepet/gui/`, `pokepet/sprite_setup.py`)** :
  - Interface desktop PySide6 (`app.py`, `launcher.py`, `wizard.py`) avec sélecteur de Pokémon, contrôles en direct, stats shiny/RPG, configuration, gestion du démarrage Windows et téléchargement/indexation automatique de `SpriteCollab` au premier lancement.
  - Exposition via `pokepet gui`, `pokepetw` et le binaire autonome `Pokepet.exe`.
- **Packaging Windows autonome (`packaging/windows/`, `.github/workflows/build-windows.yml`)** :
  - `make_icon.py`, `pokepet_entry.py`, `pokepet.spec`, `build_exe.ps1` (génération de `dist\Pokepet\Pokepet.exe`), `pokepet.iss` (installeur utilisateur Inno Setup `Pokepet-Setup.exe`) et workflow GitHub Actions.
- **Validation** :
  - Smoke test de `dist\Pokepet\Pokepet.exe` vérifié dans `%LOCALAPPDATA%\pokepet\pokepet.log` : multi-écrans Windows détectés (`NE153WUM-NY1` + `24E6CA`, `10080 px`), IPC TCP loopback actif, auto-pause plein écran et mode interactif `pet` propres, zéro erreur ni warning.
  - `pytest` : **77 passed, 10 skipped** (tests Linux/GTK ignorés sous Windows).
