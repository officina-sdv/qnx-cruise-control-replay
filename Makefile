# SPDX-License-Identifier: Apache-2.0
# One entry point. "make" alone prints this list.
QNX_FILES ?= $(HOME)/Downloads
export QNX_FILES
export PYTHONDONTWRITEBYTECODE=1   # the tools and their tests write no __pycache__ into the folders

.DEFAULT_GOAL := help
.PHONY: help check verify test pages setup build replay fail-demo clean

help:  ## Show this list
	@echo "Cruise control on QNX 8.0, checked by replay. Start with: make verify   (needs only Python)"
	@echo
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F ':.*## ' '{printf "  make %-10s %s\n", $$1, $$2}'
	@echo
	@echo "QNX_FILES is the folder with your QNX SDP download (now: $(QNX_FILES)). Guide: docs/getting-started.md"

verify:  ## No QNX needed: compare the recorded QNX runs with the Linux reference again (30 s)
	@scripts/verify_recorded.sh

test:  ## No QNX needed: run the tests of the tools
	@scripts/test_tools.sh

pages:  ## No QNX needed: write the result pages of the recorded runs to out/pages/
	@scripts/make_pages.sh

check:  ## Say what this machine still needs for the QNX run, and how to get it
	@scripts/check_host.sh

setup:  ## Prepare what needs no root: Docker network, bridge image, router image, Python environment
	@scripts/setup.sh

build:  ## Build the component for QNX 8.0 (first time: several minutes)
	@qnx/build.sh qnx-x86_64

replay:  ## Replay both judged recordings into QNX in QEMU and compare (expected: pass, pass)
	@scripts/replay_and_compare.sh

fail-demo:  ## Build a deliberately broken component, replay the fault, compare (expected: fail)
	@scripts/fail_demo.sh

clean:  ## Remove everything these commands wrote (the folder out/)
	@rm -rf out
