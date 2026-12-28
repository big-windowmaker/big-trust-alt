# Big Trust Alt: build, test and install (PREFIX=/usr DESTDIR=… for packaging).
PREFIX ?= /usr
DESTDIR ?=
APPDIR = $(PREFIX)/share/big-trust-alt
PYTHON ?= python3
APP_ID = io.github.big_windowmaker.BigTrustAlt
LANGS = $(shell cat po/LINGUAS)
DATA = data/desktop/$(APP_ID)

.PHONY: all build check check-window lint install uninstall clean

all: build

build:
	@mkdir -p build/locale
	@for l in $(LANGS); do \
		mkdir -p build/locale/$$l/LC_MESSAGES; \
		msgfmt --check -o build/locale/$$l/LC_MESSAGES/big-trust-alt.mo po/$$l.po || exit 1; \
	done
	msgfmt --check --desktop --template=$(DATA).desktop.in -d po -o build/$(APP_ID).desktop
	msgfmt --check --xml --template=$(DATA).metainfo.xml.in -d po -o build/$(APP_ID).metainfo.xml

check: build
	$(PYTHON) tools/validate_catalog.py
	PYTHONDONTWRITEBYTECODE=1 $(PYTHON) -m pytest -q -p no:cacheprovider --ignore=tests/test_window.py tests

# Opens the program's windows on the display it finds, so a package build must not run it.
check-window:
	PYTHONDONTWRITEBYTECODE=1 $(PYTHON) -m pytest -q -p no:cacheprovider tests/test_window.py

lint:
	ruff check src tests tools

install: build
	install -d $(DESTDIR)$(APPDIR)
	cp -r src/big_trust_alt $(DESTDIR)$(APPDIR)/
	find $(DESTDIR)$(APPDIR) -name '__pycache__' -prune -exec rm -rf {} +
	install -d $(DESTDIR)$(APPDIR)/app-db/catalog $(DESTDIR)$(APPDIR)/schemas
	install -m644 data/app-db/catalog/*.json $(DESTDIR)$(APPDIR)/app-db/catalog/
	install -m644 data/schemas/*.json $(DESTDIR)$(APPDIR)/schemas/
	install -d $(DESTDIR)$(PREFIX)/bin
	sed 's|/usr/share/big-trust-alt|$(APPDIR)|' bin/big-trust-alt > $(DESTDIR)$(PREFIX)/bin/big-trust-alt
	chmod 755 $(DESTDIR)$(PREFIX)/bin/big-trust-alt
	install -Dm644 build/$(APP_ID).desktop $(DESTDIR)$(PREFIX)/share/applications/$(APP_ID).desktop
	install -Dm644 build/$(APP_ID).metainfo.xml $(DESTDIR)$(PREFIX)/share/metainfo/$(APP_ID).metainfo.xml
	install -Dm644 data/icons/hicolor/scalable/apps/$(APP_ID).svg \
		$(DESTDIR)$(PREFIX)/share/icons/hicolor/scalable/apps/$(APP_ID).svg
	install -Dm644 data/icons/hicolor/symbolic/apps/$(APP_ID)-symbolic.svg \
		$(DESTDIR)$(PREFIX)/share/icons/hicolor/symbolic/apps/$(APP_ID)-symbolic.svg
	@for l in $(LANGS); do \
		install -Dm644 build/locale/$$l/LC_MESSAGES/big-trust-alt.mo \
			$(DESTDIR)$(PREFIX)/share/locale/$$l/LC_MESSAGES/big-trust-alt.mo; \
	done

uninstall:
	rm -rf $(DESTDIR)$(APPDIR)
	rm -f $(DESTDIR)$(PREFIX)/bin/big-trust-alt \
		$(DESTDIR)$(PREFIX)/share/applications/$(APP_ID).desktop \
		$(DESTDIR)$(PREFIX)/share/metainfo/$(APP_ID).metainfo.xml \
		$(DESTDIR)$(PREFIX)/share/icons/hicolor/scalable/apps/$(APP_ID).svg \
		$(DESTDIR)$(PREFIX)/share/icons/hicolor/symbolic/apps/$(APP_ID)-symbolic.svg
	@for l in $(LANGS); do rm -f $(DESTDIR)$(PREFIX)/share/locale/$$l/LC_MESSAGES/big-trust-alt.mo; done

clean:
	rm -rf build
