# tracker-live: engine tests and tools. Output goes to build/.
#   make test-engine   build and run the engine tests (from inside engine/)
#   make blocks        build build/blocks FILE (prints "start end" bytes per block)
#
# To add a tool: list its main file under TOOLS below and give it a rule like blocks.

CXX      ?= c++
BUILD    := build
# Upstream's warning flags; -Wno-format-truncation is gcc-only, so only pass it when known.
WARN     := -Wall -Wextra -Wno-missing-field-initializers
ifeq ($(shell $(CXX) -Werror -Wno-format-truncation -x c++ -fsyntax-only /dev/null 2>/dev/null && echo yes),yes)
WARN     += -Wno-format-truncation
endif
CXXFLAGS ?= -std=c++17 -O2 -g $(WARN)
CPPFLAGS += -Iengine/core -MMD -MP

CORE_SRC := $(wildcard engine/core/*.cpp)
CORE_OBJ := $(CORE_SRC:%.cpp=$(BUILD)/%.o)
TEST_SRC := engine/tests/test_core.cpp engine/tests/test_scheduler.cpp engine/tests/test_mapping.cpp
TEST_OBJ := $(TEST_SRC:%.cpp=$(BUILD)/%.o)

.PHONY: all test-engine blocks clean
all: test-engine

# Tests open golden/... relatively, so they run from inside engine/.
test-engine: $(BUILD)/engine_tests
	cd engine && ../$(BUILD)/engine_tests

blocks: $(BUILD)/blocks

$(BUILD)/engine_tests: $(CORE_OBJ) $(TEST_OBJ)
	$(CXX) $(CXXFLAGS) -o $@ $^

$(BUILD)/blocks: $(CORE_OBJ) $(BUILD)/engine/tests/blocks_main.o
	$(CXX) $(CXXFLAGS) -o $@ $^

$(BUILD)/%.o: %.cpp
	@mkdir -p $(dir $@)
	$(CXX) $(CXXFLAGS) $(CPPFLAGS) -c -o $@ $<

clean:
	rm -rf $(BUILD)

-include $(CORE_OBJ:.o=.d) $(TEST_OBJ:.o=.d) $(BUILD)/engine/tests/blocks_main.d
