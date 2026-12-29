# Purpose: Entry points for transformer verification.
# Parameters: PYTHON selects the interpreter. TEST, SEED, CFG and SEEDS
# configure the matrix. TIMEOUT and GLOBAL_TIMEOUT are seconds.
# Operation: the Python runner isolates simulator files under sim_out/dv.

PYTHON ?= python3
TEST ?= T01
SEED ?= 1
CFG ?= par8
SEEDS ?= 10
TIMEOUT ?= 120
GLOBAL_TIMEOUT ?= 3600
VERBOSE ?= 0
WAVE ?= 0

.PHONY: ci compile run regress golden cov report selfcheck lint clean trace

# Keep entry points available with GNU Make on Windows and MSYS2 UCRT64.
ci compile run regress golden cov report selfcheck lint clean trace:
	$(PYTHON) regression.py $@ --test $(TEST) --seed $(SEED) --cfg $(CFG) \
	    --seeds $(SEEDS) --timeout $(TIMEOUT) --global-timeout $(GLOBAL_TIMEOUT) \
	    $(if $(filter 1,$(VERBOSE)),--verbose) $(if $(filter 1,$(WAVE)),--wave)
