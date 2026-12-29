"""Small, scale-aware toolbar pictograms, drawn once per tab."""

import io
import tkinter as tk

from PIL import Image, ImageDraw


def photo_image(image, root):
    """Use Tk's PNG decoder, also available in the standalone packages."""
    with io.BytesIO() as data:
        image.save(data, format="PNG")
        return tk.PhotoImage(data=data.getvalue(), master=root)



def tool_icons(root, mode, label_width):
    # Draw on a 4x grid for smooth diagonals on low-DPI screens.
    small = round(root.winfo_fpixels("14p"))
    large = round(root.winfo_fpixels("19p"))
    icon = Image.new("RGBA", (144, 96))
    draw = ImageDraw.Draw(icon)
    blue, red, green, gold = "#478bcd", "#da5254", "#329574", "#db962c"

    def sheet(left, color):
        draw.rounded_rectangle((left, 10, left + 52, 86), 8, fill=color)
        draw.polygon([(left + 32, 10), (left + 52, 30), (left + 32, 30)], fill="#ffe1df")
        for y in (42, 55, 68):
            draw.line((left + 10, y, left + 40, y), fill="white", width=5)

    def picture(left):
        draw.rounded_rectangle((left, 21, left + 56, 76), 7, fill=blue)
        draw.ellipse((left + 33, 28, left + 45, 40), fill="white")
        draw.polygon([(left + 5, 68), (left + 22, 43), (left + 34, 57),
                      (left + 42, 50), (left + 52, 68)], fill="white")

    if mode in ("PDF to images", "Images to PDF", "Office to PDF", "CAD export"):
        if mode == "PDF to images":
            sheet(0, red)
            picture(88)
        else:
            sheet(92, red)
            if mode == "Images to PDF":
                picture(0)
            elif mode == "CAD export":
                draw.polygon([(2, 77), (26, 13), (55, 77)], outline=blue, width=8)
                draw.line((8, 63, 48, 63), fill=blue, width=7)
            else:
                sheet(0, green)
        draw.line((59, 48, 77, 48), fill=blue, width=7)
        draw.line((71, 36, 83, 48, 71, 60), fill=blue, width=7)
    elif mode == "PDF passwords":
        sheet(25, red)
        draw.ellipse((62, 44, 99, 81), fill=gold)
        draw.ellipse((73, 55, 87, 69), fill="#fff5df")
        draw.line((91, 61, 124, 61, 124, 77), fill=gold, width=11)
    elif mode == "Organize PDF":
        for x, y, color in [(34, 9, blue), (75, 9, green), (34, 51, gold), (75, 51, red)]:
            draw.rounded_rectangle((x, y, x + 34, y + 35), 6, fill=color)
    elif mode == "Compress PDF":
        sheet(46, red)
        for x, dx in ((5, 1), (139, -1)):
            draw.line((x, 48, x + 30 * dx, 48), fill=blue, width=8)
            draw.line((x + 18 * dx, 34, x + 32 * dx, 48, x + 18 * dx, 62), fill=blue, width=8)
    else:
        sheet(38, green)
        draw.ellipse((70, 38, 107, 75), outline=blue, width=8)
        draw.line((101, 69, 119, 87), fill=blue, width=9)
    # Reserve the same space for either state, including the bold label below.
    width = max(label_width, round(large * 1.5))

    def tile(size):
        with Image.new("RGBA", (width, large)) as canvas:
            with icon.resize((round(size * 1.5), size), Image.Resampling.LANCZOS) as scaled:
                canvas.paste(scaled, ((width - scaled.width) // 2, (large - size) // 2))
            return photo_image(canvas, root)

    return tile(small), tile(large)
