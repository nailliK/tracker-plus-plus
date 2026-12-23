#include "configEditor/configMenu.h"
#include "configEditor/configEditor.h"

#include "configEditor/configMenuActions.h"
#include "ThemeManager.h"

#include "infoViewer/infoViewerDefs.h"

#include "polyassert.h"
#include "colorsong.h" // MT:
#include "humanize.h" // MT:
#include "masterfx.h" // MT:
#include "mods.h"     // MT:
#include "pnemqol.h"  // MT:
#include "arpfill.h"  // MT:
#include "acidfill.h" // MT:
#include "wr2.h"      // MT:
#include "swing.h"    // MT:

#include <array>

#ifdef TRACKER_MINI
#include "core/interface.h"
#include "core/interfaceMenuPopup.h"
#endif

// clang-format off

// baza baz
cMenuGroup menuBase(menuBase, 0);
//=====================================================================================================================================
//=====================================================================================================================================
//=====================================================================================================================================
//=====================================================================================================================================
//=====================================================================================================================================

// grupy glowne

cMenuGroup menuProject(menuBase, "Project Settings");
cMenuGroup menuGeneral(menuBase, "General");
cMenuGroup menuMidi(menuBase, "MIDI");

cMenuGroup menuUsb(menuBase, "USB");

cMenuGroup menuMetro(menuBase, "Metronome");
cMenuGroup menuFirmware(menuBase, "Firmware");

#if MT_MODS // MT: Config -> Mods, one Off/On item per mod after the count
cMenuGroup menuMods(menuBase, "Mods");
#endif

#ifdef TRACKER_MINI
cMenuGroup menuFunctionButtons(menuBase, "Fn buttons binding");
#endif

cMenuGroup menuCredits(menuBase, "Info");

// elementy/////////

// project settings
const strItemTypeListValues setupPatternDiv{ &mtProject.values.patternDiv, 0, 15, 1, 1 };
const strItemTypeListText setupPerfSource{ &mtConfig.general.performanceSource, 2, performanceSourceTexts };
const strItemTypeListTextWithAction setupPadsScale{ &mtProject.values.padBoardScale, 39, scaleNames, setPadBoardValues };
const strItemTypeListTextWithAction setupPadsRootNote{ &mtProject.values.padBoardRootNote,  37,  &allNotes[12], setPadBoardValues };
const strItemTypeListTextWithAction setupPadsLayout{ &mtProject.values.padBoardNoteOffset, 12, padsLayoutTexts, setPadBoardValues };
const strItemTypeListTextWithAction setupAntialiasing{ &mtProject.values.antialiasingEnable, 2, onOffStateTexts, setAntialiasingEnable };
const strItemTypeListTextWithAction setupLimiterMode{ &mtProject.values.limiterMode, 2, limiterModeTexts, setLimiterMode };
const strItemTypeListTextWithAction setupSendsMode{ &mtProject.values.sendsMode, 2, sendsModeTexts, setSendsMode };
const strItemTypeListTextWithAction setupHeadroomMode{ &mtProject.values.isHeadroomEnabled, 2, onOffStateTexts, setHeadroomMode };
const strItemTypeListTextWithAction setupSnapToZeroMode{ &mtProject.values.isSnapToZeroEnabled, 2, onOffStateTexts, setSnapToZeroMode };
const strItemTypeListTextWithAction setupMaxTracks{ &mtProject.values.maxTracksMode, kMaxTracksModeCount, maxTracksTexts, setMaxTracks };

cMenuItem melPerformanceSource(menuProject, "Performance presets", perfPresDesc, menuTypeItemListText, &setupPerfSource);
cMenuItem melPatternDiv(menuProject, "Pattern divider", pattDivDesc, menuTypeItemListValues, &setupPatternDiv);
cMenuItem melPadsScale(menuProject, "Notes scale", scaleDesc,  menuTypeItemListTextWithAction, &setupPadsScale);
cMenuItem melPadsRootNote(menuProject,  "Root note", rootNoteDesc, menuTypeItemListTextWithAction,  &setupPadsRootNote);
cMenuItem melPadsLayout(menuProject, "Notes layout", padLayDesc, menuTypeItemListTextWithAction, &setupPadsLayout);
cMenuItem melAntialiasingEnable(menuProject, "Anti-aliasing", antialDesc, menuTypeItemListTextWithAction, &setupAntialiasing);
cMenuItem melLimiterMode(menuProject, "Limiter mode", limiterDesc, menuTypeItemListTextWithAction, &setupLimiterMode);
cMenuItem melSendsMode(menuProject, "Sends mode", sendsDesc,  menuTypeItemListTextWithAction, &setupSendsMode);
cMenuItem melHeadroomMode(menuProject, "Extra headroom", headroomDesc,  menuTypeItemListTextWithAction, &setupHeadroomMode);
cMenuItem melSnapToZeroMode(menuProject, "Snap to zero", snapToZeroDesc,  menuTypeItemListTextWithAction, &setupSnapToZeroMode);
cMenuItem melMaxTracks(menuProject, "Max tracks", maxTracksDesc, menuTypeItemListTextWithAction, &setupMaxTracks);

#if MT_MODS // MT: Project Settings -> Mods: one Off/On item per mod for this project, then where the defaults are
cMenuGroup menuProjectMods(menuProject, "Mods");

#if MT_HAS_ACIDFILL // MT: Project Settings -> Mods -> Acid Fill
const char projectAcidfillDesc[] = { "Acid Fill for this project: a Pattern screen button that fills the track or "
                                     "selection with a TimeSting-style acid line, previewed as you set it. " };
const strItemTypeListTextWithAction projectAcidfillSetup{
    &mods::switches[static_cast<size_t>(mods::Mod::acidfill)], 2, onOffStateTexts, mods::projectSwitchChanged };
cMenuItem melProjectAcidfill(menuProjectMods, "Acid Fill", projectAcidfillDesc, menuTypeItemListTextWithAction, &projectAcidfillSetup);
#endif

#if MT_HAS_ARPFILL
const char projectArpfillDesc[] = { "Arp Fill for this project: a button on the Pattern screen's third page "
                                    "that fills the track or selection with an arpeggio of a chord "
                                    "progression, previewed as you set it. " };
const strItemTypeListTextWithAction projectArpfillSetup{
    &mods::switches[static_cast<size_t>(mods::Mod::arpfill)], 2, onOffStateTexts, mods::projectSwitchChanged };
cMenuItem melProjectArpfill(menuProjectMods, "Arp Fill", projectArpfillDesc, menuTypeItemListTextWithAction, &projectArpfillSetup);
#endif

#if MT_HAS_COLORSONG
const char projectColorsongDesc[] = { "Color Song for this project: Song screen blocks are colored by their "
                                      "content, so the same material can be followed through the song. "
                                      "Same instruments, same hue. " };
const strItemTypeListTextWithAction projectColorsongSetup{
    &mods::switches[static_cast<size_t>(mods::Mod::colorsong)], 2, onOffStateTexts, mods::projectColorsongSwitchChanged };
cMenuItem melProjectColorsong(menuProjectMods, "Color Song", projectColorsongDesc, menuTypeItemListTextWithAction, &projectColorsongSetup);
#endif

#if MT_HAS_COPYPATTERN
const char projectCopypatternDesc[] = { "Copy to New for this project: a button on the Pattern screen's third "
                                        "page that copies the pattern, unsaved edits included, into the next "
                                        "empty pattern. You stay on your pattern. " };
const strItemTypeListTextWithAction projectCopypatternSetup{
    &mods::switches[static_cast<size_t>(mods::Mod::copypattern)], 2, onOffStateTexts, mods::projectSwitchChanged };
cMenuItem melProjectCopypattern(menuProjectMods, "Copy to New", projectCopypatternDesc, menuTypeItemListTextWithAction, &projectCopypatternSetup);
#endif

#if MT_HAS_SWING
const char projectSwingDesc[] = { "Global Swing for this project: every take and every pattern starts "
                                  "with the Swing amount. A Swing FX still changes it until the pattern "
                                  "starts again. " };
const strItemTypeListTextWithAction projectSwingSetup{
    &mods::switches[static_cast<size_t>(mods::Mod::swing)], 2, onOffStateTexts, mods::projectSwingSwitchChanged };
cMenuItem melProjectSwing(menuProjectMods, "Global Swing", projectSwingDesc, menuTypeItemListTextWithAction, &projectSwingSetup);
#endif

#if MT_HAS_HUMANIZE
const char projectHumanizeDesc[] = { "Humanize for this project: a button on the Pattern screen's third "
                                     "page that randomizes timing and level of the selected notes. " };
const strItemTypeListTextWithAction projectHumanizeSetup{
    &mods::switches[static_cast<size_t>(mods::Mod::humanize)], 2, onOffStateTexts, mods::projectSwitchChanged };
cMenuItem melProjectHumanize(menuProjectMods, "Humanize", projectHumanizeDesc, menuTypeItemListTextWithAction, &projectHumanizeSetup);
#endif

#if MT_HAS_LEGATO
const char projectLegatoDesc[] = { "Legato for this project: a Glide FX on a MIDI or synth note sends "
                                   "its note-on before the track's previous note-off, so a mono synth "
                                   "slides or keeps its envelopes going. " };
const strItemTypeListTextWithAction projectLegatoSetup{
    &mods::switches[static_cast<size_t>(mods::Mod::legato)], 2, onOffStateTexts, mods::projectSwitchChanged };
cMenuItem melProjectLegato(menuProjectMods, "Legato", projectLegatoDesc, menuTypeItemListTextWithAction, &projectLegatoSetup);
#endif

#if MT_HAS_MASTERFX
const char projectMasterfxDesc[] = { "Master FX for this project: other reverbs and delays, chosen on the "
                                     "Master screen or in Project Settings > Master FX. Off plays CE's own "
                                     "and keeps the choice. " };
const strItemTypeListTextWithAction projectMasterfxSetup{
    &mods::switches[static_cast<size_t>(mods::Mod::masterfx)], 2, onOffStateTexts, mods::projectMasterfxSwitchChanged };
cMenuItem melProjectMasterfx(menuProjectMods, "Master FX", projectMasterfxDesc, menuTypeItemListTextWithAction, &projectMasterfxSetup);
#endif

#if MT_HAS_RESAMPLE
const char projectResampleDesc[] = { "Resample for this project: Trk Audio and Trk Record in the Sample "
                                     "Recorder, so the tracker plays during a take and can be recorded "
                                     "with the Line In. Takes effect at the next visit. " };
const strItemTypeListTextWithAction projectResampleSetup{
    &mods::switches[static_cast<size_t>(mods::Mod::resample)], 2, onOffStateTexts, mods::projectSwitchChanged };
cMenuItem melProjectResample(menuProjectMods, "Resample", projectResampleDesc, menuTypeItemListTextWithAction, &projectResampleSetup);
#endif

#if MT_HAS_SLICETHRU
const char projectSlicethruDesc[] = { "Slice Loop for this project: Loop on the Sample Playback screen's "
                                      "second page for Slice and Beat Slice. A note plays to the sample's "
                                      "end, then loops the whole sample. Off keeps the setting. " };
const strItemTypeListTextWithAction projectSlicethruSetup{
    &mods::switches[static_cast<size_t>(mods::Mod::slicethru)], 2, onOffStateTexts, mods::projectSwitchChanged };
cMenuItem melProjectSlicethru(menuProjectMods, "Slice Loop", projectSlicethruDesc, menuTypeItemListTextWithAction, &projectSlicethruSetup);
#endif

#if MT_HAS_SONGLOOP
const char projectSongloopDesc[] = { "Song Loop for this project, by P-N-E-M: on the Song screen with Rec "
                                     "on, Shift + Down selects a block of positions and Play Selection "
                                     "repeats it. Continue Song plays on. " };
const strItemTypeListTextWithAction projectSongloopSetup{
    &mods::switches[static_cast<size_t>(mods::Mod::songloop)], 2, onOffStateTexts, mods::projectSongloopSwitchChanged };
cMenuItem melProjectSongloop(menuProjectMods, "Song Loop", projectSongloopDesc, menuTypeItemListTextWithAction, &projectSongloopSetup);
#endif

#if MT_HAS_SYNTHFX
const char projectSynthfxDesc[] = { "Synth FX for this project: the Synths effects, a Distortion then "
                                    "Chorus, Flanger or Phaser, on each synth part's output. Off "
                                    "bypasses them and keeps the settings. " };
const strItemTypeListTextWithAction projectSynthfxSetup{
    &mods::switches[static_cast<size_t>(mods::Mod::synthfx)], 2, onOffStateTexts, mods::projectSwitchChanged };
cMenuItem melProjectSynthfx(menuProjectMods, "Synth FX", projectSynthfxDesc, menuTypeItemListTextWithAction, &projectSynthfxSetup);
#endif

#if MT_HAS_SYNTHS
const char projectSynthsDesc[] = { "Synths for this project: WAVE (wavetable), PHASE (phase distortion) and DCO6 (virtual analog) "
                                   "in the synth model picker. Off hides them; a part already playing one "
                                   "keeps it. " };
const strItemTypeListTextWithAction projectSynthsSetup{
    &mods::switches[static_cast<size_t>(mods::Mod::synths)], 2, onOffStateTexts, mods::projectSwitchChanged };
cMenuItem melProjectSynths(menuProjectMods, "Synths", projectSynthsDesc, menuTypeItemListTextWithAction, &projectSynthsSetup);
#endif

#if MT_HAS_TRACKLEN
const char projectTracklenDesc[] = { "Variable Track Length for this project: hold Trk Len on the Pattern "
                                     "screen's third page and turn the encoder to give the cursor's track "
                                     "its own length. Off plays every track whole and keeps the lengths. " };
const strItemTypeListTextWithAction projectTracklenSetup{
    &mods::switches[static_cast<size_t>(mods::Mod::tracklen)], 2, onOffStateTexts, mods::projectSwitchChanged };
cMenuItem melProjectTracklen(menuProjectMods, "Track Length", projectTracklenDesc, menuTypeItemListTextWithAction, &projectTracklenSetup);
#endif

#if MT_HAS_VISUALIZER
const char projectVisualizerDesc[] = { "Visualizer for this project: while a pattern plays, the pads show "
                                       "slow drifting smoke. Shift + Pattern or the Visual button on the "
                                       "Pattern screen turns it on or off. It is off when the project opens. " };
const strItemTypeListTextWithAction projectVisualizerSetup{
    &mods::switches[static_cast<size_t>(mods::Mod::visualizer)], 2, onOffStateTexts, mods::projectSwitchChanged };
cMenuItem melProjectVisualizer(menuProjectMods, "Visualizer", projectVisualizerDesc, menuTypeItemListTextWithAction, &projectVisualizerSetup);
#endif

#if MT_HAS_WR2
const char projectWr2Desc[] = { "Weighted Random for this project: a third Sample Playback page for Beat "
                                "Slice groups. A note on a group's master plays one of its slices, "
                                "chosen by weight. Off keeps the groups. " };
const strItemTypeListTextWithAction projectWr2Setup{
    &mods::switches[static_cast<size_t>(mods::Mod::wr2)], 2, onOffStateTexts, mods::projectSwitchChanged };
cMenuItem melProjectWr2(menuProjectMods, "Weighted Random", projectWr2Desc, menuTypeItemListTextWithAction, &projectWr2Setup);
#endif

const strItemTypeLabel projectModsDefaultsSetup{ "Config > Mods" };
cMenuItem melProjectModsDefaults(menuProjectMods, "Defaults", nullptr, menuTypeItemLabel, &projectModsDefaultsSetup);

#if MT_HAS_SWING // MT: Project Settings -> Global Swing
cMenuGroup menuProjectSwing(menuProject, "Global Swing");
cMenuItem melSwingOn(menuProjectSwing, "Global swing", projectSwingDesc, menuTypeItemListTextWithAction, &projectSwingSetup);
const char swingAmountDesc[] = { "25 to 75, as the Swing FX: 50 is no swing, above 50 the off-beat steps "
                                 "come later. Used when Global swing is On. " };
const strItemTypeListValues swingAmountSetup{ &mods::swing::settings.amount, 0, 50, 1, 25 };
cMenuItem melSwingAmount(menuProjectSwing, "Swing amount", swingAmountDesc, menuTypeItemListValues, &swingAmountSetup);
#endif

#if MT_HAS_ARPFILL // MT: Project Settings -> Arp Fill
cMenuGroup menuProjectArpfill(menuProject, "Arp Fill");
const char arpfillBarDesc[] = { "The bar Arp Fill counts in: for N/bar and a chord's Steps. Metronome is "
                                "the metronome's bar (16 steps at 4/4). Used when Arp Fill is On in "
                                "Project Settings > Mods. " };
const strItemTypeListTextWithAction arpfillBarSetup{ &mods::arpfill::settings.barLength, mods::arpfill::kMaxBarLength + 1,
                                                     mods::arpfill::kBarLengthTexts, mods::projectSettingEdited };
cMenuItem melArpfillBar(menuProjectArpfill, "Bar length", arpfillBarDesc, menuTypeItemListTextWithAction, &arpfillBarSetup);
const char arpfillRestsDesc[] = { "Mute note: a rest or tie uses up its note, and the order goes on past it. "
                                  "Move note: the next note that plays takes it, so every note of the order "
                                  "plays. Used for the next fill. " };
const strItemTypeListTextWithAction arpfillRestsSetup{ &mods::arpfill::settings.rests, 2, mods::arpfill::kRestsTexts,
                                                       mods::projectSettingEdited };
cMenuItem melArpfillRests(menuProjectArpfill, "Rests and ties", arpfillRestsDesc, menuTypeItemListTextWithAction, &arpfillRestsSetup);
const char arpfillPlaceDesc[] = { "Exact: a note between two steps is moved there with Micro-move. Snap: it goes on "
                                  "the nearest step. Used for the next fill. " };
const strItemTypeListTextWithAction arpfillPlaceSetup{ &mods::arpfill::settings.place, 2, mods::arpfill::kPlaceTexts,
                                                       mods::projectSettingEdited };
cMenuItem melArpfillPlace(menuProjectArpfill, "Note placement", arpfillPlaceDesc, menuTypeItemListTextWithAction, &arpfillPlaceSetup);
#endif

#if MT_HAS_HUMANIZE // MT: Project Settings -> Humanize
cMenuGroup menuProjectHumanize(menuProject, "Humanize");
cMenuItem melHumanizeOn(menuProjectHumanize, "Humanize", projectHumanizeDesc, menuTypeItemListTextWithAction, &projectHumanizeSetup);
const char humanizeTimingDesc[] = { "How far Humanize moves timing. Empty m: 0 to this value. A value "
                                    "already there: a random value in a window this wide. " };
const char humanizeVolumeDesc[] = { "Off: Humanize changes only timing and leaves V alone. " };
const char humanizeRangeDesc[] = { "How far Humanize moves level: a random value in a window this wide. " };
const char humanizeMidiDesc[] = { "Center for an empty V on MIDI and synth instruments. " };
const char humanizeSampleDesc[] = { "Center for an empty V on sample instruments. " };
const strItemTypeListValues humanizeTimingSetup{ &mods::humanize::settings.timingRange, 0, 99, 1, 1 };
const strItemTypeListTextWithAction humanizeVolumeSetup{ &mods::humanize::settings.volumeOn, 2, onOffStateTexts, mods::projectSettingEdited };
const strItemTypeListValues humanizeRangeSetup{ &mods::humanize::settings.volumeRange, 0, 99, 1, 1 };
const strItemTypeListValues humanizeMidiSetup{ &mods::humanize::settings.midiVelocity, 0, 99, 1, 1 };
const strItemTypeListValues humanizeSampleSetup{ &mods::humanize::settings.sampleVolume, 0, 99, 1, 1 };
cMenuItem melHumanizeTiming(menuProjectHumanize, "Timing range", humanizeTimingDesc, menuTypeItemListValues, &humanizeTimingSetup);
cMenuItem melHumanizeVolume(menuProjectHumanize, "Volume/velocity", humanizeVolumeDesc, menuTypeItemListTextWithAction, &humanizeVolumeSetup);
cMenuItem melHumanizeRange(menuProjectHumanize, "Volume range", humanizeRangeDesc, menuTypeItemListValues, &humanizeRangeSetup);
cMenuItem melHumanizeMidi(menuProjectHumanize, "MIDI velocity", humanizeMidiDesc, menuTypeItemListValues, &humanizeMidiSetup);
cMenuItem melHumanizeSample(menuProjectHumanize, "Sample volume", humanizeSampleDesc, menuTypeItemListValues, &humanizeSampleSetup);
#endif

#if MT_HAS_MASTERFX // MT: Project Settings -> Master FX
cMenuGroup menuProjectMasterfx(menuProject, "Master FX");
const char masterfxReverbDesc[] = { "The Master reverb for this project: Stock is CE's own, the rest are "
                                    "plugins in /MasterFX on the card. Used when Master FX is On in Project "
                                    "Settings > Mods. " };
const char masterfxDelayDesc[] = { "The Master delay for this project: Stock is CE's own, the rest are "
                                   "plugins in /MasterFX on the card. Used when Master FX is On in Project "
                                   "Settings > Mods. " };
const char masterfxLimiterDesc[] = { "The Master limiter for this project: Stock is CE's own, the rest are "
                                     "plugins in /MasterFX on the card, such as the Glue compressor. Used "
                                     "when Master FX is On in Project Settings > Mods. " };
// The lists follow the card's plugins: masterfx keeps them
cMenuItem melMasterfxReverb(menuProjectMasterfx, "Reverb", masterfxReverbDesc, menuTypeItemListTextWithAction,
                            mods::masterfx::menuSetup(mods::masterfx::kReverb));
cMenuItem melMasterfxDelay(menuProjectMasterfx, "Delay", masterfxDelayDesc, menuTypeItemListTextWithAction,
                           mods::masterfx::menuSetup(mods::masterfx::kDelay));
cMenuItem melMasterfxLimiter(menuProjectMasterfx, "Limiter", masterfxLimiterDesc, menuTypeItemListTextWithAction,
                             mods::masterfx::menuSetup(mods::masterfx::kDynamics));
#endif

#if MT_HAS_PNEMQOL // MT: Project Settings -> PNEM QoL
cMenuGroup menuProjectPnemqol(menuProject, "PNEM QoL");
const char pnemqolTransposeDesc[] = { "In scale: the jog moves notes in the Pattern screen by steps of the "
                                      "Notes scale from the Root note, a chord to the next chord of the scale. "
                                      "Used when PNEM QoL is On in Config > Mods. " };
const char* const pnemqolTransposeTexts[2] = { "Chromatic", "In scale" };
const strItemTypeListTextWithAction pnemqolTransposeSetup{ &mods::pnemqol::settings.transpose, 2, pnemqolTransposeTexts, mods::projectSettingEdited };
cMenuItem melPnemqolTranspose(menuProjectPnemqol, "Transpose", pnemqolTransposeDesc, menuTypeItemListTextWithAction, &pnemqolTransposeSetup);
#endif
#endif

// general
const strItemTypeListTextWithAction setupRadioRegion{ &mtConfig.general.radioRegion, 4, radioRegion, setRadioRegion };
const strItemTypeListTextWithAction setupDispBrightness{ &mtConfig.general.dispBrightness, 3, brightness, setDisplayBrightness };
strItemTypeListTextWithAction setupDispTheme{ &mtConfig.general.theme, DisplayThemes::kCount, themeChoices, setDisplayTheme };
strItemTypeListTextWithAction setupDispFont{ &mtConfig.general.font, 1,  ptrFont, setDisplayFont };

void refreshThemeAndFontMenuOptions()
{
    setupDispTheme.count = ThemeManager::getThemeCount();
    setupDispTheme.ptrText = ThemeManager::getThemeNames();
    setupDispFont.count = ThemeManager::getFontCount();
    setupDispFont.ptrText = ThemeManager::getFontNames();

    if (mtConfig.general.theme >= setupDispTheme.count)
    {
        mtConfig.general.theme = 0;
    }
    if (mtConfig.general.font >= setupDispFont.count)
    {
        mtConfig.general.font = 0;
    }
}

const strItemTypeListTextWithAction setupPadsBrightness{ &mtConfig.general.padsBrightness, 3, brightness, setPadsBrightness };
const strItemTypeListText setupRecQuantization{ &mtConfig.general.recOptions, 4, recOptionsTexts };
const strItemTypeListText setupRecThreshold{ &mtConfig.general.recThreshold, recThreshold_count, recThresholdTexts };
const strItemTypeListText setupHexMode{ &mtConfig.general.numberingMode, std::size(numberingModeTexts), numberingModeTexts };
const strItemTypeListText setupPadPreviewInPatternEdit{ &mtConfig.general.padPreviewInPatternEdit, 3, padPreviewInPatternEditTexts };
const strItemTypeListText setupPatternArrangement{ &mtConfig.general.patternArrangement, 3, patternArrangementTexts };
const strItemTypeListText setupPatternInfo{ &mtConfig.general.patternInfo, 3, patternInfoTexts };
const strItemTypeListText setupNoteDisplayMode{ &mtConfig.general.noteDisplayMode, std::size(noteDisplayModeTexts), noteDisplayModeTexts };
const strItemTypeListText setupConfirmFileDelete{ &mtConfig.general.confirmFileDelete, std::size(fileManagerConfirmTexts), fileManagerConfirmTexts };

#ifndef TRACKER_MINI
cMenuItem melRadioReg(menuGeneral,
                      "Radio region",
                      radioRegDesc,
                      menuTypeItemListTextWithAction,
                      &setupRadioRegion);
#endif
cMenuItem melDispBright(menuGeneral,
                        "Display brightness",
                        displBrightDesc,
                        menuTypeItemListTextWithAction,
                        &setupDispBrightness);
cMenuItem melDispTheme(menuGeneral,
                       "Display theme",
                       displThemeDesc,
                       menuTypeItemListTextWithAction,
                       &setupDispTheme);
cMenuItem melDispFont(menuGeneral,
                      "Display font",
                      displFontDesc,
                      menuTypeItemListTextWithAction,
                      &setupDispFont);

#ifndef TRACKER_MINI
cMenuItem melPadsBright(menuGeneral,
                        "Pads brightness",
                        padsBrightDesc,
                        menuTypeItemListTextWithAction,
                        &setupPadsBrightness);
cMenuItem melPadPreview(menuGeneral,
                        "Pads preview",
                        padsPrevDesc,
                        menuTypeItemListText,
                        &setupPadPreviewInPatternEdit);
#endif
cMenuItem melRecQuantization(menuGeneral,
                             "Recording options",
                             recNotesDesc,
                             menuTypeItemListText,
                             &setupRecQuantization);
cMenuItem melRecThreshold(menuGeneral,
                          "Recording Threshold",
                          recThresholdDesc,
                          menuTypeItemListText,
                          &setupRecThreshold);
cMenuItem melHexMode(menuGeneral,
                     "Numbering mode",
                     hexModeDesc,
                     menuTypeItemListText,
                     &setupHexMode);
cMenuItem melPatternArrangement(menuGeneral,
                                "Pattern arrangement",
                                patternArraDesc,
                                menuTypeItemListText,
                                &setupPatternArrangement);
cMenuItem melPatternInfo(menuGeneral,
                         "Pattern top info",
                         patternInfo,
                         menuTypeItemListText,
                         &setupPatternInfo);
cMenuItem melNoteDisplayMode(menuGeneral,
                             "Note display",
                             noteDisplayModeDesc,
                             menuTypeItemListText,
                             &setupNoteDisplayMode);
cMenuItem melConfirmFileDelete(menuGeneral,
                               "File Manager",
                               confirmFileDeleteDesc,
                               menuTypeItemListText,
                               &setupConfirmFileDelete);

//==================================================================================================================================================================
// Metroneome
const strItemTypeListTextWithAction setupMetroState{ &mtConfig.metronome.state, 2, onOffStateTexts, setMetronomValues };
const strItemTypeListTextWithAction setupMetroPreRoll{ &mtConfig.metronome.preRoll, 2, onOffStateTexts, setMetronomValues };
const strItemTypeListTextWithAction setupMetroTimeSigNum{ &mtConfig.metronome.timeSignatureNumerator, 12, metroTimeSig, setMetronomValues };
const strItemTypeListTextWithAction setupMetroTimeSigDenum{ &mtConfig.metronome.timeSignatureDenominator, 12, metroTimeSig, setMetronomValues };
const strItemTypeListValues setupMetroVolume{ &mtConfig.metronome.volume, 0, 100, 1, 0 };

cMenuItem melMetroState(menuMetro,
                        "State",
                        nullptr,
                        menuTypeItemListTextWithAction,
                        &setupMetroState);
cMenuItem melMetroPreRoll(menuMetro,
                          "Pre roll",
                          nullptr,
                          menuTypeItemListTextWithAction,
                          &setupMetroPreRoll);
cMenuItem melMetroTimeSigNum(menuMetro,
                             "Time signature num",
                             nullptr,
                             menuTypeItemListTextWithAction,
                             &setupMetroTimeSigNum);
cMenuItem melMetroTimeSigDenum(menuMetro,
                               "Time signature denum",
                               nullptr,
                               menuTypeItemListTextWithAction,
                               &setupMetroTimeSigDenum);
cMenuItem melMetroVolume(menuMetro, "Volume", nullptr, menuTypeItemListValues, &setupMetroVolume);

//==================================================================================================================================================================
// MIDI
const strItemTypeListText clockInSetup{ &mtConfig.midi.clkIn, 3, clockIn };
const strItemTypeListText clockOutSetup{ &mtConfig.midi.clkOut, 4, midiOut };
const strItemTypeListText transportInSetup{ &mtConfig.midi.transportIn, 3, clockIn };
const strItemTypeListText transportOutSetup{ &mtConfig.midi.transportOut, 4, midiOut };
const strItemTypeListText notesInModeSetup{ &mtConfig.midi.notesInMode, 4, midiIn };
const strItemTypeListText notesOutModeSetup{ &mtConfig.midi.notesOutMode, 4, midiOut };
const strItemTypeListText notesInChanneletup{ &mtConfig.midi.notesInChannel, 17, notesChannel };
const strItemTypeListText ccInModeSetup{ &mtConfig.midi.ccInMode, 4, midiIn };
const strItemTypeListText ccInChannelSetup{ &mtConfig.midi.ccInChannel, 17, notesChannel };
const strItemTypeListText programChangeInModeSetup{ &mtConfig.midi.programChangeInMode, 4, midiIn };
const strItemTypeListText programChangeInChannelSetup{ &mtConfig.midi.programChangeInChannel,
                                                       17,
                                                       notesChannel };
const strItemTypeListText middleCSetup{ &mtConfig.midi.middleC, 4, middleC };
const strItemTypeListTextWithAction slaveClockCompSetup{ &mtConfig.midi.slaveClockComp, std::size(slaveClockComp),  slaveClockComp, setSlaveClockCompValue };

cMenuItem melClockIn(menuMidi, "Clock in", nullptr, menuTypeItemListText, &clockInSetup);
cMenuItem melClockOut(menuMidi, "Clock out", nullptr, menuTypeItemListText, &clockOutSetup);
cMenuItem melTransportIn(menuMidi,
                         "Transport in",
                         nullptr,
                         menuTypeItemListText,
                         &transportInSetup);
cMenuItem melTransportOut(menuMidi,
                          "Transport out",
                          nullptr,
                          menuTypeItemListText,
                          &transportOutSetup);
cMenuItem melNotsInMode(menuMidi, "Notes in", nullptr, menuTypeItemListText, &notesInModeSetup);
cMenuItem melNotesInChannel(menuMidi,
                            "Notes in channel",
                            nullptr,
                            menuTypeItemListText,
                            &notesInChanneletup);
cMenuItem melNotsOutMode(menuMidi, "MIDI out", nullptr, menuTypeItemListText, &notesOutModeSetup);
cMenuItem melCCInMode(menuMidi, "CC in", supportedCcInDesc, menuTypeItemListText, &ccInModeSetup);
cMenuItem melCCInChannel(menuMidi,
                         "CC in channel",
                         supportedCcInDesc,
                         menuTypeItemListText,
                         &ccInChannelSetup);
cMenuItem melProgramChangeInMode(menuMidi,
                                 "Program Change in",
                                 programChangeInDesc,
                                 menuTypeItemListText,
                                 &programChangeInModeSetup);
cMenuItem melProgramChangeInChannel(menuMidi,
                                    "Program Change in ch.",
                                    programChangeInDesc,
                                    menuTypeItemListText,
                                    &programChangeInChannelSetup);
cMenuItem melMiddleC(menuMidi, "Middle C", nullptr, menuTypeItemListText, &middleCSetup);
cMenuItem melSlaveClockComp(menuMidi,
                            "Clock sync correction",
                            slaveClockCompDesc,
                            menuTypeItemListTextWithAction,
                            &slaveClockCompSetup);

//==================================================================================================================================================================
// Firmware
const strItemTypeActionButton updateFirmwareSetup{ firmwareUpgradeActivate, nullptr };
const strItemTypeLabel currentVersionSetup{ interfaceGlobals.currentFirmwareVersion };
const strItemTypeLabelPtr currentBuildSetup{ &interfaceGlobals.currentFirmwareBuild };
const strItemTypeActionButton resetConfigSetup{ resetConfigShowPopup, nullptr };

cMenuItem melUpdateFirmware(menuFirmware,
                            "Firmware update",
                            firmUpdDesc,
                            menuTypeItemActionButton,
                            &updateFirmwareSetup);
cMenuItem melCurrentVersion(menuFirmware,
                            "Current version",
                            nullptr,
                            menuTypeItemLabel,
                            &currentVersionSetup);
cMenuItem melCurrentBuild(menuFirmware,
                            "Build",
                            nullptr,
                            menuTypeItemLabelPtr,
                            &currentBuildSetup);
cMenuItem melResetConfig(menuFirmware,
                         "Reset config",
                         nullptr,
                         menuTypeItemActionButton,
                         &resetConfigSetup);

//==================================================================================================================================================================
// MT: Mods
#if MT_MODS
const strItemTypeLabel modsCountSetup{ mods::kModCountText.text };

cMenuItem melModsCount(menuMods,
                       "Mods in build",
                       nullptr,
                       menuTypeItemLabel,
                       &modsCountSetup);

// Each item is the mod's default for new projects; a project's own switch is in
// Project Settings -> Mods.
#if MT_HAS_ACIDFILL // MT: Config -> Mods -> Acid Fill: the default for new projects
cMenuGroup menuModsAcidfill(menuMods, "Acid Fill");
const char modsAcidfillDesc[] = { "Whether new projects start with Acid Fill on. Each project has its own "
                                  "switch in Project Settings > Mods. Acid Fill: a Pattern button that fills "
                                  "the track or selection with an acid line. " };
const strItemTypeListTextWithAction modsAcidfillSetup{
    &mods::defaults[static_cast<size_t>(mods::Mod::acidfill)], 2, onOffStateTexts, mods::defaultsChanged };
cMenuItem melModsAcidfill(menuModsAcidfill, "Acid Fill", modsAcidfillDesc, menuTypeItemListTextWithAction, &modsAcidfillSetup);
#endif

#if MT_HAS_ARPFILL // MT: Config -> Mods -> Arp Fill: the default for new projects, then Time names
cMenuGroup menuModsArpfill(menuMods, "Arp Fill");
const char modsArpfillDesc[] = { "Whether new projects start with Arp Fill on. Each project has its own "
                                 "switch in Project Settings > Mods. Arp Fill: a Pattern button that fills "
                                 "the track or selection with an arpeggio. " };
const strItemTypeListTextWithAction modsArpfillSetup{
    &mods::defaults[static_cast<size_t>(mods::Mod::arpfill)], 2, onOffStateTexts, mods::defaultsChanged };
cMenuItem melModsArpfill(menuModsArpfill, "Arp Fill", modsArpfillDesc, menuTypeItemListTextWithAction, &modsArpfillSetup);
const char arpfillNamesDesc[] = { "How Arp Fill's Time list reads. Triplet, dotted: 1/12 reads 1/8T and 3/16 "
                                  "reads 1/8D. Only the names change. For this unit. " };
const strItemTypeListTextWithAction arpfillNamesSetup{ &mods::arpfill::timeNames, 2, mods::arpfill::kTimeNamesTexts,
                                                       mods::arpfill::timeNamesChanged };
cMenuItem melArpfillNames(menuModsArpfill, "Time names", arpfillNamesDesc, menuTypeItemListTextWithAction, &arpfillNamesSetup);
#endif

#if MT_HAS_COLORSONG
const char modsColorsongDesc[] = { "Whether new projects start with Color Song on. Each project has its "
                                   "own switch in Project Settings > Mods. Color Song: Song screen blocks "
                                   "are colored by their content. " };
const strItemTypeListTextWithAction modsColorsongSetup{
    &mods::defaults[static_cast<size_t>(mods::Mod::colorsong)], 2, onOffStateTexts, mods::defaultsChanged };
cMenuItem melModsColorsong(menuMods, "Color Song", modsColorsongDesc, menuTypeItemListTextWithAction, &modsColorsongSetup);
#endif

#if MT_HAS_COPYPATTERN
const char modsCopypatternDesc[] = { "Whether new projects start with Copy to New on. Each project has its "
                                     "own switch in Project Settings > Mods. Copy to New: a Pattern button "
                                     "that copies the pattern into the next empty one. " };
const strItemTypeListTextWithAction modsCopypatternSetup{
    &mods::defaults[static_cast<size_t>(mods::Mod::copypattern)], 2, onOffStateTexts, mods::defaultsChanged };
cMenuItem melModsCopypattern(menuMods, "Copy to New", modsCopypatternDesc, menuTypeItemListTextWithAction, &modsCopypatternSetup);
#endif

#if MT_HAS_SWING
const char modsSwingDesc[] = { "Whether new projects start with Global Swing on. Each project has its "
                               "own switch in Project Settings > Mods. Global Swing: every take and "
                               "every pattern starts with the Swing amount. " };
const strItemTypeListTextWithAction modsSwingSetup{
    &mods::defaults[static_cast<size_t>(mods::Mod::swing)], 2, onOffStateTexts, mods::defaultsChanged };
cMenuItem melModsSwing(menuMods, "Global Swing", modsSwingDesc, menuTypeItemListTextWithAction, &modsSwingSetup);
#endif

#if MT_HAS_HUMANIZE
const char modsHumanizeDesc[] = { "Whether new projects start with Humanize on. Each project has its "
                                  "own switch in Project Settings > Mods. Humanize: a Pattern button "
                                  "that randomizes timing and level of the selected notes. " };
const strItemTypeListTextWithAction modsHumanizeSetup{
    &mods::defaults[static_cast<size_t>(mods::Mod::humanize)], 2, onOffStateTexts, mods::defaultsChanged };
cMenuItem melModsHumanize(menuMods, "Humanize", modsHumanizeDesc, menuTypeItemListTextWithAction, &modsHumanizeSetup);
#endif

#if MT_HAS_LEGATO
const char modsLegatoDesc[] = { "Whether new projects start with Legato on. Each project has its own "
                                "switch in Project Settings > Mods. Legato: a Glide FX on a MIDI or "
                                "synth note plays it legato. " };
const strItemTypeListTextWithAction modsLegatoSetup{
    &mods::defaults[static_cast<size_t>(mods::Mod::legato)], 2, onOffStateTexts, mods::defaultsChanged };
cMenuItem melModsLegato(menuMods, "Legato", modsLegatoDesc, menuTypeItemListTextWithAction, &modsLegatoSetup);
#endif

#if MT_HAS_LIVE // MT: Config -> Mods -> Live mode: the unit's switch
const char modsLiveDesc[] = { "Live mode for the unit: live coding from a computer over USB. Off, nothing of it "
                              "runs and its memory is unused. " };
const strItemTypeListTextWithAction modsLiveSetup{
    &mods::defaults[static_cast<size_t>(mods::Mod::live)], 2, onOffStateTexts, mods::defaultsChanged };
cMenuItem melModsLive(menuMods, "Live mode", modsLiveDesc, menuTypeItemListTextWithAction, &modsLiveSetup);
#endif

#if MT_HAS_MASTERFX
const char modsMasterfxDesc[] = { "Whether new projects start with Master FX on. Each project has its "
                                  "own switch in Project Settings > Mods. Master FX: other reverbs and "
                                  "delays, chosen on the Master screen. " };
const strItemTypeListTextWithAction modsMasterfxSetup{
    &mods::defaults[static_cast<size_t>(mods::Mod::masterfx)], 2, onOffStateTexts, mods::defaultsChanged };
cMenuItem melModsMasterfx(menuMods, "Master FX", modsMasterfxDesc, menuTypeItemListTextWithAction, &modsMasterfxSetup);
#endif

#if MT_HAS_PNEMQOL // MT: Config -> Mods -> PNEM QoL: one switch for the unit, then one per item
cMenuGroup menuModsPnemqol(menuMods, "PNEM QoL");
const char modsPnemqolDesc[] = { "PNEM QoL for every project, by P-N-E-M: small workflow features, each "
                                 "with its own switch below. Off: every one works as in CE. " };
const strItemTypeListTextWithAction modsPnemqolSetup{
    &mods::defaults[static_cast<size_t>(mods::Mod::pnemqol)], 2, onOffStateTexts, mods::pnemqol::itemsChanged };
cMenuItem melModsPnemqol(menuModsPnemqol, "PNEM QoL", modsPnemqolDesc, menuTypeItemListTextWithAction, &modsPnemqolSetup);
const char pnemqolSynthMuteDesc[] = { "Global Mixer: the button under a synth mutes or unmutes it, Shift + "
                                      "the button solos it. The synth runs on silently. Mutes aren't saved. " };
const strItemTypeListTextWithAction pnemqolSynthMuteSetup{
    &mods::pnemqol::items[mods::pnemqol::kSynthMute], 2, onOffStateTexts, mods::pnemqol::itemsChanged };
cMenuItem melPnemqolSynthMute(menuModsPnemqol, "Synth Mute", pnemqolSynthMuteDesc, menuTypeItemListTextWithAction, &pnemqolSynthMuteSetup);
const char pnemqolAlignDesc[] = { "Pattern screen: Shift + a button under the screen mutes (with Rec: arms) "
                                  "the tracks on screen. The last track on screen is the last button. " };
const strItemTypeListTextWithAction pnemqolAlignSetup{
    &mods::pnemqol::items[mods::pnemqol::kAlignMuteKeys], 2, onOffStateTexts, mods::pnemqol::itemsChanged };
cMenuItem melPnemqolAlign(menuModsPnemqol, "Align mute keys", pnemqolAlignDesc, menuTypeItemListTextWithAction, &pnemqolAlignSetup);
const char pnemqolWrapDesc[] = { "Pattern screen: Left on the first track goes to the last one, and Right "
                                 "on the last track to the first. " };
const strItemTypeListTextWithAction pnemqolWrapSetup{
    &mods::pnemqol::items[mods::pnemqol::kTrackWrap], 2, onOffStateTexts, mods::pnemqol::itemsChanged };
cMenuItem melPnemqolWrap(menuModsPnemqol, "Track wrap", pnemqolWrapDesc, menuTypeItemListTextWithAction, &pnemqolWrapSetup);
const char pnemqolNavigateDesc[] = { "Pattern screen: the arrows go through a track's columns (Note, Instr, "
                                     "FX1, FX2) before moving on to the next track. " };
const strItemTypeListTextWithAction pnemqolNavigateSetup{
    &mods::pnemqol::items[mods::pnemqol::kNavigateWithinTrack], 2, onOffStateTexts, mods::pnemqol::itemsChanged };
cMenuItem melPnemqolNavigate(menuModsPnemqol, "Navigate within track", pnemqolNavigateDesc, menuTypeItemListTextWithAction, &pnemqolNavigateSetup);
const char pnemqolEightDesc[] = { "Pattern screen: it opens with 8 tracks after the Tracker starts, and a "
                                  "tap on Pattern switches between 8 and 4 tracks. " };
const strItemTypeListTextWithAction pnemqolEightSetup{
    &mods::pnemqol::items[mods::pnemqol::kEightTrackView], 2, onOffStateTexts, mods::pnemqol::itemsChanged };
cMenuItem melPnemqolEight(menuModsPnemqol, "8 track view", pnemqolEightDesc, menuTypeItemListTextWithAction, &pnemqolEightSetup);
const char pnemqolDeleteDesc[] = { "Pattern screen: Delete on the Note column clears the whole row on synth "
                                   "and MIDI steps too, as on sample steps. " };
const strItemTypeListTextWithAction pnemqolDeleteSetup{
    &mods::pnemqol::items[mods::pnemqol::kDeleteNoteRow], 2, onOffStateTexts, mods::pnemqol::itemsChanged };
cMenuItem melPnemqolDelete(menuModsPnemqol, "Delete note: full row", pnemqolDeleteDesc, menuTypeItemListTextWithAction, &pnemqolDeleteSetup);
#endif

#if MT_HAS_RESAMPLE
const char modsResampleDesc[] = { "Whether new projects start with Resample on. Each project has its own "
                                  "switch in Project Settings > Mods. Resample: the Sample Recorder can "
                                  "play and record the tracker. " };
const strItemTypeListTextWithAction modsResampleSetup{
    &mods::defaults[static_cast<size_t>(mods::Mod::resample)], 2, onOffStateTexts, mods::defaultsChanged };
cMenuItem melModsResample(menuMods, "Resample", modsResampleDesc, menuTypeItemListTextWithAction, &modsResampleSetup);
#endif

#if MT_HAS_SLICETHRU
const char modsSlicethruDesc[] = { "Whether new projects start with Slice Loop on. Each project has its own "
                                   "switch in Project Settings > Mods. Slice Loop: a slice plays on and "
                                   "loops the whole sample. " };
const strItemTypeListTextWithAction modsSlicethruSetup{
    &mods::defaults[static_cast<size_t>(mods::Mod::slicethru)], 2, onOffStateTexts, mods::defaultsChanged };
cMenuItem melModsSlicethru(menuMods, "Slice Loop", modsSlicethruDesc, menuTypeItemListTextWithAction, &modsSlicethruSetup);
#endif

#if MT_HAS_SONGLOOP
const char modsSongloopDesc[] = { "Whether new projects start with Song Loop on. Each project has its own "
                                  "switch in Project Settings > Mods. Song Loop, by P-N-E-M: repeat a "
                                  "block of song positions. " };
const strItemTypeListTextWithAction modsSongloopSetup{
    &mods::defaults[static_cast<size_t>(mods::Mod::songloop)], 2, onOffStateTexts, mods::defaultsChanged };
cMenuItem melModsSongloop(menuMods, "Song Loop", modsSongloopDesc, menuTypeItemListTextWithAction, &modsSongloopSetup);
#endif

#if MT_HAS_SYNTHFX
const char modsSynthfxDesc[] = { "Whether new projects start with Synth FX on. Each project has its own "
                                 "switch in Project Settings > Mods. " };
const strItemTypeListTextWithAction modsSynthfxSetup{
    &mods::defaults[static_cast<size_t>(mods::Mod::synthfx)], 2, onOffStateTexts, mods::defaultsChanged };
cMenuItem melModsSynthfx(menuMods, "Synth FX", modsSynthfxDesc, menuTypeItemListTextWithAction, &modsSynthfxSetup);
#endif

#if MT_HAS_SYNTHS
const char modsSynthsDesc[] = { "Whether new projects start with Synths on. Each project has its own "
                                "switch in Project Settings > Mods. Synths: the WAVE, PHASE and DCO6 synth "
                                "models. " };
const strItemTypeListTextWithAction modsSynthsSetup{
    &mods::defaults[static_cast<size_t>(mods::Mod::synths)], 2, onOffStateTexts, mods::defaultsChanged };
cMenuItem melModsSynths(menuMods, "Synths", modsSynthsDesc, menuTypeItemListTextWithAction, &modsSynthsSetup);
#endif

#if MT_HAS_TEMPLATES
const char modsTemplatesDesc[] = { "Templates on the File screen for every project: New from Template and "
                                   "Save as Template. Templates are kept in /Templates on the card. " };
const strItemTypeListTextWithAction modsTemplatesSetup{
    &mods::defaults[static_cast<size_t>(mods::Mod::templates)], 2, onOffStateTexts, mods::defaultsChanged };
cMenuItem melModsTemplates(menuMods, "Templates", modsTemplatesDesc, menuTypeItemListTextWithAction, &modsTemplatesSetup);
#endif

#if MT_HAS_TRACKLEN
const char modsTracklenDesc[] = { "Whether new projects start with Variable Track Length on. Each project "
                                  "has its own switch in Project Settings > Mods. Variable Track Length: "
                                  "each track of a pattern can have its own length. " };
const strItemTypeListTextWithAction modsTracklenSetup{
    &mods::defaults[static_cast<size_t>(mods::Mod::tracklen)], 2, onOffStateTexts, mods::defaultsChanged };
cMenuItem melModsTracklen(menuMods, "Track Length", modsTracklenDesc, menuTypeItemListTextWithAction, &modsTracklenSetup);
#endif

#if MT_HAS_VISUALIZER
const char modsVisualizerDesc[] = { "Whether new projects start with Visualizer on. Each project has its "
                                    "own switch in Project Settings > Mods. Visualizer: Shift + Pattern turns "
                                    "on slow drifting smoke on the pads. " };
const strItemTypeListTextWithAction modsVisualizerSetup{
    &mods::defaults[static_cast<size_t>(mods::Mod::visualizer)], 2, onOffStateTexts, mods::defaultsChanged };
cMenuItem melModsVisualizer(menuMods, "Visualizer", modsVisualizerDesc, menuTypeItemListTextWithAction, &modsVisualizerSetup);
#endif

#if MT_HAS_WR2
const char modsWr2Desc[] = { "Whether new projects start with Weighted Random on. Each project has its "
                             "own switch in Project Settings > Mods. Weighted Random: Beat Slice groups "
                             "that play one slice at random by weight. " };
const strItemTypeListTextWithAction modsWr2Setup{
    &mods::defaults[static_cast<size_t>(mods::Mod::wr2)], 2, onOffStateTexts, mods::defaultsChanged };
cMenuItem melModsWr2(menuMods, "Weighted Random", modsWr2Desc, menuTypeItemListTextWithAction, &modsWr2Setup);
#endif
#endif

//==================================================================================================================================================================
// USB

const strItemTypeActionButton usbStorageSetup{ usbStorageEnter, nullptr };
const strItemTypeListTextWithAction usbAudioSetup{ &mtConfig.common.usbAudioMode,
                                              sizeof(kUsbAudioList)/sizeof(kUsbAudioList[0]), kUsbAudioList, usbAudioChange };
#ifdef PLATFORM_IMX
const strItemTypeListTextWithAction usbSpeedSetup{ &mtConfig.common.usbSpeedMode,
                                              sizeof(kUsbSpeedList)/sizeof(kUsbSpeedList[0]), kUsbSpeedList, usbSpeedChange };
#endif

cMenuItem melUsbStorage(menuUsb,
                          "Storage",
						  nullptr,
						  menuTypeItemActionButton,
                          &usbStorageSetup);

cMenuItem melUsbAudio(menuUsb,
                          "Audio",
						  usbAudioDesc,
						  menuTypeItemListTextWithAction,
                          &usbAudioSetup);
#ifdef PLATFORM_IMX
cMenuItem melUsbSpeed(menuUsb,
                          "Speed",
						  usbSpeedDesc,
						  menuTypeItemListTextWithAction,
                          &usbSpeedSetup);
#endif
//==================================================================================================================================================================
// File transfer
// const strItemTypeActionButton startfileTransferSetup 		{ startFileTransferMode, nullptr};
// cMenuItem melStartFileTransfer	(menuFileTransfer, "Start file transfer",	nullptr,
// menuTypeItemActionButton, &startfileTransferSetup);

//==================================================================================================================================================================
// Credits & Info

cMenuItem melOpenCredits(menuCredits,
                         "About",
                         nullptr,
                         menuItemTypeEmpty,
                         nullptr);


//==================================================================================================================================================================
// Function keys binding
#ifdef TRACKER_MINI

const strItemTypeListTextWithAction setupFunctionKeys1{ &mtConfig.interface.functionKeysBinding[0],
	                                          kMenuModulesCount,  kModuleNamesList, setFunctionKey1 };
const strItemTypeListTextWithAction setupFunctionKeys2{ &mtConfig.interface.functionKeysBinding[1],
                                              kMenuModulesCount,  kModuleNamesList, setFunctionKey2 };
const strItemTypeListTextWithAction setupFunctionKeys3{ &mtConfig.interface.functionKeysBinding[2],
                                              kMenuModulesCount, kModuleNamesList, setFunctionKey3 };
const strItemTypeListTextWithAction setupFunctionKeys4{ &mtConfig.interface.functionKeysBinding[3],
	                                          kMenuModulesCount,  kModuleNamesList, setFunctionKey4 };
const strItemTypeListTextWithAction setupFunctionKeys5{ &mtConfig.interface.functionKeysBinding[4],
	                                          kMenuModulesCount, kModuleNamesList, setFunctionKey5 };
const strItemTypeListTextWithAction setupFunctionKeys6{ &mtConfig.interface.functionKeysBinding[5],
                                              kMenuModulesCount, kModuleNamesList, setFunctionKey6 };
const strItemTypeListTextWithAction setupFunctionKeys7{ &mtConfig.interface.functionKeysBinding[6],
                                              kMenuModulesCount, kModuleNamesList, setFunctionKey7 };
const strItemTypeListTextWithAction setupFunctionKeys8{ &mtConfig.interface.functionKeysBinding[7],
                                              kMenuModulesCount, kModuleNamesList, setFunctionKey8 };

cMenuItem melFunctionButtons1(menuFunctionButtons,
                              "Fn1",
                              setupFunctionKeysDesc,
							  menuTypeItemListTextWithAction,
                              &setupFunctionKeys1);
cMenuItem melFunctionButtons2(menuFunctionButtons,
                              "Fn2",
                              setupFunctionKeysDesc,
							  menuTypeItemListTextWithAction,
                              &setupFunctionKeys2);
cMenuItem melFunctionButtons3(menuFunctionButtons,
                              "Fn3",
                              setupFunctionKeysDesc,
							  menuTypeItemListTextWithAction,
                              &setupFunctionKeys3);
cMenuItem melFunctionButtons4(menuFunctionButtons,
                              "Fn4",
                              setupFunctionKeysDesc,
							  menuTypeItemListTextWithAction,
                              &setupFunctionKeys4);
cMenuItem melFunctionButtons5(menuFunctionButtons,
                              "Fn1+Shift",
                              setupFunctionKeysDesc,
							  menuTypeItemListTextWithAction,
                              &setupFunctionKeys5);
cMenuItem melFunctionButtons6(menuFunctionButtons,
                              "Fn2+Shift",
                              setupFunctionKeysDesc,
							  menuTypeItemListTextWithAction,
                              &setupFunctionKeys6);
cMenuItem melFunctionButtons7(menuFunctionButtons,
                              "Fn3+Shift",
                              setupFunctionKeysDesc,
							  menuTypeItemListTextWithAction,
                              &setupFunctionKeys7);
cMenuItem melFunctionButtons8(menuFunctionButtons,
                              "Fn4+Shift",
                              setupFunctionKeysDesc,
							  menuTypeItemListTextWithAction,
                              &setupFunctionKeys8);

#endif

// clang-format on

//=====================================================================================================================================
//=====================================================================================================================================
//=====================================================================================================================================
//=====================================================================================================================================
//=====================================================================================================================================

hMenuItem activeSubmenu;

void cConfigEditor::createConfigMenu()
{
    activeSubmenu = menuBase.getSelChild();

    createMenuBaseList();
    refreshConfigMenu();
}

void cConfigEditor::hideConfigMenu()
{
    inlineInfoShown = 0;

    display.setControlHide(configLabel);

    display.setControlHide(configListControl);
    display.setControlHide(configBasemenuListControl);
    display.setControlHide(configSubmenuListControl);
    display.setControlHide(creditsTextBox);
    display.setControlHide(frameControl);
    display.setControlHide(blankSpaceCover[0]);
    display.setControlHide(blankSpaceCover[1]);

    display.refreshControl(frameControl);
}

void cConfigEditor::createMenuBaseList()
{
    basemenuList.linesCount = 14;
    basemenuList.start = menuBase.getSelectedItem();
    basemenuList.length = menuBase.getCount();
    basemenuList.data = menuBase.getNames();

    display.setControlData(configBasemenuListControl, &basemenuList);
    display.refreshControl(configBasemenuListControl);
    display.setControlShow(configBasemenuListControl);
}

void cConfigEditor::reloadSubmenu()
{
    cMenuGroup* submenu = (cMenuGroup*)activeSubmenu;

    submenuList.linesCount = 14;
    submenuList.start = submenu->getSelectedItem();
    submenuList.length = submenu->getCount();
    submenuList.params = submenu->getNames();
    submenuList.values = submenu->getValues();
    submenuList.valueEditActive = 0;

    if (submenu->parentMenu != &menuBase)
        changeLabelText(6, "Back");
    else
        changeLabelText(6, "");

    display.setControlData(configSubmenuListControl, &submenuList);
    display.refreshControl(configSubmenuListControl);
    display.setControlShow(configSubmenuListControl);
}

void cConfigEditor::loadConfigTextList(strItemTypeListText* itemSetup)
{
    changeLabelText(7, "Apply");
    changeLabelText(6, "Cancel");

    uint8_t start = (*itemSetup->value < itemSetup->count) ? *itemSetup->value : 0;
    showConfigList4(2, start, itemSetup->count, (char**)itemSetup->ptrText);
}

void cConfigEditor::loadConfigValuesList(strItemTypeListValues* itemSetup)
{
    changeLabelText(7, "Apply");
    changeLabelText(6, "Cancel");

    showConfigList4Val(
      itemSetup->value, itemSetup->min, itemSetup->max, itemSetup->interval, itemSetup->dev);
}

// wyjdz do menu wyzszego poziomu
bool cConfigEditor::menuGoOut()
{
    // tylko jesli nadrzede menu jest inne niz bazowe
    if (((cMenuGroup*)activeSubmenu)->parentMenu != &menuBase)
    {
        activeSubmenu = ((cMenuGroup*)activeSubmenu)->parentMenu;

        refreshConfigMenu();

        return true;
    }

    return false;
}

// wejdz do nizszego podmenu
void cConfigEditor::menuGoIn()
{
    // wykonaj akcje na zaznaczonej pozycji wybranej listy
    if (((cMenuGroup*)activeSubmenu)->type == menuTypeGroup)
    {
        // jesli to kolejna grupa to ustaw ja jako aktywna i odswiez
        if (((cMenuGroup*)activeSubmenu)->getSelChild()->type == menuTypeGroup)
        {
            activeSubmenu = ((cMenuGroup*)activeSubmenu)->getSelChild();

            refreshConfigMenu();
        }
        // jesli to element ostateczny przejdz do jego edycji/akcji
        else if (((cMenuGroup*)activeSubmenu)->getSelChild()->type == menuTypeItem)
        {
            ((cMenuGroup*)activeSubmenu)->executeItem();
        }
    }
}

// source = 0 - encoder, = 1 - klawisze pod ekranem
void cConfigEditor::changeMenuListPosition(uint8_t list, int16_t value, uint8_t)
{
    // sprawdzanie czy taka lista wogole dostepna
    if (list == 1 && menuBase.getSelChild()->type != menuTypeGroup)
        return;

    // wykownywanie akcji na zjechanie/ukrycie itemu listy ActionButton
    uint8_t itemPositionChanged = 0;
    void (*action_funct)(void) = nullptr;
    cMenuItem* selectedMenuItem = nullptr;

    if (itemEditorShown && list == 0)
    {
        itemEditorClose();
    }

    if (list == 0)
    {
        uint8_t start_position = menuBase.selectedItem;

        if (menuBase.selectedItem + value < 0)
            menuBase.selectedItem = 0;
        else if (menuBase.selectedItem + value > menuBase.getCount() - 1)
            menuBase.selectedItem = menuBase.getCount() - 1;
        else
            menuBase.selectedItem += value;

        if (start_position != menuBase.selectedItem)
            itemPositionChanged++;

        activeSubmenu = menuBase.getSelChild();

        display.setControlValue(configBasemenuListControl, menuBase.selectedItem);
        display.refreshControl(configBasemenuListControl);
    }
    else if (list == 1)
    {
        cMenuGroup* submenu = (cMenuGroup*)activeSubmenu;

        uint8_t start_position = submenu->selectedItem;

        uint8_t* item_selected = &submenu->selectedItem;
        uint8_t item_max = submenu->getCount() - 1;

        if (*item_selected + value < 0)
            *item_selected = 0;
        else if (*item_selected + value > item_max)
            *item_selected = item_max;
        else
            *item_selected += value;

        display.setControlValue(configSubmenuListControl, submenu->selectedItem);
        display.refreshControl(configSubmenuListControl);

        if (start_position != submenu->selectedItem)
            itemPositionChanged++;
    }

    if (itemPositionChanged)
    {
        // odswiezenie menu
        if (selectedMenuItem != nullptr)
            selectedMenuItem->resetValueEditState();

        refreshConfigMenu();

        // sprawdzanie czy zmieniono element menu z wczesniejszego typu actionbutton
        if (action_funct != nullptr)
        {
            action_funct();
        }
    }
}

void cConfigEditor::chanegeItemValue(void* selectedMenuItem, int16_t value)
{
    if (selectedMenuItem == nullptr)
        return;
    if (((cMenuItem*)selectedMenuItem)->getItemType() != menuItemTypeValueU8)
        return; // narazie tylko dla U8

    strItemTypeValue8* itemSetup =
      (strItemTypeValue8*)((cMenuItem*)selectedMenuItem)->getItemSetup();

    if (*itemSetup->value + value < itemSetup->min)
        *itemSetup->value = itemSetup->min;
    else if (*itemSetup->value + value > itemSetup->max)
        *itemSetup->value = itemSetup->max;
    else
        *itemSetup->value += value;
}

void cConfigEditor::refreshConfigMenu()
{
    reloadConfigLabels();

    assert(menuBase.getSelectedItem() < menuBase.getCount());
    changeLabelText(0, menuBase.getNames()[menuBase.getSelectedItem()]);

    if (menuBase.getSelChild()->type == menuTypeGroup && activeSubmenu != &menuCredits)
    {
        assert(menuBase.getSelChild()->getSelectedItem() < menuBase.getSelChild()->getCount());
        changeLabelText(
          3, menuBase.getSelChild()->getNames()[menuBase.getSelChild()->getSelectedItem()]);
    }

    if (menuBase.type == menuTypeItem)
    {
        hideSubmenu();
        return;
    }
    else if (menuBase.type == menuTypeGroup)
    {
        if (activeSubmenu == &menuCredits)
        {
            showInlineInfoPanel();
            display.synchronizeRefresh();
            return;
        }

        hideInlineInfoPanel();
        reloadSubmenu();
        showSubmenu();

        // ustawianie etykiety przycisku edycji/akcji
        if (((cMenuGroup*)activeSubmenu)->getSelChild()->type == menuTypeItem)
        {
            cMenuItem* selected_child = (cMenuItem*)((cMenuGroup*)activeSubmenu)->getSelChild();

            setLabelByMenuItemType(
              7, selected_child->getItemType(), selected_child->getValueEditState());
        }
        else
        {
            changeLabelText(7, "Enter"); // xxx wejscie do podmenu
        }

        refreshListsColors();
    }

    display.synchronizeRefresh();
}

void cConfigEditor::setLabelByMenuItemType(uint8_t label, menu_item_t type, uint8_t variant)
{
    switch (type)
    {
        case menuItemTypeValueU8:
        {
            if (variant == 0)
                changeLabelText(label, "Enter");
            else if (variant == 1)
                changeLabelText(label, "Confirm");
        }
        break;
        case menuTypeItemListValues: changeLabelText(label, "Enter"); break;
        case menuTypeItemListText: changeLabelText(label, "Enter"); break;
        case menuTypeItemListTextWithAction: changeLabelText(label, "Enter"); break;
        case menuTypeItemLabel: changeLabelText(label, ""); break;
        case menuTypeItemLabelPtr: changeLabelText(label, ""); break;
        case menuItemTypeEmpty: changeLabelText(label, ""); break;
        case menuTypeItemActionButton: changeLabelText(label, "Enter"); break;
        default: changeLabelText(label, ""); break;
    }
}

// edytowanie wartosci elementu menu
void cConfigEditor::itemEditorOpen(menu_item_t type,
                                   const char* title,
                                   const char* description,
                                   const void* setup)
{
    hideSubmenu();

    itemEditorShown = 1;

    showConfigItemLabel(title);
    showConfigItemDesctription(description);

    switch (type)
    {
        case menuItemTypeValueU8:
        {
            configEditor.loadConfigValuesList((strItemTypeListValues*)setup);
            break;
        }
        case menuTypeItemListValues:
        {
            configEditor.loadConfigValuesList((strItemTypeListValues*)setup);
            break;
        }
        case menuTypeItemListText:
        {
            configEditor.loadConfigTextList((strItemTypeListText*)setup);
            break;
        }
        case menuTypeItemListTextWithAction:
        {
            if (setup == &setupDispTheme || setup == &setupDispFont)
            {
                ThemeManager::scanThemesAndFonts();
                refreshThemeAndFontMenuOptions();
            }
            configEditor.loadConfigTextList((strItemTypeListText*)setup);
            break;
        }
        case menuTypeItemActionButton:
        {

            break;
        }

        default: break;
    }
}

void cConfigEditor::itemEditorClose()
{
    itemEditorShown = 0;
    hideConfigList();
    hideConfigItemLabel();
    hideConfigItemDesctription();

    refreshConfigMenu();

    cMenuItem* selected_child = (cMenuItem*)((cMenuGroup*)activeSubmenu)->getSelChild();
    switch (selected_child->getItemType())
    {
        case menuTypeItemActionButton:
        {
            if (((strItemTypeActionButton*)selected_child->getItemSetup())->funct2 != nullptr)
            {
                ((strItemTypeActionButton*)selected_child->getItemSetup())->funct2();
            }
            break;
        }

        default: break;
    }
}

void cConfigEditor::itemEditorApply()
{
    configListConfirm(configEditor.selectedConfigListPosition);

    itemEditorClose();
}

void cConfigEditor::itemEditorChangeValue(int16_t value)
{
    changeConfigListPosition(value);
}

void cConfigEditor::configListConfirm(uint8_t list_pos)
{
    if (((cMenuGroup*)activeSubmenu)->getSelChild()->type != menuTypeItem)
    {
        return;
    }

    cMenuItem* selected_child = (cMenuItem*)((cMenuGroup*)activeSubmenu)->getSelChild();

    switch (selected_child->getItemType())
    {
        case menuItemTypeValueU8:
        {

            break;
        }
        case menuTypeItemListValues:
        {
            strItemTypeListValues* temp_str =
              (strItemTypeListValues*)selected_child->getItemSetup();
            if (list_pos <= temp_str->max - temp_str->min)
                *(temp_str->value) = temp_str->min + list_pos;
            break;
        }
        case menuTypeItemListText:
        {
            strItemTypeListText* temp_str = (strItemTypeListText*)selected_child->getItemSetup();
            if (list_pos < temp_str->count)
                *(temp_str->value) = list_pos;
            break;
        }
        case menuTypeItemListTextWithAction:
        {
            strItemTypeListTextWithAction* temp_str =
              (strItemTypeListTextWithAction*)selected_child->getItemSetup();
            if (list_pos < temp_str->count)
                *(temp_str->value) = list_pos;
            temp_str->funct1();
            break;
        }
        case menuTypeItemActionButton:
        {

            break;
        }
        default: break;
    }

#if MT_MODS // MT: list items have no action of their own
    mods::projectSettingEdited();
#endif

    saveConfigToEeprom();
}

// wykonywanie akcji/edycji na elemencie menu
void cMenuGroup::executeItem()
{
    if (childs[selectedItem] == nullptr || childs[selectedItem]->type != menuTypeItem)
        return;

    cMenuItem* selected_child = (cMenuItem*)childs[selectedItem];

    switch (selected_child->itemType)
    {
        case menuItemTypeValueU8:
        case menuTypeItemListValues:
        case menuTypeItemListText:
        case menuTypeItemListTextWithAction:
            configEditor.itemEditorOpen(selected_child->itemType,
                                        selected_child->itemName,
                                        selected_child->itemDesc,
                                        selected_child->itemSetup);
            break;
        case menuTypeItemLabel: break;
        case menuTypeItemLabelPtr: break;
        case menuItemTypeEmpty: break;
        case menuTypeItemActionButton:
        {
            if (((strItemTypeActionButton*)selected_child->itemSetup)->funct1 != nullptr)
            {
                ((strItemTypeActionButton*)selected_child->itemSetup)->funct1();
            }

            break;
        }

        default: break;
    }
}

void cMenuGroup::reloadValues()
{
    for (uint8_t i = 0; i < getCount(); i++)
    {
        if (childs[i] != nullptr && childs[i]->type == menuTypeItem)
        {
            char* valueText = ((cMenuItem*)childs[i])->getValue();

            childsValues[i] = valueText != nullptr ? valueText : (char*)ptrEmptyName;
        }
        else
        {
            childsValues[i] = (char*)ptrEmptyName;
        }
    }
}
