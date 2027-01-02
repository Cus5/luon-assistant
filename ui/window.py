"""Luon's desktop window. Only this module touches Tk."""
from __future__ import annotations

import math
import queue
import sqlite3
import sys
import time
import tkinter as tk
from datetime import datetime
from tkinter import font

from PIL import Image, ImageChops, ImageTk

from .icons import glyph, panel
from .orb import INK, Orb, backdrop
from .seen import visible
from .stage import Stage, guide_rows
from .shop_canvas import ShopCanvas
from .explain_canvas import ExplainCanvas
from assistant import explain as explaining
from assistant import shop as shopping
from .morning import KST, claim_day, load_report
from .briefing import accounts
from .brief_canvas import BriefCanvas

WHITE = "#f4f6ff"
SUB = "#a0adc5"
BLUE = "#86bcff"
SOFT = "#191f30"
BORDER = "#2c354a"
ACTIVE = "#5474ff"
WIDTH, HEIGHT = 446, 616

STATUS = {
    "starting": ("준비하고 있어요", "잠시만 기다려 주세요"),
    "keyboard": ("무엇을 도와드릴까요?", "메시지를 입력하거나 마이크를 켜 보세요"),
    "awake": ("듣고 있어요", "바로 이어서 말씀하세요"),
    "hearing": ("듣고 있어요", "말씀을 마치면 답할게요"),
    "thinking": ("생각하고 있어요", "요청을 확인하고 있어요"),
    "recognizing": ("말을 옮기고 있어요", "음성 인식 중"),
    "speaking": ("답변을 읽고 있어요", "다 읽으면 다시 들을게요"),
    "confirm": ("확인이 필요해요", "실행할지 선택해 주세요"),
    "closing": ("다음에 또 만나요", "종료 중"),
    "failed": ("시작하지 못했어요", "설정을 확인해 주세요"),
}
TOOLS = {"consult_council": "여러 AI의 의견을 모으고 있어요", "get_weather": "날씨 확인 중",
         "look_at_screen": "화면 확인 중", "look_at_camera": "카메라로 보는 중",
         "get_calendar": "일정 확인 중", "check_mail": "메일 확인 중", "read_mail": "메일 읽는 중",
         "edit_3d": "3D 모델 고치는 중", "design_3d": "3D 모델 만드는 중", "read_notes": "메모 확인 중", "add_note": "메모 저장 중"}

TOOLS.update(show_products="상품 페이지를 읽는 중", show_product_detail="상품 여는 중")


class Window(Stage):
    def __init__(self, session):
        self.s = session
        self.root = root = tk.Tk()
        root.withdraw()
        self.name = session.config.name
        root.title(self.name)
        self.pinned = getattr(session.config, "hud_on_top", True)
        self.full = getattr(session.config, "hud_fullscreen", True)
        self.orb_zoom, self.hint_at, self.placed = 0, None, False
        root.configure(bg=INK)
        root.resizable(False, False)
        self.icon = ImageTk.PhotoImage(glyph("logo", BLUE, 48))
        root.iconphoto(True, self.icon)
        self.c = tk.Canvas(root, bg=INK, highlightthickness=0)
        self.c.pack(fill="both", expand=True)
        self.ko = "Noto Sans KR" if "Noto Sans KR" in font.families() else "맑은 고딕"
        self.entry = tk.Entry(root, font=(self.ko, -15), bg=SOFT, fg=WHITE, bd=0, insertbackground=WHITE,
                              selectbackground="#3f5aad", highlightthickness=0)
        self.entry.bind("<Return>", self.send)
        self.entry.bind("<KeyRelease>", self.placeholder)
        self.entry.bind("<FocusIn>", self.placeholder)
        self.entry.bind("<FocusOut>", self.placeholder)
        self.entry.bind("<<Paste>>", lambda _: root.after_idle(self.placeholder))
        self.log = tk.Text(root, font=(self.ko, -15), bg=INK, fg=WHITE, bd=0, highlightthickness=0,
                           selectbackground="#394e87", wrap="char", spacing2=4, padx=1, cursor="xterm")
        self.log.tag_configure("label", foreground=BLUE, font=(self.ko, -13, "bold"), spacing1=9, spacing3=4)
        self.log.tag_configure("me", foreground=SUB, font=(self.ko, -13, "bold"), spacing1=9, spacing3=4)
        self.log.tag_configure("error", foreground="#ffab9e", spacing1=6, spacing3=6)
        self.log.tag_configure("body", spacing3=12)
        self.scroll = tk.Canvas(root, width=4, bg=INK, bd=0, highlightthickness=0)
        self.scroll.bind("<Button-1>", lambda e: self.log.yview_moveto(e.y / self.scroll.winfo_height()))
        self.log.configure(yscrollcommand=self._scroll)
        self.page, self.compact, self.messages = "home", False, []
        self.drafts, self.phrases, self.last, self.greeting = {}, {}, "", ""
        self.notice, self.notice_end, self.ignored = "", 0., ""
        self.question, self.review = "", None
        self.smooth, self.phase, self.last_frame = 0., .8, 0.
        self.layout = self.status_key = self.last_doc = self.last_render = None
        self.buttons, self.photos, self.kept = [], {}, {}
        self.trouble_until = 0.
        self.hovered, self.tip_job = None, None
        self.actions, self.timers = [], []
        self.last_poll = 0.
        self.seen, self.seen_check = True, 0.
        self.shop = None
        shopping.BOARD.attached = True
        self.explain = None
        explaining.BOARD.attached = True
        self.morning_day = self.morning_row = None
        self.morning_manual = False
        self.brief = None
        self.morning_poll = self.morning_expiry = 0.
        self.entry_hint = ""
        self.c.bind("<Button-1>", self._click)
        self.c.bind("<Motion>", self._hover)
        self.c.bind("<Leave>", self._unhover)
        self.c.bind("<MouseWheel>", lambda e: self.log.yview_scroll(-int(e.delta/120)*3, "units"))
        root.bind("<Escape>", lambda _: self.s.hush() or self.go("home"))
        root.bind("<F11>", lambda _: self.fullscreen())
        root.bind("<Control-Shift-F12>", lambda _: self.panic())
        root.bind("<F1>", lambda _: self.go("guide"))
        for key, func in (("m", self.mic), ("h", lambda: self.go("history")), ("t", lambda: self.go("timer")),
                          ("j", self.mini), ("n", lambda: self.go("notes")), ("l", lambda: self.go("chat")),
                          ("g", lambda: self.go("tasks"))):
            root.bind(f"<Control-{key}>", lambda _, fn=func: fn())
            # 입력 칸에서는 Ctrl+H가 글자 지우기, Ctrl+T가 글자 바꾸기라서, 적던 글이 망가지지 않게 여기서 끝낸다.
            self.entry.bind(f"<Control-{key}>", lambda _, fn=func: (fn(), "break")[1])
        root.protocol("WM_DELETE_WINDOW", self.close)
        self._resize()
        root.update_idletasks()
        self._caption()
        root.deiconify()

    def _caption(self):
        if sys.platform != "win32":
            return
        import ctypes as ct
        try:
            hwnd = ct.windll.user32.GetParent(self.root.winfo_id())
            for key, v in [(20, 1), (35, 0x180e0b), (36, 0xdacec1)]:
                ct.windll.dwmapi.DwmSetWindowAttribute(hwnd, key, ct.byref(ct.c_int(v)), 4)
        except (OSError, AttributeError):
            pass

    @property
    def staged(self):
        """The full-screen layout is showing (see stage.py)."""
        return self.full and not self.compact

    @property
    def talk(self):
        """The page that shows the conversation: the stage itself when full screen."""
        return "home" if self.staged else "chat"

    def fullscreen(self):
        self.full = not self.staged
        self.compact = False
        self._resize()

    def _resize(self):
        root = self.root
        root.attributes("-fullscreen", self.staged)
        root.attributes("-topmost", self.pinned and not self.staged)  # full screen must not cover what Luon opens
        if self.staged:
            self.w, self.h = root.winfo_screenwidth(), root.winfo_screenheight()
            self.stage_metrics()
            self.placed = False
        else:
            self.w, self.h = (363, 142) if self.compact else (WIDTH, HEIGHT)
            spot = "" if self.placed else f"+{(root.winfo_screenwidth()-self.w)//2}+{(root.winfo_screenheight()-self.h)//2}"
            root.geometry(f"{self.w}x{self.h}{spot}")
            self.placed = True
            root.after(60, self._caption)  # the dark title bar is lost while full screen
        size, k = (20, self.k) if self.staged else (15, 1)
        px = lambda n: -round(n * k)
        self.entry.configure(font=(self.ko, px(22 if self.staged else 15)), bg=INK if self.staged else SOFT,
                             insertbackground=BLUE if self.staged else WHITE, insertwidth=max(2, round(2 * k)))
        self.log.configure(font=(self.ko, px(size)), spacing2=round(4 * k), wrap="word" if self.staged else "char")
        self.log.tag_configure("label", font=(self.ko, px(size - 4), "bold"), spacing1=round(12 * k), spacing3=round(4 * k))
        self.log.tag_configure("me", font=(self.ko, px(size - 4), "bold"), spacing1=round(12 * k), spacing3=round(4 * k))
        self.log.tag_configure("body", spacing3=round(12 * k))
        self.layout = self.last_doc = None

    def _scroll(self, start, end):
        self.scroll.delete("all")
        h = self.scroll.winfo_height()
        if float(end)-float(start) < .999:
            self.scroll.create_rectangle(0, float(start)*h, 3, float(end)*h, fill="#3c455f", outline="")

    def _click(self, event):
        for x1, y1, x2, y2, action, title in reversed(self.buttons):
            if x1 <= event.x < x2 and y1 <= event.y < y2:
                self._unhover()
                action()
                return

    def _unhover(self, _=None):
        if self.tip_job:
            self.root.after_cancel(self.tip_job)
            self.tip_job = None
        self.hovered = None
        self.c.delete("tip")
        self.c.configure(cursor="")

    def _hover(self, e):
        hit = next((b for b in reversed(self.buttons) if b[0] <= e.x < b[2] and b[1] <= e.y < b[3]), None)
        if hit is self.hovered:
            return
        self._unhover()
        if hit:
            self.hovered = hit
            self.c.configure(cursor="hand2")
            if hit[5]:
                self.tip_job = self.root.after(430, self._hint)

    def _hint(self):
        self.tip_job = None
        if not self.hovered:
            return
        a,b,x,y,_,text = self.hovered
        cx, cy = min(self.w-90, max(90, (a+x)//2)), (y+17 if y < 100 else b-18)
        tag = self.c.create_text(cx, cy, text=text, font=(self.ko,-12), fill=WHITE, tags="tip")
        l,t,r,d = self.c.bbox(tag)
        bg = self.c.create_rectangle(l-7,t-4,r+7,d+4, fill="#293147", outline="", tags="tip")
        self.c.tag_lower(bg, tag)

    def picture(self, x, y, img, anchor="center"):
        key = id(img)
        if key not in self.photos:
            # 바로 앞 화면에서 쓰던 그림이면 다시 만들지 않는다(전체 화면 배경은 한 번 만드는 데 30ms 가까이 든다).
            self.photos[key] = self.kept.pop(key, None) or (img, ImageTk.PhotoImage(img))
        return self.c.create_image(x,y,anchor=anchor,image=self.photos[key][1])

    def txt(self, x, y, text, size=14, color=WHITE, align="center", bold=False, **kw):
        family = kw.pop("family", self.ko)
        return self.c.create_text(x,y,anchor=align,text=text, font=(family,-size,"bold" if bold else "normal"),
                                  fill=color, **kw)

    def button(self, x, y, icon, fn, title="", color=SUB, size=20):
        self.picture(x,y,glyph(icon, color, size))
        self.buttons.append((x-18, y-18, x+18, y+18, fn, title))

    def pill(self, x, y, width, text, fn, icon="", color=BLUE, active=False):
        bg, edge = (ACTIVE, ACTIVE) if active else ("#141a28","#252e43")
        self.picture(x, y, panel(width, 40, 14, bg, edge))
        if icon:
            self.picture(int(x-width/2+21),y,glyph(icon,color,18))
        self.txt(x+11 if icon else x,y-1,text,14,WHITE if active else "#dce4f8")
        self.buttons.append((x-width//2,y-20,x+width//2,y+20,fn,""))

    def show(self, message, seconds=3.5):
        self.notice, self.notice_end = message, time.monotonic()+seconds
        self.status_key = None

    def go(self, page):
        if getattr(self, "brief", None):
            self.brief.close()
        if self.question:
            return
        if page != "chat":
            self.morning_row = None
        if self.compact:
            self.mini()
        self.drafts[self.page] = self.entry.get()
        self.page = page
        self.entry.delete(0,"end")
        self.entry.insert(0,self.drafts.get(page,""))
        self.layout = None
        self.draw()
        if self.entry_hint:
            self.entry.focus_set()

    def mic(self):
        if not self.s.brain or self.question:
            return
        self.s.mic = not self.s.mic
        self.layout = None

    def sound(self):
        self.s.sound = not self.s.sound
        self.show("다음 답변부터 소리 켜짐" if self.s.sound else "다음 답변부터 소리 꺼짐")
        self.layout = None

    def pin(self):
        self.pinned = not self.pinned
        self.root.attributes("-topmost", self.pinned)
        self.layout = None

    def panic(self):
        """긴급 정지. 떠 있던 확인 질문도 함께 거둔다(남겨 두면 눌러도 아무 일도 없는 단추가 된다)."""
        if self.question:
            self.question, self.layout = "", None
        self.s.submit("긴급 정지")

    def mini(self):
        if self.brief:
            self.brief.close()
        if self.shop:
            self.shop.close()
        if self.explain:
            self.explain.close()
        if not self.question:
            self.compact = not self.compact
            self._resize()

    def _header(self):
        self.picture(34,34,glyph("logo",BLUE,26))
        self.txt(55,32,"Luon",23,WHITE,"w",True, family="Segoe UI")
        w = self.w
        self.button(w-151,34,"history",lambda: self.go("history"),"대화 기록   Ctrl+H")
        self.button(w-111,34,"sound" if self.s.sound else "mute", self.sound,
                    "음성 답변 끄기" if self.s.sound else "음성 답변 켜기")
        self.button(w-71,34,"pinned" if self.pinned else "pin",self.pin,
                    "고정 해제" if self.pinned else "항상 위에 표시",BLUE if self.pinned else SUB)
        self.button(w-31,34,"expand" if self.compact else "compact",self.mini,"창 크기 전환   Ctrl+J")

    def _orb(self, x, y, size):
        self.orb = Orb(size)
        self.orb_zoom = 0
        w,h = (WIDTH, 326) if size > 150 else (size + 18, size + 18)
        bg = backdrop(w,h,size*.4 if size > 150 else size*.25)
        self.picture(x,y,bg)
        self.orb_bg = bg.crop(((w-size)//2,(h-size)//2,(w+size)//2,(h+size)//2))
        self.orb_item = self.c.create_image(x, y)
        self.last_frame = 0

    def _watched(self, now):
        """움직이는 그림이 지금 사용자 눈에 보이는가. 다른 화면이나 다른 창에 완전히 덮여 있으면 그리지 않는다."""
        if self.shop or self.brief or getattr(self, "explain", None):
            return False
        if now >= self.seen_check and self.orb_item:
            self.seen_check = now + .5
            x, y = self.c.coords(self.orb_item)
            reach = (self.orb_zoom or self.orb.size) * .3
            self.seen = visible(self.root, [(x, y)] + [(x + a * reach, y + b * reach) for a in (-1, 1) for b in (-1, 1)])
        return self.seen

    def _animate(self, now):
        if not self.orb_item or self.root.state() != "normal" or not self._watched(now):
            return
        state = self.s.state
        idle = state in ("keyboard", "standby", "starting", "confirm", "failed", "closing")  # 기다리는 동안은 천천히
        if now-self.last_frame < ((1/8 if idle else 1/20) if self.orb_zoom else (1/13 if idle else 1/26)):
            return
        self.phase += min(.1, now-self.last_frame) * (.44 if idle else 1.85 if state=="thinking" else 1.)
        self.last_frame = now
        energy = self.s.level if state in ("hearing","awake","standby") else 0.
        if state == "speaking":
            energy = abs(math.sin(now*6) * math.cos(now*2))
        self.smooth += (energy-self.smooth)*.45
        im = ImageChops.add(self.orb_bg,self.orb.render(self.phase,self.smooth,float(state=="thinking")))
        if self.orb_zoom:
            im = im.resize((self.orb_zoom, self.orb_zoom), Image.Resampling.BILINEAR)
            if self.c.itemcget(self.orb_item, "image") and self.frame.width() == self.orb_zoom:
                self.frame.paste(im)  # reusing the large picture is much cheaper than making a new one
                return
        self.frame = ImageTk.PhotoImage(im)
        self.c.itemconfig(self.orb_item,image=self.frame)

    def _composer(self):
        self.entry_hint = {"home":f"{self.name}에게 물어보세요", "chat":"메시지 입력", "notes":"새 메모 작성",
                           "timer":"시간 입력   예) 3분 20초", "tasks":"새 목표 입력"}.get(self.page, "")
        if not self.entry_hint:
            return
        self.picture(223,531,panel(402,64,23,SOFT,BORDER))
        self.button(53,531,"mic" if self.s.mic else "mic_off", self.mic,
                    "마이크 끄기   Ctrl+M" if self.s.mic else "마이크 켜기   Ctrl+M",
                    "#6be3ff" if self.s.mic else SUB,22)
        self.picture(392,531,panel(42,42,21,ACTIVE,ACTIVE,SOFT))
        self.button(392,531,"arrow",self.send,"보내기   Enter", WHITE,22)
        self.entry.place(x=79,y=514,width=279,height=32)
        self.hint = tk.Label(self.root, text=self.entry_hint, fg="#939fb8", bg=SOFT,
                             font=(self.ko,-15),bd=0,cursor="xterm")
        self.hint.bind("<Button-1>",lambda _: self.entry.focus_set())
        self.placeholder()

    def placeholder(self, _=None):
        if not self.entry_hint or self.compact or self.question:
            return
        if self.staged:  # the hint stays while the field is empty; the bar stands in for the cursor until it has focus
            focused = self.root.focus_get() is self.entry
            self.c.itemconfigure("caret", state="hidden" if focused else "normal")
            if self.entry.get():
                self.hint.place_forget()
            else:
                self.hint.place(x=self.hint_at[0], y=self.hint_at[1], height=self.hint_at[2])
        elif self.entry.get() or self.root.focus_get() is self.entry:
            self.hint.place_forget()
        else:
            self.hint.place(x=78,y=515,height=30)

    def _footer(self):
        if self.entry_hint:
            self.txt(37,586,self.s.provider or "준비 중",12,SUB,"w",family="Segoe UI Semibold")
            self.c.create_oval(24,584,30,590,fill="#70ddc4" if self.s.provider else SUB,outline="")
            self.button(407,586,"chat" if self.page!="chat" else "back",
                        lambda: self.go("home" if self.page=="chat" else "chat"),"대화 전환   Ctrl+L",SUB,17)
            self.buttons.append((110,569,340,608,lambda:self.go("tasks" if self.review and self.page!="tasks" else "guide"),"제안 및 사용 방법"))
        else:
            self.pill(223,570,160,"대화로 돌아가기",lambda:self.go("chat" if self.messages else "home"),"back")

    def _home(self):
        self._orb(223,189,238)
        self.pill(82,443,114,"메모",lambda:self.go("notes"),"note","#ffca79")
        self.pill(207,443,118,"타이머",lambda:self.go("timer"),"timer","#65dcec")
        self.pill(346,443,140,"목표와 학습",lambda:self.go("tasks"),"check","#b298ff")
        if self.review:
            self.c.create_oval(401,425,408,432,fill="#8b96ff",outline="")
        if self.messages:
            self.txt(223,480,"최근 대화로 돌아가기",12,BLUE)
            self.buttons.append((119,465,325,496,lambda:self.go("chat"),""))

    def _document(self, rows, top, bottom, end=False):
        doc = (self.page,rows)
        if doc != self.last_doc:
            self.log.config(state="normal")
            self.log.delete("1.0","end")
            for label, body in rows:
                if label:
                    self.log.insert("end",label+"\n","me" if label.startswith("나  ") else "label")
                self.log.insert("end",body+"\n","error" if label=="알림" else "body")
            self.log.config(state="disabled")
            self.last_doc = doc
            self.log.yview_moveto(1.0 if end else 0.)
        left, width = (self.col, self.colw - 16) if self.staged else (28, 389)
        self.log.place(x=left,y=top,width=width,height=bottom-top)
        self.scroll.place(x=left+width+10,y=top,width=4,height=bottom-top)
        if end and doc != self.last_render:
            self.log.see("end")
        self.last_render = doc

    def _inner(self):
        page = self.page
        self.button(33,91,"back",lambda:self.go("home"),"처음으로   Esc")
        title = {"chat":"대화", "history":"대화 기록", "tasks":"목표와 학습", "notes":"메모",
                 "timer":"타이머", "guide":"사용 방법", "learn":"배운 내용"}[page]
        self.txt(60,89,title,20,WHITE,"w",True)
        if page == "chat":
            self._orb(344,91,50)
            self.button(408,91,"copy",self.copy,"마지막 답변 복사")
            self._document(self.chat_rows(),136,428,not self.morning_row)
            for x,icon,text,target in ((76,"note","메모","notes"),(193,"timer","타이머","timer"),(339,"check","목표와 학습","tasks")):
                self.pill(x,461,148 if x==339 else 106,text,lambda p=target:self.go(p),icon)
        elif page == "guide":
            self._document(guide_rows(self.name, getattr(self.s, "local", False),
                                      "Ctrl+M  마이크 전환    ·    Ctrl+J  미니 창\nCtrl+H  대화 기록    ·    Esc  처음으로\n"
                                      "F1  사용 방법    ·    Ctrl+G  목표와 학습"),124,532)
        elif page == "history":
            items = self.s.ctx.memory.recent_exchanges(100) if self.s.ctx else []
            rows = []
            for t in reversed(items):
                rows.extend([("나  "+t.get("t","").replace("T"," ")[:16],t["user"]),(self.name,t["assistant"])])
            self._document(rows or [("","아직 저장된 대화가 없어요.")],125,530)
        elif page == "notes":
            rows = []
            for item in self.s.notes():
                when,sep,body = item.partition("] ")
                rows.append((when.lstrip("[") if sep else "메모",body if sep else item))
            self._document(rows or [("첫 메모를 남겨 보세요","아래에 적고 Enter를 누르면 이 PC에 저장돼요.")],128,475)
        elif page == "timer":
            self.txt(223,187,"얼마나 맞출까요?",21,WHITE,bold=True)
            for x,n in ((87,5),(223,10),(359,25)):
                self.pill(x,247,122,f"{n}분",lambda n=n:self.add_timer(f"{n}분"),"timer")
            self.txt(24,308,"실행 중인 타이머",14,SUB,"w")
            self._timers()
        elif page == "tasks":
            self.pill(358,91,130,"배운 내용",lambda:self.go("learn"),"history")
            self.review = self.s.brain.suggestion() if self.s.brain else None
            rows = []
            if self.review:
                rows = [("루온의 제안   ·   "+self.review[0],self.review[1])]
            tasks = self.s.brain.tasks() if self.s.brain else []
            rows += [(f"{i}번   ·   " + ("목표" if goal else "할 일"),name) for i,name,goal in tasks]
            self._document(rows or [("새 목표를 적어 보세요","예를 들어 ‘물리 시험 준비’를 입력하면 루온이 단계를 제안해요.")],
                           123,379 if self.review else 440)
            if self.review:
                self.pill(124,414,190,"제안 거절",lambda:self.review_choice(False))
                self.pill(322,414,190,"제안 수락",lambda:self.review_choice(True),active=True)
            self.txt(223,465,"완료한 일은 ‘1번 완료’처럼 입력하세요.",13,SUB)
        elif page == "learn":
            rows = [(q,a) for q,a,_ in self.s.brain.lessons()] if self.s.brain else []
            if self.s.brain and self.s.brain.reflection:
                n = self.s.brain.reflection.count()
                rows.insert(0, (f"오늘의 자동 검토   {n} / 3", "새 대화나 목표가 생기면 연결된 AI가 검토해요. 수락한 제안만 할 일에 추가돼요."))
            self._document([("직접 가르치기","대화에서 ‘학습 질문 = 답변’ 또는 ‘정정 새 답변’으로 알려 주세요. ‘학습 삭제 질문’으로 지울 수 있어요.")]+rows,128,530)


    def _timers(self):
        if self.staged:
            return self.stage_timers()
        self.c.delete("timer")
        self.buttons = [b for b in self.buttons if b[5]!="타이머 취소"]
        timers = self.s.ctx.timers.list() if self.s.ctx else []
        if not timers:
            self.txt(24,355,"현재 실행 중인 타이머가 없어요.",14,SUB,"w",tags="timer")
        for i,(tid,label,left) in enumerate(timers[:4]):
            y = 342+i*38
            sec = math.ceil(left)
            self.txt(26,y,f"{tid}   {label[:14]}",14,WHITE,"w",tags="timer")
            self.txt(353,y,f"{sec//3600:02}:{sec//60%60:02}:{sec%60:02}",17,BLUE,"e",family="Consolas", tags="timer")
            self.txt(397,y,"취소",13,SUB,tags="timer")
            self.buttons.append((375,y-17,419,y+17,lambda n=tid:self.s.ctx.timers.cancel(n),"타이머 취소"))

    def _status(self, now):
        state = self.s.state
        main, sub = STATUS.get(state, ("무엇을 도와드릴까요?", f"“{self.name}”이라고 부르면 들을게요"))
        if state == "thinking" and self.s.tool:
            sub = TOOLS.get(self.s.tool, "작업을 처리하고 있어요")
        if state == "standby" and self.ignored:
            sub = f"넘긴 말   ·   {self.ignored[:24]}"
        notice = self.notice if now < self.notice_end else ""
        if self.staged:
            return self.stage_status(now, state, main, sub, notice)
        key = (main,sub,notice,self.s.mic,self.review is not None,self.greeting)
        if key != self.status_key:
            self.c.delete("status")
            self.status_key = key
            if self.compact:
                self.txt(119,87,main,16,WHITE,"w",True,tags="status")
                self.txt(119,115,(notice or self.last or sub).replace("\n"," ")[:18],13,SUB,"w",tags="status")
            elif self.page == "home":
                self.txt(223,335,main,25,WHITE,bold=True,tags="status")
                self.txt(223,378,self.greeting[:58] if self.greeting and state in ("standby","keyboard") else sub,
                         14,SUB,width=395,justify="center",tags="status")
            elif self.page == "chat":
                activity = "마이크 대기" if state=="standby" else "키보드 입력" if state=="keyboard" else main
                self.txt(307,90,activity,13,BLUE,"e",tags="status")
            if self.entry_hint and not self.question and not self.compact:
                hint = notice or ("새 제안 보기" if self.review and self.page != "tasks" else "사용 방법")
                if self.s.mic and not notice:
                    self.txt(246,586,hint,12,SUB,tags="status")
                else:
                    self.txt(223,586,hint,12,BLUE if notice else SUB,tags="status")
        self.c.delete("level")
        if not self.compact and self.entry_hint and self.s.mic and not notice and not self.question:
            for i in range(11):
                x = 167 + i*3
                h = 1.4 + (2 + self.smooth*6) * abs(math.sin(i*.78+now*(6 if self.smooth>.12 else 1.3)))
                self.c.create_line(x,587-h,x,587+h,width=2,fill="#71c9ff",tags="level")

    def draw(self):
        self._unhover()
        self.orb_item = None
        self.entry_hint = ""
        self.log.place_forget()
        self.scroll.place_forget()
        self.entry.place_forget()
        if hasattr(self,"hint"):
            self.hint.destroy()
        self.c.delete("all")
        self.kept, self.photos = self.photos, {}
        try:
            self._paint()
        finally:
            self.kept = {}

    def _paint(self):
        self.buttons.clear()
        self.status_key = None
        self.layout = (self.page,self.compact,self.s.mic,self.s.provider,self.question)
        if self.staged:
            return self.stage_draw()
        if self.question:
            self.txt(223,88,"실행할까요?",24,WHITE,bold=True)
            self._document([("확인 요청",self.question)],130,467)
            self.pill(118,530,177,"취소",lambda:self.decide(False))
            self.pill(327,530,177,"실행",lambda:self.decide(True),active=True)
            return
        if self.compact:
            self._orb(61,99,88)
            self.button(330,99,"mic" if self.s.mic else "mic_off",self.mic,"마이크 전환",BLUE)
        else:
            if self.page == "home":
                self._home()
            else:
                self._inner()
            self._composer()
            self._footer()
        self._header()

    def decide(self, yes):
        self.question = ""
        self.s.decide(yes)
        self.go(self.talk)

    def review_choice(self, yes):
        self.request("제안 수락" if yes else "제안 거절")

    def copy(self):
        if self.last:
            self.root.clipboard_clear()
            self.root.clipboard_append(self.last)
            self.show("답변을 복사했어요")

    def add_timer(self, text):
        from local_tools import duration
        sec = duration(text)
        if not self.s.ctx:
            self.show("아직 준비하고 있어요. 잠시 뒤에 다시 해 주세요.")
            return False
        if not sec:
            self.show("‘3분 20초’처럼 시간·분·초를 붙여 적어 주세요.")
            return False
        if not 1 <= sec <= 86400 or len(self.s.ctx.timers.list()) >= 12:
            self.show("1초부터 24시간까지 12개만 설정할 수 있어요.")
            return False
        self.s.ctx.timers.add(sec,"타이머")
        self._timers()
        self.show("타이머를 시작했어요")
        return True

    def request(self, text):
        if self.s.submit(text):
            self.entry.delete(0,"end")
            if self.page != self.talk or self.compact:
                self.go(self.talk)
        elif self.s.state == "failed":
            self.show("시작하지 못했어요. 루온을 다시 실행해 주세요.", 6)
        elif not self.s.brain:
            self.show("아직 준비하고 있어요. 잠시 뒤에 다시 보내 주세요.")
        else:
            self.show("진행 중인 작업이 끝나면 다시 보내 주세요.")

    def send(self, _=None):
        text = self.entry.get().strip()
        if not text or self.question:
            return
        if self.page == "notes" and self.s.ctx:
            result, err = self.s.add_note(text)
            self.show(result if not err else "메모를 저장하지 못했어요.")
            if not err:
                self.entry.delete(0,"end")
                self.layout = None
        elif self.page == "timer":
            if self.add_timer(text):
                self.entry.delete(0,"end")
        elif self.page == "tasks":
            self.request(text if text.endswith("완료") or text.startswith(("할 일","목표")) else "목표 "+text)
        else:
            self.request(text)

    def _event(self, kind, value):
        if kind == "desk":
            self.morning_row = ("LUON  ·  PC", value)
            self.morning_expiry = time.monotonic() + 300
            self.go("chat")
        elif kind == "morning":
            self.morning_manual = not self.brief  # 이미 떠 있으면 닫은 뒤에 또 열리지 않게 한다
        elif kind == "close":
            self.root.after(900,self.close)
        elif kind == "confirm":
            if self.shop:
                self.shop.close()   # 확인 질문은 이 화면 아래에 있다
            if self.explain:
                self.explain.close()
            if getattr(self, "brief", None):
                self.brief.close()
            if self.compact:
                self.mini()
            self.question = value
            self.root.deiconify()
            self.root.lift()
        elif kind == "notice":
            self.show(value,6)
        elif kind == "ignored":
            self.ignored = value
        elif kind == "briefing":
            self.greeting = value
        elif kind in ("review", "idea"):
            self.review = self.s.brain.suggestion()
            self.layout = None
        elif kind == "refresh":
            self.review = self.s.brain.suggestion()
            if self.page in ("tasks","notes","history"):
                self.layout = None
        elif kind != "wake":
            self.morning_row = None
            self.ignored = self.greeting = ""
            clock = datetime.now().strftime("%H:%M")
            label = {"user":"나  "+clock, "error":"알림","alarm":"타이머  "+clock}.get(kind,self.name+"  "+clock)
            self.messages.append((label,value))
            self.messages = self.messages[-120:]
            if kind != "user":
                self.last = value
            if (kind in ("alarm","error") or self.page=="home") and not self.compact:
                self.go(self.talk)   # 여기서 이미 다시 그린다
            else:
                self.layout = None

    def chat_rows(self):
        if self.morning_row:
            return [self.morning_row]
        return self.messages[:] or [("", "새 메시지를 입력해 보세요.")]

    def _morning(self, now):
        if self.morning_row and now >= self.morning_expiry:
            self.morning_row = self.last_doc = self.layout = None
            self.last_render = None
        if self.question or self.brief or (not self.morning_manual and
                (now < self.morning_poll or self.compact or self.entry.get() or getattr(self, "shop", None)
                 or getattr(self, "explain", None))):
            return
        self.morning_poll = now + 1
        source = getattr(self.s.config, "morning_report", "")
        if not source or not self.s.brain or self.root.state() != "normal":
            return
        clock = datetime.now(KST)
        due = clock.hour >= 8 and self.morning_day != clock.date()
        if due:
            try:
                due = claim_day(self.s.config.data_path, clock)
            except (OSError, sqlite3.Error):
                self.morning_poll = now + 30
                self.show("브리핑 표시 날짜를 저장하지 못했어요.")
                return
            self.morning_day = clock.date()
        if due or self.morning_manual:
            self.morning_manual = False
            if self.compact:
                self.mini()
            if getattr(self, "shop", None):
                self.shop.close()   # 두 화면이 겹쳐 하나가 가려지지 않게 한다
            if getattr(self, "explain", None):
                self.explain.close()
            self.brief = BriefCanvas(self, accounts(load_report(source), clock))

    def _shopping(self, kind, value):
        """물건 찾기 화면을 띄우거나(show), 하나를 크게 보이거나(detail), 비교표로 돌아간다(back)."""
        if kind == "show":
            if self.compact:
                self.mini()
            if self.explain:
                self.explain.close()   # 한 번에 한 화면만 띄운다
            if self.shop:
                self.shop.show(value)
            else:
                self.shop = ShopCanvas(self, value)
        else:
            if not self.shop and shopping.BOARD.result:
                # 화면을 닫은 뒤에 "2번 자세히"라고 하면, 찾아 둔 것으로 화면을 다시 띄운다.
                if self.compact:
                    self.mini()
                self.shop = ShopCanvas(self, shopping.BOARD.result)
            if self.shop:
                self.shop.detail(value) if kind == "detail" else self.shop.back()

    def _explaining(self, kind, value):
        """설명 화면을 띄우거나(show), 하는 법에서 지금 보는 단계를 옮긴다(step)."""
        if kind == "show":
            if self.compact:
                self.mini()
            if self.shop:
                self.shop.close()   # 한 번에 한 화면만 띄운다
            if getattr(self, "brief", None):
                self.brief.close()
            if self.explain:
                self.explain.show(value)
            else:
                self.explain = ExplainCanvas(self, value)
        elif self.explain:
            self.explain.select(value)

    def tick(self):
        """화면을 한 번 챙기고 다음 차례를 잡는다. 한 번 잘못돼도 화면이 영영 멈추지 않게 한다."""
        try:
            self._tick()
        except tk.TclError:
            if not self._alive():
                return  # 창이 닫혔다
        except Exception as exc:  # noqa: BLE001
            now = time.monotonic()
            if now >= self.trouble_until:
                self.trouble_until = now + 10
                try:
                    self.show(f"화면을 그리다 문제가 생겼어요. ({type(exc).__name__})", 6)
                except Exception:  # noqa: BLE001
                    pass
        try:
            self.root.after(36 if self.root.state()=="normal" else 200,self.tick)  # 가려져 있어도 답과 소리 크기 표시는 제때 챙긴다
        except tk.TclError:
            pass

    def _alive(self):
        try:
            return bool(self.root.winfo_exists())
        except tk.TclError:
            return False

    def _tick(self):
        now = time.monotonic()
        while True:
            try:
                self._event(*self.s.events.get_nowait())
            except queue.Empty:
                break
        order = None if self.question else shopping.BOARD.take()   # 확인 질문 위에 다른 화면을 덮지 않는다
        if order:
            self._shopping(*order)
        order = None if self.question else explaining.BOARD.take()
        if order:
            self._explaining(*order)
        self._morning(now)
        if self.layout != (self.page,self.compact,self.s.mic,self.s.provider,self.question):
            self.draw()
        if self.shop:
            self.shop.hold()   # 다시 그리면 새 위젯이 이 화면 위로 올라온다
        elif getattr(self, "explain", None):
            self.explain.hold()
        elif self.brief:
            tk.Misc.lift(self.brief)
        if self.question and self.staged:
            self._animate(now)
        if not self.question:
            self._status(now)
            self._animate(now)
            if self.page=="timer" and not self.compact and now-self.last_poll>.4:
                self._timers()
                self.last_poll = now

    def close(self):
        self.s.close()
        self.root.destroy()

    def run(self):
        self.last_render = None
        self.entry.focus_set()   # 켜자마자 바로 적을 수 있게
        self.tick()
        self.root.mainloop()
