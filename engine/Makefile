# Power-up chess C engine.  `make` builds libpup.so (for engine/pup.py) and pupc.
CC ?= gcc
CFLAGS ?= -O2 -march=native -Wall -Wextra -std=c11 -D_POSIX_C_SOURCE=200809L
SRC = src/pup.c src/tb.c

all: libpup.so pupc

libpup.so: $(SRC) src/pup.h
	$(CC) $(CFLAGS) -fopenmp -fPIC -shared -o $@ $(SRC)

pupc: $(SRC) src/pupc.c src/pup.h
	$(CC) $(CFLAGS) -fopenmp -o $@ $(SRC) src/pupc.c

clean:
	rm -f libpup.so pupc

.PHONY: all clean
