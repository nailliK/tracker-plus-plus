# MT: the dev console's USB serial port (docs/developer_guide.md section 6) is in Tracker+ mods builds, but not in the
# lockup recorder build, whose fault handlers the console's would replace. Only /.develop on the card turns it on;
# without that file the USB device is as CE's. core/makefile and platforms/imx/makefile include this.
ifeq ($(PRODUCT), PLUS)
ifeq ($(findstring MT_NO_MODS,$(CUSTOM_DEFINES)),)
ifeq ($(findstring MT_LOCKUP_RECORDER,$(CUSTOM_DEFINES)),)
DEFINES += -DENABLE_DEV_CONSOLE
endif
endif
endif
