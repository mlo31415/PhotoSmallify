"""
PhotoSmallify.py

Makes a small copy of a photo, optionally cropped, for use on the web.

A photo is loaded with File/Open (Ctrl-O) or by dropping it on the window, and is shown
scaled to fit the window.  A photo taken with the camera turned on its side is shown -- and
saved -- the right way up, as its EXIF orientation says it should be.  If several files are
dropped at once only the first is loaded.  Loading a photo replaces whatever photo was there:
the original file is never changed, so nothing can be lost by it.

An image can also be dragged straight in from a browser window, or pasted in with Ctrl+V after
"Copy image" in the browser.  (Paste is the way to bring in a photo the browser will not let you
drag -- one from Google Photos, say, which hands a drag only a login-gated link, but rasterises
the photo onto the clipboard when you copy it.)  A dragged or pasted image has no file of its own,
so there is nothing to sit a copy beside: saving it (Save, Next or Save As) asks where the copy
should go; Delete or Skip simply lets it go.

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
    * The original's metadata -- the camera details, the date, the GPS position, the colour
      profile -- is carried into the copy, except that the photo is turned the right way up for
      good (so no orientation tag is kept) and the small embedded thumbnail is dropped.

The copy is saved beside the original, under the original's name with " (small)" added and
a .jpg extension: "Worldcon 1939.png" becomes "Worldcon 1939 (small).jpg".  If that file is
already there the user is asked before it is replaced.  Once saved, the window is emptied
ready for the next photo.

The window's size and position and the folder last opened from are remembered from one run
of the program to the next in "PhotoSmallify State.json" alongside this program.  Should that
stored position no longer sit on a screen (a monitor unplugged, say), the window is slid --
and if need be shrunk -- back onto a visible display at start-up.

The mode radio pair chooses what a save does.  "Just Smallify" is the normal behaviour above.
"Obfuscate" works one photo at a time and is for sharing a photo without giving away where or
when it was taken: it does everything Smallify does but first trims a little off all four edges
(so the copy is not a pixel-exact crop of the original) and then strips every scrap of metadata,
by writing the copy out to a temporary PNG and reading it back before saving the JPEG.  Instead
of the automatic " (small).jpg" name it asks (via "Save As") where to put each copy.
"""

import base64
import json
import os
import sys
import tempfile
import urllib.request
from io import BytesIO

import wx
from PIL import Image, ImageOps, UnidentifiedImageError
from send2trash import send2trash

StateFileName="PhotoSmallify state.json"

# The longer side of the small copy, in pixels, when nothing has been typed into the box.
DefaultLongestSide=500

# The JPEG quality the small copy is saved at.
JpegQuality=90

# How much Obfuscate trims off each of the four edges (a fraction of the width or height), before
# the copy is smallified, so the result is not a pixel-exact crop of the original.
ObfuscateTrimFraction=0.03

# An image dragged in from a browser as a URL is fetched; this caps how much will be pulled down,
# so a stray link cannot drag in something enormous.
MaxDownloadBytes=50*1024*1024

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


# Turn an opened photo the right way up as its EXIF orientation says, put any transparency on a
# white background (which is what the JPEG it ends up as will show), and carry its own metadata --
# the EXIF (camera, date, GPS), minus the now-applied orientation tag and the embedded thumbnail,
# and the colour profile -- on the returned image's .info, so that a Just-Smallify copy keeps it.
# Crop and resize both pass .info along, so it survives Smallify.  Obfuscate throws it away, in
# SaveAsCleanJpeg.
def ProcessLoaded(im: Image.Image) -> Image.Image:
    im=ImageOps.exif_transpose(im)      # upright; exif_transpose drops the orientation tag
    exif=im.getexif()
    exifBytes=exif.tobytes() if len(exif) else None     # re-serialised, so without the thumbnail
    icc=im.info.get("icc_profile")
    flat=FlattenToRGB(im)       # may hand back the original EXIF/profile untouched, so set both afresh
    if exifBytes is not None:
        flat.info["exif"]=exifBytes
    else:
        flat.info.pop("exif", None)
    if icc is not None:
        flat.info["icc_profile"]=icc
    else:
        flat.info.pop("icc_profile", None)
    return flat


def LoadImage(path: str) -> Image.Image:
    with Image.open(path) as im:
        im.load()
        return ProcessLoaded(im)


# Read a photo from the raw bytes of a file (a URL or a data: URL dragged in from a browser).
def LoadImageFromBytes(data: bytes) -> Image.Image:
    with Image.open(BytesIO(data)) as im:
        im.load()
        return ProcessLoaded(im)


# Turn a wx.Bitmap (an image dragged in from a browser as a bitmap, which carries no metadata) into
# a PIL image on a white background.
def BitmapToImage(bmp: wx.Bitmap) -> Image.Image|None:
    img=bmp.ConvertToImage()
    if not img.IsOk():
        return None
    size=(img.GetWidth(), img.GetHeight())
    pil=Image.frombytes("RGB", size, bytes(img.GetData()))
    if img.HasAlpha():
        pil.putalpha(Image.frombytes("L", size, bytes(img.GetAlpha())))
    return FlattenToRGB(pil)


# Read an image off the clipboard, or None if there is none.  This is the way to bring in a photo
# that a browser will not hand over on a drag, such as one from Google Photos: "Copy image" in the
# browser rasterises it onto the clipboard (as a DIB, which Windows also offers as a bitmap), even
# though a drag of the same photo yields only a login-gated URL.
def ImageFromClipboard() -> Image.Image|None:
    bmp=None
    if wx.TheClipboard.Open():
        try:
            if wx.TheClipboard.IsSupported(wx.DataFormat(wx.DF_BITMAP)):
                obj=wx.BitmapDataObject()
                if wx.TheClipboard.GetData(obj):
                    bmp=obj.GetBitmap()
        finally:
            wx.TheClipboard.Close()
    if bmp is None or not bmp.IsOk():
        return None
    return BitmapToImage(bmp)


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


# Trim a fraction off each of the four edges (for Obfuscate), so the copy is not a pixel-exact
# crop of the original.  A photo too small to trim is left as it is.
def TrimEdges(im: Image.Image, fraction: float) -> Image.Image:
    width, height=im.size
    dx=int(width*fraction)
    dy=int(height*fraction)
    if width-2*dx < 1 or height-2*dy < 1:
        return im
    return im.crop((dx, dy, width-dx, height-dy))


# The Obfuscate copy: the photo cropped to the drawn box (if any), then trimmed a little off every
# edge, then reduced so its longer side is longestSide.
def Obfuscated(im: Image.Image, box: tuple[int, int, int, int]|None, longestSide: int) -> Image.Image:
    if box is not None:
        im=im.crop(box)
    im=TrimEdges(im, ObfuscateTrimFraction)
    return Smallify(im, None, longestSide)


# Save the image as a JPEG, keeping the metadata it carries (the EXIF and colour profile LoadImage
# put on its .info).  This is the Just-Smallify save: the copy keeps the camera's details.
def SaveSmallJpeg(im: Image.Image, path: str) -> None:
    kwargs={"quality": JpegQuality}
    if im.info.get("exif"):
        kwargs["exif"]=im.info["exif"]
    if im.info.get("icc_profile"):
        kwargs["icc_profile"]=im.info["icc_profile"]
    im.save(path, "JPEG", **kwargs)


# Save the image as a JPEG by way of a temporary PNG, read back in, so that nothing of the
# original's metadata survives into the JPEG.  The image's own info (where Pillow keeps the
# EXIF, the colour profile and the rest) is emptied first so that the PNG is clean too.  This is
# the Obfuscate save: metadata is discarded here, not in LoadImage.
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


# Accepts a photo dropped on the window and hands it to the frame.  As well as files (dropped from
# Explorer), it takes an image dragged straight out of a browser window, which arrives not as a file
# but as a bitmap or, failing that, as the image's URL -- so a FileDropTarget alone would refuse it
# with the no-drop cursor.
class PhotoSmallifyDropTarget(wx.DropTarget):
    def __init__(self, frame: "PhotoSmallifyFrame") -> None:
        wx.DropTarget.__init__(self)
        self.Frame=frame
        self.Composite=wx.DataObjectComposite()
        self.DibObj=wx.CustomDataObject(wx.DataFormat(wx.DF_DIB))
        self.FileObj=wx.FileDataObject()
        self.BitmapObj=wx.BitmapDataObject()
        self.TextObj=wx.TextDataObject()
        # A browser offers an image both as its pixels (a Windows DIB, CF_DIB -- which wx.BitmapData-
        # Object does not advertise, so it is grabbed explicitly here) and as its URL.  We want the
        # pixels: they need no fetch and no login, where fetching the URL fails on a signed-in gallery.
        # But wx matches whichever format the *source* lists first, and a browser lists the URL ahead
        # of the pixels -- so while the Text object is in the composite the URL always wins.  So Text
        # is left OUT: the pixels (or a dropped file) are taken, and a URL-only drag is simply refused.
        self.Composite.Add(self.DibObj, True)
        self.Composite.Add(self.FileObj)
        self.Composite.Add(self.BitmapObj)
        self.SetDataObject(self.Composite)

    def OnData(self, x, y, defResult):
        if not self.GetData():
            return wx.DragNone
        # Not handled inside the drop itself, so the source app is not left waiting on us.
        fmt=self.Composite.GetReceivedFormat().GetType()
        if fmt == wx.DF_DIB:
            wx.CallAfter(self.Frame.BytesDropped, bytes(self.DibObj.GetData()))
        elif fmt == wx.DF_FILENAME:
            names=self.FileObj.GetFilenames()
            if names:
                wx.CallAfter(self.Frame.PhotosDropped, list(names))
        elif fmt == wx.DF_BITMAP:
            bmp=self.BitmapObj.GetBitmap()
            if bmp.IsOk():
                wx.CallAfter(self.Frame.BitmapDropped, bmp)
        elif fmt in (wx.DF_TEXT, wx.DF_UNICODETEXT):
            wx.CallAfter(self.Frame.TextDropped, self.TextObj.GetText())
        return defResult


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
        self.Message=""                         # Big centred text shown when there is no photo (e.g. "5 photos dropped")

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
            self.Message=""         # A real photo replaces any "N photos dropped" message
            self.Preview=im.copy()
            displayWidth, displayHeight=wx.GetDisplaySize()
            self.Preview.thumbnail((displayWidth, displayHeight), Image.BILINEAR)
        self.Rectangle=None
        self.Dragging=None
        self.Bitmap=None
        self.Refresh()


    # Show a line of big centred text in place of a photo (empty string for the normal prompt).
    def SetMessage(self, text: str) -> None:
        self.Message=text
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
            dc.SetTextForeground(wx.Colour(*PromptColour))
            if self.Message != "":
                prompt=self.Message
                dc.SetFont(wx.Font(wx.FontInfo(25)))        # 25-point, for the "N photos dropped" count
            else:
                prompt="Open a photo (Ctrl-O) or drop one here"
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
        else:
            # Anywhere else -- on the photo or in the margin around it -- starts a new box.  The
            # start and end points are held to the photo's edges by ToImage, so a drag may begin
            # and end out in the margin and the box simply reaches the edge there.
            self.Rectangle=[x, y, x, y]
            self.Dragging="new"
            self.Refresh()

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
        self.Obfuscate=False        # The mode toggle; no effect on Save yet

        # The photos dropped in, stepped through one at a time with Next/Skip/Delete.  QueueIndex
        # is the one now showing, or -1 while only the "N photos dropped" count is up.  Processed
        # counts the small copies made from the current drop, for the "nn Photos Processed" tally.
        self.Queue: list[str]=[]
        self.QueueIndex=-1
        self.Processed=0

        fileMenu=wx.Menu()
        miOpen=fileMenu.Append(wx.ID_OPEN, "&Open...\tCtrl+O")
        miSave=fileMenu.Append(wx.ID_SAVE, "&Save\tCtrl+S")
        miPaste=fileMenu.Append(wx.ID_PASTE, "&Paste image\tCtrl+V")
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

        # Delete, Process Batch, Next, Skip and Exit sit at the right-hand end of the row.
        top.AddStretchSpacer()
        self.bDelete=wx.Button(panel, label="Delete")
        top.Add(self.bDelete, 0, wx.ALIGN_CENTER_VERTICAL|wx.RIGHT, 5)
        self.bBatch=wx.Button(panel, label="Process Batch")
        top.Add(self.bBatch, 0, wx.ALIGN_CENTER_VERTICAL|wx.RIGHT, 5)
        self.bNext=wx.Button(panel, label="Next")
        top.Add(self.bNext, 0, wx.ALIGN_CENTER_VERTICAL|wx.RIGHT, 5)
        self.bSkip=wx.Button(panel, label="Skip")
        top.Add(self.bSkip, 0, wx.ALIGN_CENTER_VERTICAL|wx.RIGHT, 5)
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
        self.Bind(wx.EVT_MENU, self.OnPaste, miPaste)
        self.Bind(wx.EVT_MENU, lambda event: self.Close(), miExit)
        self.rbSmallify.Bind(wx.EVT_RADIOBUTTON, self.OnModeChange)
        self.rbObfuscate.Bind(wx.EVT_RADIOBUTTON, self.OnModeChange)
        self.bDelete.Bind(wx.EVT_BUTTON, self.OnDelete)
        self.bBatch.Bind(wx.EVT_BUTTON, self.OnProcessBatch)
        self.bNext.Bind(wx.EVT_BUTTON, self.OnNext)
        self.bSkip.Bind(wx.EVT_BUTTON, self.OnSkip)
        self.bExit.Bind(wx.EVT_BUTTON, lambda event: self.Close())
        self.Bind(wx.EVT_CHAR_HOOK, self.OnCharHook)
        self.Bind(wx.EVT_CLOSE, self.OnClose)

        self.PlaceWindow()


    # Put the window where it was last time.  If any part of that position now falls outside every
    # screen (a monitor unplugged, the desktop rearranged), slide it -- and if need be shrink it --
    # back onto a visible display rather than leaving it stranded off the edge.
    def PlaceWindow(self) -> None:
        window=self.State.get("Window")
        if not (isinstance(window, list) and len(window) == 4):
            self.Centre()
            return

        rect=wx.Rect(int(window[0]), int(window[1]), int(window[2]), int(window[3]))
        display=wx.Display.GetFromPoint(rect.GetTopLeft())
        if display == wx.NOT_FOUND:
            display=wx.Display.GetFromPoint(wx.Point(rect.x+rect.width//2, rect.y+rect.height//2))
        if display == wx.NOT_FOUND:
            display=0       # No screen under it at all; fall back to the primary one
        area=wx.Display(display).GetClientArea()
        if not area.Contains(rect):
            rect.width=min(rect.width, area.width)
            rect.height=min(rect.height, area.height)
            rect.x=min(max(rect.x, area.x), area.x+area.width-rect.width)
            rect.y=min(max(rect.y, area.y), area.y+area.height-rect.height)
        self.SetSize(rect)


    def LoadPhoto(self, path: str) -> None:
        try:
            im=LoadImage(path)
        except Exception as e:
            wx.MessageBox(f"Unable to open {os.path.basename(path)}:\n{e}", "PhotoSmallify", wx.OK|wx.ICON_ERROR, self)
            return
        self.PhotoPath=path
        self.State["Folder"]=os.path.dirname(path)
        self.Photo.SetImage(im)
        self.SetTitle(f"PhotoSmallify - {os.path.basename(path)}")
        self.SetStatusText(f"{os.path.basename(path)}: {im.size[0]} x {im.size[1]}")
        self.Photo.SetFocus()


    # A drop, in either mode.  One photo is loaded for viewing/cropping; several just put up a
    # "N photos dropped" count, and the drop becomes the queue the buttons step through.
    def PhotosDropped(self, paths: list[str]) -> None:
        paths=[p for p in paths if os.path.splitext(p)[1].lower() in ImageExtensions]
        if len(paths) == 0:
            return
        self.Queue=paths
        self.Processed=0
        if len(paths) == 1:
            self.QueueIndex=0
            self.LoadPhoto(paths[0])
        else:
            self.QueueIndex=-1          # Nothing showing yet; the first Next brings up photo 1
            self.PhotoPath=""
            self.Photo.SetImage(None)
            self.SetTitle("PhotoSmallify")
            self.Photo.SetMessage(f"{len(paths)} photos dropped")
            self.SetStatusText(f"{len(paths)} photos dropped")


    # An image dragged in from a browser as pixels (a Windows DIB): no file.  PIL reads a raw DIB
    # directly.  It carries no metadata of its own.  Show it on its own.
    def BytesDropped(self, data: bytes) -> None:
        try:
            im=LoadImageFromBytes(data)
        except Exception:
            self.SetStatusText("Could not read the dropped image")
            return
        self.ShowDroppedImage(im)


    # An image dragged in as a wx bitmap (CF_BITMAP, the fallback form): no file, no metadata.
    def BitmapDropped(self, bmp: wx.Bitmap) -> None:
        im=BitmapToImage(bmp)
        if im is None:
            self.SetStatusText("Could not read the dropped image")
            return
        self.ShowDroppedImage(im)


    # An image dragged in from a browser as text (its URL, or a data: URL): fetch and show it.
    def TextDropped(self, text: str) -> None:
        url=text.strip().splitlines()[0].strip() if text.strip() else ""
        im=self.ImageFromUrl(url)       # sets a status line itself if it cannot
        if im is not None:
            self.ShowDroppedImage(im)


    # Fetch a dropped URL (http/https or a base64 data: URL) and read it as an image, or return None
    # (having said why in the status bar).
    def ImageFromUrl(self, url: str) -> Image.Image|None:
        try:
            if url.startswith("data:"):
                header, _, rest=url.partition(",")
                if ";base64" not in header:
                    self.SetStatusText("That dropped data isn't an image I can read")
                    return None
                return LoadImageFromBytes(base64.b64decode(rest))
            if not (url.startswith("http://") or url.startswith("https://")):
                self.SetStatusText("The dropped text isn't an image URL")
                return None
            request=urllib.request.Request(url, headers={"User-Agent": "PhotoSmallify"})
            with urllib.request.urlopen(request, timeout=10) as response:
                data=response.read(MaxDownloadBytes+1)
            if len(data) > MaxDownloadBytes:
                self.SetStatusText("That image is too big to fetch")
                return None
            return LoadImageFromBytes(data)
        except UnidentifiedImageError:
            self.SetStatusText("That link didn't point straight at an image (a signed-in gallery often won't let one through)")
            return None
        except Exception as e:
            self.SetStatusText(f"Could not fetch the dropped image: {e}")
            return None


    # Put a file-less image (dragged in from a browser, or pasted from the clipboard) up on its own.
    # It has no original to sit a copy beside, so it is not part of the queue: saving it (Save, Next
    # or Save As) will ask where to put the copy.
    def ShowDroppedImage(self, im: Image.Image, what: str="Dropped") -> None:
        self.Queue=[]
        self.QueueIndex=-1
        self.Processed=0
        self.PhotoPath=""
        self.Photo.SetImage(im)
        self.SetTitle(f"PhotoSmallify - ({what.lower()} image)")
        self.SetStatusText(f"{what} image: {im.size[0]} x {im.size[1]} -- Save to put a copy where you choose")
        self.Photo.SetFocus()


    # Paste (Ctrl+V): bring in an image from the clipboard.  This is how to get a Google Photos (or
    # other) photo in -- "Copy image" in the browser rasterises it even when a drag will not.  With
    # the cursor in the size box, Ctrl+V pastes text there as usual instead.
    def OnPaste(self, event) -> None:
        if self.FindFocus() is self.tLongestSide:
            self.tLongestSide.Paste()
            return
        im=ImageFromClipboard()
        if im is None:
            self.SetStatusText("There is no image on the clipboard to paste")
            return
        self.ShowDroppedImage(im, "Pasted")


    # A file-less image (dragged in from a browser) is up and waiting to be saved.
    def IsDroppedImage(self) -> bool:
        return self.Photo.Image is not None and self.PhotoPath == "" and not self.Queue


    # Make the small (or, in Obfuscate mode, obfuscated) copy of a dropped image.  There is no
    # original to sit it beside, so ask where to put it.
    def SaveDroppedImage(self) -> None:
        longestSide=self.LongestSide()
        if longestSide is None:
            return
        default=os.path.join(self.State.get("Folder", ""), "image (small).jpg")
        with wx.FileDialog(self, "Save the small copy as", defaultDir=os.path.dirname(default),
                           defaultFile=os.path.basename(default), wildcard="JPEG (*.jpg)|*.jpg",
                           style=wx.FD_SAVE|wx.FD_OVERWRITE_PROMPT) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            outPath=dlg.GetPath()
        try:
            box=self.Photo.CropBox()
            if self.Obfuscate:
                SaveAsCleanJpeg(Obfuscated(self.Photo.Image, box, longestSide), outPath)
            else:
                SaveSmallJpeg(Smallify(self.Photo.Image, box, longestSide), outPath)
        except Exception as e:
            wx.MessageBox(f"Unable to save {os.path.basename(outPath)}:\n{e}", "PhotoSmallify", wx.OK|wx.ICON_ERROR, self)
            return
        self.State["Folder"]=os.path.dirname(outPath)
        self.Processed+=1
        self.PhotoPath=""
        self.Photo.SetImage(None)
        self.SetTitle("PhotoSmallify")
        self.SetStatusText(f"Saved {os.path.basename(outPath)}")


    # Show the queued photo QueueIndex now points at, or -- when it has run off the end -- empty
    # the window and reset.
    def ShowQueueCurrent(self) -> None:
        if 0 <= self.QueueIndex < len(self.Queue):
            self.LoadPhoto(self.Queue[self.QueueIndex])
        else:
            self.Queue=[]
            self.QueueIndex=-1
            self.PhotoPath=""
            self.Photo.SetImage(None)
            self.Photo.SetMessage(f"{self.Processed} Photos Processed")
            self.SetTitle("PhotoSmallify")
            self.SetStatusText(f"{self.Processed} Photos Processed")


    # Act on the photo now showing and move on to the next in the queue.  Next makes a small copy
    # (cropped if a rectangle was drawn), Skip leaves it untouched, Delete recycles the original.
    # From the "N photos dropped" state nothing is showing yet, so all three just bring up photo 1.
    def StepQueue(self, process: bool, delete: bool) -> None:
        if 0 <= self.QueueIndex < len(self.Queue) and self.Photo.Image is not None:
            path=self.Queue[self.QueueIndex]
            if delete:
                try:
                    send2trash(os.path.abspath(path))
                    self.SetStatusText(f"Moved {os.path.basename(path)} to the Recycle Bin")
                except Exception as e:
                    wx.MessageBox(f"Unable to delete {os.path.basename(path)}:\n{e}", "PhotoSmallify", wx.OK|wx.ICON_ERROR, self)
                    return
            elif process and not self.Obfuscate:        # Obfuscate processing is still to come
                longestSide=self.LongestSide()
                if longestSide is None:
                    return
                err=self.MakeSmallCopy(path, self.Photo.CropBox(), longestSide)
                if err != "":
                    wx.MessageBox(f"Unable to save:\n{err}", "PhotoSmallify", wx.OK|wx.ICON_ERROR, self)
                    return
                self.Processed+=1
                self.SetStatusText(f"Made {os.path.basename(SmallName(path))}")
        self.QueueIndex+=1
        self.ShowQueueCurrent()


    # Make a small copy of one photo (cropped to box if given) beside the original, under its name
    # with " (small)" added.  Returns "" on success, or a short error line.
    def MakeSmallCopy(self, path: str, box, longestSide: int) -> str:
        try:
            SaveSmallJpeg(Smallify(LoadImage(path), box, longestSide), SmallName(path))
            return ""
        except Exception as e:
            return f"{os.path.basename(path)}: {e}"


    def OnOpen(self, event) -> None:
        with wx.FileDialog(self, "Open a photo", defaultDir=self.State.get("Folder", ""), wildcard=OpenWildcard,
                           style=wx.FD_OPEN|wx.FD_FILE_MUST_EXIST) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            path=dlg.GetPath()
        self.Queue=[path]       # A one-photo queue, so Next/Skip/Delete work the same way
        self.QueueIndex=0
        self.Processed=0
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
        if self.IsDroppedImage():       # no original to sit a copy beside -- ask where to put it
            self.SaveDroppedImage()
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
            SaveSmallJpeg(small, smallPath)
        except Exception as e:
            wx.MessageBox(f"Unable to save {os.path.basename(smallPath)}:\n{e}", "PhotoSmallify", wx.OK|wx.ICON_ERROR, self)
            return

        self.tLongestSide.SetValue("")
        self.PhotoPath=""
        self.Photo.SetImage(None)
        self.SetTitle("PhotoSmallify")
        self.SetStatusText(f"Saved {os.path.basename(smallPath)}: {small.size[0]} x {small.size[1]}")


    # The mode radio pair: "Just Smallify" (the normal behaviour) or "Obfuscate".  Obfuscate works
    # one photo at a time, so its Batch button becomes "Save As" and its Next button is greyed out:
    # the user moves on by saving the photo (Save As) or skipping it.
    def OnModeChange(self, event) -> None:
        self.Obfuscate=self.rbObfuscate.GetValue()
        self.bBatch.SetLabel("Save As..." if self.Obfuscate else "Process Batch")
        self.bNext.Enable(not self.Obfuscate)


    # Next: process the photo now showing and move to the next.  Skip: move on, leaving it alone.
    # Delete: recycle the original and move on.
    def OnNext(self, event) -> None:
        if not self.bNext.IsEnabled():     # Greyed out in Obfuscate mode (Right-arrow included)
            return
        if self.IsDroppedImage():
            self.SaveDroppedImage()
            return
        self.StepQueue(process=True, delete=False)

    def OnSkip(self, event) -> None:
        if self.IsDroppedImage():
            self.DiscardDropped()
            return
        self.StepQueue(process=False, delete=False)

    def OnDelete(self, event) -> None:
        if self.IsDroppedImage():          # no original file to recycle; just let it go
            self.DiscardDropped()
            return
        self.StepQueue(process=False, delete=True)


    # Let a dropped (file-less) image go without saving it.
    def DiscardDropped(self) -> None:
        self.PhotoPath=""
        self.Photo.SetImage(None)
        self.SetTitle("PhotoSmallify")
        self.SetStatusText("Discarded the dropped image")


    # Process Batch (Just Smallify only): make a small copy of the photos not yet stepped over --
    # the one now showing and everything after it -- in one go.  Those already handled by hand
    # (Next/Skip/Delete'd) are left as the user left them.
    def OnProcessBatch(self, event) -> None:
        if self.Obfuscate:          # The same button reads "Save As..." in Obfuscate mode
            self.OnSaveAs(event)
            return
        if self.IsDroppedImage():   # a single file-less image is its own "batch"
            self.SaveDroppedImage()
            return
        rest=self.Queue[max(self.QueueIndex, 0):]
        if len(rest) == 0:
            self.SetStatusText("Nothing to batch -- drop some photos first")
            return
        longestSide=self.LongestSide()
        if longestSide is None:
            return
        failed=[]
        for path in rest:
            err=self.MakeSmallCopy(path, None, longestSide)      # whole-batch copies are not cropped
            if err == "":
                self.Processed+=1
            else:
                failed.append(err)
        self.QueueIndex=len(self.Queue)
        self.ShowQueueCurrent()         # queue consumed -> shows the "nn Photos Processed" tally
        if len(failed) > 0:
            wx.MessageBox("Could not make a small copy of:\n\n"+"\n".join(failed),
                          "PhotoSmallify", wx.OK|wx.ICON_ERROR, self)


    # Save As (Obfuscate mode): make the obfuscated copy of the photo now showing -- cropped to the
    # drawn box if any, trimmed a little off every edge, smallified and stripped of metadata -- under
    # a name the user chooses, then move on to the next photo in the queue.
    def OnSaveAs(self, event) -> None:
        if self.Photo.Image is None:
            return
        if self.IsDroppedImage():       # file-less: SaveDroppedImage asks where to put the copy
            self.SaveDroppedImage()
            return
        path=self.Queue[self.QueueIndex] if 0 <= self.QueueIndex < len(self.Queue) else self.PhotoPath

        longestSide=self.LongestSide()
        if longestSide is None:
            return

        suggested=SmallName(path)
        with wx.FileDialog(self, "Save obfuscated copy as", defaultDir=os.path.dirname(suggested),
                           defaultFile=os.path.basename(suggested), wildcard="JPEG (*.jpg)|*.jpg",
                           style=wx.FD_SAVE|wx.FD_OVERWRITE_PROMPT) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            outPath=dlg.GetPath()

        try:
            SaveAsCleanJpeg(Obfuscated(self.Photo.Image, self.Photo.CropBox(), longestSide), outPath)
        except Exception as e:
            wx.MessageBox(f"Unable to save {os.path.basename(outPath)}:\n{e}", "PhotoSmallify", wx.OK|wx.ICON_ERROR, self)
            return

        self.Processed+=1
        self.SetStatusText(f"Saved {os.path.basename(outPath)}")
        self.QueueIndex+=1
        self.ShowQueueCurrent()


    # Esc clears the rectangle; Right does Next and Del does Delete (but not while the size box
    # has focus, where those keys do their usual editing).  Everything else goes on as before.
    def OnCharHook(self, event) -> None:
        key=event.GetKeyCode()
        if key == wx.WXK_ESCAPE and self.Photo.Dragging is None:
            self.Photo.ClearRectangle()
            return
        if self.FindFocus() is not self.tLongestSide:
            if key == wx.WXK_RIGHT:
                self.OnNext(event)
                return
            if key in (wx.WXK_DELETE, wx.WXK_NUMPAD_DELETE):
                self.OnDelete(event)
                return
        event.Skip()


    def OnClose(self, event) -> None:
        # A crop drawn on the photo now showing is unsaved work (the small/obfuscated copy has not
        # been made); don't let it be lost to a quit without a word.
        if event.CanVeto() and self.Photo.Image is not None and self.Photo.Rectangle is not None:
            if wx.MessageBox("A crop has been drawn on this photo but no copy has been saved yet.\n\nExit anyway?",
                             "PhotoSmallify", wx.YES_NO|wx.ICON_QUESTION, self) != wx.YES:
                event.Veto()
                return
        if not self.IsIconized() and not self.IsMaximized():
            x, y=self.GetPosition()
            width, height=self.GetSize()
            self.State["Window"]=[x, y, width, height]
        WriteState(self.State)
        event.Skip()


# For users upgrading from an older release: if this file is on disk only under an older name --
# one differing just in case (e.g. "...State.json"), or an explicit old name passed in (e.g.
# "...positions.json") -- rename it to the current name so their saved data carries over.  A
# no-op once a file with the current name exists.
def _UseCanonicalFilename(path: str, *oldNames: str) -> None:
    folder, want=os.path.split(str(path))
    folder=folder or "."
    try:
        here=os.listdir(folder)
    except OSError:
        return
    if want in here:
        return
    for old in [*oldNames, *(n for n in here if n.lower() == want.lower())]:
        old=os.path.basename(str(old))
        src=os.path.join(folder, old)
        if old != want and os.path.exists(src):
            try:
                os.rename(src, src+".tmp~")
                os.rename(src+".tmp~", os.path.join(folder, want))
            except OSError:
                pass
            return


def main() -> None:
    _UseCanonicalFilename(StateFilePath())
    app=wx.App(False)
    frame=PhotoSmallifyFrame()
    frame.Show()
    app.MainLoop()
    sys.exit()


if __name__ == "__main__":
    main()
