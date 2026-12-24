"""Backdrops: white, black, editor, game (moving), photo, video. Reads the wanted one from the file in argv[1]."""
import math, sys, time, tkinter as tk
from PIL import Image, ImageDraw, ImageFilter, ImageTk
import random
root = tk.Tk(); root.overrideredirect(True)
W, H = root.winfo_screenwidth(), root.winfo_screenheight()
root.geometry(f"{W}x{H}+0+0"); c = tk.Canvas(root, width=W, height=H, highlightthickness=0); c.pack()
def picture(kind):
    r = random.Random(4)
    if kind in ("white", "black"): 
        i = Image.new("RGB", (W, H), "#ffffff" if kind == "white" else "#000000"); d = ImageDraw.Draw(i)
        for y in range(20, H, 24): d.text((60, y), "The quick brown fox jumps over the lazy dog, lorem ipsum dolor sit amet. " * 3, fill="#333" if kind == "white" else "#000000")
    elif kind == "editor":
        i = Image.new("RGB", (W, H), "#1e1e1e"); d = ImageDraw.Draw(i)
        for y in range(8, H, 18):
            x = 60 + r.choice((0, 24, 48))
            for _ in range(r.randint(2, 14)):
                n = r.randint(3, 12); d.text((x, y), "abcdefghijklmnop"[:n], fill=r.choice(("#9cdcfe", "#ce9178", "#c586c0", "#dcdcaa", "#d4d4d4", "#6a9955"))); x += n * 6 + 8
    else:
        i = Image.new("RGB", (W, H)); d = ImageDraw.Draw(i)
        for y in range(H):
            t = y / H; d.line((0, y, W, y), fill=(int(60 + 190 * t), int(110 + 60 * t), int(190 - 70 * t)))
        for k in range(9): d.ellipse((r.randint(0, W), r.randint(-40, 260), r.randint(0, W) + 0, 300) if 0 else (k * W // 9, (k % 3) * 60, k * W // 9 + 130, (k % 3) * 60 + 130), fill=r.choice(("#ffd166", "#06d6a0", "#ef476f", "#118ab2", "#f78c6b", "#8338ec")))
        d.polygon([(0, 330), (200, 180), (380, 300), (600, 140), (W, 320), (W, H), (0, H)], fill="#27484f")
    return ImageTk.PhotoImage(i)
kind, t0, now = None, time.time(), None
def tick():
    global kind, now
    try: want = open(sys.argv[1]).read().strip()
    except OSError: want = "white"
    if want == "quit": root.destroy(); return
    if want != kind:
        kind = want; c.delete("all"); now = picture(kind); c.create_image(0, 0, image=now, anchor="nw")
        c.update(); open(sys.argv[1] + ".up", "w").write(kind)
    if kind == "game":
        c.delete("m"); t = time.time() - t0
        for k in range(14):
            x, y = (t * (60 + 30 * k) + k * 90) % (W + 200) - 100, 60 + k * 16 + 40 * math.sin(t * 2 + k)
            c.create_rectangle(x, y, x + 70, y + 26, fill=("#ff4040", "#40ff90", "#ffe040", "#40a0ff")[k % 4], width=0, tags="m")
    root.after(33, tick)
root.attributes("-topmost", True); root.after(500, lambda: root.attributes("-topmost", False)); tick(); root.mainloop()
