# Changelog

All notable changes to Micro View are listed in this file.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). The third digit of the version goes up when finished tickets go into `main`. The maintainer decides when the first or the second digit changes.

## [Unreleased]

## [1.8.4] - 2026-12-31

Versions 1.8.2 and 1.8.3 were not released. Their changes are in this version.

### Added

- **Start watching** (Capture tab): the app takes a snapshot by itself when a set part of the picture changes, for example when you put a new part below the lens. Type the change in percent. The app waits until the picture is still, and it does not save the empty view again. The button shows the change now and the number of snapshots. The pictures go into the capture folder, or into the open project.
- **Project log** (Project menu): each project has a log of the user actions. It shows the time, the name of the user who is signed in to Windows, Linux or macOS, the action and the detail. You can search it, select one user, and export it for a spreadsheet. The log is in the project file, so a copy of the project has it too.

### Security

- The app checks a project from another person better before it uses the files and the settings in it. Open a project of a person that you do not know only with this version or a newer one.
- **Open** in the **Project files** window asks first when the file is not a picture, a video, or a PDF, TXT or CSV file. Such a file can hold a program.
- The app reads only PNG, JPG, BMP, TIFF, WebP and GIF pictures. A picture that is damaged or too large no longer stops the save of the other files in a project.
- A report shows only pictures from its own folder.
- The app starts a downloaded setup program only when GitHub gives its checksum and the checksum is correct.
- The app needs Pillow 13 or newer. If you run the app from the source files, run `python -m pip install -r requirements.txt` one time.

### Changed

- The live picture is faster: the window shows about two times as many pictures in a second.
- The window no longer stops while a large video goes into a project, and the row of pictures at the bottom updates faster after a snapshot.
- **Show height map** is now next to **Start focus stack**, to make room in the Capture tab.
- **Tour**: the frame around a control has the accent colour in a light theme. Before, it was yellow in each theme, which is hard to see on a light window.

## [1.8.1] - 2026-12-30

### Added

- **Search the web**: a new button in the Inspect tab helps you find out what you see. It copies the picture and opens a search page in your browser, where you paste the picture. Select Google, Bing or TinEye in the list. Google is the default. The app itself sends no picture.

### Changed

- **Finish stitching** fits all pieces together before it shows the large picture. Before, small errors added up when you went around an area and came back, and a word could be in the picture two times. It also corrects a small tilt of the microscope. This takes some seconds. The text above the picture shows how far it is, and the button is locked until the large picture shows.
- **Stitching** shows the areas that are not stitched yet. On the map they have stripes, and a dashed line moves along each edge. Before, they were black, as a dark part of the object is. The map is also larger.
- **Stitching** replaces soft content with a sharper view more often. Hold the view on an area that is a little soft: when the focus is better now, the app replaces each part that is sharper. Before, the whole view had to be much sharper.
- **Stitching** finds the position again from any view that overlaps the stitched picture, also after a long time. Before, you had to move the part back to the last piece exactly, and stitching looked as if it had stopped.
- **Stitching** puts a piece into the large picture only when its fine details fit the stitched picture surely. Before, a piece could go to a wrong place after a fast move. Now the app leaves a hole, and you move back to fill it.
- **Stitching** waits for the focus. A microscope with autofocus gives soft pictures for a moment after each move. The app does not use them.
- **Stitching** works with a microscope in the hand. It finds the place, the angle and the size of each view, and turns and sizes the piece to fit. It corrects a turn of up to 25 degrees, and a change of height that makes the picture up to 30 % larger or smaller.
- **Stitching** makes larger pictures: 120 megapixels, before 64. The hint **Almost full. Finish soon.** shows before the limit. When the app finishes at the limit, the message says why.
- **Stitching** shows a hint above the picture: **Good. Move on.**, **Too fast. Slow down.**, **Wait for focus.**, **No sure match. Move back a little.**, **Turned too far. Turn back.**, **Height changed. Go back to it.** or **Position lost. Move back to the map.** The frame on the map has the colour of the hint.
- **Stitching** does not put a soft picture on top of a sharp area. A slow second pass repairs a soft area.
- **Stitching** makes the brightness of each new piece equal to the stitched picture, and the new piece fades into it. The seams are harder to see.

### Fixed

- **Camera controls**: some cameras list the gain or the white balance and take each value, but their picture does not change. The window showed sliders that did nothing. The app now tests each control with the picture, one time for each camera model, and does not show a control without effect. The test uses values at the ends and inside the range, because the microscope `0AC8:3420` ignores its highest white balance. A note names these controls, and **Test again** repeats the test. The microscope `349C:3601` is such a camera.

## [1.8.0] - 2026-12-29

### Added

- **Camera controls** (Capture tab): set the exposure, the gain, the white balance and the focus inside the camera. The window shows only the controls that the camera has. The app keeps the values for each camera. Windows only.
- **Name camera…** (Capture tab): give each camera your own name, for example "Round microscope". The camera list, the question "Which camera is your microscope?" and the messages about calibrations show this name. An empty name brings back the USB name.
- **Line up with the reference** (Compare tab): the app moves and turns the picture to fit the reference. The edges that are only in one picture do not count. If there is no reliable match, the app shows a message.
- **Areas to check** (Compare tab): mark areas on the reference, each with a name and a limit. So the alarm finds one small missing part. The app lines up each area by its own surroundings, because a high part moves more in the picture than its base. The inspection log shows the result of each area.
- **Save reference…** keeps the reference and its areas in one file.
- `tools/make_wiki.py` builds the wiki pages from the manual, the README and `CONTRIBUTING.md`.

### Changed

- **Auto (microscope)** now finds any microscope that you selected one time, not only the model `349C:3601`.
- When **Auto** finds no known microscope, the app asks "Which camera is your microscope?" and shows the cameras. It does not open a webcam that you did not select.
- macOS: **Auto** no longer opens the first camera without a question, because that is usually the webcam.

### Fixed

- **Count objects**: the label of an object with a bend is now on the object. Before, it could be next to it. Labels that cover each other move apart, and a thin line shows which object they belong to.
- **Windows uninstaller**: when Micro View was open, the removal left most of the program files on the computer. The uninstaller now asks you to close Micro View first.

## [1.7.1] - 2026-12-28

### Fixed

- **Count objects** gave an area that was too small for long, thin objects and for objects with an irregular outline. It did not find some long, straight objects at all. The outline now follows the object more closely and goes along the outer edge of its pixels. Thank you to [sakuramisakas-max](https://github.com/sakuramisakas-max) for this correction ([pull request 15](https://github.com/Jellono/MicroView/pull/15)).
- **Count objects** gave an area that was too small for small objects with square corners. The area of each outline is now the pixel count of the object.
- **Second start**: when Micro View is already open, a second start shows the open window. Before, a second window opened, could not use the camera, and could replace the settings and calibrations of the first window.

## [1.7.0] - 2026-12-28

### Added

- **Frame rate**: the right end of the status line always shows how many pictures the camera gives in one second (FPS).

### Changed

- **Resolution** (Capture tab): the list shows all the picture sizes that the connected camera has, for example 3840x2160. Before, the list always had the same three sizes. If a camera does not have the saved size, the app uses the nearest smaller one.
- **Calibration**: each calibration now belongs to the microscope that made it. With a different microscope, the app shows a warning and gives sizes in pixels. You can add a note about the zoom position and the focus height.
- A calibration from an older version does not say which microscope made it. Click **Use with this microscope** (Measure tab) one time to use it again.

### Fixed

- **Live stitching** lost its position on some computers, mostly at 1920x1080 and other 16:9 sizes. The large picture then stayed at one piece.

## [1.6.0] - 2026-12-28

### Added

- **Check version** (toolbar): the app asks GitHub for a newer version at each start, and when you click the button. When GitHub has one, the button turns green and shows the number.
- **Update in place**: a click on the green button updates the copy of the app that runs, in its own folder.
  - The installed Windows program downloads the setup program and runs it for its folder. The app starts again at the end.
  - A Git clone runs `git pull --ff-only`.
  - A folder with the source files gets the files of the new release.
  - Any other copy opens the download page.
- **Help > Check at each start** turns the automatic check off and on. **Help** also shows the version of the app.
- Each download is checked: the address must be in the Micro View repository, and the size and the SHA-256 sum must be right.

### Changed

- The macOS tests run one time each week and on demand, not at each change.

## [1.5.0] - 2026-12-23

### Added

- **Snap to edges** (Measure tab): the ends of a Distance jump to the nearest sharp edge along the line.
- **Tolerance check**: with a nominal size and a tolerance, each new Distance shows OK in green or OUT in red. The inspection log gets the result.
- **Count objects**: finds the separate objects in the picture and outlines each one with its area.
- **Save marks / Load marks**: use the marks of one part again on the next part.
- **Lens correction**: the app finds the bend of the lens from the printed calibration grid and straightens the picture.
- **Height map** (Capture tab): after a focus stack, shows which areas of the part are high and which are low.
- **Read code** (Inspect tab): reads a QR code or a barcode into the Part box.
- **Report as PDF**: the inspection report as a PDF file, six parts on a page.
- **Highlight** compare mode and a **difference alarm** (Compare tab): the app marks what differs from the reference in red, shows the difference in percent, and warns above a limit.

## [1.4.0] - 2026-12-23

### Added

- **Live stitching** (Capture tab): slide a part below the lens and get one large picture of it. A map in the corner shows the progress. The large picture keeps the calibration, so you can measure a part that is larger than the view.
- **Windows installer**: `MicroView-Setup-<version>.exe` installs the app without Python. GitHub builds it for each release.
- An app icon, and the argument `--self-test` that checks if the program is complete.

## [1.3.0] - 2026-12-23

### Added

- **Themes** (Project > Theme): Micro View (the original look), Light, Dark, Crimson, Crimson dark, Graphite, Sand and High contrast. "Follow Windows" uses the light or dark setting of Windows.
- The title bar of each window follows the theme on Windows 10 and 11.

### Fixed

- The app no longer crashes when you select a theme from the Project menu.
- The window no longer opens off the screen when the monitor it was last on is gone. It moves to the main screen.

### Changed

- The scale bar, crosshair and grid keep one colour in all themes, because they are drawn into saved pictures.

## [1.2.0] - 2026-12-23

### Added

- **File locations** (Project > File locations…): see, open and change the folders for captures, projects, and the settings and log.
- **User manual** with pictures in `docs/manual`.
- Requirements for Windows, Linux and macOS in the README, and a photo of the microscope.
- The environment variable `MICROVIEW_HOME` sets the folder for the settings and the log, for a portable copy.
- First support for macOS and Linux: camera selection, opening and printing files, mouse wheel and right-click. Not yet tested on those systems.

### Changed

- The app no longer writes into its program folder. Each user has separate files:
  - Settings and log: `%APPDATA%\MicroView` on Windows, `~/Library/Application Support/MicroView` on macOS, `~/.config/MicroView` on Linux. The files are now named `settings.json` and `microview.log`.
  - New captures: `Pictures/MicroView`.
  - New projects: `Documents/MicroView`.
- Settings from an older version are copied over at the first start. The capture folder you used stays in use.

## [1.1.0] - 2026-12-23

### Added

- **Projects.** A project is one `.mvproj` file (SQLite) with the settings, calibrations, pictures, videos and other files of a job.
  - Create, open, save, rename and close a project from the new **Project** button.
  - The last project opens again when the app starts. A green badge, the window title and a notice show which project is open.
  - **Project files** window: add, export, delete, annotate, find and sort the files of the project.
  - Recent projects, project notes, and "Save a copy" for a backup.
  - A warning when you close the app or a project with changes that are not saved.
- **Calibration grids.** The Measure tab has a **Print calibration grid…** button. It prints a page of 1 cm squares with 1 mm ticks, or 1 inch squares with 1/16 inch ticks.
- **Sample project** with one annotated picture for each feature.
- Automated tests, run by GitHub for each push and pull request.

### Changed

- The code is now a Python package in the `microview` folder. Start the app with `microview.pyw` (was `microscope.pyw`) or with `python -m microview`.
- The guide moved from `help/` to `docs/`.
- All source files have full comments.

## [1.0.0] - 2026-12-22

### Added

- First release: live view, image adjustments, calibrated measuring, capture, inspection log and compare, with a guided tour, animated tips and F1 help.

[Unreleased]: https://github.com/Jellono/MicroView/compare/v1.8.4...main
[1.8.4]: https://github.com/Jellono/MicroView/compare/v1.8.1...v1.8.4
[1.8.1]: https://github.com/Jellono/MicroView/compare/v1.8.0...v1.8.1
[1.8.0]: https://github.com/Jellono/MicroView/compare/v1.7.1...v1.8.0
[1.7.1]: https://github.com/Jellono/MicroView/compare/v1.7.0...v1.7.1
[1.7.0]: https://github.com/Jellono/MicroView/compare/v1.6.0...v1.7.0
[1.6.0]: https://github.com/Jellono/MicroView/compare/v1.4.0...v1.6.0
[1.4.0]: https://github.com/Jellono/MicroView/releases/tag/v1.4.0
