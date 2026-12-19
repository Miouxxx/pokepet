# Pokepet Native C Prototype (#96)

Lightweight standalone C prototype (`GTK3` + `gtk-layer-shell` + `Cairo`) built to benchmark pure C RAM/CPU footprint against the full Python Pokepet engine without replacing it.

## Build & Run

```bash
cd ~/.local/share/pokepet/native
make
# Run with Pikachu Walk spritesheet for 5 seconds
./pokepet-native ~/.local/share/pokepet/SpriteCollab/sprite/0025/Walk-Anim.png 32 40 2.0 5
```
