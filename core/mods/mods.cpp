// Modular-Trackular mods. SPDX-License-Identifier: MIT
//
// The firmware side: CE's FileSystem behind mods::FileIo, the settings buffers, and the
// hook functions CE's file manager calls.

#include "modsBuild.h"

#if MT_MODS && !defined(MT_HOST_TEST)

#include "mods.h"

#include "acidfill.h"
#include "arpfill.h"

#include "colorsong.h"
#include "copypattern.h"
#include "humanize.h"
#include "live/live.h"
#include "lockupRecorder.h"
#include "masterfx.h"
#include "masterfx/masterfxPlugins.h"
#include "modsConfig.h"
#include "modsLeftOut.h"
#include "modsProject.h"
#include "modsRegistry.h"
#include "modsSwitches.h"
#include "pnemqol.h"
#include "resample.h"
#include "slicethru.h"
#include "moresynths.h"
#include "ptfx_loader.h"
#include "wr2.h"
#include "songloop.h"
#include "swing.h"
#include "synthfx/synthfxMod.h"
#include "synthfx/synthfxPlugins.h"
#include "templates.h"
#include "tracklen.h"
#include "visualizer.h"

#include "Platform.h"
#include "fileManager.h"
#include "fileManagerDefs.h"
#include "mtStructs.h"

#include <algorithm>
#include <cr_section_macros.h>
#include "modsSdram.h"
#include <cstdio>
#include <cstring>
#include <strings.h>

namespace mods
{

namespace
{

bool lentNow = false; // USB storage mode: the computer has the card (cardLent)

class CeFileIo : public FileIo
{
  public:
    FileSystem* fileSystem = nullptr;

    // the card, or none while it is lent
    bool usable() const
    {
        return fileSystem != nullptr && !lentNow;
    }

    size_t read(const char* path, uint8_t* buffer, size_t capacity) override
    {
        if (!usable() || !fileSystem->exists(path))
        {
            return kReadFailed;
        }

        auto [isOpen, file] = fileSystem->openFile(path);
        if (!isOpen)
        {
            return kReadFailed;
        }

        const size_t size = fileSystem->getFileSize(file);
        const size_t wanted = std::min(size, capacity);
        const int32_t got = fileSystem->readFile(buffer, wanted, file); // < 0: error
        fileSystem->closeFile(file);

        return got >= 0 && static_cast<size_t>(got) == wanted ? size : kReadFailed;
    }

    bool write(const char* path, const uint8_t* data, size_t length) override
    {
        if (!usable())
        {
            return false;
        }

        auto [isOpen, file] =
          fileSystem->openFile(path, FileSystem::FileOpenMode::kWriteCreateNew);
        if (!isOpen)
        {
            return false;
        }

        const int32_t written = fileSystem->writeFile(data, length, file); // < 0: error
        fileSystem->closeFile(file);
        return written >= 0 && static_cast<size_t>(written) == length;
    }

    void remove(const char* path) override
    {
        if (usable() && fileSystem->exists(path))
        {
            fileSystem->remove(path);
        }
    }

    bool rename(const char* from, const char* to) override
    {
        return usable() && fileSystem->exists(from) && !fileSystem->exists(to) && fileSystem->rename(from, to);
    }

    void makeDir(const char* path) override
    {
        if (usable() && !fileSystem->exists(path))
        {
            fileSystem->mkdir(0, path);
        }
    }

    bool exists(const char* path) override
    {
        return usable() && fileSystem->exists(path);
    }

    size_t list(const char* dir, const char* suffix, char* names, size_t count, size_t nameSize) override
    {
        if (!usable() || count == 0 || nameSize < 2 || !fileSystem->exists(dir))
        {
            return 0;
        }
        int found = static_cast<int>(std::min(count, kListMax));
        fileSystem->listDirContents(
          dir,
          FileSystem::DirContentType::kFiles,
          [suffix](const char* name) {
              const size_t length = strlen(name);
              const size_t suffixLength = strlen(suffix);
              return length > suffixLength && strcasecmp(name + length - suffixLength, suffix) == 0;
          },
          listNames,
          static_cast<int>(sizeof(listNames)),
          static_cast<int>(std::min(nameSize - 1, kListNameMax)),
          found,
          listEntries);
        const size_t n = found > 0 ? static_cast<size_t>(found) : 0;
        for (size_t i = 0; i < n; i++)
        {
            snprintf(names + i * nameSize, nameSize, "%s", listEntries[i]);
        }
        return n;
    }

    // listDirContents' working space (main loop): names packed one after another, and where
    // each starts
    static constexpr size_t kListMax = 64;
    static constexpr size_t kListNameMax = 63;
    static char listNames[kListMax * (kListNameMax + 1)];
    static char* listEntries[kListMax];
};

MT_SDRAM(char) CeFileIo::listNames[CeFileIo::kListMax * (CeFileIo::kListNameMax + 1)];
MT_SDRAM(char*) CeFileIo::listEntries[CeFileIo::kListMax];

constexpr size_t kConfigBufferSize = 512;

// mods.bin with every mod's record at its largest, those of mods this build leaves out too (modsLeftOut.h).
constexpr size_t kProjectRecordSizes[] = {
    kSwitchesMaxSize,
    sizeof(project::Imports),
#if MT_HAS_HUMANIZE
    humanize::kRecordSize,
#else
    leftout::humanize,
#endif
#if MT_HAS_SWING
    swing::kRecordSize,
#else
    leftout::swing,
#endif
#if MT_HAS_MASTERFX
    sizeof(masterfx::Settings),
#else
    leftout::masterfx,
#endif
#if MT_HAS_SYNTHFX
    synthfx::kRecordSizeV4,
#else
    leftout::synthfx,
#endif
#if MT_HAS_PNEMQOL
    pnemqol::kRecordSize,
#else
    leftout::pnemqol,
#endif
#if MT_HAS_ARPFILL
    arpfill::kRecordSize,
#else
    leftout::arpfill,
#endif
#if MT_HAS_ACIDFILL
    acidfill::kRecordSize,
#else
    leftout::acidfill,
#endif
#if MT_HAS_COLORSONG
    colorsong::kMaxRecordSize,
#else
    leftout::colorsong,
#endif
#if MT_HAS_TRACKLEN
    tracklen::kMaxRecordSize,
#else
    leftout::tracklen,
#endif
#if MT_HAS_SLICETHRU
    slicethru::kRecordSize,
#else
    leftout::slicethru,
#endif
#if MT_HAS_RESAMPLE
    resample::kRecordSize,
#else
    leftout::resample,
#endif
#if MT_HAS_WR2
    wr2::kMaxRecordSize,
#else
    leftout::wr2,
#endif
    (kSynthParts - moresynths::kFirstPart) * sizeof(SynthPartSettings),
};
constexpr size_t projectBufferSize()
{
    size_t size = Store::kHeaderSize;
    for (size_t record : kProjectRecordSizes)
    {
        size += Store::kRecordHeaderSize + record;
    }
    return size;
}
constexpr size_t kProjectBufferSize = projectBufferSize();

MT_SDRAM(uint8_t) configBuffer[kConfigBufferSize];
MT_SDRAM(uint8_t) projectBuffer[kProjectBufferSize];
// Save as Template without notes: the trimmed copy of the project's mods.bin (main loop).
MT_SDRAM(uint8_t) copyBuffer[kProjectBufferSize];

CeFileIo fileIo;
Store configStore(configBuffer, kConfigBufferSize, config::kMagic);
Store projectStore(projectBuffer, kProjectBufferSize, project::kMagic);

void markProjectChanged()
{
    mtProject.values.projectNotSavedFlag |= 1;
    newFileManager.setProjectStructChanged();
}

// The open project's folder, or nullptr for a project never saved (empty path).
const char* currentProjectFolder(char* path)
{
    if (newFileManager.getCurrentProjectPath()[0] == 0)
    {
        return nullptr;
    }
    const int length = snprintf(path,
                                project::kPathSize,
                                cProjectsPathFormat,
                                newFileManager.getCurrentProjectPath(),
                                newFileManager.getCurrentProjectName());
    if (length <= 0 || static_cast<size_t>(length) >= project::kPathSize)
    {
        return nullptr;
    }
    return path;
}

} // namespace

void init(FileSystem* fileSystem)
{
    fileIo.fileSystem = fileSystem;
    PtfxLoader::clearSelectedFiles(); // its paths are in SDRAM, which isn't zeroed
    configStore.clear();
    projectStore.clear();
    registry::init();
    project::setChangedCallback(markProjectChanged);
    config::load(fileIo, configStore, defaults.data(), kModCount);
#if MT_HAS_PNEMQOL
    pnemqol::readItems(configStore, pnemqol::items); // the unit's items, from the same file
#endif
#if MT_HAS_ARPFILL
    arpfill::timeNames = arpfill::readTimeNames(configStore); // the unit's, from the same file
#endif
#if MT_HAS_SYNTHFX
    if (defaults[static_cast<size_t>(Mod::synthfx)] != 0)
    {
        synthfx::startPlugins(fileIo); // the pack onto the card, the list
    }
#endif
#if MT_HAS_MASTERFX
    if (defaults[static_cast<size_t>(Mod::masterfx)] != 0)
    {
        masterfx::startPlugins(fileIo); // the pack onto the card, the list
    }
#endif
}

void cardLent(bool lent)
{
    lentNow = lent;
}

bool cardIsLent()
{
    return lentNow;
}

void update()
{
#if MT_HAS_VISUALIZER
    visualizer::tick(); // Stop -> Play seen from any screen (RAM only)
#endif
#if MT_HAS_ARPFILL
    arpfill::update(lentNow); // the preview's rewrite; the library waits for the card
#endif
#if MT_HAS_ACIDFILL
    acidfill::update(); // the preview's rewrite
#endif
#if MT_HAS_LIVE
    if (live::wantsUpdate())
    {
        live::update(); // the engine on its own stack; needs no card
    }
#endif
    if (lentNow)
    {
        return; // USB storage mode: picks, the start marker and the slots wait for the card
    }
#if MT_HAS_SYNTHFX
    if (!synthfx::plugins::started())
    {
        if (on(Mod::synthfx)) // turned on since boot, or a project that has it
        {
            synthfx::startPlugins(fileIo);
        }
    }
    else
    {
        synthfx::plugins::update();
        synthfx::updateSlots(); // a project's slots made, old plugins let go
    }
    synthfx::convertOldPatches(); // WAVE's and PHASE's old patch effects into their slots, On or Off
#endif
#if MT_HAS_MASTERFX
    if (!masterfx::plugins::started())
    {
        if (on(Mod::masterfx)) // turned on since boot, or a project that has it
        {
            masterfx::startPlugins(fileIo);
            masterfx::apply(); // the project's plugins, now that the card is listed
        }
    }
    else
    {
        masterfx::plugins::update();
    }
#endif
}

void defaultsChanged()
{
#if MT_HAS_LIVE
    if (!liveOn())
    {
        live::setLive(false); // switched Off: nothing of it runs from here on
    }
#endif
    config::save(fileIo, configStore, defaults.data(), kModCount);
}

void projectSwitchChanged()
{
    project::setSwitches(projectStore, switches.data(), kModCount);
}

#if MT_HAS_COPYPATTERN
void copypatternPressed()
{
    copypattern::press(copypattern::ceSide());
}

void copypatternUpdate()
{
    copypattern::update(copypattern::ceSide());
}
#endif

#if MT_HAS_SWING
void projectSwingSwitchChanged()
{
    projectSwitchChanged();
    swing::switchEdited();
}
#endif

#if MT_HAS_MASTERFX
void projectMasterfxSwitchChanged()
{
    projectSwitchChanged();
    masterfx::apply();
}

void masterfxStarted()
{
    masterfx::started();
#if MT_LOCKUP_RECORDER
    lockup::arm();
#endif
}

void masterfxChosen()
{
    if (masterfx::storeIfEdited(projectStore))
    {
        project::markChanged();
    }
    masterfx::applySoon();
}

void masterfxKnobEdited()
{
    if (masterfx::storeIfEdited(projectStore))
    {
        project::markChanged();
    }
}
#endif

#if MT_HAS_COLORSONG
void projectColorsongSwitchChanged()
{
    projectSwitchChanged();
    colorsong::switchEdited();
}

void colorsongUpdate()
{
    if (colorsong::update(colorsong::ceSong(), projectStore))
    {
        project::markForWorkspaceSave();
    }
}
#endif

#if MT_HAS_TRACKLEN
void projectTracklenEdited()
{
    if (tracklen::store(projectStore))
    {
        project::markChanged();
    }
}

void tracklenTracksPasted(uint8_t sourcePattern, uint8_t destPattern, uint8_t sourceTrack, uint8_t destTrack, uint8_t tracks)
{
    if (on(Mod::tracklen) && tracklen::copyTracks(sourcePattern, destPattern, sourceTrack, destTrack, tracks))
    {
        projectTracklenEdited();
    }
}
#endif

#if MT_HAS_SONGLOOP
void projectSongloopSwitchChanged()
{
    projectSwitchChanged();
    songloop::switchEdited();
}
#endif

#if MT_HAS_RESAMPLE
void resampleRecorderStarted()
{
    resample::visitStarted(on(Mod::resample));
}

void resampleRecorderStopped()
{
    resample::visitEnded();
}

bool resampleSlotPressed(uint8_t slot, resample::Buttons buttons)
{
    if (!resample::inVisit())
    {
        return false;
    }
    resample::Settings s = resample::settings;
    if (!resample::press(slot, buttons, &s))
    {
        return false;
    }
    // Into RAM only once the record holds it, so the screen never shows a setting Save would lose.
    if (resample::store(s, projectStore))
    {
        resample::settings = s;
        project::markChanged();
    }
    return true;
}
#endif

#if MT_HAS_WR2
void wr2Changed()
{
    if (wr2::store(projectStore))
    {
        project::markChanged();
    }
}

void wr2InstrumentsDeleted(uint8_t from, uint8_t to)
{
    bool changed = false;
    for (unsigned i = from; i <= to && i < wr2::kInstruments; i++)
    {
        changed |= wr2::clearInstrument(i);
    }
    if (changed)
    {
        wr2Changed();
    }
}
#endif

#if MT_HAS_SLICETHRU
void slicethruChanged()
{
    if (slicethru::store(projectStore))
    {
        project::markChanged();
    }
}
#endif

void projectSettingEdited()
{
    registry::settingEdited(projectStore);
}

void onProjectLeaving()
{
#if MT_HAS_LIVE
    live::setLive(false);
#endif
}

void onProjectOpenCopy()
{
    char path[project::kPathSize];
    const char* folder = currentProjectFolder(path);
    if (folder == nullptr)
    {
        fileIo.remove(project::kWorkspaceFile);
        return;
    }
    project::copyIn(fileIo, projectStore, folder);
}

void onWorkspaceLoaded()
{
    char path[project::kPathSize];
    project::loadFromWorkspace(fileIo,
                               projectStore,
                               currentProjectFolder(path),
                               defaults.data(),
                               switches.data(),
                               kModCount);
#if MT_HAS_ARPFILL
    // Arp Fill's defaults for a project without its record take the project's key
    arpfill::setProjectKey(mtProject.values.padBoardRootNote, mtProject.values.padBoardScale);
    arpfill::cardChanged();
#endif
#if MT_MODS
    moresynths::load(projectStore, currentProjectFolder(path) == nullptr);
#endif
    registry::workspaceLoaded(projectStore);
}

void onWorkspaceSaved()
{
#if MT_MODS
    if (moresynths::storeIfEdited(projectStore))
    {
        project::markForWorkspaceSave(); // CE marked the project when the setting was edited
    }
#endif
    project::saveToWorkspace(fileIo, projectStore);
}

void onProjectSaved()
{
    char path[project::kPathSize];
    const char* folder = currentProjectFolder(path);
    if (folder != nullptr)
    {
        project::saveToProject(fileIo, projectStore, folder);
    }
}

#if MT_HAS_ARPFILL
FileIo& arpfillFiles()
{
    return fileIo;
}

void arpfill::timeNamesChanged()
{
    writeTimeNames(configStore, timeNames);
    config::save(fileIo, configStore, defaults.data(), kModCount);
}
#endif

#if MT_HAS_PNEMQOL
void pnemqol::itemsChanged()
{
    if (!itemOn(kSynthMute))
    {
        reset(); // Off: every synth plays
    }
    writeItems(configStore, items);
    config::save(fileIo, configStore, defaults.data(), kModCount);
}
#endif

void onProjectCopySaved(const char* folder, bool withNotes)
{
    if (folder == nullptr)
    {
        return;
    }
    if (withNotes)
    {
        project::saveToProject(fileIo, projectStore, folder);
        return;
    }

    // The open project's records stay as they are: the copy is trimmed in its own buffer.
    Store copy(copyBuffer, sizeof(copyBuffer), project::kMagic);
    const size_t size = projectStore.finalize();
    memcpy(copyBuffer, projectStore.image(), size);
    if (!copy.validate(size))
    {
        copy.clear();
    }
    templates::trimWithoutNotes(copy);
    project::saveToProject(fileIo, copy, folder);
}

} // namespace mods

#endif // MT_MODS && !MT_HOST_TEST
