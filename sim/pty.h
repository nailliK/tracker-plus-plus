// SPDX-License-Identifier: GPL-3.0-or-later
// A virtual serial port: a pseudo-terminal whose other end a program opens like a USB serial port.
#pragma once
#include <string>

namespace tl {

class VirtualPort {
public:
    VirtualPort() = default;
    ~VirtualPort() { close(); }
    VirtualPort(const VirtualPort&) = delete;
    VirtualPort& operator=(const VirtualPort&) = delete;

    bool open(std::string& error);
    void close();  // like pulling the cable
    bool isOpen() const { return fd_ >= 0; }
    int fd() const { return fd_; }
    const std::string& path() const { return path_; }

    // Does a program have the port open? Looks, so call it once per pass. Also puts the port in raw
    // mode when one opens it: the system goes back to its defaults, with echo, when the last one closes it.
    bool clientPresent();
    // Never wait. 0 = nothing to read, or no room.
    int read(void* out, int cap);
    int write(const void* data, int len);

private:
    void makeRaw();

    int fd_ = -1;
    bool present_ = false;
    std::string path_;
};

// Makes `link` a symbolic link to `target`. Replaces one that is there, but nothing else.
bool makeLink(const std::string& link, const std::string& target, std::string& error);
// Removes `link` if it still leads to `target`.
void removeLink(const std::string& link, const std::string& target);

}  // namespace tl
