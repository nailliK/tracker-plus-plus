// SPDX-License-Identifier: GPL-3.0-or-later
// token FILE: print patchToken (as the synth loader calls it: a 16-byte buffer) for each line of FILE.
#include <stdio.h>

#include <string>

#include "mapping.h"

int main(int argc, char** argv) {
    if (argc != 2) {
        fprintf(stderr, "usage: token FILE\n");
        return 2;
    }
    FILE* f = fopen(argv[1], "rb");
    if (!f) {
        perror(argv[1]);
        return 1;
    }
    std::string line;
    for (int c; (c = fgetc(f)) != EOF;) {
        if (c != '\n') {
            line += (char)c;
            continue;
        }
        char out[16];
        tc::patchToken(line.c_str(), out, sizeof out);
        printf("%s\n", out);
        line.clear();
    }
    fclose(f);
    return 0;
}
