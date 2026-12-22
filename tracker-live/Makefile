# SPDX-License-Identifier: GPL-3.0-or-later
# tracker-live: engine tests and tools. Output goes to build/.
#   make test-engine   build and run the engine tests (from inside engine/)
#   make test          run the Python tests, in four processes; ARGS=... gives pytest more options
#   make blocks        build build/blocks FILE (prints "start end" bytes per block)
#   make token         build build/token FILE (prints patchToken for each line)
#   make sim           build build/tracker-sim, the simulated Tracker (also: make tracker-sim)
#
# To add a tool: copy the `blocks` phony target and the $(BUILD)/blocks link rule for its main
# file, add the target to .PHONY and the main file's .d to the -include line at the end.

CXX      ?= c++
BUILD    := build
# Upstream's warning flags; -Wno-format-truncation is gcc-only, so only pass it when known.
WARN     := -Wall -Wextra -Wno-missing-field-initializers
ifeq ($(shell $(CXX) -Werror -Wno-format-truncation -x c++ -fsyntax-only /dev/null 2>/dev/null && echo yes),yes)
WARN     += -Wno-format-truncation
endif
# Always applied; CXXFLAGS is for the caller (optimisation, debug info, sanitizers).
BASEFLAGS := -std=c++17 $(WARN)
CXXFLAGS ?= -O2 -g
CPPFLAGS += -Iengine/core -Iengine/live -MMD -MP

CORE_SRC := $(wildcard engine/core/*.cpp)
CORE_OBJ := $(CORE_SRC:%.cpp=$(BUILD)/%.o)
# Our own code (not vendored): every engine/live/*.cpp is built into the tests.
LIVE_SRC := $(wildcard engine/live/*.cpp)
LIVE_OBJ := $(LIVE_SRC:%.cpp=$(BUILD)/%.o)
TEST_SRC := engine/tests/test_core.cpp engine/tests/test_scheduler.cpp engine/tests/test_mapping.cpp \
            engine/tests/test_live.cpp engine/tests/test_voices.cpp engine/tests/test_runtime.cpp \
            engine/tests/test_server.cpp engine/tests/test_numfmt.cpp engine/tests/test_profile.cpp engine/tests/test_follow.cpp
TEST_OBJ := $(TEST_SRC:%.cpp=$(BUILD)/%.o)

SIM_SRC  := $(wildcard sim/*.cpp)
SIM_OBJ  := $(SIM_SRC:%.cpp=$(BUILD)/%.o)

.PHONY: all test test-engine blocks token sim tracker-sim clean
all: test-engine

# Light on the processor, as the tests mostly wait. Those that measure time run one after the other (loadgroup).
test:
	uv run pytest -n 4 --dist loadgroup $(ARGS)

# Tests open golden/... relatively, so they run from inside engine/.
test-engine: $(BUILD)/engine_tests
	cd engine && ../$(BUILD)/engine_tests

blocks: $(BUILD)/blocks

token: $(BUILD)/token

sim tracker-sim: $(BUILD)/tracker-sim

$(BUILD)/engine_tests: $(CORE_OBJ) $(LIVE_OBJ) $(TEST_OBJ)
	$(CXX) $(BASEFLAGS) $(CXXFLAGS) -o $@ $^

$(BUILD)/blocks: $(CORE_OBJ) $(BUILD)/engine/tests/blocks_main.o
	$(CXX) $(BASEFLAGS) $(CXXFLAGS) -o $@ $^

$(BUILD)/token: $(CORE_OBJ) $(BUILD)/engine/tests/token_main.o
	$(CXX) $(BASEFLAGS) $(CXXFLAGS) -o $@ $^

$(BUILD)/tracker-sim: $(CORE_OBJ) $(LIVE_OBJ) $(SIM_OBJ)
	$(CXX) $(BASEFLAGS) $(CXXFLAGS) -o $@ $^

# The default project as a C++ string, built into the simulator.
$(BUILD)/sim/default_project.inc: sim/default.project
	@mkdir -p $(dir $@)
	(printf 'R"~~~('; cat $<; printf ')~~~"\n') > $@
$(BUILD)/sim/project.o: $(BUILD)/sim/default_project.inc
$(BUILD)/sim/main.o: ../my-settings.h
$(BUILD)/sim/project.o: CPPFLAGS += -I$(BUILD)/sim

$(BUILD)/%.o: %.cpp
	@mkdir -p $(dir $@)
	$(CXX) $(BASEFLAGS) $(CXXFLAGS) $(CPPFLAGS) -c -o $@ $<

clean:
	rm -rf $(BUILD)

-include $(CORE_OBJ:.o=.d) $(LIVE_OBJ:.o=.d) $(TEST_OBJ:.o=.d) $(SIM_OBJ:.o=.d) $(BUILD)/engine/tests/blocks_main.d $(BUILD)/engine/tests/token_main.d
