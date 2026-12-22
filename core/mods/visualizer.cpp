// Modular-Trackular mods. SPDX-License-Identifier: MIT
//
// Visualizer: see visualizer.h. Everything here runs in the main loop.

#include "visualizer.h"

#if MT_HAS_VISUALIZER

#include <cmath>
#include <cstring>

#ifndef MT_HOST_TEST
#include <cr_section_macros.h>
#include "modsSdram.h"

#include "modsTime.h"
#include "fileManager.h"
#include "mtPadsBacklight.h"
#include "mtSequencer.h"
#include "mtStructs.h"
#endif

namespace mods
{
namespace visualizer
{

// name: lowest, highest, and where the seed puts the project's own value. The order is Param's,
// and the seed draws them in this order (as the Python model does).
const Range kRanges[kParams] = {
    { 0.18f, 0.55f, 0.24f, 0.38f },   // scale
    { 0.30f, 2.50f, 0.80f, 1.50f },   // warp
    { 0.20f, 0.85f, 0.40f, 0.58f },   // density
    { 0.20f, 0.80f, 0.50f, 0.65f },   // soft
    { 0.02f, 0.25f, 0.04f, 0.07f },   // speed
    { 0.01f, 0.12f, 0.02f, 0.035f },  // boil
};

bool owned = false;

#ifndef MT_HOST_TEST
namespace
{
// The pads held down, a bit each. In .bss (zero at boot), as a pad can be pressed before init.
uint64_t heldPads = 0;
} // namespace
#endif

namespace
{

constexpr float kTwoPi = 6.28318531f;
constexpr float kSmokeShare = 0.75f;  // the smoke's brightest: 3/4 of the pads brightness
constexpr float kHaze = 0.05f;        // the thinnest smoke still glows a little
constexpr float kFollowS = 5.0f;      // a parameter follows its target
constexpr float kRelaxS = 40.0f;      // a target goes back to the project's own value
constexpr float kEnergyS = 8.0f;      // the steps' energy dies away
constexpr float kFadeInS = 1.5f;
constexpr float kFadeOutS = 1.0f;

struct Rng
{
    uint32_t s;

    uint32_t next()
    {
        uint32_t x = s;
        x ^= x << 13;
        x ^= x >> 17;
        x ^= x << 5;
        s = x;
        return x;
    }

    float unit() { return static_cast<float>(next() >> 8) * (1.0f / 16777216.0f); }
};

inline float clampf(float x, float lo, float hi)
{
    return x < lo ? lo : (x > hi ? hi : x);
}

inline float smoothstep(float e0, float e1, float x)
{
    const float t = clampf((x - e0) / (e1 - e0), 0.0f, 1.0f);
    return t * t * (3.0f - 2.0f * t);
}

// The integer part rounded down, without floorf (-fno-builtin makes it a call).
inline int floorInt(float x)
{
    int i = static_cast<int>(x);
    return (x < static_cast<float>(i)) ? i - 1 : i;
}

float noise(const Model& m, float x, float y)
{
    const int xi = floorInt(x), yi = floorInt(y);
    float fx = x - static_cast<float>(xi), fy = y - static_cast<float>(yi);
    fx = fx * fx * (3.0f - 2.0f * fx);
    fy = fy * fy * (3.0f - 2.0f * fy);
    const uint8_t* l = m.lattice;
    const int x0 = xi & 15, x1 = (xi + 1) & 15, y0 = (yi & 15) << 4, y1 = ((yi + 1) & 15) << 4;
    const float a00 = l[y0 | x0], a10 = l[y0 | x1], a01 = l[y1 | x0], a11 = l[y1 | x1];
    const float a = a00 + (a10 - a00) * fx;
    const float b = a01 + (a11 - a01) * fx;
    return (a + (b - a) * fy) * (1.0f / 255.0f);
}

inline float fbm(const Model& m, float x, float y)
{
    return 0.65f * noise(m, x, y) + 0.35f * noise(m, 2.03f * x + 5.2f, 2.03f * y + 1.3f);
}

} // namespace

uint32_t seedOf(const char* name)
{
    uint32_t h = 0x811C9DC5u;
    for (const char* p = name; p != nullptr && *p != 0; p++)
    {
        h = (h ^ static_cast<uint8_t>(*p)) * 0x01000193u;
    }
    return h;
}

void reset(Model& m, uint32_t seed)
{
    Rng rng{ seed != 0 ? seed : 0x9E3779B9u };
    for (uint8_t& b : m.lattice)
    {
        b = static_cast<uint8_t>(rng.next() & 0xFFu);
    }
    m.o1x = rng.unit() * 16.0f;
    m.o1y = rng.unit() * 16.0f;
    m.o2x = rng.unit() * 16.0f;
    m.o2y = rng.unit() * 16.0f;
    for (int k = 0; k < kParams; k++)
    {
        const Range& r = kRanges[k];
        m.base[k] = r.baseLo + (r.baseHi - r.baseLo) * rng.unit();
        m.cur[k] = m.tgt[k] = m.base[k];
    }
    m.baseAngle = rng.unit() * kTwoPi;
    m.angle = m.angleTgt = m.baseAngle;
    m.driftX = m.driftY = m.churn = 0.0f;
    m.energy = 0.0f;
    m.gain = 0.0f;
    m.fadingOut = false;
    memset(m.sent, 0, sizeof(m.sent));
}

void step(Model& m, int pos, int length, int note, int fx1, int fx2)
{
    m.energy += 0.12f;
    m.angleTgt = m.baseAngle +
                 0.6f * sinf(kTwoPi * static_cast<float>(pos) / static_cast<float>(length > 1 ? length : 1));
    if (note >= 0)
    {
        const float want = 0.18f + (0.55f - 0.18f) * clampf((static_cast<float>(note) - 24.0f) / 72.0f, 0.0f, 1.0f);
        m.tgt[kScale] += (want - m.tgt[kScale]) * 0.08f;
    }
    if (fx1 >= 0)
    {
        const float want = 0.30f + 2.20f * static_cast<float>(fx1 < 100 ? fx1 : 100) / 100.0f;
        m.tgt[kWarp] += (want - m.tgt[kWarp]) * 0.10f;
    }
    if (fx2 >= 0)
    {
        const float want = 0.80f - 0.60f * static_cast<float>(fx2 < 100 ? fx2 : 100) / 100.0f;
        m.tgt[kSoft] += (want - m.tgt[kSoft]) * 0.10f;
    }
}

void advance(Model& m, float dt)
{
    dt = clampf(dt, 0.0f, 0.1f);
    m.energy -= m.energy * dt / kEnergyS;
    const float e = m.energy / (1.0f + m.energy);
    for (int k = 0; k < kParams; k++)
    {
        m.tgt[k] += (m.base[k] - m.tgt[k]) * dt / kRelaxS;
    }
    m.tgt[kDensity] += (m.base[kDensity] + 0.25f * e - m.tgt[kDensity]) * dt / kRelaxS * 4.0f;
    m.tgt[kSpeed] = m.base[kSpeed] * (1.0f + 2.0f * e);
    m.tgt[kBoil] = m.base[kBoil] * (1.0f + 2.0f * e);
    for (int k = 0; k < kParams; k++)
    {
        m.tgt[k] = clampf(m.tgt[k], kRanges[k].lo, kRanges[k].hi);
        m.cur[k] += (m.tgt[k] - m.cur[k]) * dt / kFollowS;
    }
    m.angleTgt += (m.baseAngle - m.angleTgt) * dt / kRelaxS;
    m.angle += (m.angleTgt - m.angle) * dt / kFollowS;
    m.driftX += cosf(m.angle) * m.cur[kSpeed] * dt;
    m.driftY += sinf(m.angle) * m.cur[kSpeed] * dt;
    m.churn += m.cur[kBoil] * dt;
    // Far from the origin a float loses the fraction the noise needs; the lattice wraps every 16
    // cells, so taking 16s off changes nothing.
    if (m.driftX > 4096.0f || m.driftX < -4096.0f)
        m.driftX = 0.0f;
    if (m.driftY > 4096.0f || m.driftY < -4096.0f)
        m.driftY = 0.0f;
    if (m.churn > 4096.0f)
        m.churn = 0.0f;
    m.gain = m.fadingOut ? clampf(m.gain - dt / kFadeOutS, 0.0f, 1.0f) : clampf(m.gain + dt / kFadeInS, 0.0f, 1.0f);
}

void frame(Model& m, uint8_t top, uint8_t* levels)
{
    if (top > kLevelMax)
    {
        top = kLevelMax;
    }
    const float* c = m.cur;
    const float lo = 0.78f - 0.5f * c[kDensity] - c[kSoft] * 0.5f;
    const float hi = lo + c[kSoft];
    const float scale = m.gain * static_cast<float>(top) * kSmokeShare;
    const float warp = c[kWarp] * 2.0f;
    for (uint8_t p = 0; p < kPads; p++)
    {
        const float x = static_cast<float>(p % kPadCols) * c[kScale];
        const float y = static_cast<float>(p / kPadCols) * c[kScale];
        const float q1 = fbm(m, x + m.o1x + m.churn, y + m.o1y);
        const float q2 = fbm(m, x + m.o2x, y + m.o2y - m.churn);
        const float v = fbm(m, x + warp * (q1 - 0.5f) + m.driftX, y + warp * (q2 - 0.5f) + m.driftY);
        const float lit = kHaze + (1.0f - kHaze) * smoothstep(lo, hi, v);
        const int want = static_cast<int>(lit * scale + 0.5f);
        const int prev = m.sent[p];
        const int level = want > prev ? prev + 1 : (want < prev ? prev - 1 : prev);
        m.sent[p] = static_cast<uint8_t>(level);
        levels[p] = static_cast<uint8_t>(level);
    }
}

#ifndef MT_HOST_TEST

namespace
{

constexpr uint8_t kPwmSlots = 144;           // the LED chip's PWM bytes: pad + pad / 12 * 4
constexpr uint32_t kCheckMs = 1000;          // CE's register check, once a second while it shows

// In SDRAM: main-loop state. Startup doesn't zero it, so init does. `owned` (in .bss) guards
// everything the LED driver reads from here.
struct State
{
    Model model;
    uint8_t written[kPads];          // the level each pad was last given (0xFF: none yet)
    uint8_t dirty[kPwmSlots / 8];    // PWM slots changed since the last flush
    int16_t lastPos[kAllTracks];     // each track's play position last seen (-1: none)
    uint32_t lastFrameMs;
    uint32_t lastCheckMs;
    bool visualOn;                   // Shift + Pattern or the Visual button; Off when a project opens
    bool wasPlaying;
    bool takeStarted;                // Stop -> Play seen: the next frame starts from the seed
    bool needFull;                   // the next flush is CE's own (it sends the enables too)
};

MT_SDRAM(State) state;

void markDirty(uint8_t pad)
{
    const uint8_t slot = static_cast<uint8_t>(pad + pad / kPadCols * 4);
    state.dirty[slot >> 3] |= static_cast<uint8_t>(1u << (slot & 7));
}

// One pad, if its level changed. Every pad stays enabled while it shows: dark is level 0.
void put(uint8_t pad, uint8_t level)
{
    if (state.written[pad] == level)
    {
        return;
    }
    state.written[pad] = level;
    padsBacklight.mtSetLed(pad, true, level);
    markDirty(pad);
}

void show()
{
    owned = true;
    state.needFull = true; // the first flush enables every pad: CE's flush sends it all
    state.model.fadingOut = false;
    memset(state.written, 0xFF, sizeof(state.written));
    memset(state.dirty, 0, sizeof(state.dirty));
    for (int16_t& pos : state.lastPos)
    {
        pos = -1; // the first frame only notes where each track is
    }
    state.lastFrameMs = nowMs() - kFrameMs;
    state.lastCheckMs = nowMs();
    // From dark: the fade starts again, the smoke carries on where it was.
    state.model.gain = 0.0f;
    memset(state.model.sent, 0, sizeof(state.model.sent));
}

// A held pad's level: CE's, the pads brightness set in Config.
uint8_t heldLevel()
{
    const uint8_t level = mtConfig.values.padsLightFront;
    return level > kLevelMax ? kLevelMax : level;
}

void startTake()
{
    reset(state.model, seedOf(newFileManager.getCurrentProjectName()));
}

// The tracks that moved to a step since the last frame: one event each, if the step has a note or
// an FX. Only reads: the positions and the pattern belong to the sequencer.
void readSteps()
{
    Sequencer::strPattern* pattern = sequencer.getPatternToUI();
    if (pattern == nullptr)
    {
        return;
    }
    const uint8_t sampleTracks = getProjectActiveSampleTracks();
    const uint8_t midiTracks = getProjectActiveMidiTracks();
    for (uint8_t t = 0; t < kAllTracks; t++)
    {
        const bool used = t < kSampleTracks ? t < sampleTracks : (t - kSampleTracks) < midiTracks;
        if (!used)
        {
            continue;
        }
        const int16_t pos = sequencer.ptrPlayer->track[t].actual_pos;
        const int16_t last = state.lastPos[t];
        state.lastPos[t] = pos;
        if (last < 0 || pos == last || pos < 0 || pos > Sequencer::MAXSTEP)
        {
            continue;
        }
        const bool muted = t < kSampleTracks ? mtProject.values.trackMute[t] != 0
                                             : mtProject.values.midiTrackMute[t - kSampleTracks] != 0;
        if (muted)
        {
            continue;
        }
        const auto& s = pattern->track[t].step[pos];
        const int note = s.note >= 0 ? s.note : -1;
        const int fx1 = s.fx[0].type != Sequencer::strFxConsts::FX_TYPE_NONE ? s.fx[0].value : -1;
        const int fx2 = s.fx[1].type != Sequencer::strFxConsts::FX_TYPE_NONE ? s.fx[1].value : -1;
        if (note < 0 && fx1 < 0 && fx2 < 0)
        {
            continue;
        }
        step(state.model, pos, pattern->track[t].length + 1, note, fx1, fx2);
    }
}

void drawFrame(bool playing)
{
    const uint32_t now = nowMs();
    const uint32_t elapsed = now - state.lastFrameMs;
    if (elapsed < kFrameMs)
    {
        return;
    }
    state.lastFrameMs = now;
    if (playing)
    {
        readSteps();
    }
    advance(state.model, static_cast<float>(elapsed) * 0.001f);
    uint8_t smoke[kPads];
    frame(state.model, mtConfig.values.padsLightFront, smoke);
    // Only the smoke and the pads held down: CE's own pad lights (the playing note, instrument or FX)
    // stay in its layers for when the smoke hides, as on 1.2.0.
    const uint8_t pressed = heldLevel();
    for (uint8_t p = 0; p < kPads; p++)
    {
        put(p, ((heldPads >> p) & 1u) != 0 ? pressed : smoke[p]);
    }
}

} // namespace

void init()
{
    memset(&state, 0, sizeof(state)); // Visual Off
    owned = false;
}

void apply()
{
    hide();
    state.visualOn = false; // a mode you turn on: Shift + Pattern, or the Visual button
    state.takeStarted = true;
}

void tick()
{
    const bool playing = sequencer.isPlay();
    if (playing && !state.wasPlaying)
    {
        state.takeStarted = true;
    }
    state.wasPlaying = playing;
}

void hide()
{
    if (!owned)
    {
        return;
    }
    owned = false; // CE's pad writes go through again, and the next flush is CE's
    for (uint8_t p = 0; p < kPads; p++)
    {
        const uint8_t level = padsBacklight.mtLevel(p);
        padsBacklight.mtSetLed(p, level != 0, level);
    }
}

void patternUpdate(bool padsFree)
{
    if (!on(Mod::visualizer) || !state.visualOn || !padsFree)
    {
        hide();
        return;
    }
    const bool playing = sequencer.isPlay() && !sequencer.isPerformanceMode();
    if (playing && state.takeStarted)
    {
        state.takeStarted = false;
        startTake();
        if (owned)
        {
            show(); // from dark again, as at any Play
        }
    }
    if (!owned)
    {
        if (!playing)
        {
            return;
        }
        show();
    }
    state.model.fadingOut = !playing;
    drawFrame(playing);
    if (!playing && state.model.gain <= 0.0f)
    {
        hide(); // faded out after Stop
    }
}

void visualPressed()
{
    state.visualOn = !state.visualOn;
    if (!state.visualOn)
    {
        hide();
    }
}

const char* visualText()
{
    return state.visualOn ? "On" : "Off";
}

void padChange(uint8_t pad, bool pressed)
{
    if (pad >= kPads)
    {
        return;
    }
    const uint64_t bit = static_cast<uint64_t>(1) << pad;
    heldPads = pressed ? (heldPads | bit) : (heldPads & ~bit);
    if (owned)
    {
        put(pad, pressed ? heldLevel() : state.model.sent[pad]); // at once, not at the next frame
    }
}

#endif // MT_HOST_TEST

} // namespace visualizer
} // namespace mods

#ifndef MT_HOST_TEST

// ---- the LED driver's side (platforms/imx/3rdparty/Leds/LedsDriver.cpp, main loop) ---------------

extern "C"
{
    // How mtLED::update flushes: 0 CE's own flush, 1 the short flush (the page select and the
    // changed PWM bytes), 2 the short flush after CE's register check.
    int mtVisualizerFlushMode()
    {
        using namespace mods::visualizer;
        if (!owned || state.needFull)
        {
            return 0;
        }
        const uint32_t now = mods::nowMs();
        if (now - state.lastCheckMs >= kCheckMs)
        {
            state.lastCheckMs = now;
            return 2;
        }
        return 1;
    }

    // The changed PWM slots, a bit each (18 bytes); the driver clears them once sent.
    uint8_t* mtVisualizerDirty()
    {
        return mods::visualizer::state.dirty;
    }

    // After a flush. full: CE's own flush sent everything (the short flush may follow); otherwise a
    // short flush failed, and CE's flush recovers.
    void mtVisualizerFlushed(int full, int ok)
    {
        using namespace mods::visualizer;
        if (!owned)
        {
            return;
        }
        if (full && ok)
        {
            state.needFull = false;
            memset(state.dirty, 0, sizeof(state.dirty));
        }
        else if (!ok)
        {
            state.needFull = true;
        }
    }
}

#endif // MT_HOST_TEST

#endif // MT_HAS_VISUALIZER
