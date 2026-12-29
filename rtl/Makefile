# =============================================================================
# Purpose   : Lint and compile checks of the RTL (no simulation).
# Parameters: VERILATOR - verilator executable.
#             VLOG, VLIB - Questa compile tools.
# Ports     : targets lint, questa, all.
# Operation : Run from the repository root: make -C rtl all
#             lint   = verilator --lint-only -Wall, PAR = 8 and 16.
#             questa = vlog -sv of rtl/rtl.f into a library under sim_out/.
# =============================================================================
ROOT      := ..
VERILATOR ?= verilator
VLIB      ?= vlib
VLOG      ?= vlog
QLIB      := sim_out/rtl/work

.PHONY: all lint questa

all: lint questa

# Lint both parallel configurations.
lint:
	cd $(ROOT) && $(VERILATOR) --lint-only -Wall -f rtl/rtl.f --top-module xfmr_block_top -GPAR=8
	cd $(ROOT) && $(VERILATOR) --lint-only -Wall -f rtl/rtl.f --top-module xfmr_block_top -GPAR=16
	@echo "LINT CLEAN PAR=8 and PAR=16"

# Compile check on the four-state simulator.
questa:
	cd $(ROOT) && mkdir -p sim_out/rtl && $(VLIB) $(QLIB) > /dev/null && $(VLOG) -sv -work $(QLIB) -f rtl/rtl.f
