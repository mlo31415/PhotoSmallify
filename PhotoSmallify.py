"""
PhotoSmallify.py

Makes a small copy of a photo, optionally cropped, for use on the web.

A photo is loaded with File/Open (Ctrl-O) or by dropping it on the window, and is shown
scaled to fit the window.  A photo taken with the camera turned on its side is shown -- and
saved -- the right way up, as its EXIF orientation says it should be.  If several files are
dropped at once only the first is loaded.  Loading a photo replaces whatever photo was there:
the original file is never changed, so nothing can be lost by it.

A red rectangle may be drawn on the photo with the mouse to say what is to be kept.  Drawing
one is optional.  Once drawn, its sides and corners can be dragged to adjust it, and dragging
inside it moves the whole rectangle.  Dragging anywhere else on the photo draws a new one in
place of the old.  Esc or a right-click clears it.

File/Save (Ctrl-S) then makes the small copy:

    * The photo is cropped to the rectangle, if there is one.
    * It is reduced so that its longer side is 500 pixels -- or whatever number has been
      typed into the "Longest side" box at the top of the window.  That number is used for
      this one save and the box is then emptied, so the next save is back to 500.  A photo
      already that small or smaller is left at its own size: nothing is ever enlarged.
    * A transparent image is put on a white background, JPEG having no transparency.
    * It is written to a temporary PNG which is then read back and saved as a JPEG, so that
      none of the original's metadata (EXIF, GPS position, camera details, colour profile)
      finds its way into the copy.

The copy is saved beside the original, under the original's name with " (small)" added and
a .jpg extension: "Worldcon 1939.png" becomes "Worldcon 1939 (small).jpg".  If that file is
already there the user is asked before it is replaced.  Once saved, the window is emptied
ready for the next photo.

The window's size and position and the folder last opened from are remembered from one run
of the program to the next in "PhotoSmallify state.json" alongside this program.
"""

import json
import os
import sys
import tempfile

import wx
from PIL import Image, ImageOps
from send2trash import send2trash

StateFileName="PhotoSmallify state.json"

# The longer side of the small copy, in pixels, when nothing has been typed into the box.
DefaultLongestSide=500

# The JPEG quality the small copy is saved at.
JpegQuality=90

# The file types which can be opened.
OpenWildcard="Images (*.jpg;*.jpeg;*.png;*.gif;*.bmp;*.tif;*.tiff;*.webp)|*.jpg;*.jpeg;*.png;*.gif;*.bmp;*.tif;*.tiff;*.webp|All files (*.*)|*.*"

# The image extensions the Next button steps through (the same set the Open dialog offers).
ImageExtensions={".jpg", ".jpeg", ".png", ".gif", ".bmp", ".tif", ".tiff", ".webp"}

# How close the mouse needs to be to a side of the rectangle to grab it, in 96-to-the-inch
# units (turned into real pixels with FromDIP()).
GrabDistance=6

# A rectangle drawn smaller than this, in the same units, is taken to be a click rather than
# a rectangle, and is thrown away.
MinimumRectangle=4

RectangleColour=wx.RED
RectangleWidth=2
BackgroundColour=(64, 64, 64)
PromptColour=(200, 200, 200)


# Where the program's own directory is.  PyInstaller unpacks a frozen program into a
# temporary folder and points __file__ at that, so the state file must be looked for beside
# the executable instead.
def ProgramDirectory() -> str:
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def StateFilePath() -> str:
    return os.path.join(ProgramDirectory(), StateFileName)


# Where a bundled resource (such as the window icon) is.  PyInstaller unpacks the files added
# with --add-data into a temporary folder it points _MEIPASS at; from source they sit beside
# this program.
def ResourcePath(name: str) -> str:
    base=getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, name)


# Put the title-bar/taskbar icon on a window, if the .ico is there.  A missing or bad file is
# fine: the window just keeps the default icon.
def SetWindowIcon(win: wx.TopLevelWindow) -> None:
    path=ResourcePath("PhotoSmallify.ico")
    if not os.path.exists(path):
        return
    nolog=wx.LogNull()      # Don't let wx pop up its own box if the file isn't a valid icon
    icon=wx.Icon(path, wx.BITMAP_TYPE_ICO)
    del nolog
    if icon.IsOk():
        win.SetIcon(icon)


# Read the saved state.  It holds nothing which matters much, so one which is missing or
# cannot be read just means starting clean.
def ReadState() -> dict:
    try:
        with open(StateFilePath(), "r", encoding="utf-8") as f:
            state=json.load(f)
        if isinstance(state, dict):
            return state
    except (OSError, json.JSONDecodeError):
        pass
    return {}


def WriteState(state: dict) -> None:
    try:
        with open(StateFilePath(), "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2)
    except OSError:
        pass        # Losing the window position is not worth bothering the user about


# Read a photo, turned the right way up as its EXIF orientation says, and with any
# transparency put on a white background (which is what the JPEG it ends up as will show).
def LoadImage(path: str) -> Image.Image:
    with Image.open(path) as im:
        im.load()
        im=ImageOps.exif_transpose(im)
    return FlattenToRGB(im)


def FlattenToRGB(im: Image.Image) -> Image.Image:
    if im.has_transparency_data:
        rgba=im.convert("RGBA")
        flat=Image.new("RGB", rgba.size, (255, 255, 255))
        flat.paste(rgba, mask=rgba.getchannel("A"))
        return flat
    if im.mode != "RGB":
        return im.convert("RGB")
    return im


# Crop the photo to box (left, top, right, bottom, in the photo's own pixels), if there is a
# box, and then reduce it so its longer side is longestSide.  A photo already that small is
# left alone: nothing is ever enlarged.
def Smallify(im: Image.Image, box: tuple[int, int, int, int]|None, longestSide: int) -> Image.Image:
    if box is not None:
        im=im.crop(box)
    width, height=im.size
    if max(width, height) > longestSide:
        scale=longestSide/max(width, height)
        im=im.resize((max(1, round(width*scale)), max(1, round(height*scale))), Image.LANCZOS)
    return im


# Save the image as a JPEG by way of a temporary PNG, read back in, so that nothing of the
# original's metadata survives into the JPEG.  The image's own info (where Pillow keeps the
# EXIF, the colour profile and the rest) is emptied first so that the PNG is clean too.
def SaveAsCleanJpeg(im: Image.Image, path: str) -> None:
    fd, tempPath=tempfile.mkstemp(prefix="PhotoSmallify ", suffix=".png")
    os.close(fd)
    try:
        im.info={}
        im.save(tempPath, "PNG")
        with Image.open(tempPath) as reloaded:
            reloaded.load()
            reloaded.save(path, "JPEG", quality=JpegQuality)
    finally:
        try:
            os.remove(tempPath)
        except OSError:
            pass


# The name the small copy is saved under: the original's, with " (small)" added and a .jpg
# extension, in the same folder.
def SmallName(path: str) -> str:
    return os.path.splitext(path)[0]+" (small).jpg"


# Accepts a photo dropped on the window and hands it to the frame.
class PhotoSmallifyDropTarget(wx.FileDropTarget):
    def __init__(self, frame: "PhotoSmallifyFrame") -> None:
        wx.FileDropTarget.__init__(self)
        self.Frame=frame

    def OnDropFiles(self, x, y, filenames) -> bool:
        if len(filenames) == 0:
            return False
        # Not handled inside the drop, so Explorer is not left waiting on a message box.
        wx.CallAfter(self.Frame.PhotosDropped, list(filenames))
        return True


# The panel the photo is shown in, and the red rectangle drawn on it.
# The rectangle is kept in the photo's own pixels, not the screen's, so that it stays put on
# the photo when the window is resized.  While it is being dragged its sides may cross over
# (the left side dragged past the right), so it is only put in order when it is used.
class PhotoPanel(wx.Panel):
    def __init__(self, parent: wx.Window) -> None:
        wx.Panel.__init__(self, parent)
        self.SetBackgroundStyle(wx.BG_STYLE_PAINT)

        self.Image: Image.Image|None=None       # The photo at full size
        self.Preview: Image.Image|None=None     # A copy no bigger than the screen, to scale for display from
        self.Bitmap: wx.Bitmap|None=None        # The photo as shown, at the current window size
        self.Scale=1.0                          # Screen pixels per photo pixel
        self.OffsetX=0                          # Where the photo's top-left corner is on the panel
        self.OffsetY=0

        self.Rectangle: list[float]|None=None        # [left, top, right, bottom], in photo pixels
        self.Dragging: str|None=None            # "new", "move", or the sides being dragged ("l", "tr", ...)
        self.DragStart=(0.0, 0.0)               # Where a move started, in photo pixels
        self.DragStartRect: list[float]=[]      # And where the rectangle was then

        self.Bind(wx.EVT_PAINT, self.OnPaint)
        self.Bind(wx.EVT_SIZE, self.OnSize)
        self.Bind(wx.EVT_LEFT_DOWN, self.OnLeftDown)
        self.Bind(wx.EVT_LEFT_UP, self.OnLeftUp)
        self.Bind(wx.EVT_MOTION, self.OnMotion)
        self.Bind(wx.EVT_RIGHT_DOWN, self.OnRightDown)
        self.Bind(wx.EVT_MOUSE_CAPTURE_LOST, self.OnCaptureLost)


    def SetImage(self, im: Image.Image|None) -> None:
        self.Image=im
        self.Preview=None
        if im is not None:
            self.Preview=im.copy()
            displayWidth, displayHeight=wx.GetDisplaySize()
            self.Preview.thumbnail((displayWidth, displayHeight), Image.BILINEAR)
        self.Rectangle=None
        self.Dragging=None
        self.Bitmap=None
        self.Refresh()


    def ClearRectangle(self) -> None:
        if self.Rectangle is not None:
            self.Rectangle=None
            self.Refresh()


    # The rectangle with its sides in order and rounded to whole pixels, ready to crop with;
    # or None if there is no rectangle.
    def CropBox(self) -> tuple[int, int, int, int]|None:
        if self.Rectangle is None or self.Image is None:
            return None
        left, top, right, bottom=self.Ordered(self.Rectangle)
        width, height=self.Image.size
        left=min(max(0, round(left)), width-1)
        top=min(max(0, round(top)), height-1)
        right=min(max(left+1, round(right)), width)
        bottom=min(max(top+1, round(bottom)), height)
        return left, top, right, bottom


    @staticmethod
    def Ordered(rect: list[float]) -> list[float]:
        return [min(rect[0], rect[2]), min(rect[1], rect[3]), max(rect[0], rect[2]), max(rect[1], rect[3])]


    # Work out the scale and position at which the photo fits the panel, and build the bitmap
    # to show it with.
    def FitImage(self) -> None:
        self.Bitmap=None
        if self.Image is None:
            return
        panelWidth, panelHeight=self.GetClientSize()
        if panelWidth < 1 or panelHeight < 1:
            return
        width, height=self.Image.size
        self.Scale=min(panelWidth/width, panelHeight/height)
        shownWidth=max(1, round(width*self.Scale))
        shownHeight=max(1, round(height*self.Scale))
        self.OffsetX=(panelWidth-shownWidth)//2
        self.OffsetY=(panelHeight-shownHeight)//2

        shown=self.Preview.resize((shownWidth, shownHeight), Image.BILINEAR)
        self.Bitmap=wx.Image(shownWidth, shownHeight, shown.tobytes()).ConvertToBitmap()


    def ToScreen(self, x: float, y: float) -> tuple[float, float]:
        return self.OffsetX+x*self.Scale, self.OffsetY+y*self.Scale


    # Turn a point on the panel into photo pixels, held to the edges of the photo.
    def ToImage(self, sx: float, sy: float) -> tuple[float, float]:
        width, height=self.Image.size
        x=(sx-self.OffsetX)/self.Scale
        y=(sy-self.OffsetY)/self.Scale
        return min(max(0.0, x), width), min(max(0.0, y), height)


    def IsOnImage(self, sx: float, sy: float) -> bool:
        if self.Image is None:
            return False
        width, height=self.Image.size
        x=(sx-self.OffsetX)/self.Scale
        y=(sy-self.OffsetY)/self.Scale
        return 0 <= x <= width and 0 <= y <= height


    # What the mouse is over: the sides of the rectangle it is near enough to grab (e.g. "l",
    # or "tr" at a corner), "move" if it is inside the rectangle, or "" otherwise.
    def WhatIsUnder(self, sx: float, sy: float) -> str:
        if self.Rectangle is None:
            return ""
        left, top, right, bottom=self.Ordered(self.Rectangle)
        sLeft, sTop=self.ToScreen(left, top)
        sRight, sBottom=self.ToScreen(right, bottom)
        grab=self.FromDIP(GrabDistance)

        if not (sLeft-grab <= sx <= sRight+grab and sTop-grab <= sy <= sBottom+grab):
            return ""
        sides=""
        if abs(sy-sTop) <= grab:
            sides+="t"
        elif abs(sy-sBottom) <= grab:
            sides+="b"
        if abs(sx-sLeft) <= grab:
            sides+="l"
        elif abs(sx-sRight) <= grab:
            sides+="r"
        if len(sides) > 0:
            return sides
        if sLeft < sx < sRight and sTop < sy < sBottom:
            return "move"
        return ""


    def CursorFor(self, hit: str, onImage: bool) -> wx.Cursor:
        if hit in ("tl", "br"):
            return wx.Cursor(wx.CURSOR_SIZENWSE)
        if hit in ("tr", "bl"):
            return wx.Cursor(wx.CURSOR_SIZENESW)
        if hit in ("l", "r"):
            return wx.Cursor(wx.CURSOR_SIZEWE)
        if hit in ("t", "b"):
            return wx.Cursor(wx.CURSOR_SIZENS)
        if hit == "move":
            return wx.Cursor(wx.CURSOR_SIZING)
        if onImage:
            return wx.Cursor(wx.CURSOR_CROSS)
        return wx.Cursor(wx.CURSOR_ARROW)


    def OnSize(self, event) -> None:
        self.Bitmap=None
        self.Refresh()
        event.Skip()


    def OnPaint(self, event) -> None:
        dc=wx.AutoBufferedPaintDC(self)
        dc.SetBackground(wx.Brush(wx.Colour(*BackgroundColour)))
        dc.Clear()

        if self.Image is None:
            prompt="Open a photo (Ctrl-O) or drop one here"
            dc.SetTextForeground(wx.Colour(*PromptColour))
            textWidth, textHeight=dc.GetTextExtent(prompt)
            panelWidth, panelHeight=self.GetClientSize()
            dc.DrawText(prompt, (panelWidth-textWidth)//2, (panelHeight-textHeight)//2)
            return

        if self.Bitmap is None:
            self.FitImage()
        if self.Bitmap is None:
            return
        dc.DrawBitmap(self.Bitmap, self.OffsetX, self.OffsetY)

        if self.Rectangle is not None:
            left, top, right, bottom=self.Ordered(self.Rectangle)
            sLeft, sTop=self.ToScreen(left, top)
            sRight, sBottom=self.ToScreen(right, bottom)
            dc.SetPen(wx.Pen(RectangleColour, self.FromDIP(RectangleWidth)))
            dc.SetBrush(wx.TRANSPARENT_BRUSH)
            dc.DrawRectangle(round(sLeft), round(sTop), round(sRight-sLeft), round(sBottom-sTop))


    def OnLeftDown(self, event) -> None:
        if self.Image is None or self.Bitmap is None:
            return
        sx, sy=event.GetPosition()
        hit=self.WhatIsUnder(sx, sy)
        x, y=self.ToImage(sx, sy)

        if hit == "move":
            self.Dragging="move"
            self.DragStart=(x, y)
            self.DragStartRect=self.Ordered(self.Rectangle)
        elif len(hit) > 0:
            self.Rectangle=self.Ordered(self.Rectangle)
            self.Dragging=hit
        elif self.IsOnImage(sx, sy):
            self.Rectangle=[x, y, x, y]
            self.Dragging="new"
            self.Refresh()
        else:
            return

        self.CaptureMouse()


    def OnMotion(self, event) -> None:
        if self.Image is None or self.Bitmap is None:
            return
        sx, sy=event.GetPosition()

        if self.Dragging is None or not event.LeftIsDown():
            self.SetCursor(self.CursorFor(self.WhatIsUnder(sx, sy), self.IsOnImage(sx, sy)))
            return

        x, y=self.ToImage(sx, sy)
        if self.Dragging == "new":
            self.Rectangle[2]=x
            self.Rectangle[3]=y
        elif self.Dragging == "move":
            # Moved as a whole, and kept on the photo.
            width, height=self.Image.size
            left, top, right, bottom=self.DragStartRect
            dx=min(max(x-self.DragStart[0], -left), width-right)
            dy=min(max(y-self.DragStart[1], -top), height-bottom)
            self.Rectangle=[left+dx, top+dy, right+dx, bottom+dy]
        else:
            if "l" in self.Dragging:
                self.Rectangle[0]=x
            if "r" in self.Dragging:
                self.Rectangle[2]=x
            if "t" in self.Dragging:
                self.Rectangle[1]=y
            if "b" in self.Dragging:
                self.Rectangle[3]=y
        self.Refresh()


    def OnLeftUp(self, event) -> None:
        if self.Dragging is None:
            return
        self.Dragging=None
        if self.HasCapture():
            self.ReleaseMouse()

        # Too small to be meant -- most likely just a click on the photo -- and thrown away.
        left, top, right, bottom=self.Ordered(self.Rectangle)
        smallest=self.FromDIP(MinimumRectangle)
        if (right-left)*self.Scale < smallest or (bottom-top)*self.Scale < smallest:
            self.Rectangle=None
        else:
            self.Rectangle=[left, top, right, bottom]
        self.Refresh()


    def OnRightDown(self, event) -> None:
        if self.Dragging is None:
            self.ClearRectangle()


    def OnCaptureLost(self, event) -> None:
        self.Dragging=None


class PhotoSmallifyFrame(wx.Frame):
    def __init__(self) -> None:
        wx.Frame.__init__(self, None, title="PhotoSmallify", size=wx.Size(900, 700))
        SetWindowIcon(self)

        self.State=ReadState()
        self.PhotoPath=""
        self.LastPath=""            # The most recent photo loaded, kept past Save/Delete so Next can step on
        self.Obfuscate=False        # The mode toggle; no effect on Save yet

        fileMenu=wx.Menu()
        miOpen=fileMenu.Append(wx.ID_OPEN, "&Open...\tCtrl+O")
        miSave=fileMenu.Append(wx.ID_SAVE, "&Save\tCtrl+S")
        fileMenu.AppendSeparator()
        miExit=fileMenu.Append(wx.ID_EXIT, "E&xit")
        menuBar=wx.MenuBar()
        menuBar.Append(fileMenu, "&File")
        self.SetMenuBar(menuBar)

        panel=wx.Panel(self)
        sizer=wx.BoxSizer(wx.VERTICAL)

        top=wx.BoxSizer(wx.HORIZONTAL)
        top.Add(wx.StaticText(panel, label="Longest side:"), 0, wx.ALIGN_CENTER_VERTICAL|wx.LEFT|wx.RIGHT, 5)
        self.tLongestSide=wx.TextCtrl(panel, size=panel.FromDIP(wx.Size(60, -1)))
        self.tLongestSide.SetHint(str(DefaultLongestSide))
        top.Add(self.tLongestSide, 0, wx.ALIGN_CENTER_VERTICAL)
        top.Add(wx.StaticText(panel, label="pixels"), 0, wx.ALIGN_CENTER_VERTICAL|wx.LEFT, 5)

        # The mode radio pair (stacked) sits just to the right of the size controls.
        mode=wx.BoxSizer(wx.VERTICAL)
        self.rbSmallify=wx.RadioButton(panel, label="Just Smallify", style=wx.RB_GROUP)
        self.rbObfuscate=wx.RadioButton(panel, label="Obfuscate")
        mode.Add(self.rbSmallify)
        mode.Add(0, self.rbSmallify.GetBestSize().height//2)     # 50% more gap than the flush pitch
        mode.Add(self.rbObfuscate)
        top.Add(mode, 0, wx.ALIGN_CENTER_VERTICAL|wx.LEFT, 15)

        # Delete, Process Batch, Next and Exit sit at the right-hand end of the row.
        top.AddStretchSpacer()
        self.bDelete=wx.Button(panel, label="Delete")
        top.Add(self.bDelete, 0, wx.ALIGN_CENTER_VERTICAL|wx.RIGHT, 5)
        self.bBatch=wx.Button(panel, label="Process Batch")
        top.Add(self.bBatch, 0, wx.ALIGN_CENTER_VERTICAL|wx.RIGHT, 5)
        self.bNext=wx.Button(panel, label="Next")
        top.Add(self.bNext, 0, wx.ALIGN_CENTER_VERTICAL|wx.RIGHT, 5)
        self.bExit=wx.Button(panel, label="Exit")
        top.Add(self.bExit, 0, wx.ALIGN_CENTER_VERTICAL)

        # Make the control row about twice a single line tall (a 0-width spacer sets the height;
        # everything else is centred vertically within it).
        top.Insert(0, 0, self.bDelete.GetBestSize().height*2)
        sizer.Add(top, 0, wx.EXPAND|wx.ALL, 5)

        self.Photo=PhotoPanel(panel)
        sizer.Add(self.Photo, 1, wx.EXPAND)
        panel.SetSizer(sizer)

        self.CreateStatusBar()

        # A photo may be dropped anywhere on the window.
        panel.SetDropTarget(PhotoSmallifyDropTarget(self))
        self.Photo.SetDropTarget(PhotoSmallifyDropTarget(self))

        self.Bind(wx.EVT_MENU, self.OnOpen, miOpen)
        self.Bind(wx.EVT_MENU, self.OnSave, miSave)
        self.Bind(wx.EVT_MENU, lambda event: self.Close(), miExit)
        self.rbSmallify.Bind(wx.EVT_RADIOBUTTON, self.OnModeChange)
        self.rbObfuscate.Bind(wx.EVT_RADIOBUTTON, self.OnModeChange)
        self.bDelete.Bind(wx.EVT_BUTTON, self.OnDelete)
        self.bBatch.Bind(wx.EVT_BUTTON, self.OnProcessBatch)
        self.bNext.Bind(wx.EVT_BUTTON, self.OnNext)
        self.bExit.Bind(wx.EVT_BUTTON, lambda event: self.Close())
        self.Bind(wx.EVT_CHAR_HOOK, self.OnCharHook)
        self.Bind(wx.EVT_CLOSE, self.OnClose)

        # Just Smallify is the default, so Delete, Process Batch and Next start greyed out.
        self.bDelete.Enable(False)
        self.bBatch.Enable(False)
        self.bNext.Enable(False)

        self.PlaceWindow()


    # Put the window where it was last time, if that is still on a screen.
    def PlaceWindow(self) -> None:
        window=self.State.get("Window")
        if isinstance(window, list) and len(window) == 4:
            x, y, width, height=window
            if wx.Display.GetFromPoint(wx.Point(x+50, y+20)) != wx.NOT_FOUND:
                self.SetSize(x, y, width, height)
                return
        self.Centre()


    def LoadPhoto(self, path: str) -> None:
        try:
            im=LoadImage(path)
        except Exception as e:
            wx.MessageBox(f"Unable to open {os.path.basename(path)}:\n{e}", "PhotoSmallify", wx.OK|wx.ICON_ERROR, self)
            return
        self.PhotoPath=path
        self.LastPath=path
        self.State["Folder"]=os.path.dirname(path)
        self.Photo.SetImage(im)
        self.SetTitle(f"PhotoSmallify - {os.path.basename(path)}")
        self.SetStatusText(f"{os.path.basename(path)}: {im.size[0]} x {im.size[1]}")
        self.Photo.SetFocus()


    # A drop.  In Just Smallify mode every dropped photo is turned straight into a small copy;
    # in Obfuscate mode the first is loaded for editing (that mode's behaviour is still to come).
    def PhotosDropped(self, paths: list[str]) -> None:
        if self.Obfuscate:
            self.LoadPhoto(paths[0])
        else:
            self.SmallifyDropped(paths)


    # Make a small copy of each dropped photo, beside the original and under its name with
    # " (small)" added, asking before replacing any that is already there.
    def SmallifyDropped(self, paths: list[str]) -> None:
        paths=[p for p in paths if os.path.splitext(p)[1].lower() in ImageExtensions]
        if len(paths) == 0:
            return
        longestSide=self.LongestSide()
        if longestSide is None:
            return

        made=0
        failed=[]
        for path in paths:
            smallPath=SmallName(path)
            if os.path.exists(smallPath):
                if wx.MessageBox(f"{os.path.basename(smallPath)} already exists in {os.path.dirname(smallPath)}.\n\nReplace it?",
                                 "PhotoSmallify", wx.YES_NO|wx.ICON_QUESTION, self) != wx.YES:
                    continue
            try:
                small=Smallify(LoadImage(path), None, longestSide)
                SaveAsCleanJpeg(small, smallPath)
                made+=1
            except Exception as e:
                failed.append(f"{os.path.basename(path)}: {e}")

        self.tLongestSide.SetValue("")
        if len(failed) > 0:
            wx.MessageBox("Could not make a small copy of:\n\n"+"\n".join(failed),
                          "PhotoSmallify", wx.OK|wx.ICON_ERROR, self)
        self.SetStatusText(f"Made {made} small {'copy' if made == 1 else 'copies'}")


    def OnOpen(self, event) -> None:
        with wx.FileDialog(self, "Open a photo", defaultDir=self.State.get("Folder", ""), wildcard=OpenWildcard,
                           style=wx.FD_OPEN|wx.FD_FILE_MUST_EXIST) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            path=dlg.GetPath()
        self.LoadPhoto(path)


    # The longest side to reduce to, for Save or for a dropped batch: the number typed into the
    # box, or the default when it is empty.  Returns None (after an error) if the box holds junk.
    def LongestSide(self) -> int|None:
        text=self.tLongestSide.GetValue().strip()
        if text == "":
            return DefaultLongestSide
        try:
            value=int(text)
        except ValueError:
            value=0
        if value <= 0:
            wx.MessageBox(f"The longest side must be a whole number of pixels, such as {DefaultLongestSide}.",
                          "PhotoSmallify", wx.OK|wx.ICON_ERROR, self)
            self.tLongestSide.SetFocus()
            return None
        return value


    def OnSave(self, event) -> None:
        if self.Photo.Image is None:
            return

        longestSide=self.LongestSide()
        if longestSide is None:
            return

        smallPath=SmallName(self.PhotoPath)
        if os.path.exists(smallPath):
            if wx.MessageBox(f"{os.path.basename(smallPath)} already exists in {os.path.dirname(smallPath)}.\n\nReplace it?",
                             "PhotoSmallify", wx.YES_NO|wx.ICON_QUESTION, self) != wx.YES:
                return

        try:
            small=Smallify(self.Photo.Image, self.Photo.CropBox(), longestSide)
            SaveAsCleanJpeg(small, smallPath)
        except Exception as e:
            wx.MessageBox(f"Unable to save {os.path.basename(smallPath)}:\n{e}", "PhotoSmallify", wx.OK|wx.ICON_ERROR, self)
            return

        self.tLongestSide.SetValue("")
        self.PhotoPath=""
        self.Photo.SetImage(None)
        self.SetTitle("PhotoSmallify")
        self.SetStatusText(f"Saved {os.path.basename(smallPath)}: {small.size[0]} x {small.size[1]}")


    # The mode radio pair: "Just Smallify" (the normal behaviour) or "Obfuscate".  Delete,
    # Process Batch and Next belong to the Obfuscate (load-and-step) workflow, so they are greyed
    # out while Just Smallify is selected, where a drop makes small copies directly.
    def OnModeChange(self, event) -> None:
        self.Obfuscate=self.rbObfuscate.GetValue()
        self.bDelete.Enable(self.Obfuscate)
        self.bBatch.Enable(self.Obfuscate)
        self.bNext.Enable(self.Obfuscate)


    # Move the loaded original to the Recycle Bin (recoverable) and empty the window, after
    # asking.  The small copy, if one was saved, is left alone.
    def OnDelete(self, event) -> None:
        if self.Photo.Image is None:
            return
        name=os.path.basename(self.PhotoPath)
        if wx.MessageBox(f"Move {name} to the Recycle Bin?", "PhotoSmallify",
                         wx.YES_NO|wx.ICON_QUESTION, self) != wx.YES:
            return
        try:
            send2trash(os.path.abspath(self.PhotoPath))
        except Exception as e:
            wx.MessageBox(f"Unable to delete {name}:\n{e}", "PhotoSmallify", wx.OK|wx.ICON_ERROR, self)
            return
        self.PhotoPath=""
        self.Photo.SetImage(None)
        self.SetTitle("PhotoSmallify")
        self.SetStatusText(f"Moved {name} to the Recycle Bin")


    # Load the next image (alphabetically) in the current photo's folder.  It works from the
    # loaded photo, or -- after a Save or Delete has emptied the window -- from the last one
    # loaded, so the usual "smallify, Next, smallify" flow steps through a folder.  Looking for
    # the first name after the current one (rather than the current one's position) means it
    # still finds the next photo when the current one has just been deleted.
    def OnNext(self, event) -> None:
        base=self.PhotoPath or self.LastPath
        if base == "":
            return
        folder=os.path.dirname(base)
        here=os.path.basename(base).lower()
        try:
            names=[n for n in os.listdir(folder) if os.path.splitext(n)[1].lower() in ImageExtensions]
        except OSError:
            return
        nxt=min((n for n in names if n.lower() > here), key=str.lower, default=None)
        if nxt is None:
            self.SetStatusText("No next image in this folder")
            return
        self.LoadPhoto(os.path.join(folder, nxt))


    # Placeholder: what "Process Batch" does is still to be specified.
    def OnProcessBatch(self, event) -> None:
        self.SetStatusText("Process Batch is not wired up yet")


    # Esc clears the rectangle.  Everything else goes on to wherever it was going.
    def OnCharHook(self, event) -> None:
        if event.GetKeyCode() == wx.WXK_ESCAPE and self.Photo.Dragging is None:
            self.Photo.ClearRectangle()
            return
        event.Skip()


    def OnClose(self, event) -> None:
        if not self.IsIconized() and not self.IsMaximized():
            x, y=self.GetPosition()
            width, height=self.GetSize()
            self.State["Window"]=[x, y, width, height]
        WriteState(self.State)
        event.Skip()


def main() -> None:
    app=wx.App(False)
    frame=PhotoSmallifyFrame()
    frame.Show()
    app.MainLoop()
    sys.exit()


if __name__ == "__main__":
    main()
