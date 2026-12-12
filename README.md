# PhotoSmallify

Makes a small JPEG copy of a photo, optionally cropped -- keeping the photo's own details, or
scrubbed clean for anonymous sharing.

## Using it

1. Load a photo with **File/Open** (Ctrl-O), by dropping a file on the window, by dragging an image
   out of a browser window, or by copying an image in the browser and pasting it with **Ctrl+V**.
   It is shown scaled to fit, turned the right way up if the camera was on its side.  A dragged or
   pasted image has no file of its own, so saving it asks where the copy should go (Delete or Skip
   just lets it go).

   Paste is the way to bring in a photo the browser won't let you *drag* — one from **Google
   Photos**, for instance, offers a drag only a login-gated link, but **Copy image** rasterises the
   photo onto the clipboard, and Ctrl+V then brings it in.
2. Optionally, drag out a red rectangle on the photo to say what is to be kept.  Its sides
   and corners can be dragged to adjust it, and dragging inside it moves it.  Dragging
   elsewhere on the photo draws a new one; Esc or a right-click clears it.
3. Optionally, type a size into **Longest side** at the top of the window.  Left empty, it
   is 500 pixels.  The number is used for one save only and the box is then emptied.
4. **File/Save** (Ctrl-S).  The photo is cropped to the rectangle (if any), reduced so its
   longer side is the chosen size (never enlarged), and saved beside the original as
   `<original name> (small).jpg`.  The window then empties, ready for the next photo.

If the `(small)` file already exists you are asked before it is replaced.

## Just Smallify vs Obfuscate

The mode radio pair chooses what a save does.  Transparent images are put on a white background
either way.

- **Just Smallify** (the default) keeps the photo's metadata in the copy -- the camera details,
  the date, the GPS position, the colour profile -- except that the photo is turned the right way
  up for good (no orientation tag) and the small embedded thumbnail is dropped.
- **Obfuscate** is for sharing a photo without giving away where or when it was taken.  It trims a
  little off every edge (so the copy is not a pixel-exact crop) and then scrubs out all metadata by
  writing the copy to a temporary PNG and reading it back before saving the JPEG.  It works one
  photo at a time and asks (via **Save As**) where to put each copy.

## Requirements

Python 3.12, wxPython and Pillow (`pip install -r requirements.txt`).

The window's size and position and the last folder opened from are kept in
`PhotoSmallify State.json` beside the program.
