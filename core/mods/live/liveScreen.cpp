// Modular-Trackular mods. SPDX-License-Identifier: GPL-3.0-or-later WITH additional permissions
// (see core/mods/live/engine/ADDITIONAL-PERMISSION)
//
// A screen of its own (a CE module) and not a page over the Pattern screen, as Arp Fill is: nothing of the pattern
// shows here, CE's own code then gives every other screen button its usual work, and the Pattern screen's popups,
// pads and edit keys can't get at it. CE deletes a screen's controls when it is left: they are made on each entry.
//
// Main loop only. The rows are read into Shown ten times a second and drawn again only when something in it changed.

#include "liveScreen.h"

#if MT_HAS_LIVE && !defined(MT_HOST_TEST)

#include <cstdio>
#include <cstring>

#include "FT812.h"
#include "Platform.h"
#include "Tracker.h"
#include "core/interface.h"
#include "core/interfaceDefs.h"
#include "core/interfacePopups.h"
#include "core/songTimer.h"
#include "core/titleBar.h"
#include "display.h"
#include "displayControls.h"
#include "fileManager.h"
#include "live.h"
#include "liveMemory.h"
#include "livePort.h"
#include "modsSdram.h"
#include "mtPadsBacklight.h"
#include "mtSequencer.h"
#include "mtStructs.h"
#include "patternEditor/patternEditor.h"

namespace mods
{
namespace live
{
namespace screen
{

namespace
{

constexpr int kRows = tc::kSlots;
constexpr int kRowsInColumn = kRows / 2;
constexpr uint32_t kRefreshMs = 100;

// fonts[] (display.cpp)
constexpr uint8_t kFont14 = 0;
constexpr uint8_t kFont17 = 1;
constexpr uint8_t kFont14Bold = 2;
constexpr uint8_t kFont17Bold = 3;
constexpr uint8_t kFont12 = 4;

constexpr int16_t kTop = 29;      // under the title bar's line
constexpr int16_t kPanelH = 394;
constexpr int16_t kRowTop = 56;   // the first row's middle
constexpr int16_t kRowH = 47;
constexpr int16_t kNameX = 13;    // in the panel
constexpr int16_t kStateX = 58;
constexpr int16_t kRowTextW = 228; // from kStateX to the end of the line under the row
constexpr int16_t kSideX = 614;
constexpr int16_t kSideRight = 786;

struct Panel
{
    int16_t x, w;
};
constexpr Panel kPanels[3] = { { 1, 297 }, { 301, 297 }, { 601, 198 } };

enum class Row : uint8_t
{
    empty,
    waiting,
    playing,
    muted,
    failed,
    noTrack,
    kCount
};
const char* const kRowTexts[static_cast<int>(Row::kCount)] = { "empty", "waiting", "playing",
                                                               "muted", "failed",  "no track" };

struct Shown // compared as bytes: cleared whole before it is filled
{
    Row row[kRows];
    char source[kRows][40]; // "1. Kick", "Synth 1 (ACD)"; "" = nothing played yet
    char tempo[16], memory[8], load[8];
    bool on, editor, playing;
};

struct ScreenState // set in initDisplayControls() and start()
{
    Shown shown;
    Shown next;
    uint32_t readMs;
    hControl view, bottom, label[8];
    alignas(strLabelData) uint8_t line[sizeof(strLabelData)]; // it has default values: not for SDRAM as it is
};
MT_SDRAM(ScreenState) st;

uint32_t nowMs()
{
    return Tracker::getInstance()->getPlatform()->getTimer()->millis();
}

// -- what to show --

Row rowOf(const Parts* parts, int slot)
{
    if (slot >= getProjectMaxTracks())
    {
        return Row::noTrack;
    }
    if (parts == nullptr)
    {
        return Row::empty;
    }
    const tl::SlotStatus s = parts->runtime.status(slot);
    if (s.err[0] != '\0')
    {
        return Row::failed;
    }
    if (s.state == tl::SlotStatus::Stopped)
    {
        return Row::empty;
    }
    if (s.muted || sequencer.trackMutedForMods(static_cast<uint8_t>(slot)))
    {
        return Row::muted;
    }
    // while the Tracker is stopped every pattern waits for Play
    return s.state == tl::SlotStatus::Playing && sequencer.isPlay() ? Row::playing : Row::waiting;
}

void sourceName(char* out, size_t size, const Host& host, uint8_t source)
{
    if (source == Host::kNoSource || source >= Host::kFirstSynth + kSynthInstrumentsCount)
    {
        return;
    }
    if (source >= Host::kFirstSynth)
    {
        // as CE's title bar has it (Synth::getSynthName, whose std::string takes the heap for a name of 16 characters
        // or more), from the host's copy of the project's synths
        const int part = source - Host::kFirstSynth;
        const tl::SynthState& synth = host.synth(part);
        snprintf(out, size, "Synth %d (%s)", part + 1, synth.loaded ? synth.engine : "Off");
        return;
    }
    const int i = source - Host::kFirstSample;
    snprintf(out, size, "%d. %.*s", i + 1, static_cast<int>(sizeof(mtProject.instrument[i].sample.file_name)),
             mtProject.instrument[i].sample.file_name);
}

void read(Shown& s)
{
    memset(&s, 0, sizeof(s));
    s.on = state() == State::on;
    const Parts* parts = s.on ? memory::parts() : nullptr;
    for (int i = 0; i < kRows; i++)
    {
        s.row[i] = rowOf(parts, i);
        if (parts != nullptr && s.row[i] != Row::empty && s.row[i] != Row::noTrack)
        {
            sourceName(s.source[i], sizeof(s.source[i]), parts->host, parts->host.lastSource(i));
        }
    }
    s.editor = port::hostConnected();
    s.playing = sequencer.isPlay();
    const int tenths = static_cast<int>(sequencer.getCurrentTempo() * 10.0f + 0.5f);
    snprintf(s.tempo, sizeof(s.tempo), "%d.%d BPM", tenths / 10, tenths % 10);
    if (parts != nullptr)
    {
        snprintf(s.memory, sizeof(s.memory), "%d%%", parts->usage.memoryPercent());
        snprintf(s.load, sizeof(s.load), "%d%%", parts->usage.loadPercent());
    }
    else
    {
        strcpy(s.memory, "--");
        strcpy(s.load, "--");
    }
}

// -- the drawing: plain display-list words, counted in test_live.py's screen section --

void rect(int16_t x, int16_t y, int16_t w, int16_t h)
{
    API_VERTEX2F(x, y);
    API_VERTEX2F(x + w - 1, y + h - 1);
}

void drawText(int16_t x, int16_t y, uint8_t font, uint32_t color, const char* s, uint16_t options = 0, int16_t width = 0)
{
    uint32_t length = 0; // 0: all of it
    if (width != 0)
    {
        length = getMaxTextLengthThatFitSpecificWidth(&fonts[font], s, width);
    }
    API_COLOR(color);
    API_CMD_TEXT(x, y, fonts[font].handle, OPT_CENTERY | options, s, length);
}

class cLiveView : public cDisplayControl
{
  public:
    explicit cLiveView(strControlProperties* properties)
      : cDisplayControl(controlIdSimpleBox, 1)
    {
        style = properties->style;
    }
    void setStyle(uint32_t s) override { style = s; }
    void setText(const char* t) override { text = t; }
    void setValue(int v) override { value = v; }
    void setColors(const uint32_t* c) override { colors = c; }
    void setData(void*) override {}

    void update() override
    {
        panels();
        rows();
        side();
    }

  private:
    static constexpr uint32_t kGrey90 = 0x909090; // muted: readable on a light theme too

    static void panels()
    {
        const Theme& theme = display.getTheme();
        const uint32_t back = theme.blankSpaceCoverLabelColors[1];
        API_LINE_WIDTH(16);
        API_COLOR(back);
        API_BEGIN(RECTS);
        for (const Panel& p : kPanels)
        {
            rect(p.x, kTop, p.w, kPanelH);
        }
        API_END();
        if (theme.bottomScreenShadow > 0) // as cLabel's controlStyleBottomShadow
        {
            constexpr int16_t y = kTop + kPanelH - 10;
            API_BLEND_FUNC(SRC_ALPHA, ZERO);
            for (const Panel& p : kPanels)
            {
                API_SAVE_CONTEXT();
                API_SCISSOR_XY(p.x, y);
                API_SCISSOR_SIZE(p.w, 12);
                API_CMD_GRADIENT(0, y, back, 0, y + 12, 0x0);
                API_RESTORE_CONTEXT();
            }
            API_BLEND_FUNC(SRC_ALPHA, ONE_MINUS_SRC_ALPHA);
        }
        API_COLOR(theme.patternTrackerColors[12]); // the lines between the rows
        API_BEGIN(RECTS);
        for (int i = 0; i < kRows; i++)
        {
            if (i % kRowsInColumn != kRowsInColumn - 1)
            {
                rect(kPanels[i / kRowsInColumn].x + 10, rowMiddle(i) + 23, 277, 1);
            }
        }
        API_END();
    }

    static int16_t rowMiddle(int i) { return static_cast<int16_t>(kRowTop + kRowH * (i % kRowsInColumn)); }

    static uint32_t rowColor(Row r)
    {
        const Theme& theme = display.getTheme();
        switch (r)
        {
        case Row::waiting: return theme.yellow;
        case Row::playing: return theme.green;
        case Row::muted: return kGrey90;
        case Row::failed: return theme.red;
        default: return theme.inactiveLabelsColors[3];
        }
    }

    static void rows()
    {
        const Shown& s = st.shown;
        const uint32_t bright = display.getTheme().activeLabelsColors[3];
        for (int i = 0; i < kRows; i++)
        {
            const bool used = s.row[i] != Row::empty && s.row[i] != Row::noTrack;
            const int16_t x = kPanels[i / kRowsInColumn].x;
            const int16_t y = rowMiddle(i);
            const bool two = s.source[i][0] != '\0';
            char name[4];
            snprintf(name, sizeof(name), "d%d", i + 1);
            drawText(x + kNameX, y, kFont17Bold, used ? bright : rowColor(s.row[i]), name);
            drawText(x + kStateX, two ? y - 9 : y, kFont14Bold, rowColor(s.row[i]), kRowTexts[static_cast<int>(s.row[i])]);
            if (two)
            {
                drawText(x + kStateX, y + 10, kFont14, bright, s.source[i], 0, kRowTextW);
            }
        }
    }

    static void side()
    {
        const Shown& s = st.shown;
        const Theme& theme = display.getTheme();
        const uint32_t bright = theme.activeLabelsColors[3];
        const uint32_t grey = theme.activeLabelsColors[0];
        drawText(kSideX, 50, kFont14Bold, s.editor ? theme.green : grey, s.editor ? "Editor connected" : "No editor");
        drawText(kSideX, 92, kFont14Bold, grey, "Tempo");
        drawText(kSideX, 114, kFont17, bright, s.tempo);
        if (s.playing) // a triangle, as lines one pixel wide: plain words
        {
            API_BEGIN(RECTS);
            for (int16_t i = 0; i < 8; i++)
            {
                rect(static_cast<int16_t>(768 + 2 * i), static_cast<int16_t>(106 + i), 2, static_cast<int16_t>(17 - 2 * i));
            }
            API_END();
        }
        else
        {
            API_BEGIN(RECTS);
            rect(768, 107, 14, 14);
            API_END();
        }
        drawText(kSideX, 378, kFont12, grey, "Memory");
        drawText(kSideRight, 378, kFont12, grey, s.memory, OPT_RIGHTX);
        drawText(kSideX, 398, kFont12, grey, "Load");
        drawText(kSideRight, 398, kFont12, grey, s.load, OPT_RIGHTX);
    }

};

// -- the screen --

class cLiveScreen final : public ModuleBase
{
  public:
    void update() override;
    void start(uint32_t options) override;
    void stop() override;
    void initDisplayControls() override;
    void destroyDisplayControls() override {}

    void leave(uint8_t button);
};

cLiveScreen liveScreen; // DTCM, 8 B: CE keeps every screen's object there

void switchModule(uint8_t button)
{
    liveScreen.leave(button);
}

void back()
{
    liveScreen.leave(interfaceButtonPattern);
}

void showLive()
{
    display.setControlText2(st.label[0], st.shown.on ? "On" : "Off");
    display.refreshControl(st.label[0]);
}

void toggleLive()
{
    const bool on = state() != State::on;
    if (!setLive(on))
    {
        if (state() == State::failed)
        {
            mtPopups.show(0, "Live mode has stopped:", "switch the Tracker off and on");
        }
        else
        {
            mtPopups.show(0, "Can't turn Live on now");
        }
    }
    st.readMs = nowMs() - kRefreshMs; // shown at once
}

// As the other screens' Play button
void play()
{
    if (sequencer.getSeqState() != Sequencer::SEQ_STATE_STOP)
    {
        sequencer.stop();
    }
    else if (ModuleBase::buttons->isButtonPressed(interfaceButtonShift))
    {
        sequencer.playSong();
    }
    else
    {
        sequencer.playPattern();
    }
}

void cLiveScreen::leave(uint8_t button)
{
    eventFunct(eventSwitchModule, this, &button, nullptr);
}

void cLiveScreen::initDisplayControls()
{
    memset(&st, 0, sizeof(st));
    read(st.shown);
    st.readMs = nowMs();

    const Theme& theme = display.getTheme();
    strLabelData line{};
    line.line.x1 = static_cast<uint16_t>(-40); // the Pattern screen's labelDataGreen
    line.line.y1 = 50;
    line.line.x2 = 40;
    line.line.y2 = 50;
    line.line.color = theme.green;
    memcpy(st.line, &line, sizeof(line));

    strControlProperties prop{};
    for (int i = 0; i < 8; i++)
    {
        prop.colors = theme.activeButtonLabelsColors;
        prop.text = "";
        prop.style = controlStyleShow | controlStyleCenterX | controlStyleCenterY | controlStyleFont3;
        prop.x = (800 / 8) * i + (800 / 16);
        prop.y = 424;
        prop.w = 800 / 8 - 6;
        prop.h = 55;
        prop.value = 0;
        prop.data = nullptr;
        if (i == 0 || i == 7) // the only buttons
        {
            st.label[i] = display.createControl<cLabel>(&prop);
        }
    }

    strControlProperties back{};
    back.style = controlStyleShow;
    back.colors = theme.bottomButtonsBgColors;
    back.value = (1 << 1) | (1 << 7); // a line right of Live and one left of Back
    back.x = 0;
    back.w = 800;
    back.y = 425;
    back.h = 54;
    st.bottom = display.createControl<cBgLabel>(&back);

    strControlProperties view{};
    view.style = controlStyleShow;
    view.w = 800;
    view.h = 480;
    st.view = display.createControl<cLiveView>(&view);
}

void cLiveScreen::start(uint32_t)
{
    moduleRefresh = 1;
    songTimer.hide();
    padsBacklight.clearGlobalPads(1, 1, 1);

    for (const uint8_t b : { interfaceButtonPerformance, interfaceButtonParams, interfaceButtonFile, interfaceButtonConfig,
                             interfaceButtonMaster, interfaceButtonSamplePlay, interfaceButtonSampleEdit,
                             interfaceButtonSampleRec, interfaceButtonSampleLoad, interfaceButtonSong,
                             interfaceButtonPattern, interfaceButtonGame })
    {
        ip->setButtonObj(b, buttonPress, switchModule);
    }
    ip->setButtonObj(interfaceButtonPlay, buttonPress, play);
    ip->setButtonObj(interfaceButton0, buttonPress, toggleLive);
    ip->setButtonObj(interfaceButton7, buttonPress, back);

    titleBar->show();
    titleBar->showRightLabel(false);
    titleBar->setTitle("Live mode");

    const Theme& theme = display.getTheme();
    display.setControlText(st.label[0], "Live");
    display.setControlValue(st.label[0], 1); // the second line is drawn (label.cpp)
    display.setControlColors(st.label[0], theme.activeLabelsColors);
    display.setControlData(st.label[0], st.line);
    display.setControlStyle(st.label[0], controlStyleShow | controlStyleCenterX | controlStyleCenterY | controlStyleFont3 |
                                           (theme.patternEditorBottomButtonsLines ? controlStyleSpecialFx : 0));
    display.setControlStyle2(st.label[0], controlStyleCenterX | controlStyleCenterY | controlStyleFont2);
    showLive();
    display.setControlText(st.label[7], "Back");
    display.refreshControl(st.label[7]);
    display.refreshControl(st.bottom);
    display.refreshControl(st.view);
    display.synchronizeRefresh();
}

void cLiveScreen::stop()
{
    moduleRefresh = 0;
}

void cLiveScreen::update()
{
    if (!liveOn()) // come back to from Config, where the switch was turned Off: Live mode has no screen then
    {
        back();
        return;
    }
    const uint32_t now = nowMs();
    if (now - st.readMs < kRefreshMs)
    {
        return;
    }
    st.readMs = now;
    read(st.next);
    if (memcmp(&st.next, &st.shown, sizeof(Shown)) == 0)
    {
        return;
    }
    memcpy(&st.shown, &st.next, sizeof(Shown));
    showLive();
    display.refreshControl(st.view);
    display.synchronizeRefresh();
}

} // namespace

void open()
{
    newFileManager.saveWorkspacePatternNow(mtProject.values.actualPattern);
    mtInterface.deactivateModule(&patternEditor);
    mtInterface.activateModule(&liveScreen, 0);
}

} // namespace screen
} // namespace live
} // namespace mods

#endif // MT_HAS_LIVE && !MT_HOST_TEST
