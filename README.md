# Embroidery Studio

A Windows desktop app for creating machine embroidery designs. Draw stitches, shapes and text, or auto-digitize a logo. Then watch a stitch-out simulation and export a file your embroidery machine can read.

![icon](assets/icon.png)

## Features

| Area | What you get |
|---|---|
| **Stitch types** | Running stitch (single or triple "bean"), satin column with underlay and pull compensation, tatami fill with angle, density, underlay and staggered stitch offsets |
| **Drawing tools** | Running stitch, satin path and fill shape as smooth curves or straight lines (Ctrl+click for sharp corners), rectangle, ellipse, star, heart, text |
| **Line styles** | Picture buttons for running-stitch lines: Running, Triple, Bold, Satin line, Zigzag, E-stitch (blanket, for appliqué), Cross and V-stitch, each with its own width/spacing settings. Satins wider than 7 mm split long stitches so they don't snag. |
| **Stitch length** | A number box, slider and Short / Normal / Long presets (1.5 / 2.5 / 4 mm) for lines and fills |
| **Stitch preview** | A slider in the status bar changes how thick stitches look on screen without changing the machine file |
| **Fonts** | Every font installed on the computer, listed by name (e.g. "Arial Bold"), with search and a live preview |
| **Auto-digitize** | Import PNG/JPG/BMP/GIF/TIFF and reduce it to 1–12 thread colours. It cleans up specks, routes travel inside shapes and sews areas nearest-first to keep jump stitches to a minimum. |
| **Tracing image** | Put a picture behind the design to trace over, with a transparency slider, show/hide and lock. It's never stitched or exported. |
| **Look** | Modern flat interface with a toolbar, icon tool tiles and rounded controls, in light and dark mode, plus a fabric colour setting to preview on dark garments |
| **Resize with the mouse** | Select text or a shape and drag its handles. Corners keep the proportions (hold Shift to resize freely), side handles stretch the width or height, Alt resizes from the centre. The size shows while you drag, and stitches are rebuilt at the new size. |
| **Grid & rulers** | Size numbers along the top and left of the hoop, in millimetres or inches. Turn them on or off with the ruler button or **View → Show Grid Numbers**; switch units with the **mm / in** button or **View → Units**. |
| **Editing** | Select, move, reshape points, resize, rotate, mirror, center, duplicate, sewing order, undo/redo, per-object properties |
| **Machine output** | PES (Brother/Baby Lock), DST (Tajima), JEF (Janome), EXP (Melco), VP3 (Husqvarna Viking/Pfaff), PEC, XXX (Singer), U01, plus CSV and SVG |
| **Machine safety** | Tie-in and tie-off lock stitches, trims for long jumps, travel stitches routed inside shapes, long stitches split to suit each format, design centred on the hoop |
| **Preview** | Thread-width stitch rendering, animated stitch-out simulation, stitch count / colours / trims / size / estimated sew time |
| **Files** | Projects save as `.emb.json` and stay editable. Existing PES/DST/JEF/EXP/VP3/HUS/… files can be imported. |

## Install on Windows

**Option A: build a standalone .exe (recommended)**

1. Install Python 3.10 or newer from <https://www.python.org/downloads/windows/>. Tick **"Add python.exe to PATH"**.
2. Double-click **`build_windows.bat`**.
3. Your app is at **`dist\EmbroideryStudio.exe`**. Copy it anywhere; the target PC doesn't need Python.
4. *(Optional)* For a proper installer with Start-menu shortcuts, open `installer.iss` in [Inno Setup](https://jrsoftware.org/isinfo.php) and press **Compile**. This makes `dist\EmbroideryStudioSetup.exe`.

**Option B: run from source.** Install Python as above, then double-click **`run.bat`**. The first run installs the libraries it needs; if anything fails, the window stays open with the error.

**Option C: build in the cloud.** Push this folder to GitHub. Then run **Actions → Build Windows app** (or push a `v1.0` tag) and download `EmbroideryStudio.exe` and the installer from the run's artifacts.

## Quick start

1. Choose a hoop size and a thread colour on the left.
2. Pick a tool:
   - **Running stitch (R)**: click points, then double-click, right-click or press Enter to finish.
     With **Smooth curves** ticked, the line curves through your points. Ctrl+click makes a sharp corner.
     You can also click the **last point** again to finish, or the **first point** to close a loop.
   - **Satin column (S)**: click along the centre line of a border or stroke.
   - **Fill shape (F)**, **Rectangle (B)**, **Ellipse (E)**, **Star**, **Heart**: fill an area.
   - **Text (T)**: click where the text should go, then pick a font and letter height.
   - **File → Import Image** auto-digitizes a logo.
   - **Tracing image → Load** puts a picture behind the design to trace over. Untick **Lock in place** to drag it.
3. With the **Select** tool, click an object and drag the square handles around it to resize it.
   Select an object to adjust its row spacing, stitch length, angle, width and underlay. ▲/▼ change the sewing order.
4. Press **F5** to watch the stitch-out.
5. Use **Export machine file** and choose your machine's format.

Mouse wheel zooms, middle-drag pans, and arrow keys nudge (Shift for fine steps). Ctrl+Z/Ctrl+Y undo and redo.
With the Select tool, Ctrl+click a point of a curve to switch it between smooth and a sharp corner.
The moon/sun button in the toolbar (or **View → Dark Mode**) switches the theme. It's remembered between launches, along with the grid numbers and units. **View → Fabric Colour** previews the design on coloured fabric.

## Brother 4x4 machines (SE600, SE700, PE535 ...)

These machines can only sew a design up to 100 x 100 mm.

- Choose the **4 x 4 in (100 x 100 mm)** hoop before you design.
- When you export, the app checks the size. If the design is too big, it offers to shrink it to fit.
- After exporting, the app reads the file back and shows the size the machine will see. The size on the machine's screen should match.
- `samples/hoop_test_60x40mm.pes` is a 60 x 40 mm box with the word TEST in it. Stitch it on scrap fabric to check that a file loads at full size and sews in the centre of the hoop.

## Digitizing tips

- **Density:** 0.4 mm row spacing suits most fills on medium fabric. Use 0.45–0.5 for stretchy or thin fabric.
- **Satin width:** keep satin columns between 1.5 and 8 mm. Wider satins snag, so use a fill instead.
- **Text:** letters under about 6 mm tall are hard to stitch as fills.
- **Images:** auto-digitizing works best on flat-colour logos. Photos need manual simplification first.
  If a logo still has many jumps, raise **Ignore details smaller than** in the import dialog.
- **Before a real garment:** always test-stitch on scrap fabric with the same stabilizer.

## Project layout

```
embroidery_studio.py   GUI (Tkinter)
ui.py                  themes, icons and modern widgets used by the GUI
design.py              objects, project files, image/text digitizing, import/export
stitch_engine.py       stitch generation: running, satin, tatami fill, travel, lock stitches
tests/                 pytest suite (geometry, export round-trips, digitizing)
build_windows.bat      one-click PyInstaller build -> dist\EmbroideryStudio.exe
installer.iss          Inno Setup installer script
.github/workflows/     GitHub Actions build on windows-latest
```

Run the tests with `python -m pytest tests`.
