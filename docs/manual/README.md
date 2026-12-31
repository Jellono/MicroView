# Micro View user manual

This manual shows you how to use Micro View with a USB microscope. The pictures of the parts come from the [sample project](../../Sample%20Project) in this repository.

**Version 1.5** · Author: David Libby

![The Micro View main window](img/main_window.png)

## Contents

1. [Install and start](#1-install-and-start)
2. [The main window](#2-the-main-window)
3. [Look at a part](#3-look-at-a-part)
4. [Improve the picture (Image tab)](#4-improve-the-picture-image-tab)
5. [Calibrate](#5-calibrate)
6. [Measure and mark (Measure tab)](#6-measure-and-mark-measure-tab)
7. [Save pictures and videos (Capture tab)](#7-save-pictures-and-videos-capture-tab)
8. [Inspect parts (Inspect tab)](#8-inspect-parts-inspect-tab)
9. [Compare with a good part (Compare tab)](#9-compare-with-a-good-part-compare-tab)
10. [Projects](#10-projects)
11. [Where your files are](#11-where-your-files-are)
12. [Themes](#12-themes)
13. [Keys and mouse](#13-keys-and-mouse)
14. [If something is wrong](#14-if-something-is-wrong)

---

## 1. Install and start

<img src="../img/my_microscope.jpg" alt="The microscope on a printed calibration grid" width="360" align="right">

**What you need**

| System | Requirement |
|---|---|
| All | Python 3.12 or later with Tkinter, a USB microscope, a free USB port |
| Windows (tested) | Windows 10 or 11. Python from python.org. |
| Linux (not tested) | `python3-tk`, and your user in the `video` group |
| macOS (not tested) | macOS 12 or later. Python from python.org. Permission to use the camera. |

The [main page](../../README.md#requirements) has the full list.

The picture shows the microscope on a printed calibration grid.

<br clear="right">

**Windows: use the installer**

You do not need Python for this.

1. Open the [releases page](https://github.com/Jellono/MicroView/releases/latest).
2. Download `MicroView-Setup-<version>.exe`.
3. Run the file. Windows can show the warning "Windows protected your PC", because the installer is not signed. Click **More info**, then **Run anyway**.
4. Connect the microscope with its USB cable.
5. Select **PC Camera** on the screen of the microscope.
6. Start **Micro View** from the Start menu.

**All systems: run from the source**

1. Download or clone this repository.
2. Open a terminal in the `MicroView` folder.
3. Install the packages:
   ```
   python -m pip install -r requirements.txt
   ```
4. Connect the microscope with its USB cable.
5. Select **PC Camera** on the screen of the microscope.
6. Double-click `microview.pyw`.

A tour starts the first time. It shows each feature in turn. Click **Tour** on the toolbar to see it again.

### Get help in the app

- Hold the mouse over a control. A tip with a moving picture shows what the control does.
- Press <kbd>F1</kbd> for help about the control under the mouse.
- Click **Help** for the guide and the list of keys.

![A picture tip](../img/tip.png)

### Update the app

The app asks GitHub for the newest version at each start. It sends no data about you or your computer.

1. Look at the button at the top right of the toolbar.
   - **Check version**: the app knows of no newer version. Click the button to ask GitHub now.
   - A green **New version** button with a number: GitHub has a newer version.
2. Click the green **New version** button. The app tells you what it will do.
3. Click **Yes**.

The app updates the copy that runs, in the folder that it runs from.

| Your copy | What the update does |
|---|---|
| The installed Windows program | Downloads the setup program, closes, updates the folder, and starts again |
| A Git clone | Runs `git pull --ff-only`, then starts again |
| The source files from a ZIP file | Replaces the files in the folder with the files of the new version, then starts again |
| Any other copy | Opens the download page in your browser |

Your settings, pictures and projects are not changed.

The app asks you to save an open project before it closes. If you click **Cancel** there, the update stops.

To stop the check at each start, click **Help**, then **Check at each start**.

---

## 2. The main window

![The main window with numbers](img/main_window.png)

| No. | Part | Use |
|---|---|---|
| 1 | Toolbar | The actions you use most: Project, Snapshot, Record, Freeze, Open, zoom and turn. |
| 2 | Focus meter | Shows how sharp the picture is. Longer is sharper. |
| 3 | Project badge | Shows the open project in green. Click it to see the files in the project. |
| 4 | Picture | The live picture from the microscope, or a saved picture. |
| 5 | Scale bar | Shows the real size, after you calibrate. |
| 6 | Tabs | Image, Measure, Capture, Inspect and Compare. |
| 7 | Recent pictures | Your newest snapshots. Click one to open it. |
| 8 | Status line | Camera state, picture size and zoom. The frame rate (**FPS**) is at the right end and always stays visible. |

---

## 3. Look at a part

1. Put the part under the microscope.
2. Turn the focus wheel until the **focus meter** is as long as it gets.
3. Turn the mouse wheel to zoom in and out.
4. Drag with the right mouse button to move the picture.

| Button | Key | Result |
|---|---|---|
| **Freeze** | <kbd>Space</kbd> | Holds the picture still. Click again to go live. |
| **Fit** | <kbd>F</kbd> | Shows the whole picture. |
| **1:1** | <kbd>1</kbd> | Shows each camera pixel at full size. |
| **Rotate** | <kbd>R</kbd> | Turns the picture a quarter turn. |
| **Mirror** | <kbd>H</kbd> | Swaps left and right. |
| **Flip** | | Turns the picture upside down. |
| **Full screen** | <kbd>F11</kbd> | Fills the screen. Press <kbd>Esc</kbd> to go back. |
| **Open…** | <kbd>Ctrl</kbd>+<kbd>O</kbd> | Opens a saved picture, so you can measure on it. |

> **Tip:** The focus meter remembers the sharpest view so far. Click the meter to start again with a new part.

![The focus meter](../img/focus.gif)

---

## 4. Improve the picture (Image tab)

<img src="img/tab_image.png" alt="The Image tab" width="300" align="right">

The Image tab changes how the picture looks. It does not change the microscope.

- Drag a slider to change a value.
- Double-click a slider to set it back.
- Click **Reset all adjustments** to set the full tab back.

The **histogram** at the bottom shows dark tones on the left and bright tones on the right. If the curve piles up against an edge, detail is lost.

<br clear="right">

### Sliders

The first picture is the live view with no adjustment. Each other picture shows one slider.

| | |
|---|---|
| ![Live view](img/sample_01_live_view.jpg) **Live view.** No adjustment. | ![Brightness](img/sample_02_brightness.jpg) **Brightness.** Makes the picture lighter or darker. |
| ![Contrast](img/sample_03_contrast.jpg) **Contrast.** Makes edges stand out. | ![Gamma](img/sample_04_gamma.jpg) **Gamma.** Brings out detail in dark areas. |
| ![Colour](img/sample_05_colour.jpg) **Colour.** 0 is grey, 1 is normal, higher is more vivid. | ![Sharpen](img/sample_06_sharpen.jpg) **Sharpen.** Makes edges crisp. It cannot repair a picture that is out of focus. |
| ![Local contrast](img/sample_07_local_contrast.jpg) **Local contrast.** Evens out the light and lifts faint detail. | ![Auto white balance](img/sample_09_white_balance_auto.jpg) **White balance > Auto.** Balances the colours. |

**Noise averaging** blends several frames into a cleaner picture. Keep the part still, or it smears.

### White balance

- **Auto** balances the colours over the whole picture.
- **Pick white…** lets you click something that must be white or grey.
- **Reset** goes back to the colours of the camera.

### View styles

The **View** list shows the same part in different ways. Negative and Edges can make faint marks and cracks easier to see.

| | |
|---|---|
| ![Greyscale](img/sample_10_view_greyscale.jpg) **Greyscale** | ![Negative](img/sample_11_view_negative.jpg) **Negative** |
| ![False colour](img/sample_12_view_false_colour.jpg) **False colour** | ![Edges](img/sample_13_view_edges.jpg) **Edges** |

### Focus peaking

Select **Focus peaking** (key <kbd>K</kbd>). The app paints the parts that are in focus red while you turn the focus wheel. The **Peaking threshold** slider sets how many edges get paint.

![Focus peaking](img/sample_15_focus_peaking.jpg)

---

## 5. Calibrate

Sizes show in pixels until you calibrate. A calibration tells the app how large things really are.

> **Important:** A calibration is correct only for one microscope, one zoom, one focus height and one resolution. Calibrate again when you change one of these. You can save one calibration for each setup.

### Calibrate with a ruler

1. Put a ruler under the microscope, at the same height as your parts.
2. Focus on the ruler.
3. Press <kbd>Space</kbd> to freeze the picture.
4. On the **Measure** tab, select your unit.
5. Click **Calibrate…**
6. Drag from the left edge of one ruler mark to the left edge of another. A longer line is more accurate.
7. Type the real length, for example `5`, `0.5` or `1/8`.
8. Give the calibration a name.
9. Type a note about the zoom position and the focus height. The note can stay empty.
10. Measure a different part of the ruler to check the result.

![How to calibrate](../img/calibrate.gif)

### More than one microscope

Each calibration belongs to the microscope that made it. With a different microscope, the app shows a warning, and sizes show in pixels. Calibrate each microscope, and give each calibration its own name.

The app cannot see the zoom or the focus height. Compare them with your note before you measure. The app also cannot tell two microscopes of the same model apart.

A calibration from version 1.5.0 or older does not say which microscope made it. Do these steps before you use it:

1. Connect the microscope that made the calibration.
2. On the **Measure** tab, select the calibration.
3. Click **Use with this microscope**. The app shows this button only for an old calibration.
4. Compare the name of the microscope in the question. If it is correct, click **Yes**.

If you are not sure which microscope made it, calibrate again.

### No ruler? Print a calibration grid

<img src="img/print_grid.png" alt="The Print calibration grid window" width="330" align="right">

1. On the **Measure** tab, click **Print calibration grid…**
2. Select **Metric** (1 cm squares, 1 mm ticks) or **Imperial** (1 inch squares, 1/16 inch ticks).
3. Click **Print** to use your default printer. Click **Open** to see the page first.
4. Print at **100% (Actual size)**, not "Fit to page".
5. Measure the printed grid with a ruler. The correct size is written under the grid.
6. Put the page under the microscope and calibrate as above.

The two pages are also in the [`calibration`](../../calibration) folder.

<br clear="right">

---

## 6. Measure and mark (Measure tab)

![Marks on the picture](img/measure_tools.png)

<img src="img/tab_measure.png" alt="The Measure tab" width="300" align="right">

1. Press <kbd>Space</kbd> to freeze the picture. This stops shake.
2. Click a tool.
3. Draw on the picture.

- The coloured squares set the colour of the next mark.
- **Undo** (<kbd>Ctrl</kbd>+<kbd>Z</kbd>) removes the last mark.
- **Clear marks** (<kbd>Delete</kbd>) removes all marks.
- **Copy values** copies all measurements, ready to paste into a spreadsheet.
- **Show sizes in** changes the unit: mm, µm, in or mil. Existing marks change too.

<br clear="right">

### The tools

| Tool | How to draw | Example from the sample project |
|---|---|---|
| **Distance** (<kbd>D</kbd>) | Drag from one edge to the other. Hold <kbd>Shift</kbd> to keep the line straight. | ![Distance](img/sample_19_measure_distance.jpg) |
| **Rectangle** | Drag from corner to corner. Shows width, height and area. | ![Rectangle](img/sample_20_measure_rectangle.jpg) |
| **Circle** | Start at the centre and drag to the edge. Shows diameter and area. | ![Circle](img/sample_21_measure_circle.jpg) |
| **Angle** | Click three points: one end, the corner, the other end. | ![Angle](img/sample_22_measure_angle.jpg) |
| **Area** | Click around a shape. Double-click or press <kbd>Enter</kbd> to finish. Shows area and perimeter. | ![Area](img/sample_23_measure_area.jpg) |
| **Arrow** and **Note** | Arrow: drag toward the detail, then type a label. Note: click a spot and type. | ![Arrow and Note](img/sample_24_arrow_and_note.jpg) |
| **Pan** (<kbd>P</kbd>) | Drag to move the picture when you are zoomed in. | |

### Snap to edges

Tick **Snap to edges**. The ends of a new Distance then jump to the nearest sharp edge along the line. You do not need to hit the edge exactly, and two people get the same result.

### Check a size against a tolerance

1. Calibrate the picture.
2. Type the size the part must have in **Nominal**.
3. Type the allowed difference in the **±** box.
4. Draw a Distance.

The mark shows **OK** in green, or **OUT** in red with the difference. When you log a result on the Inspect tab, the notes get the number of measurements inside the tolerance. Empty the Nominal box to stop the check.

![A size inside the tolerance and a size outside it](img/tolerance.jpg)

### Count objects

Click **Count objects**. The app freezes the picture, finds the separate objects and outlines each one with its area. The status line shows the number and the mean area. **Copy values** copies the list for a spreadsheet.

![Eight objects, each with its area](img/count_objects.jpg)

- The objects must be clearly darker or brighter than the background.
- Objects that touch count as one object.
- At most 300 objects are marked, the largest first.

### Use the same marks on the next part

1. Put the marks on a good part.
2. Click **Save marks…** and give the file a name.
3. Put the next part below the lens.
4. Click **Load marks…** and select the file.
5. Move the part until the marks fit.

Each mark measures the new part, and a tolerance is checked again.

### Correct the lens

A cheap lens bends straight lines near the edge of the picture. Sizes near the edge are then wrong.

1. Print a calibration grid.
2. Put the grid below the lens, in focus. The lines must go across the full picture.
3. Click **Correct lens from grid**.
4. Calibrate again.

The app finds the bend and straightens the live picture from then on. **Lens correction off** shows the picture as the camera gives it.

![The grid before and after the lens correction](img/lens_correction.jpg)

*The pictures of this section show drawn test scenes, not real parts.*

### Guides

The guides help you judge size and position. The picture shows all three.

- **Scale bar** shows the real size on screen and in saved pictures.
- **Crosshair** (<kbd>C</kbd>) marks the exact centre.
- **Grid** (<kbd>G</kbd>) draws evenly spaced lines, in real units after you calibrate.

![Scale bar, crosshair and grid](img/sample_26_guides_scale_bar_crosshair_grid.jpg)

---

## 7. Save pictures and videos (Capture tab)

<img src="img/tab_capture.png" alt="The Capture tab" width="300" align="right">

### Snapshot

Click **Snapshot** on the toolbar, or press <kbd>S</kbd>. The app saves the picture you see.

- **PNG** keeps all detail. **JPG** makes a smaller file.
- **Include marks and scale bar** draws your marks into the saved picture.
- **Also save a copy without marks** saves a second picture with `_clean` in its name.
- **Snapshot in 3 s** gives you three seconds to let go of the microscope.

### Snapshot at a change

The app can take a snapshot by itself when enough of the picture changes. Use it to photograph many parts, one after the other.

1. Take all parts away from the lens. The app does not save this empty view again.
2. Type the change in percent, for example 5.
3. Click **Start watching**.
4. Put a part below the lens and take your hand away. The app waits until the picture is still for one second, and saves it.
5. Take the part away and put the next one below the lens.
6. Click the button again to stop.

While the app watches, the button shows the change now and the number of snapshots. Use this to find a good number: it must be lower than the change that a part makes. You can change the number at any time.

- The app compares the picture with the last snapshot. So a slow change adds up, and gives a snapshot when it is large enough.
- A picture that moves all the time gives a snapshot every five seconds.
- A large change of the light also counts as a change.
- The app does not watch while the picture is frozen, or during a focus stack or stitching.
- The pictures go into your captures folder. While a project is open, they go into the project.

### Video

Click **Record** on the toolbar, or press <kbd>V</kbd>. Click again to stop and save.

### Camera

**Auto (microscope)** looks for these cameras, in this order:

1. The camera that you selected last and that gave a picture.
2. The microscope model with the USB ID `349C:3601`.

If **Auto** finds neither, the app asks "Which camera is your microscope?" Click the name of your microscope. The app remembers it, so **Auto** finds it the next time.

**Auto** does not open a webcam that you did not select. If you select a webcam by name, **Auto** remembers the webcam. Select your microscope again to correct this.

#### Give a camera your own name

The USB names of cameras, for example `HD video`, can be hard to tell apart. You can give each camera a name that you know.

1. Select the camera in the list, and wait for its picture.
2. Click **Name camera…**
3. Type a name, for example "Round microscope".

The camera list, the question "Which camera is your microscope?" and the messages about calibrations then show this name. The app keeps the name on this computer, also when you use a different USB port. Leave the name empty to use the USB name again.

Two microscopes of the same model have the same USB ID, so they get the same name.

The second list shows all the picture sizes that the connected camera has, the largest first. A larger size shows more detail, but it can be slower. If the camera does not have the size that you used before, the app uses the nearest smaller one.

A calibration is correct only for one resolution. Calibrate again when you change it.

### Camera controls

The sliders in the Image tab change the picture after the capture. The camera controls change the capture itself. They can bring back detail in areas that are fully white or fully black.

1. Click **Camera controls…** in the Capture tab.
2. Clear **Automatic** for a control to set it yourself.
3. Move the slider and look at the live picture.

| Control | Use |
|---|---|
| **Exposure** | A lower value brings back detail in bright areas. A higher value shows more in dark areas, but the frame rate can become lower. |
| **Gain** | Makes a dark picture brighter. It also makes the noise brighter. Try more light or a higher exposure first. |
| **White balance** | Set it so that white parts look white. |
| **Focus** | Only for a camera with a focus motor. Calibrate again after you change it. |

The window shows only the controls that your camera has. Many microscopes have no control, or only some of them. Some cameras show a control but do not change it. Then the slider turns off and shows "only the camera sets this".

Some cameras list a control and take each value, but their picture stays the same. Micro View tests this one time for each camera model, at the first connection. The test sets each control to different values and compares the pictures. It takes about five seconds, and the picture stands still in that time. The window does not show a control that failed the test, and a note names it. Use the sliders in the Image tab for such a camera.

The test needs a steady picture that is not almost black or almost white. If the picture is not like that, the test waits for the next connection. Click **Test again** in the note to repeat the test, for example with a different part under the microscope.

Each camera has its own scale for the values, so the same number is not the same setting on a different camera. **Camera defaults** sets the values of the camera maker. The app keeps your values for each camera, and sets them again when the camera connects.

This function works on Windows only.

<br clear="right">

### Time-lapse

1. Type the seconds between pictures.
2. Type the number of pictures.
3. Click **Start time-lapse**.

The app takes the pictures and joins them into a video. Use this for slow changes, such as drying or corrosion.

![Time-lapse](../img/lapse.gif)

### Focus stacking

A tall part is never sharp from bottom to top in one picture. A focus stack merges the sharp areas of many pictures.

1. Keep the part still.
2. Click **Start focus stack**.
3. Turn the focus slowly from the bottom of the part to the top.
4. Click the button again to finish.

![A focus stack from the sample project](img/sample_32_focus_stack.jpg)

### Height map

After a focus stack, click **Show height map**. The map shows which areas of the part are high (red) and which are low (blue).

![A height map: the left side is low, the right side is high](img/height_map.jpg)

The map shows the order of the heights, not a size in millimetres. Turn the focus from the bottom of the part to the top, or the colours are the wrong way round.

### Stitching

The microscope sees only a few millimetres. Stitching joins many views into one large picture of the part.

1. Put one end of the part below the lens and focus.
2. Click **Start stitching**.
3. Slide the part slowly, or move the microscope slowly across the part.
4. Read the hint above the picture. It tells you what to do now.
5. Look at the map in the top right corner of the picture. It shows the area you have so far, and a frame for the current view.
6. Look for areas with stripes on the map. Those areas are empty: the microscope did not see them. A dashed line moves along each edge of an empty area. Move the view to a striped area to fill it.
7. Cover the full area that you want. You can go left, right, up and down in any order.
8. Click **Finish stitching**. The app now fits all pieces together. The text above the picture shows how far it is.
9. Wait until the large picture shows. The button is locked until then. A picture of 150 pieces takes about 25 seconds.
10. Press <kbd>S</kbd> to save the large picture.

![Stitching in progress, with the map in the corner](img/stitching.jpg)

The large picture keeps the calibration of the live picture. So you can measure a distance that is longer than one view.

![A measurement across a stitched picture](img/stitched_result.jpg)

The two pictures above show a drawn test board, not a real part.

A piece goes into the large picture only when it is sharp and when its details fit the stitched picture surely. If not, the app leaves a hole and tells you why. A hole is better than a piece in a wrong place: move back and fill it.

| Hint | Meaning | What to do |
|---|---|---|
| **Good. Move on.** | The position is known, or a piece went in | Slide the part to the next area |
| **Too fast. Slow down.** | The part moves too fast for a sharp piece | Slide more slowly |
| **Wait for focus.** | The picture is not sharp yet. A microscope with autofocus needs a moment after each move | Hold the part still until the hint changes |
| **No sure match. Move back a little.** | The details of the view do not fit the stitched picture | Move back until the view overlaps the map |
| **Turned too far. Turn back.** | The view is turned by more than 25 degrees | Turn the microscope or the part back |
| **Height changed. Go back to it.** | The microscope is much higher or lower than at the start, so the picture is more than 30 % larger or smaller | Go back to the first height |
| **Position lost. Move back to the map.** | The app does not know where the view is | Slide the part back to any area that is on the map |

- The hint and the frame on the map have one colour. The colours come from the theme.
- Move slowly: about one quarter of the view each second is a good speed.
- With an autofocus microscope, the best way is: move, stop, move, stop.
- You can hold the microscope in the hand. The app finds the place, the angle and the size of each view, and turns and sizes the piece to fit. It corrects a turn of up to 25 degrees and a change of size of up to 30 %.
- When you go around an area and come back, the two ends can be a little apart on the map. **Finish stitching** corrects that: it compares all pieces that overlap, moves them together until they fit best, and corrects a small tilt of the microscope.
- The large picture has the scale of the first view. For a measurement on it, hold the microscope at the height of the first view, or use a stand.
- After a long time without a better focus, the app takes a soft piece too. It never puts a soft piece on top of sharp content.
- To repair a soft area, move the view back to it and hold it still until the picture is sharp. The app replaces each part of the area where the new picture is sharper. It never replaces sharp content with a softer picture.
- A pattern that repeats exactly, such as a fine grid, gives no sure match.
- The app makes the brightness of each new piece equal to the stitched picture, so a change of the camera exposure does not show.
- A surface without detail, such as clean glass or plain paper, cannot be stitched.
- Areas that the microscope did not see stay black.
- The largest stitched picture is 120 megapixels, with the empty area around it. Before that size the hint **Almost full. Finish soon.** shows. At that size the app finishes by itself, and the message says so.

---

## 8. Inspect parts (Inspect tab)

<img src="img/tab_inspect.png" alt="The Inspect tab" width="300" align="right">

The Inspect tab keeps a record of the parts you check.

1. Type the part name or serial number in **Part**.
2. Type what you see in **Notes**.
3. Click **PASS**, **FAIL** or **CHECK**.

Each result saves a snapshot and adds a line to `inspection_log.csv`. The file opens in Excel. Close it in Excel before you log more parts.

Click **Create and open report** to make a page with each logged part, its picture and its result. You can print the page from the browser.

Click **Report as PDF** to get the same report as a PDF file, with six parts on a page.

**Read the part name from a code.** Put the QR code or barcode of the part below the lens, in focus. Click **Read code from picture**. The text of the code goes into the Part box.

<br clear="right">

| | |
|---|---|
| ![A PASS result](img/inspect_pass.jpg) **PASS** for "Sample part A" | ![A FAIL result](img/inspect_fail.jpg) **FAIL** for "Sample part B" |

### Search the web

Use this to find out what you see, for example a part, a mark or an insect.

1. Go to the **Inspect** tab.
2. Select a search engine in the list. Google is the default.
3. Click **Search the web**. The app copies the picture without marks, and opens the search page in your browser.
4. Paste the picture on that page:

| Search engine | What to do on the page |
|---|---|
| **Google** | Click the search box. Press <kbd>Ctrl</kbd>+<kbd>V</kbd>. |
| **Bing** | Click the camera in the search box. Click the box for an image link. Press <kbd>Ctrl</kbd>+<kbd>V</kbd>. |
| **TinEye** | Press <kbd>Ctrl</kbd>+<kbd>V</kbd>. TinEye finds the same picture on other pages. It does not tell you what the object is. |

- On macOS, press <kbd>Cmd</kbd>+<kbd>V</kbd>.
- The app does not send the picture. The picture goes to the search engine when you paste it. Do not paste a picture that must stay private.
- The picture replaces the content of your clipboard.
- On Linux, install `wl-clipboard` or `xclip` first.
- The app makes a large picture smaller, to 1600 pixels for the longer side.

---

## 9. Compare with a good part (Compare tab)

<img src="img/tab_compare.png" alt="The Compare tab" width="300" align="right">

Compare a part with a known good part. Keep the zoom and the focus the same for both. Put the part in almost the same position.

1. Put the good part under the microscope.
2. Click **Use current view**. This picture is now the reference.
3. Put the part to check under the microscope.
4. Select **Highlight**, **Difference** or **Blink** to make changes stand out.

The slider moves the split line, or sets the strength of the blend or the difference. **Save reference…** saves the reference with its areas in one file. **Load…** brings both back. **Clear** stops the comparison.

<br clear="right">

| | | |
|---|---|---|
| ![Split](img/sample_29_compare_split.jpg) **Split.** Reference on one side, live picture on the other. | ![Blend](img/sample_30_compare_blend.jpg) **Blend.** Both pictures, one over the other. | ![Difference](img/sample_31_compare_difference.jpg) **Difference.** Only what is not the same shows bright. |

*In the sample project, a mirrored view takes the place of the second part.*

### Highlight and the difference alarm

Select **Highlight** to mark the areas that differ from the reference in red. The slider sets the sensitivity.

![A missing part, marked in red](img/compare_highlight.jpg)

Below the slider, the app shows how much of the picture differs from the reference, in percent. Type a limit in **Alarm above**. Above the limit, the value turns red and shows **ALARM**. Each result that you log gets the value in its notes.

### Line up with the reference

A part is never in exactly the same position as the reference part. With **Line up with the reference** selected, the app moves and turns the picture until it fits the reference. It does not count the strip at the edge that is only in one of the two pictures.

- The app corrects a small difference in size, up to 6 %. It cannot correct a different zoom.
- If the app finds no reliable position, it shows a message and does not compare. Move the part nearer to the position of the reference part.
- While a compare style is on, the picture that you see is the moved one. Select **Off** to see the camera picture. Marks that you made before can then be a little off.

### Check single areas

One small missing part changes less than 1 % of the full picture. So the alarm for the full picture does not find it. Mark an area around each important part. The part is then a large share of its area.

1. Set the reference.
2. Click **Add area…** The app shows the reference.
3. Drag a box closely around the part.
4. Type a name, for example `R5`.
5. Type the limit in percent. Start with 10 %.
6. Do these steps again for each part.
7. Click **Save reference…** to keep the areas for the next time.

A good area has a green box. An area above its limit has a red box and shows **ALARM**. "Not in view" means that more than half of the area is outside the picture. "Not checked" means that the picture, or the surroundings of the area, does not fit the reference.

A part that is higher than its base moves more in the picture, like a near object when you move your head. The app lines up each area by its own surroundings, so the box follows the part. The value for the full picture cannot do this. After a large move it can show an alarm for a good part, so put the part in almost the same position. The app writes the result of each area in the notes when you log a result.

Test the limits with some good parts before you use them. The parts and the light are always a little different.

---

## 10. Projects

A project keeps one job together in a single file with the ending `.mvproj`. The file holds your settings, calibrations, pictures, videos and any other file that you add. Copy that one file to move the job to another computer.

### Use a project

1. Click **Project**, then **New project…**
2. Type a name and select a place for the file.
3. Work as usual. Each snapshot, video, time-lapse and inspection result goes into the project.
4. To stop, click **Project**, then **Close project**. Your own settings come back.

Micro View opens the last project again when it starts. The green badge at the top right shows the name of the open project.

### Unsaved changes

The app saves new pictures and videos into the project by itself. Changed settings are saved when you click **Project > Save now** or close the project.

While settings are not saved, the badge shows **● not saved**:

![The badge with unsaved changes](img/badge_unsaved.png)

If you close the app or the project now, the app asks you what to do:

- **Yes** saves the changes.
- **No** closes without the changed settings. Your pictures and videos are kept.
- **Cancel** keeps the project open.

### The files in a project

Click the green badge, or click **Project**, then **Project files…**

![The Project files window](img/project_files.png)

| Button | Result |
|---|---|
| **Add files…** | Copies pictures, videos or any other file into the project. |
| **Export selected…** / **Export all…** | Copies files out to a folder. Files in that folder are never replaced. |
| **Open** | Opens a picture in the app, so you can measure on it. Other files open in their own program. The app asks first when the file can hold a program. |
| **Note…** | Adds a note to a file. The **Find** box searches names and notes. |
| **Delete** | Removes the selected files from the project. |

> **Caution:** **Delete** cannot be undone. Export a file first if you need a copy.

More commands in the **Project** menu:

- **Save a copy…** writes a full backup of the project file.
- **Rename…** changes the name of the project.
- **Notes…** keeps a description of the job in the project.
- **Recent projects** lists the last projects you used.

### The project log

The log shows who did what in a project, and when. The app writes it by itself while a project is open.

1. Click **Project**, then **Project log…** The newest action is at the top.
2. To search, type a word in the **Find** box.
3. To see the actions of one person, select the name in the list.
4. To use the list in a spreadsheet, click **Export log…**

![The Project log window](img/project_log.png)

- **User** is the name of the person who is signed in to Windows, Linux or macOS.
- The log has captures, inspection results, marks, calibrations, the reference, changed settings, reports, and work with the project files.
- A changed setting shows the old and the new value, for example `Contrast: 1 → 1.4`.
- Zoom and other changes of the view are not in the log.
- An older project gets a log when you open it. Actions before that are not in it.

The app has no function to change or delete an entry. But a project is a normal database file, and a different program can change it. So do not use the log as legal proof.

> **Caution:** The log has the names of the users, and it goes with each copy of the project. Think of that before you give a project to other people.

### Try the sample project

1. Click **Project**, then **Open project…**
2. Select `Sample Project/Sample Project.mvproj` in this repository.
3. Click the green badge to see the 45 files and their notes.

---

## 11. Where your files are

Micro View keeps your files in your own user folders. Each user of the computer has separate files.

| What | Standard place on Windows |
|---|---|
| Snapshots and videos that are not in a project | `Pictures\MicroView` |
| Project files | `Documents\MicroView` |
| Settings (`settings.json`) and log (`microview.log`) | `%APPDATA%\MicroView` |

### Change a location

1. Click **Project**, then **File locations…**
2. Click **Change…** in the row of the location.
3. Select the new folder.

![The File locations window](img/locations.png)

- **Open** shows a folder in the file manager.
- **Use the standard folders** sets the capture folder and the project folder back.
- A change of the capture folder does not move the files in the old folder.
- While a project is open, captures go into the project. Close the project to change the capture folder.

---

## 12. Themes

A theme sets the colours of the app. It does not change the picture from the microscope or your saved pictures.

1. Click **Project**.
2. Point to **Theme**.
3. Click a theme.

The app changes at once. The theme is saved for your user account on this computer.

![The eight themes](img/themes.jpg)

| Theme | Look |
|---|---|
| **Micro View** | The original look: dark with teal accents |
| **Follow Windows** | Light or Dark, the same as Windows |
| **Light** | Clean and bright, blue accents |
| **Dark** | For a dim room |
| **Crimson** / **Crimson dark** | Red accents on a light or a dark background |
| **Graphite** | Soft mid-grey with teal accents |
| **Sand** | Warm paper tones, amber accents |
| **High contrast** | Black and white with yellow, for bright workshop screens |

> **Note:** You cannot change the theme during a recording, a time-lapse, a focus stack or stitching.

---

## 13. Keys and mouse

| Key | Action | | Key | Action |
|---|---|---|---|---|
| <kbd>S</kbd> | Snapshot | | <kbd>D</kbd> | Distance tool |
| <kbd>V</kbd> | Start or stop video | | <kbd>P</kbd> | Move tool |
| <kbd>Space</kbd> | Freeze or go live | | <kbd>G</kbd> | Grid |
| <kbd>L</kbd> | Back to live | | <kbd>C</kbd> | Crosshair |
| <kbd>F</kbd> | Fit to window | | <kbd>K</kbd> | Focus peaking |
| <kbd>1</kbd> | Actual size | | <kbd>Ctrl</kbd>+<kbd>Z</kbd> | Undo the last mark |
| <kbd>+</kbd> / <kbd>-</kbd> | Zoom | | <kbd>Delete</kbd> | Clear all marks |
| <kbd>R</kbd> | Rotate | | <kbd>Ctrl</kbd>+<kbd>O</kbd> | Open a picture |
| <kbd>H</kbd> | Mirror | | <kbd>F11</kbd> | Full screen |
| <kbd>F1</kbd> | Help for the control under the mouse | | <kbd>Esc</kbd> | Cancel a drawing, end the tour, or leave full screen |

| Mouse | Action |
|---|---|
| Wheel | Zoom |
| Right or middle drag | Move the picture |
| <kbd>Shift</kbd> while you draw | Keep a line straight |
| Double-click a slider | Set it back |
| Right-click a recent picture | Find the file, or open the project actions |

---

## 14. If something is wrong

| What you see | What to do |
|---|---|
| "Microscope not found" | Examine the cable. Turn the microscope on. Select **PC Camera** on its screen, not storage. The app keeps looking, so you do not need to start it again. |
| "Which camera is your microscope?" | The app does not know this microscope. Click its name. If it is not in the list, plug it in and select **PC Camera** on its screen. |
| "Can't open the camera" | A different program uses the camera. Close other camera apps. |
| A second start opens no new window | Only one window can use the microscope. Micro View shows the window that is already open. |
| "Micro View is already open, but its window does not answer" | Wait a moment. Start Micro View again. If that does not help, end Micro View in the task manager of your computer. |
| The camera keeps disconnecting | Use a different USB cable. Use a port on the computer, not a hub. |
| Sizes show in pixels | No calibration is selected, or the calibration was made at a different resolution or with a different microscope. See [Calibrate](#5-calibrate). |
| Sizes look wrong | The focus or the stand height changed. Calibrate again. |
| The sliders do nothing | You are looking at a saved picture. Press <kbd>L</kbd> for live, or select **Also adjust opened pictures**. |
| The focus meter never fills | It remembers the sharpest view so far. Click it to start again. |
| "A needed Python package is missing" | Run `python -m pip install -r requirements.txt` in the `MicroView` folder. |
| Anything else | The file `microview.log` has the details. Click **Project**, then **File locations…**, then **Open** in the row "Settings and log". |

To report a problem, open an [issue](https://github.com/Jellono/MicroView/issues) and attach the log file.

---

[Back to the repository](../../README.md)
