CFLAGS ?= -O2 -Wall -Wextra -Werror
GTK_CFLAGS = $(shell pkg-config --cflags gtk4)
GTK_LIBS = $(shell pkg-config --libs gtk4)
RULE = generated/rules.c generated/rules.h generated/rules_names.h

all: build/checkout

test: build/test
	build/test ../cases/cases.txt

# Needs a display. Under CI, run it with xvfb-run.
ui-test: build/ui_test
	build/ui_test

# Generate on every run, so the app can't keep an old copy of the rule.
generate:
	../generate.sh generated
$(RULE): generate ;

build/rules.o: generated/rules.c generated/rules.h
	@mkdir -p build
	$(CC) $(CFLAGS) -include generated/rules.h -c $< -o $@
build/cart.o: cart.c cart.h $(RULE)
	@mkdir -p build
	$(CC) $(CFLAGS) -c $< -o $@
build/%.o: %.c window.h cart.h $(RULE)
	@mkdir -p build
	$(CC) $(CFLAGS) $(GTK_CFLAGS) -c $< -o $@

build/test: test.c build/cart.o build/rules.o
	$(CC) $(CFLAGS) $^ -o $@
build/checkout: build/main.o build/window.o build/cart.o build/rules.o
	$(CC) $^ $(GTK_LIBS) -o $@
build/ui_test: build/ui_test.o build/window.o build/cart.o build/rules.o
	$(CC) $^ $(GTK_LIBS) -o $@

clean:
	rm -rf build generated

.PHONY: all test ui-test generate clean
