# PhotoSmallify

Makes a small, metadata-free JPEG copy of a photo, optionally cropped.

## Using it

1. Load a photo with **File/Open** (Ctrl-O) or by dropping it on the window.  It is shown
   scaled to fit, turned the right way up if the camera was on its side.
2. Optionally, drag out a red rectangle on the photo to say what is to be kept.  Its sides
   and corners can be dragged to adjust it, and dragging inside it moves it.  Dragging
   elsewhere on the photo draws a new one; Esc or a right-click clears it.
3. Optionally, type a size into **Longest side** at the top of the window.  Left empty, it
   is 500 pixels.  The number is used for one save only and the box is then emptied.
4. **File/Save** (Ctrl-S).  The photo is cropped to the rectangle (if any), reduced so its
   longer side is the chosen size (never enlarged), and saved beside the original as
   `<original name> (small).jpg`.  The window then empties, ready for the next photo.

If the `(small)` file already exists you are asked before it is replaced.

## Metadata

The copy is written to a temporary PNG with Pillow's metadata emptied, read back, and saved
as a JPEG, so no EXIF, GPS position, camera details or colour profile survive.  Transparent
images are put on a white background.

## Requirements

Python 3.12, wxPython and Pillow (`pip install -r requirements.txt`).

The window's size and position and the last folder opened from are kept in
`PhotoSmallify state.json` beside the program.
