// SPDX-License-Identifier: GPL-3.0-or-later
#include "pty.h"

#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <termios.h>
#include <unistd.h>

namespace tl {

bool VirtualPort::open(std::string& error) {
    close();
    fd_ = posix_openpt(O_RDWR | O_NOCTTY);
    const char* name = nullptr;
    if (fd_ >= 0 && grantpt(fd_) == 0 && unlockpt(fd_) == 0) name = ptsname(fd_);
    // Until the first time the other end is closed, the system doesn't tell that nobody is there.
    const int other = name ? ::open(name, O_RDWR | O_NOCTTY) : -1;
    if (other < 0 || fcntl(fd_, F_SETFL, O_NONBLOCK) != 0) {
        error = std::string("can't make a virtual serial port: ") + strerror(errno);
        if (other >= 0) ::close(other);
        close();
        return false;
    }
    path_ = name;
    ::close(other);
    present_ = false;
    return true;
}

void VirtualPort::close() {
    if (fd_ >= 0) ::close(fd_);
    fd_ = -1;
    present_ = false;
}

bool VirtualPort::clientPresent() {
    pollfd p{fd_, POLLIN, 0};
    const bool now = fd_ >= 0 && ::poll(&p, 1, 0) >= 0 && !(p.revents & (POLLHUP | POLLERR | POLLNVAL));
    if (now && !present_) makeRaw();
    present_ = now;
    return now;
}

// Through the program's end of the port: macOS throws away what it has written already if the settings
// are changed from this end. Can't be done if it has opened the port for itself only, but then it knows
// about serial ports. Leaves what else it may have set: how it waits for input, speed and so on.
void VirtualPort::makeRaw() {
    const int other = ::open(path_.c_str(), O_RDWR | O_NOCTTY | O_NONBLOCK);
    if (other < 0) return;
    termios now;
    if (tcgetattr(other, &now) == 0) {
        termios raw = now;
        cfmakeraw(&raw);
        memcpy(raw.c_cc, now.c_cc, sizeof raw.c_cc);
        if (now.c_lflag != raw.c_lflag || now.c_iflag != raw.c_iflag || now.c_oflag != raw.c_oflag) tcsetattr(other, TCSANOW, &raw);
    }
    ::close(other);
}

int VirtualPort::read(void* out, int cap) {
    const ssize_t n = fd_ >= 0 ? ::read(fd_, out, (size_t)cap) : 0;
    return n > 0 ? (int)n : 0;
}

int VirtualPort::write(const void* data, int len) {
    const ssize_t n = fd_ >= 0 ? ::write(fd_, data, (size_t)len) : 0;
    return n > 0 ? (int)n : 0;
}

bool makeLink(const std::string& link, const std::string& target, std::string& error) {
    struct stat st;
    if (lstat(link.c_str(), &st) == 0 && !S_ISLNK(st.st_mode)) {
        error = link + " is there already, and isn't a symbolic link";
        return false;
    }
    // made beside it and moved, so that `link` always leads somewhere
    const std::string fresh = link + "." + std::to_string(getpid());
    if (symlink(target.c_str(), fresh.c_str()) == 0) {
        if (rename(fresh.c_str(), link.c_str()) == 0) return true;
        const int why = errno;
        unlink(fresh.c_str());
        errno = why;
    }
    error = "can't make the link " + link + ": " + strerror(errno);
    return false;
}

void removeLink(const std::string& link, const std::string& target) {
    char now[PATH_MAX];
    const ssize_t n = readlink(link.c_str(), now, sizeof now);
    if (n >= 0 && std::string(now, (size_t)n) == target) unlink(link.c_str());
}

}  // namespace tl
