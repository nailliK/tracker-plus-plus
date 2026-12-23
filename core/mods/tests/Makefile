# Modular-Trackular mods: host tests (Linux or WSL, any recent g++).
#   make -C core/mods/tests

CXX      ?= g++
CXXFLAGS := -std=gnu++20 -Wall -Wextra -Werror -g -fsanitize=address,undefined -DMT_HOST_TEST -I..
COMMON   := ../modsStore.cpp ../modsSwitches.cpp ../modsProject.cpp ../humanize.cpp ../swing.cpp ../colorsong.cpp ../masterfx.cpp ../tracklen.cpp ../copypattern.cpp ../songloop.cpp ../synthfx/synthfxSettings.cpp ../masterfx/masterfxPlugins.cpp ../masterfx/masterfxPack.cpp ../resample.cpp ../templates.cpp ../slicethru.cpp ../wr2.cpp ../pnemqol.cpp ../arpfill.cpp ../acidfill.cpp
BUILD    := build
TESTS    := test_mods test_registry test_registry_partial test_humanize test_swing test_colorsong test_masterfx test_tracklen test_copypattern test_songloop test_synthfx test_synthfx_plugins test_masterfx_plugins test_cardguard test_resample test_templates test_slicethru test_legato test_visualizer test_pnemqol test_arpfill test_acidfill test_wr2 test_coldheap test_live test_live_port test_leftout
# The registry again with some mods left out of the build.
PARTIAL  := -DMT_HAS_SWING=0 -DMT_HAS_COLORSONG=0 -DMT_HAS_RESAMPLE=0 -DMT_HAS_TEMPLATES=0 -DMT_HAS_SLICETHRU=0 -DMT_HAS_LEGATO=0 -DMT_HAS_VISUALIZER=0 -DMT_HAS_PNEMQOL=0 -DMT_HAS_ARPFILL=0 -DMT_HAS_WR2=0 -DMT_HAS_ACIDFILL=0 -DMT_HAS_LIVE=0

.PHONY: all clean

all: $(addprefix $(BUILD)/,$(TESTS))
	@for t in $(TESTS); do echo "$$t:"; ./$(BUILD)/$$t || exit 1; done

$(BUILD)/test_mods: $(COMMON) ../modsConfig.cpp test_mods.cpp $(wildcard ../*.h)
	@mkdir -p $(BUILD)
	$(CXX) $(CXXFLAGS) -o $@ $(filter %.cpp,$^)

$(BUILD)/test_registry: $(COMMON) ../modsRegistry.cpp test_registry.cpp $(wildcard ../*.h)
	@mkdir -p $(BUILD)
	$(CXX) $(CXXFLAGS) -o $@ $(filter %.cpp,$^)

$(BUILD)/test_registry_partial: $(COMMON) ../modsRegistry.cpp test_registry.cpp $(wildcard ../*.h)
	@mkdir -p $(BUILD)
	$(CXX) $(CXXFLAGS) $(PARTIAL) -o $@ $(filter %.cpp,$^)

$(BUILD)/test_humanize: $(COMMON) test_humanize.cpp $(wildcard ../*.h)
	@mkdir -p $(BUILD)
	$(CXX) $(CXXFLAGS) -o $@ $(filter %.cpp,$^)

$(BUILD)/test_swing: $(COMMON) test_swing.cpp $(wildcard ../*.h)
	@mkdir -p $(BUILD)
	$(CXX) $(CXXFLAGS) -o $@ $(filter %.cpp,$^)

$(BUILD)/test_colorsong: $(COMMON) test_colorsong.cpp $(wildcard ../*.h)
	@mkdir -p $(BUILD)
	$(CXX) $(CXXFLAGS) -o $@ $(filter %.cpp,$^)

$(BUILD)/test_masterfx: $(COMMON) test_masterfx.cpp $(wildcard ../*.h) $(wildcard ../masterfx/*.h) $(wildcard ../plugins/*.h) ../masterfx/masterfxPack.inc
	@mkdir -p $(BUILD)
	$(CXX) $(CXXFLAGS) -o $@ $(filter %.cpp,$^)

$(BUILD)/test_tracklen: $(COMMON) test_tracklen.cpp $(wildcard ../*.h)
	@mkdir -p $(BUILD)
	$(CXX) $(CXXFLAGS) -o $@ $(filter %.cpp,$^)

$(BUILD)/test_coldheap: ../coldHeap.cpp test_coldheap.cpp $(wildcard ../*.h)
	@mkdir -p $(BUILD)
	$(CXX) $(CXXFLAGS) -o $@ $(filter %.cpp,$^)

$(BUILD)/test_cardguard: test_cardguard.cpp $(wildcard ../*.h)
	@mkdir -p $(BUILD)
	$(CXX) $(CXXFLAGS) -o $@ $(filter %.cpp,$^)

$(BUILD)/test_copypattern: $(COMMON) test_copypattern.cpp $(wildcard ../*.h)
	@mkdir -p $(BUILD)
	$(CXX) $(CXXFLAGS) -o $@ $(filter %.cpp,$^)

$(BUILD)/test_songloop: $(COMMON) test_songloop.cpp $(wildcard ../*.h)
	@mkdir -p $(BUILD)
	$(CXX) $(CXXFLAGS) -o $@ $(filter %.cpp,$^)

$(BUILD)/test_resample: $(COMMON) test_resample.cpp $(wildcard ../*.h)
	@mkdir -p $(BUILD)
	$(CXX) $(CXXFLAGS) -o $@ $(filter %.cpp,$^)

$(BUILD)/test_templates: $(COMMON) test_templates.cpp $(wildcard ../*.h)
	@mkdir -p $(BUILD)
	$(CXX) $(CXXFLAGS) -o $@ $(filter %.cpp,$^)

$(BUILD)/test_pnemqol: $(COMMON) test_pnemqol.cpp $(wildcard ../*.h)
	@mkdir -p $(BUILD)
	$(CXX) $(CXXFLAGS) -o $@ $(filter %.cpp,$^)

$(BUILD)/test_arpfill: $(COMMON) test_arpfill.cpp arpfill_vectors.inc $(wildcard ../*.h)
	@mkdir -p $(BUILD)
	$(CXX) $(CXXFLAGS) -o $@ $(filter %.cpp,$^)

# Without Arp Fill: neither mod may need the other
$(BUILD)/test_acidfill: ../modsStore.cpp ../acidfill.cpp test_acidfill.cpp acidfill_vectors.inc $(wildcard ../*.h)
	@mkdir -p $(BUILD)
	$(CXX) $(CXXFLAGS) -DMT_HAS_ARPFILL=0 -o $@ $(filter %.cpp,$^)

$(BUILD)/test_slicethru: $(COMMON) test_slicethru.cpp $(wildcard ../*.h)
	@mkdir -p $(BUILD)
	$(CXX) $(CXXFLAGS) -o $@ $(filter %.cpp,$^)

$(BUILD)/test_legato: test_legato.cpp $(wildcard ../*.h)
	@mkdir -p $(BUILD)
	$(CXX) $(CXXFLAGS) -o $@ $(filter %.cpp,$^)

$(BUILD)/test_synthfx: $(COMMON) test_synthfx.cpp $(wildcard ../*.h) $(wildcard ../synthfx/*.h)
	@mkdir -p $(BUILD)
	$(CXX) $(CXXFLAGS) -o $@ $(filter %.cpp,$^)

$(BUILD)/test_synthfx_plugins: ../synthfx/synthfxPlugins.cpp ../synthfx/synthfxPack.cpp test_synthfx_plugins.cpp ../modsFileIo.h $(wildcard ../synthfx/*.h) $(wildcard ../plugins/*.h) ../synthfx/synthfxPack.inc
	@mkdir -p $(BUILD)
	$(CXX) $(CXXFLAGS) -o $@ $(filter %.cpp,$^)

$(BUILD)/test_masterfx_plugins: ../masterfx/masterfxPlugins.cpp ../masterfx/masterfxPack.cpp test_masterfx_plugins.cpp ../modsFileIo.h $(wildcard ../masterfx/*.h) $(wildcard ../plugins/*.h) ../masterfx/masterfxPack.inc ../../../masterfx-sdk/ptmfx.h
	@mkdir -p $(BUILD)
	$(CXX) $(CXXFLAGS) -o $@ $(filter %.cpp,$^)

clean:
	rm -rf $(BUILD)

$(BUILD)/test_visualizer: ../visualizer.cpp test_visualizer.cpp visualizer_reference.inc $(wildcard ../*.h)
	@mkdir -p $(BUILD)
	$(CXX) $(CXXFLAGS) -o $@ $(filter %.cpp,$^)

$(BUILD)/test_leftout: test_leftout.cpp $(wildcard ../*.h) $(wildcard ../synthfx/*.h)
	@mkdir -p $(BUILD)
	$(CXX) $(CXXFLAGS) -o $@ $(filter %.cpp,$^)

$(BUILD)/test_wr2: $(COMMON) test_wr2.cpp $(wildcard ../*.h)
	@mkdir -p $(BUILD)
	$(CXX) $(CXXFLAGS) -o $@ $(filter %.cpp,$^)

$(BUILD)/test_live: test_live.cpp ../live/liveClock.h ../live/livePlayer.h ../modsBuild.h
	@mkdir -p $(BUILD)
	$(CXX) $(CXXFLAGS) -o $@ $(filter %.cpp,$^)

$(BUILD)/test_live_port: test_live_port.cpp ../live/livePort.cpp ../live/livePort.h ../modsBuild.h
	@mkdir -p $(BUILD)
	$(CXX) $(CXXFLAGS) -I../live/engine/live -I../live/engine/core -I../../.. -o $@ $(filter %.cpp,$^)
