// SPDX-License-Identifier: GPL-3.0-or-later
// Number formatting with integers only: no heap, no snprintf with a float (newlib's may call malloc).
#pragma once

namespace tc {

// Same bytes and return value as snprintf with the g conversion and a precision of `digits` (1 to 9)
// (other values are clamped to that range). Like snprintf it writes at most cap bytes with a closing 0
// (none if cap <= 0), and returns the length the whole text has. Rounds half to even on the exact value.
// NaN and infinity come out as "nan" and "inf", with a "-" when the sign bit is set.
int formatG(char* buf, int cap, float v, int digits);

}  // namespace tc
