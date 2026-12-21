// Modular-Trackular mods. SPDX-License-Identifier: MIT
//
// What the developer console (platforms/imx/source/DevConsole.cpp) asks of Live mode's side of the serial port
// (core/mods/live/livePort.cpp). Without a port set, the console works as CE's.

#ifndef DEVCONSOLELIVEPORT_H_
#define DEVCONSOLELIVEPORT_H_

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C"
{
#endif

    struct DevConsoleLivePort
    {
        // Main loop. All input, a packet at a time; the console's lines come back by DevConsole_ConsoleRx.
        void (*rx)(const uint8_t* data, size_t length);
        // Main loop. False: no room for a packet of 512 bytes now, so the computer has to wait.
        bool (*rxReady)(void);
        // Main loop. The next bytes for the computer, Live mode's lines and the console's. log reads the console's.
        size_t (*tx)(uint8_t* out, size_t cap, size_t (*log)(uint8_t* out, size_t cap));
        // A line of Live mode is partly sent.
        bool (*txMidLine)(void);
        // Interrupt (USB). A program on the computer opened the port, or closed it.
        void (*hostOpen)(bool open);
        // Main loop. The USB device goes away next.
        void (*bye)(void);
        // Interrupt (USB). The bus was configured afresh: a packet that waited for room is gone, nobody has the port.
        void (*busReset)(void);
    };

    void DevConsole_SetLivePort(const struct DevConsoleLivePort* port);
    // The console's own input: its line handling.
    void DevConsole_ConsoleRx(const uint8_t* data, size_t length);

#ifdef __cplusplus
}
#endif

#endif /* DEVCONSOLELIVEPORT_H_ */
