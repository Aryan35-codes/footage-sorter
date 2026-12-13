# Footage Sorter: how to use (one page)

**What it does:** Takes footage from one or more cameras and puts **one copy** of every clip and photo into an event folder, **sorted by the real shoot time**. It also groups clips by **scene** (location) and **people**. Your original files are **never changed, moved or renamed**.

---

## 1. Install (once per computer)

Open the repo page (github.com/Aryan35-codes/footage-sorter) and click the **Download** button for your computer, or use these direct links:

| Computer | File | Install |
|---|---|---|
| Windows 10/11 | [FootageSorter-Windows-Setup.exe](https://github.com/Aryan35-codes/footage-sorter/releases/latest/download/FootageSorter-Windows-Setup.exe) | Double-click → Next → Install. If Windows shows *"Windows protected your PC"*: click **More info → Run anyway** (first time only). |
| Mac with Apple chip (M1–M4) | [FootageSorter-Mac-AppleSilicon.dmg](https://github.com/Aryan35-codes/footage-sorter/releases/latest/download/FootageSorter-Mac-AppleSilicon.dmg) | Open it, drag **Footage Sorter** onto **Applications**. |
| Older Intel Mac | [FootageSorter-Mac-Intel.dmg](https://github.com/Aryan35-codes/footage-sorter/releases/latest/download/FootageSorter-Mac-Intel.dmg) | Same as above. |

**Mac, first launch only:** if macOS says it *can't verify the developer*, open **System Settings → Privacy & Security**, scroll down, click **Open Anyway**, and confirm.

Everything is included: FFmpeg, ExifTool and the face models. There's nothing else to install, and no internet is needed after downloading. An NVIDIA graphics card is used automatically if present; on newer Macs, the Apple chip is used. Otherwise the normal processor (CPU) does the work.

*Backup option (no installer):* download the [source ZIP](https://github.com/Aryan35-codes/footage-sorter/archive/refs/heads/main.zip), unzip it, and double-click `Install (Windows).bat` or `Install (Mac).command`.

**Updating:** download the newer file from Releases and install it over the old one. Your settings, folders and events are kept.

## 2. First-time setup (once)

1. **Add folder…** for each place you keep footage (for example `D:\Shoots` or your external drive).
2. **Choose…** the **main output folder** (for example `D:\Sorted`). It must be *outside* your footage folders, and the app checks this.
3. Mac only: the first time, macOS asks *"Allow access to files on a removable volume?"* Click **Allow**.

## 3. Sorting a shoot

1. Tick **☐ → ☑** next to the folder(s) to sort.
2. Click **Sort ticked folders ▶**. The app scans and reads the dates. Nothing is copied yet.
3. **Check & choose event** window:
   - **Cameras:** if one camera's clock was wrong, the app often *suggests* a correction (for example `+00:03:12`). Check it, change it if needed, and click **Apply clock changes**.
   - **Each shoot day:** pick an **existing event** (for example Day 2 of a wedding, usually pre-selected), **Same as the row above**, or **➕ New event…** and type a name such as `Sharma Wedding`. The date is added in front automatically.
4. Click **Start sorting ▶**. When it's done, click **Open catalogue**.

A shoot day runs from **5 am to 5 am**, so a sangeet or after-party that goes past midnight stays on its own day.

## 4. What you get

```
D:\Sorted\2026-12-10_Sharma_Wedding\
├── Timeline\          ← every file once, all cameras, in shoot order
│     2026-12-10_14-30-02_CamA_S01_C0011.MP4
│     (date_time_camera_scene_original-name)
├── _Needs_Review\     ← files without a reliable date inside (check these)
├── Catalogue.html     ← open in a browser: filter by person, scene, day, camera
├── shoot_log.csv      ← opens in Excel: every file, original path, time, scene, people
├── Edit_Import\       ← Premiere (Premiere_Bins.xml) and Resolve (Resolve_Metadata.csv)
└── Unsupported_files.txt  ← only if some files could not be read
```

- **Name people and scenes:** click **Name people & scenes…**, type names (for example P01 → *Bride*), and merge a person who was split in two. The catalogue updates, and **file names never change**, so editing projects don't break.
- **Premiere Pro:** File → Import → `Edit_Import\Premiere_Bins.xml` gives bins By Scene / By Person / By Camera. They point at `Timeline\` and use no extra space.
- **DaVinci Resolve:** import the `Timeline` folder, then in the Media Pool right-click → *Import Metadata* → `Resolve_Metadata.csv` (match by file name). Then make Smart Bins on Scene / Keywords (people) / Camera #.

## 5. Watch folders (optional)

Select a folder and click **Watch on/off**. Keep the app open (it can be minimised). When new footage is copied into that folder, the app asks *"New footage found… sort now?"* and then which event it belongs to.

## 6. Good to know

- **Unsupported formats** (for example `.braw`, `.r3d`, or files the computer can't play) are skipped, and you get a list saying *"Please convert them to MP4 or MOV and run the sort again."*
- **Running the same card twice is safe:** files already sorted are skipped.
- **Speed:** *Fast* (no people), *Standard* (recommended) or *Thorough* (finds smaller faces). Only a few small frames per clip are looked at, never the whole video.
- **People detection:** it finds clear, front-facing faces. Backs of heads, very wide shots and tiny faces in crowds may be missed. Those clips are still sorted by time and scene.
- **Nothing leaves the computer:** everything runs offline, apart from the one-time model download.
