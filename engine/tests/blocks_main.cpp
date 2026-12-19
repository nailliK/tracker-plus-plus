// SPDX-License-Identifier: GPL-3.0-or-later
// blocks FILE: print "start end" (UTF-8 byte offsets) for each block splitBlocks finds.
#include <stdio.h>

#include <string>

#include "parse.h"

int main(int argc, char** argv) {
    if (argc != 2) {
        fprintf(stderr, "usage: blocks FILE\n");
        return 2;
    }
    FILE* f = fopen(argv[1], "rb");
    if (!f) {
        perror(argv[1]);
        return 1;
    }
    std::string text;
    char buf[4096];
    size_t n;
    while ((n = fread(buf, 1, sizeof buf, f)) > 0) text.append(buf, n);
    fclose(f);

    // The cap is far above what a test file needs; this is a host tool, so the heap is fine.
    tc::BlockSpan spans[256];
    int count = tc::splitBlocks(text.data(), (int)text.size(), spans, 256);
    if (count < 0) {
        fprintf(stderr, "more than 256 blocks\n");
        return 1;
    }
    for (int i = 0; i < count; i++) printf("%d %d\n", spans[i].start, spans[i].end);
    return 0;
}
