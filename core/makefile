# Variables to provide (example values):
# TOOLCHAIN=/usr/local/bin/arm-none-eabi-
# PLATFORM=MK66 (MK66 and IMX are valid values)
# DEBUG=1 (any value turns on)

# Target configuration
TARGET		:= libTracker.a

# Build environment setup
.DEFAULT_GOAL := build

BUILD_DIR   := build-$(PLATFORM)-$(PRODUCT)
OBJ_DIR 	:= $(BUILD_DIR)/obj/
RM 			:= rm -rf

CPP_SRCS 	+= $(shell find ./source/ -name *.cpp)
CPP_SRCS 	+= $(shell find ./libs/ -name *.cpp)
CPP_SRCS 	+= $(shell find ./interface/ -name *.cpp)
CPP_SRCS 	+= $(shell find ./effector/ -name *.cpp)
CPP_SRCS 	+= $(shell find ./FileManager/ -name *.cpp)
CPP_SRCS 	+= $(shell find ./Exporter/ -name *.cpp)
CPP_SRCS 	+= $(shell find ./AudioEngine/ -name *.cpp)
CPP_SRCS 	+= $(shell find ./synth/ -name *.cpp)
# MT: Modular-Trackular mods (host tests in mods/tests/ are not firmware, and nor are WAVE and
# PHASE in mods/synths/psyn/: they are .psyn plugins, built by the root Makefile's psyn target)
CPP_SRCS 	+= $(shell find ./mods/ -name *.cpp -not -path "./mods/tests/*" -not -path "./mods/synths/psyn/*" -not -path "./mods/live/engine/*")
# MT: Live mode's engine (copied from tracker-live, core/mods/live/engine/): built only where the mods are,
# so MT_NO_MODS and Tracker Mini builds stay as plain CE. TC_EVENT_SRC=1 gives it lit steps on ARM (engine.h).
MT_LIVE_ENGINE :=
ifeq ($(PLATFORM), IMX)
ifneq ($(PRODUCT), MINI)
ifeq ($(findstring MT_NO_MODS,$(CUSTOM_DEFINES)),)
MT_LIVE_ENGINE := 1
CPP_SRCS 	+= $(shell find ./mods/live/engine/ -name *.cpp)
endif
endif
endif
C_SRCS 	 	+= $(shell find ./libs/ -name *.c)

_CPP_OBJS	= $(patsubst ./%.cpp, %.o, $(CPP_SRCS))
_C_OBJS		= $(patsubst ./%.c, %.o, $(C_SRCS))

OBJS		+= $(addprefix $(OBJ_DIR)/, $(_CPP_OBJS))
OBJS		+= $(addprefix $(OBJ_DIR)/, $(_C_OBJS))

OBJS_SORTED := $(sort $(OBJS))
OBJ_DIRS	:= $(dir $(OBJS_SORTED))
DEPS		:= $(OBJS_SORTED:.o=.d)

INCLUDES=-I./include -I./config -I./source -I./synth -I./libs -I./libs/Audio -I./libs/ElapsedMillis -I./libs/SerialFlash -I./libs/SPI -I./libs/Audio/utility -I./libs/FT812 -I./libs/fonts -I./libs/NewDisplay -I./interface -I./effector -I./FileManager -I./Exporter -I./AudioEngine -I./libs/Audio/Polyverb -I./AudioEngine/ConstantValues -I./AudioEngine/MasterEnhancer -I./mods -I${POLYUTIL_DIR}/include -I${POLYUTIL_DIR}/3rdparty -I${POLYSYNTH_DIR}/include  
COMPILER_OPTIONS=-MMD -MP -fno-common -g -mcpu=cortex-m4 -mfpu=fpv4-sp-d16 -mfloat-abi=hard -mthumb -fstack-usage -specs=nano.specs -Wall -Wextra -c -ffunction-sections -fdata-sections -ffreestanding -fno-builtin 
ifdef DEBUG
COMPILER_OPTIONS+=-Og -DDEBUG
else
COMPILER_OPTIONS+=-O2 -DNDEBUG
endif

CPP_OPTIONS=-std=gnu++20 -felide-constructors -includecstdint -fno-rtti -fno-exceptions 
CC_OPTIONS=

DEFINES+=-DAUDIO_PERFORMANCE_INFO_ENABLED -DMEMORY_USAGE_INFO_ENABLED -DAUDIO_NULL_IS_SILENCE=1 -D__NEWLIB__ -DKINETISK -D__MK66FX1M0__ -DF_CPU=180000000 -DUSB_MIDI -DTEENSYDUINO=142 -DARDUINO=10805 -DLAYOUT_US_ENGLISH -DCPU_MK66FX1M0VMD18
POLYUTIL_DIR ?= ../util
POLYSYNTH_DIR ?= ../synth
-include ../version.mk
DEFINES += $(FW_VERSION_DEFINES) $(CUSTOM_DEFINES)
ifdef MT_LIVE_ENGINE
INCLUDES += -I./mods/live/engine/core -I./mods/live/engine/live
DEFINES += -DTC_EVENT_SRC=1
# MT: the engine's own buffers (event arena, control pool, parameter stack, checker, function table: 169 KB) in
# SDRAM, not DTCM (tracker-live docs/firmware-notes.md lists every TC_*_ATTR).
# Raw storage the engine writes before reading (engine.h, check.cpp), in .noinit, so nothing runs before main.
# Their room comes out of sample memory with the block's (MT_LIVE_SDRAM_KIB, modsBuild.h).
DEFINES += -DTC_ENGINE_ARENA_ATTR='__attribute__((section(".noinit.$$EXTERNAL_RAM")))'
DEFINES += -DTC_CHECKER_ATTR='__attribute__((section(".noinit.$$EXTERNAL_RAM")))'
DEFINES += -DTC_FNINFO_ATTR='__attribute__((section(".noinit.$$EXTERNAL_RAM")))'
endif

ifeq ($(PLATFORM), MK66)
COMPILER_OPTIONS+=-mcpu=cortex-m4 -mfpu=fpv4-sp-d16 
else ifeq ($(PLATFORM), IMX)
COMPILER_OPTIONS+=-mcpu=cortex-m7 -mfpu=fpv5-sp-d16 -mfp16-format=ieee
DEFINES+=-DPLATFORM_IMX
# MT: MT_NO_SYNTH=1 builds without the synth feature (emulator test builds that need no engines)
ifneq ($(MT_NO_SYNTH),1)
DEFINES+=-DFEATURE_SYNTH
endif
else 
$(error Invalid PLATFORM value $(PLATFORM))
endif

ifeq ($(PRODUCT), MINI)
DEFINES+=-DTRACKER_MINI
else ifeq ($(PRODUCT), ORIGINAL)
else ifeq ($(PRODUCT), PLUS)
# MT: the dev console's serial port is in mods builds (Tracker.cpp and mtActions.cpp read this; the same line is
# in platforms/imx/makefile, which compiles DevConsole.cpp). Still turned on only by /.develop.
ifeq ($(PLATFORM), IMX)
ifeq ($(findstring MT_NO_MODS,$(CUSTOM_DEFINES)),)
ifeq ($(findstring MT_LOCKUP_RECORDER,$(CUSTOM_DEFINES)),)
# (the lockup recorder build has its own fault handlers, which the console's would replace)
DEFINES += -DENABLE_DEV_CONSOLE
endif
endif
endif
else 
$(error Invalid PRODUCT value $(PRODUCT))
endif




# Build rules

$(OBJ_DIR)/%.o: %.cpp
	$(TOOLCHAIN)c++ $(DEFINES) $(INCLUDES) $(CPP_OPTIONS) $(COMPILER_OPTIONS) -o "$@" "$<"

$(OBJ_DIR)/%.o: %.c
	$(TOOLCHAIN)gcc $(DEFINES) $(INCLUDES) $(CC_OPTIONS) $(COMPILER_OPTIONS) -o "$@" "$<"

$(TARGET): $(OBJS)
	@rm -f "$(BUILD_DIR)/$(TARGET)"
	$(TOOLCHAIN)ar -r "$(BUILD_DIR)/$(TARGET)" $(OBJS_SORTED)
	$(MAKE) --no-print-directory post-build
	
# Main rules

build:
	$(MAKE) --no-print-directory pre-build
	$(MAKE) --no-print-directory main-build

main-build: $(TARGET)

pre-build:
	$(foreach dir,$(sort $(OBJ_DIRS)),mkdir -p $(dir);)
post-build: 

clean:
	-$(RM) $(BUILD_DIR)
	
-include $(DEPS)

.PHONY: build
