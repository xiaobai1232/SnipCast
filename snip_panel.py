"""High-DPI launcher artwork and native Tk controls for SnipCast."""
from functools import lru_cache
import tkinter as tk
from tkinter import messagebox
from PIL import Image, ImageDraw, ImageFont, ImageTk

BG, INK, SUB, LINE = "#f4f6fa", "#19263d", "#596a83", "#e0e6ef"
BLUE, ICE = "#255ddd", "#eaf1ff"
W, H = 472, 578
S = 3


@lru_cache(maxsize=24)
def font(size, bold):
    return ImageFont.truetype("msyhbd.ttc" if bold else "msyh.ttc", size*S)


class Art:
    def __init__(self, w, h, color=None):
        self.im = Image.new("RGBA", (w*S, h*S), color)
        self.d = ImageDraw.Draw(self.im)

    def render(self, scale):
        return self.im.resize(tuple(round(v*scale/S) for v in self.im.size), Image.Resampling.LANCZOS)

    def box(self, x, y, w, h, r, color, edge=None):
        self.d.rounded_rectangle((x*S, y*S, (x+w)*S-1, (y+h)*S-1), r*S, color, edge, S)

    def text(self, x, y, label, size=13, color=INK, bold=False, center=False, limit=None):
        face = font(size, bold)
        if limit and face.getlength(label) > limit*S:
            left, right = 0, len(label)
            while left < right:
                n = (left+right+1)//2
                if face.getlength(label[:n//2]+"…"+label[len(label)-(n+1)//2:]) <= limit*S:
                    left = n
                else:
                    right = n-1
            label = label[:left//2]+"…"+label[len(label)-(left+1)//2:]
        self.d.text((x*S, y*S), label, color, face, anchor="mm" if center else "lm")

    def glyph(self, name, x, y, color=BLUE, k=1):
        def points(p):
            return [(round((x+a*k)*S), round((y+b*k)*S)) for a,b in p]

        def stroke(*p):
            self.d.line(points(p), color, round(2*k*S), joint="curve")

        def rect(a,b,c,d,r=2,fill=None):
            self.d.rounded_rectangle(points([(a,b),(c,d)]), r*k*S, fill,
                                     None if fill else color, round(2*k*S))

        if name in ("logo", "capture"):
            if name == "logo":
                rect(0,0,24,24,6,BLUE)
                color = "white"
            for i,j in [(1,1),(-1,1),(1,-1),(-1,-1)]:
                dist = 7 if name == "logo" else 10
                a,b = 12+i*dist, 12+j*dist
                stroke((a-5*i,b),(a,b),(a,b-5*j))
            rect(8,8,16,16,4,"#ffb483" if name == "logo" else color)
        elif name == "scroll":
            stroke((3,8),(3,2),(21,2),(21,8))
            stroke((3,16),(3,22),(21,22),(21,16))
            stroke((12,5),(12,17))
            stroke((7,12),(12,17),(17,12))
        elif name == "pin":
            stroke((9,3),(21,15))
            stroke((10,5),(7,11),(3,12),(12,21),(13,17),(19,14))
            stroke((8,16),(2,22))
        elif name == "record":
            rect(2,5,16,19,3)
            stroke((16,10),(22,6),(22,18),(16,14))
            rect(5,8,9,12,2,color)
        elif name == "screen":
            rect(2,3,22,17,2)
            stroke((12,17),(12,21))
            stroke((7,21),(17,21))
            self.d.polygon(points([(10,7),(10,13),(15,10)]), color)
        elif name == "folder":
            stroke((2,19),(2,5),(9,5),(11,8),(22,8),(22,19),(2,19))
        elif name == "tray":
            stroke((12,2),(12,15))
            stroke((6,9),(12,15),(18,9))
            stroke((3,15),(3,21),(21,21),(21,15))
        elif name == "play":
            self.d.polygon(points([(6,3),(21,12),(6,21)]), color)
        elif name == "help":
            rect(2,2,22,22,10)
            self.text(x+12*k,y+12*k,"?",12,color,True,True)


def logo():
    art = Art(96,96)
    art.glyph("logo",0,0,k=4)
    return art.im


def backdrop(path, status):
    a = Art(W,H,BG)
    a.glyph("logo",22,19,k=1.5)
    a.text(70,36,"SnipCast",20,INK,True)
    a.box(22,308,428,204,15,"white",LINE)
    a.text(24,286,"录屏设置",15,INK,True)
    a.text(42,340,"帧率")
    a.text(42,384,"格式")
    for y in (410,458):
        a.box(42,y,388,1,0,LINE)
    a.text(42,485,"保存到",12,SUB)
    a.text(94,485,path,12,INK,limit=267)
    a.box(23,542,7,7,4,"#1ca67b")
    a.text(39,545,status.replace("\n"," "),12,SUB,limit=289)
    return a


def action(kind, label, key, hover):
    main = kind == "capture"
    a = Art(208,58,BG)
    a.box(0,0,208,58,13, ("#194ec5" if hover else BLUE) if main else
          ("#edf3ff" if hover else "white"), None if main else ("#acc6ff" if hover else LINE))
    color = "white" if main else INK
    a.glyph(kind,17,17, "white" if main else ("#e05362" if kind == "record" else BLUE))
    a.text(54,29,label,15,color,True)
    if key:
        a.box(158,17,34,24,7,"#4979e9" if main else BG)
        a.text(175,29,key,12,"white" if main else SUB,True,True)
    return a


def option(label, selected, hover):
    a = Art(154,34,"white")
    a.box(0,0,154,34,8,ICE if selected or hover else BG,
          "#bbd1ff" if selected else None)
    a.text(77,17,label,13,BLUE if selected else SUB,selected,True)
    return a


def toggle(label, on, hover, width=186, bg="white"):
    a = Art(width,34,bg)
    a.text(0,17,label,13,BLUE if hover else INK)
    a.box(width-36,7,36,20,10,BLUE if on else "#abb7c9")
    a.box(width-(17 if on else 33),10,14,14,7,"white")
    return a


def link(label, width, icon, hover, enabled=True, bg=BG):
    a = Art(width,32,bg)
    color = (BLUE if hover or not icon else SUB) if enabled else "#8996aa"
    if hover and enabled:
        a.box(0,0,width,32,8,ICE)
    if icon:
        a.glyph(icon,7,7,color,.75)
    a.text(30 if icon else 8,16,label,13,color)
    return a


def build_panel(app):
    root = app.root
    scale = max(1, min(root.winfo_fpixels("1i")/96, (root.winfo_screenheight()-90)/H))
    def px(v):
        return round(v*scale)

    root.geometry(f"{px(W)}x{px(H)}")
    root.iconphoto(True, *(ImageTk.PhotoImage(logo().resize((n,n), Image.Resampling.LANCZOS))
                           for n in (16, 24, 32, 48, 64)))
    panel = tk.Label(root, bd=0, bg=BG, highlightthickness=0)
    panel.pack(fill="both", expand=True)

    def refresh(*_):
        panel.image = ImageTk.PhotoImage(backdrop(app.output_dir.get(),app.status_var.get()).render(scale))
        panel.configure(image=panel.image)

    refresh()
    for var in (app.output_dir,app.status_var):
        var.trace_add("write", refresh)

    def button(x, y, paint, command, variable=None):
        b = tk.Button(root, bd=0, relief="flat", highlightthickness=0, padx=0, pady=0,
                      cursor="hand2", takefocus=True, command=command, bg=BG, activebackground=BG)
        b.place(x=px(x), y=px(y))
        def redraw(*_):
            hot = b.focus_get() == b or b["state"] == "active"
            b.image = ImageTk.PhotoImage(paint(hot).render(scale))
            b.configure(image=b.image)
        for event in ("<Enter>", "<Leave>", "<FocusIn>", "<FocusOut>"):
            b.bind(event, lambda e: b.after_idle(redraw))
        b.bind("<Return>",lambda e: b.invoke())
        if variable is not None:
            variable.trace_add("write",redraw)
        redraw()
        return b

    def help_dialog():
        messagebox.showinfo("SnipCast · 快捷操作", "F1  截图    F3  贴图    F9  框选录屏 / 停止\n\n"
            "Shift+F1  滚动截图：框选网页或表格，向下滚动并稍停。每次保留半屏重叠，完成后预览长图。\n\n"
            "截图时悬停可放大取色，按 C 复制色值。框选后可标注、保存或贴图。\n\n"
            "拖动贴图可移动，滚轮缩放，右键调整透明度或保存。双击或按 Esc 关闭。", parent=root)

    button(163,20,lambda h: toggle("开机自启",app.startup_var.get(),h,98,BG),
           app.toggle_startup,app.startup_var)
    button(267,21,lambda h: link("帮助",66,"help",h),help_dialog)
    button(341,21,lambda h: link("隐藏到托盘",109,"tray",h),app.hide_to_tray)
    for i,(kind,label,key,cmd) in enumerate((
        ("capture","区域截图","F1",app.start_snip), ("pin","剪贴板贴图","F3",app.paste_from_clipboard),
        ("record","框选录屏","F9",app.start_region_select), ("screen","全屏录屏","",app.start_fullscreen))):
        button(22+i%2*220,75+i//2*70,
               lambda h,k=kind,l=label,s=key: action(k,l,s,h),cmd)
    button(22,215,scroll_action,lambda: app.start_snip(scroll_only=True))
    for y,var,items in ((323,app.fps_var,(("30 FPS",30),("60 FPS",60))),
                        (367,app.fmt_var,(("MP4 · H.264","mp4"),("GIF 动图","gif")))):
        for i,(label,value) in enumerate(items):
            button(114+i*162,y,lambda h,l=label,v=var,n=value: option(l,v.get()==n,h),
                   lambda v=var,n=value: v.set(n),var)
    for x,label,var in ((42,"录制鼠标指针",app.cursor_var),(244,"显示录制边框",app.border_var)):
        button(x,417,lambda h,l=label,v=var: toggle(l,v.get(),h),
               lambda v=var: v.set(not v.get()),var)
    button(376,469,lambda h: link("更改",54,None,h,bg="white"),app.choose_dir)
    button(343,270,lambda h: link("打开目录",107,"folder",h),app.open_output_dir)
    app.open_file_btn = button(337,529,lambda h: link("最近录制",113,"play",h,bool(app.last_file)),
                               app.open_last_file,app.status_var)
    app.open_file_btn.configure(state="disabled",cursor="arrow")


def scroll_action(hover):
    a = Art(428,52,BG)
    a.box(0,0,428,52,13,"#e4eeff" if hover else "white","#acc6ff" if hover else LINE)
    a.glyph("scroll",17,14)
    a.text(54,26,"滚动截图",15,INK,True)
    a.text(140,26,"向下滚动拼接长图",13,SUB)
    a.box(334,14,78,24,7,BG)
    a.text(373,26,"Shift+F1",12,SUB,True,True)
    return a
