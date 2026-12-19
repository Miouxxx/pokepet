CC ?= gcc
CFLAGS ?= -O2 -Wall -Wextra
GTK_FLAGS := $(shell pkg-config --cflags gtk+-3.0 gtk-layer-shell-0)
GTK_LIBS := $(shell pkg-config --libs gtk+-3.0 gtk-layer-shell-0) -lm

all: pokepet-native

pokepet-native: pokepet_native.c
	$(CC) $(CFLAGS) $(GTK_FLAGS) -o $@ $< $(GTK_LIBS)

clean:
	rm -f pokepet-native
