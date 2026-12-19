# Pokepet — Feuille de route des 105 fonctionnalités

Suivi persistant de l'implémentation par vagues (reprise stricte à la première case `[ ]`).

---

## Vague 0 : Fondations, Docs Obsidian (`pokepet doc`) & Filet de sécurité
- [x] V0.1 Documentation Obsidian complète (`~/.local/share/pokepet/docs/Pokepet.md` + sync vault actif) & commande `pokepet doc` / `pokepet docs`
- [x] V0.2 Refactorisation en package modulaire `~/.local/share/pokepet/pokepet/` (compatibilité complète avec `pokepet_engine.py`, `pokepet_index.py`, `~/.local/bin/pokepet`)
- [x] #105 Suite de tests permanente `tests/` exécutable via `pytest` (et `unittest` fallback)
- [x] #69 Fichier de configuration `~/.config/pokepet/config.toml` (`tomllib`, génération automatique commentée)
- [x] #93 Base SQLite légère `~/.local/share/pokepet/pokepet.db` (mode WAL)
- [x] #98 Mode `--debug-overlay` (périmètre extérieur, zones sales `queue_draw_area`, fenêtres détectées, vecteurs de direction)
- [x] #64 Commande `pokepet bench` (mesure 5 s : CPU %, RAM RSS, `queue_draw_area`/s, surfaces en cache)

---

## Vague 1 : Index enrichi, Français, CLI & Ergonomie
- [x] #65 Enrichissement `index.json` : noms FR officiels, génération, types, taille, stat Vitesse, couleur Pokédex, chaîne d'évolution (FR et EN acceptés partout)
- [x] #66 Recherche tolérante aux fautes (fuzzy search + suppression d'accents) dans `search`, `start`, `add`
- [x] #67 Sélecteur graphique `pokepet menu` (détection auto fuzzel/rofi/wofi/walker/quickshell) + raccourci Hyprland/Rumda sans conflit
- [x] #68 Autocomplétion Zsh complète (`_pokepet`) installée dans `$fpath` utilisateur
- [x] #70 Favoris & blacklist (`pokepet fav add/rm/list`, `pokepet blacklist add/rm/list`, `--favorites-only`)
- [x] #71 Aperçu pixel-art Kitty (`$TERM == xterm-kitty` ou `--preview`) dans `pokepet search` et `pokepet info`
- [x] #72 Fiche détaillée `pokepet info <nom>` (FR/EN, types, gen, vitesse, taille, formes, shiny, animations & nb frames)
- [x] #73 Changement d'échelle à chaud (`pokepet scale <facteur>`)
- [x] #74 Réglage de vitesse à chaud (`pokepet speed <multiplicateur>`)
- [x] #75 Commandes `pokepet pause` et `pokepet resume`
- [x] #77 Historique des apparitions (`pokepet history [N]`, SQLite)
- [x] #78 Commande `pokepet update-sprites` (`git pull` sparse-checkout + réindexation)
- [x] #89 Dossier `~/.local/share/pokepet/custom/` pour spritesheets personnalisés
- [x] #97 Profils automatiques selon la signature des écrans connectés dans `config.toml`
- [x] #104 Sauvegarde complète de session et restauration au redémarrage (`--restore`)

---

## Vague 2 : Rendu visuel, Polish & Performance
- [x] #79 Ombres portées natives via `*-Shadow.png` de SpriteCollab (configurable)
- [x] #80 Aura pixel-art subtile pour Méga-Évolutions et Légendaires
- [x] #81 Micro-particules élémentaires d'ambiance selon le type (optionnelles)
- [x] #82 Opacité globale configurable (`--opacity 0.1..1.0` et `pokepet opacity`)
- [x] #83 Offsets et ancrages fins de `AnimData.xml` (`ShadowOffset`, centre de frame)
- [x] #84 Virages lissés dans les coins (~150 ms d'interpolation d'angle)
- [x] #85 Transitions de sommeil (`EventSleep`, `Wake`, `Sleep`)
- [x] #86 Z-order déterministe entre Pokémon qui se croisent
- [x] #87 Teinte/balance de couleur légère optionnelle (`--tint` / `config.toml`)
- [x] #88 Mini-étiquette de nom pixel-art temporaire (`pokepet labels [secondes]`) avec `✨`
- [x] #90 Effet translucide temporaire pour les Pokémon Spectre (attaque / changement de bord)
- [x] #91 Cache LRU borné des surfaces Cairo pré-scalées
- [x] #92 Redessin strictement événementiel par écran (ne redessine un écran que si un Pokémon visible change)
- [x] #94 Purge explicite des caches et audit mémoire (test automatisé stabilité RAM sur cycles shuffle)
- [x] #102 Contraste adaptatif des étoiles shiny (contour sombre 1 px)
- [x] #103 Support complet du scaling fractionnaire mixte entre écrans Hyprland

---

## Vague 3 : Physique, Fenêtres & Comportements
- [x] #1 Marcher sur le bord supérieur des fenêtres visibles (`hyprctl clients -j` + socket2, `--windows`)
- [x] #2 Sauter en parabole de gravité entre deux fenêtres proches ou d'une fenêtre vers le sol
- [x] #3 Chute avec gravité + léger rebond à l'atterrissage (fermeture/déplacement de fenêtre ou lâcher du plafond)
- [x] #4 Vol libre en trajectoire sinusoïdale douce pour type Vol / lévitants (option activable)
- [x] #5 Mini parties de chat et de la souris entre deux Pokémon
- [x] #6 Rythme jour/nuit (bâillements et siestes le soir + bulles `Zzz` pixel-art)
- [x] #7 Bulle d'exclamation `!` rouge avant une interaction ou un duel
- [x] #8 Bulles d'émotions pixel-art contextuelles (cœur, note, `?`, colère, sueur)
- [x] #9 Vitesse de marche modulée par la vraie stat Vitesse du Pokédex
- [x] #10 Échelle proportionnelle optionnelle (`--real-scale`, bornée)
- [x] #11 Animation d'apparition et de rappel en Poké Ball
- [x] #12 Particules d'attaque pixel-art Cairo adaptées au type du Pokémon
- [x] #13 Mini-combats chorégraphiés lors des croisements (2–3 coups + `Hurt`)
- [x] #14 Mode Duel (`pokepet duel [poke1] [poke2]`) avec barres de PV pixel-art, `Faint`/K.O. et relève
- [x] #15 Petits nuages de poussière pixel-art aux démarrages rapides, atterrissages et dashs

---

## VAGUE 4 : Interactions souris, clavier & Hyprland
- [x] #16 Réaction au curseur en restant 100 % click-through (`hyprctl cursorpos`)
- [x] #17 Mode compagnon (`pokepet follow [on|off]`)
- [x] #18 Mode caresse temporaire (`pokepet pet`, hitbox 5 s → `Joy` + pluie de cœurs, retour click-through)
- [x] #19 Mode attraper/lancer temporaire (saisie souris + lancer avec rebonds physiques, retour click-through)
- [x] #20 Réaction optionnelle au rythme de frappe (sans keylogger : signal/hook volontaire ou compteur neutre)
- [x] #21 Comportement cache-cache aux bords de l'écran
- [x] #22 Esquive du curseur (petit saut `Hop` quand la souris arrive rapidement)
- [x] #23 Auto-pause intelligente en plein écran (écoute `.socket2.sock` Hyprland, 0 % CPU en fullscreen)
- [x] #24 Mode Partage d'écran / Stealth (`pokepet stealth [on|off|auto]`, détection screencast/OBS/PipeWire)
- [x] #25 Presets / ambiances de Pokémon par workspace Hyprland dans `config.toml`
- [x] #26 Petite réaction (saut ou glissade) lors du changement de workspace Hyprland
- [x] #27 Mode gardiens d'angles (`--corners`)
- [x] #28 Opacité intelligente sous le curseur (~25 % à moins de 60 px d'un Pokémon)
- [x] #59 Mode Zen / Focus (`pokepet zen [on|off]`, opacité 30 % + marche lente/calme)

---

## Vague 5 : Mécaniques Pokémon, RPG & Shiny Hunting
- [x] #29 Pokédex local automatique en SQLite (`pokepet dex [--shiny] [--missing]`)
- [x] #30 Statistiques de Shiny Hunting (`pokepet shiny-stats`)
- [x] #31 Son rétro discret optionnel (`pw-play`, WAV 8-bit synthétisé en Python, mute par défaut)
- [x] #32 Évolution dans le temps passé à l'écran (flash blanc + Pierre Stase `pokepet everstone`)
- [x] #33 Filtres avancés (`--gen 1..9`, `--type feu,eau`, `--megas`, `--starters`, `--legendaries`)
- [x] #34 Équipes sauvegardées (`pokepet team save/load/list/delete <nom>`)
- [x] #35 Mode rotation sur équipe de 6 (`pokepet team rotate <nom> --active 2 --interval 3`)
- [x] #36 Niveau d'amitié persistant par Pokémon (débloque plus souvent `Dance`, `Pose`, `Joy`, cœurs)
- [x] #37 Rencontres sauvages à capturer (`pokepet catch` + Poké Ball + secousses + capture)
- [x] #38 Boîtes PC (`pokepet pc list/summon/release/rename`)
- [x] #39 Option `--rarity-weights` (Légendaires, Fabuleux, Méga plus rares)
- [x] #40 Charme Chroma déblocable selon la complétion du Pokédex local
- [x] #41 Méga-Évolution à la demande (`pokepet mega [nom]`, flash arc-en-ciel + forme Méga temporaire)
- [x] #42 Baies pixel-art (`pokepet berry` + chute occasionnelle, course et repas)
- [x] #43 Mode Œuf Pokémon (`pokepet egg`, tremblements progressifs + éclosion + chance shiny)
- [x] #44 Ultra-Shiny « carrés » (1 shiny sur 16 avec carrés brillants)
- [x] #45 Surnoms personnalisés (`pokepet nickname <cible> <surnom>`)
- [x] #46 Mode météo réelle optionnel (`--weather`, Open-Meteo sans clé API, cache 30 min)
- [x] #76 Notification bureau discrète (`notify-send` + miniature PNG du sprite) à l'apparition d'un Shiny

---

## Vague 6 : Intégration système Arch, Dev & Homelab
- [x] #47 Réaction à la charge CPU/GPU (`/proc/stat` + sysfs sans réveiller dGPU en D3cold)
- [x] #48 Réaction batterie & chargeur (`/sys/class/power_supply`)
- [x] #49 Danse sur la musique via `playerctl` / MPRIS
- [x] #50 Réaction légère aux notifications bureau (`Gio.DBus` `org.freedesktop.Notifications`, optionnelle)
- [x] #51 Commandes `pokepet celebrate` / `pokepet fail` + hook Zsh optionnel (`pokepet-hook`)
- [x] #52 Mode Pomodoro intégré (`pokepet pomo [travail_min] [pause_min]` / `pokepet pomo stop`)
- [x] #53 Widget barre de statut (Rumda/Quickshell/Waybar) + `pokepet bar-status` JSON
- [x] #54 Service utilisateur `~/.config/systemd/user/pokepet.service`
- [x] #55 Mode éco batterie automatique (24 FPS sur batterie, 60 FPS sur secteur)
- [x] #56 Plugin/snippet Lua optionnel pour Neovim (`~/.config/nvim`)
- [x] #57 Endpoint Webhook HTTP local léger (+ option MQTT si `paho-mqtt` présent)
- [x] #58 Séparation données utilisateur (`~/.local/share/pokepet/userdata/`) vs cache lourd `SpriteCollab/`
- [x] #60 Gestion mise en veille `logind` via DBus `PrepareForSleep`
- [x] #61 Teinte nocturne automatique (après 23h, configurable)
- [x] #62 Mode palette accordée au wallpaper actuel (Hyprland/Rumda + Pillow)
- [x] #63 Animation d'accueil (`Wave`/`Joy`) au premier lancement de la journée

---

## Vague 7 : Réseau, Packaging & Bonus Natif
- [x] #95 Structure GitHub (`README.md`, `LICENSE`, `pyproject.toml`, `.gitignore`) + `PKGBUILD` Arch Linux validé
- [x] #96 Prototype natif léger en C (`~/.local/share/pokepet/native/`) avec `gtk-layer-shell` pour benchmark RAM/CPU
- [x] #99 Mini-API HTTP locale + interface web mobile responsive (`pokepet web start`, désactivée par défaut)
- [x] #100 Traversée d'écran entre deux PC (`pokepet link`, TCP/JSON avec secret partagé, LAN/Tailscale)
- [x] #101 Intégration Discord Rich Presence optionnelle (socket IPC local pur Python, désactivée par défaut)
