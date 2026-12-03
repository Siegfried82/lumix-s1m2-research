CC ?= clang
CFLAGS ?= -O2 -Wall -Wextra
USB_CFLAGS = $(shell pkg-config --cflags libusb-1.0)
USB_LIBS = $(shell pkg-config --libs libusb-1.0)

svc_probe: svc_probe.c
	$(CC) $(CFLAGS) $(USB_CFLAGS) $< $(USB_LIBS) -o $@

test:
	@set -eu; test_dir=$$(mktemp -d "$${TMPDIR:-/tmp}/svc-probe-test.XXXXXX"); \
	trap 'rm -rf "$$test_dir"' 0 1 2 15; \
	$(CC) $(CFLAGS) -Werror -UNDEBUG -Itests/include tests/offline_test.c -o "$$test_dir/offline_test"; \
	(cd "$$test_dir" && ./offline_test); \
	python3 tests/test_cli.py "$$test_dir/offline_test"

clean:
	rm -f svc_probe

.PHONY: clean test
