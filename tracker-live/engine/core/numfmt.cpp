// SPDX-License-Identifier: GPL-3.0-or-later
#include "numfmt.h"

#include <stdint.h>
#include <string.h>

namespace tc {

namespace {

constexpr int kLimbs = 6;  // 192 bits: a fraction below 2^149, times 10

// The decimal digits of |v|, rounded to `want` significant digits (half to even on the exact value).
// Returns the exponent of the first digit; digs[0..want) are the digits ('0'..'9' as 0..9).
int digitsOf(uint32_t bits, int want, uint8_t* digs) {
    const uint32_t ef = (bits >> 23) & 0xFF, frac = bits & 0x7FFFFF;
    const uint32_t m = ef ? (frac | 0x800000u) : frac;
    const int e = (ef ? (int)ef : 1) - 150;  // value = m * 2^e
    if (!m) {
        for (int i = 0; i < want; i++) digs[i] = 0;
        return 0;
    }
    uint8_t all[48];  // digits of the integer part, most significant first
    int nint = 0;
    uint32_t n[kLimbs] = {0};  // the fraction, as a numerator over 2^k
    int k = 0;
    if (e >= 0) {
        uint32_t big[4] = {0, 0, 0, 0};  // m << e, below 2^128
        for (int i = 0; i < 4; i++) {
            const int lo = i * 32 - e;  // bit of m that lands on bit 0 of limb i
            uint64_t part = 0;
            if (lo >= 0) part = lo < 32 ? (uint64_t)m >> lo : 0;
            else if (lo > -32) part = (uint64_t)m << -lo;
            big[i] = (uint32_t)part;
        }
        uint8_t rev[48];
        int nr = 0;
        for (;;) {
            uint64_t rem = 0;
            bool any = false;
            for (int i = 3; i >= 0; i--) {
                const uint64_t cur = (rem << 32) | big[i];
                big[i] = (uint32_t)(cur / 10);
                rem = cur % 10;
                any |= big[i] != 0;
            }
            rev[nr++] = (uint8_t)rem;
            if (!any) break;
        }
        while (nr) all[nint++] = rev[--nr];
    } else {
        k = -e;
        uint32_t ip = k >= 32 ? 0 : m >> k;
        uint8_t rev[12];
        int nr = 0;
        while (ip) rev[nr++] = (uint8_t)(ip % 10), ip /= 10;
        while (nr) all[nint++] = rev[--nr];
        // the fraction: low k bits of m
        n[0] = k >= 32 ? m : m & ((1u << k) - 1);
    }

    // Next digit of the fraction: n = n * 10, the digit is what is above bit k.
    auto nextFrac = [&]() -> int {
        uint64_t carry = 0;
        for (int i = 0; i < kLimbs; i++) {
            const uint64_t cur = (uint64_t)n[i] * 10 + carry;
            n[i] = (uint32_t)cur;
            carry = cur >> 32;
        }
        const int li = k / 32, sh = k % 32;
        uint64_t two = n[li] | (li + 1 < kLimbs ? (uint64_t)n[li + 1] << 32 : 0);
        const int d = (int)((two >> sh) & 0xF);
        // clear the bits from k up
        n[li] &= sh ? (1u << sh) - 1 : 0;
        for (int i = li + 1; i < kLimbs; i++) n[i] = 0;
        return d;
    };
    auto fracNonzero = [&]() {
        for (int i = 0; i < kLimbs; i++)
            if (n[i]) return true;
        return false;
    };
    // 2*n against 2^k: -1 less, 0 equal, 1 greater
    auto cmpHalf = [&]() -> int {
        if (k == 0) return -1;  // no fraction
        // n == 2^(k-1) exactly?  n > 2^(k-1) ?
        const int hb = k - 1, li = hb / 32, sh = hb % 32;
        const bool bit = (n[li] >> sh) & 1;
        bool lower = (n[li] & ((1u << sh) - 1)) != 0;  // sh < 32 so the shift is fine
        for (int i = 0; i < li; i++) lower |= n[i] != 0;
        // bits above hb are zero (n < 2^k)
        if (!bit) return -1;
        return lower ? 1 : 0;
    };

    int expo, got = 0;
    int cmp;                   // remainder against half a unit of the last kept digit
    if (nint) {
        expo = nint - 1;
        for (int i = 0; i < nint && got < want; i++) digs[got++] = all[i];
        if (nint > want) {
            const int r = all[want];
            bool tail = fracNonzero();
            for (int i = want + 1; i < nint; i++) tail |= all[i] != 0;
            cmp = r > 5 ? 1 : r < 5 ? -1 : tail ? 1 : 0;  // r is the first digit that is dropped
        } else {
            while (got < want) digs[got++] = (uint8_t)nextFrac();
            cmp = cmpHalf();
        }
    } else {
        int zeros = 0, d;
        while ((d = nextFrac()) == 0) zeros++;
        expo = -(zeros + 1);
        digs[got++] = (uint8_t)d;
        while (got < want) digs[got++] = (uint8_t)nextFrac();
        cmp = cmpHalf();
    }
    // the remainder after the kept digits is what cmp says; round half to even
    if (cmp > 0 || (cmp == 0 && (digs[want - 1] & 1))) {
        int i = want - 1;
        while (i >= 0 && digs[i] == 9) digs[i--] = 0;
        if (i >= 0) {
            digs[i]++;
        } else {
            digs[0] = 1;  // 999 -> 1000
            expo++;
        }
    }
    return expo;
}

}  // namespace

int formatG(char* buf, int cap, float v, int digits) {
    if (digits < 1) digits = 1;
    if (digits > 9) digits = 9;
    uint32_t bits;
    memcpy(&bits, &v, sizeof bits);
    char tmp[64];
    int n = 0;
    if (bits >> 31) tmp[n++] = '-';
    if ((bits & 0x7F800000u) == 0x7F800000u) {
        const char* s = (bits & 0x7FFFFF) ? "nan" : "inf";
        memcpy(tmp + n, s, 3);
        n += 3;
    } else {
        uint8_t d[9];
        const int x = digitsOf(bits & 0x7FFFFFFFu, digits, d);
        int last = digits - 1;  // trailing zeros are dropped
        while (last > 0 && d[last] == 0) last--;
        if (x < -4 || x >= digits) {
            tmp[n++] = (char)('0' + d[0]);
            if (last > 0) {
                tmp[n++] = '.';
                for (int i = 1; i <= last; i++) tmp[n++] = (char)('0' + d[i]);
            }
            tmp[n++] = 'e';
            int ax = x;
            tmp[n++] = ax < 0 ? '-' : '+';
            if (ax < 0) ax = -ax;
            if (ax >= 100) tmp[n++] = (char)('0' + ax / 100);
            tmp[n++] = (char)('0' + ax / 10 % 10);
            tmp[n++] = (char)('0' + ax % 10);
        } else if (x >= 0) {
            for (int i = 0; i <= x; i++) tmp[n++] = (char)('0' + (i <= last ? d[i] : 0));
            if (last > x) {
                tmp[n++] = '.';
                for (int i = x + 1; i <= last; i++) tmp[n++] = (char)('0' + d[i]);
            }
        } else {
            tmp[n++] = '0';
            tmp[n++] = '.';
            for (int i = 0; i < -x - 1; i++) tmp[n++] = '0';
            for (int i = 0; i <= last; i++) tmp[n++] = (char)('0' + d[i]);
        }
    }
    if (cap > 0) {
        const int c = n < cap - 1 ? n : cap - 1;
        memcpy(buf, tmp, (size_t)c);
        buf[c] = 0;
    }
    return n;
}

}  // namespace tc
