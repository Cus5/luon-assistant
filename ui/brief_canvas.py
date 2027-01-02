"""Design C. This canvas is never included in chat, speech or clipboard text."""
import tkinter as tk
from datetime import datetime
from PIL import Image, ImageChops, ImageTk

from .briefing import fmt, percent, share, with_unit
from .morning import UNKNOWN, KST
from .stage import ACCENT, ALERT, MID, HI, LOW, LINE, INK, DIN, WEEKDAYS, Orb

UP, DOWN = "#ff7468", "#6f9bff"


def tint(n):
    return UP if n and n > 0 else DOWN if n else HI


class BriefCanvas(tk.Canvas):
    def __init__(self, host, pages):
        super().__init__(host.root, bg=INK, highlightthickness=0)
        self.host, self.pages = host, pages
        self.index = self.offset = 0
        self.previous = host.root.focus_get()
        self.place(x=0, y=0, relwidth=1, relheight=1)
        self.focus_set()
        self.bind("<Configure>", lambda _: self.paint())
        self.bind("<MouseWheel>", lambda e: self.move(-1 if e.delta > 0 else 1))
        self.bind("<Button-1>", self.click)
        self.bind("<Key>", self.key)

    def close(self):
        self.host.brief = None
        self.destroy()
        if self.previous and self.previous.winfo_exists():
            self.previous.focus_set()
        return "break"

    def click(self, event):
        if event.y < 85*self.scale and event.x > self.winfo_width()-70*self.scale:
            self.close()
        else:
            self.focus_set()

    def key(self, event):
        key = event.keysym
        if key == "Escape":
            return self.close()
        if key in ("Left", "Right") and self.pages:
            self.index = (self.index + (1 if key == "Right" else -1)) % len(self.pages)
            self.offset = 0
            self.paint()
        elif key in ("Up", "Down"):
            self.move(1 if key == "Down" else -1)
        elif key == "F11" or event.state & 4:
            return None
        return "break"

    def move(self, direction):
        self.offset = max(0, min(self.limit, self.offset + direction*(1 if self.wide else 88)))
        self.paint()

    def text(self, x, y, value, size, width, color=HI, right=False, bold=False):
        size = max(1, round(size*self.scale))
        face = DIN if str(value).isascii() else self.host.ko
        item = self.create_text(self.x+x*self.scale, y*self.scale+self.y, text=value,
                                anchor="e" if right else "w", fill=color)
        while True:
            self.itemconfigure(item, font=(face, -size, "bold" if bold else "normal"))
            bounds = self.bbox(item)
            if not bounds or bounds[2]-bounds[0] <= width*self.scale or size == 1:
                return bounds
            size = max(1, min(size-1, int(size*width*self.scale/(bounds[2]-bounds[0]))))

    def box(self, x, y, w, h, color=LINE):
        s = self.scale
        self.create_rectangle(self.x+x*s, self.y+y*s, self.x+(x+w)*s, self.y+(y+h)*s,
                              fill=color, outline="")

    def graph(self, x, y, w, h):
        values = self.p.series
        points = [n for n in values if n is not None]
        if len(points) < 2:
            return
        self.text(x, y-24, "최근 7일 총평가", 17, 185, MID)
        self.text(x+w, y-24, f"{fmt(min(points))} – {fmt(max(points))}", 15, w-190, MID, True)
        s = self.scale
        prev = None
        base = self.y+(y+h)*s
        for i, n in enumerate(values):
            if n is None:
                prev = None
                continue
            px = self.x+(x+w*i/6)*s
            py = base-h*s*(float((n-min(points))/(max(points)-min(points))) if max(points)!=min(points) else .5)
            if prev:
                self.create_polygon(prev[0],base,*prev,px,py,px,base,fill="#14233a")
                self.create_line(*prev,px,py,fill=ACCENT,width=max(1,3*s))
            self.create_oval(px-3,py-3,px+3,py+3,fill=ACCENT,outline="")
            prev = px, py

    def paint(self):
        w, h = self.winfo_width(), self.winfo_height()
        self.delete("all")
        self.wide = w >= 960 and h >= 540
        self.scale = min(w/1920,h/1080) if self.wide else min(w/446,h/616)
        width, height = (1920,1080) if self.wide else (446,616)
        self.x, self.y = (w-width*self.scale)/2, (h-height*self.scale)/2
        self.limit = 0
        self.text(width-28, 48, "×", 30, 36, MID, True)
        if not self.pages:
            self.text(24, height/2, "기준 시각 확인 불가 · 보고서가 없거나 형식을 읽을 수 없어요.", 20, width-48)
            return
        p = self.p = self.pages[self.index]
        self.label = f"계좌 {self.index+1} (전체 {len(self.pages)}개)    ·    기준 {p.at:%Y-%m-%d %H:%M} KST"
        primary = ("잔액", p.balance) if p.stocks is None and p.balance is not None else ("주식 평가액", p.stocks)
        self.metrics = [primary, ("예수금", p.cash), ("평가 손익", p.pnl), ("직전 거래일 실현 손익", p.realized)]
        self.diff = "전일 대비  " + (UNKNOWN if p.delta is None else
            ("▲ " if p.delta > 0 else "▼ " if p.delta < 0 else "") + fmt(abs(p.delta))+p.unit+"   "+percent(p.change))
        self.status = f"{p.state}   ·   마지막 기록 {p.when}   ·   최근 오류 {p.error}"
        if self.wide:
            self.full()
        else:
            self.small()

    def full(self):
        t, p = self.text, self.p
        now = datetime.now(KST)
        t(72,54,"LUON",32,125,HI,False,True)
        icon = Orb(max(24,round(48*self.scale))).render(0)
        self.orb = ImageTk.PhotoImage(ImageChops.add(icon,Image.new("RGB",icon.size,INK)))
        self.create_image(self.x+230*self.scale,self.y+54*self.scale,image=self.orb)
        t(270,54,"읽기 전용",18,200,MID)
        t(1820,54,f"{now:%Y.%m.%d   %H:%M}",23,350,MID,True)
        t(72,150,"오전 브리핑  ·  읽기 전용",16,520,ACCENT)
        t(72,199,f"{now.month}월 {now.day}일 {WEEKDAYS[now.weekday()]}요일",30,520,HI,False,True)
        t(72,242,self.label,17,520,MID)
        t(72,311,"총평가",20,520,MID)
        edge = t(72,383,fmt(p.total),88,452)
        if p.total is not None:
            t((edge[2]-self.x)/self.scale+6,399,p.unit,28,60,MID)
        t(72,460,self.diff,26,520,tint(p.delta))
        if p.note:
            self.box(72,502,3,32,ACCENT)
            t(90,518,p.note,23,500)
        t(72,591,"오늘 확인할 것",24,520,HI,False,True)
        for i,(title,detail,alert) in enumerate(p.checks):
            y = 647+i*65
            self.box(72,y-14,29,29,"#14233a")
            t(81,y,str(i+1),16,18,ACCENT)
            t(116,y,title,19,476,ALERT if alert else HI,False,True)
            t(116,y+26,detail,16,476,MID)
        self.graph(72,865,520,84)
        self.box(648,136,1,812)
        for i,(title,value) in enumerate(self.metrics):
            x = 704+i*290
            if i:
                self.box(x-21,145,1,94)
            t(x,157,title,18,245,MID)
            edge = t(x,209,fmt(value,i>=2),34,195,tint(value) if i>=2 else HI)
            if value is not None:
                t((edge[2]-self.x)/self.scale+4,211,p.unit,16,45,MID)
        self.limit = max(0,len(p.holdings)-5,len(p.fills)-4,len(p.orders)-3)
        self.offset = min(self.offset,self.limit)
        def section(x,y,title,width):
            t(x,y,title,23,width,HI,False,True)
            self.box(x,y+27,width,1,"#2c3550")
        def part(items,n):
            start = min(self.offset,max(0,len(items)-n))
            return items[start:start+n]
        if p.holdings:
            section(704,306,f"보유 종목   {len(p.holdings)}",1144)
            cols = [(704,206),(1030,110),(1230,182),(1420,170),(1570,130),(1848,110)]
            for j,(x,width) in enumerate(cols):
                t(x,360,("종목","수량","평가 금액","평가 손익","수익률","비중")[j],16,width,MID,j>0)
            for i,(name,q,v,profit,rate,weight) in enumerate(part(p.holdings,5)):
                y = 411+i*51
                for j,val in enumerate((name,with_unit(q,"주"),with_unit(fmt(v),p.unit),
                                        with_unit(fmt(profit,True),p.unit),percent(rate),share(weight))):
                    x,width = cols[j]
                    t(x,y,val,21,width,tint(profit) if j in (3,4) else HI,j>0)
                if weight is not None:
                    self.box(1598,y-3,120,6)
                    self.box(1598,y-3,1.2*min(100,float(weight)),6,ACCENT)
                self.box(704,y+25,1144,1)
        section(704,716,"직전 거래일 체결   "+p.fill_count,660)
        for i,row in enumerate([("시각","종목","구분","수량","단가","금액")]+part(p.fills,4)):
            for value,x,width in zip(row,[704,788,948,1032,1116,1238],[74,150,74,74,112,126]):
                t(x,769+i*40,value,18,width,MID if not i else HI)
        section(1410,716,"미체결 주문   "+p.open_count,438)
        for i,row in enumerate(part(p.orders,3)):
            t(1410,769+i*34,"   ".join(row),18,438)
        section(1410,884,"자동매매 상태",438)
        t(1410,938,self.status,17,438,MID)
        self.box(72,984,1776,1)
        t(72,1026,"Esc  닫기       Ctrl+L  대화       ← →  계좌       ↑ ↓  목록",18,1040,MID)
        t(1848,1026,"저장된 기록만 표시해요",17,520,LOW,True)

    def small(self):
        t,p = self.text,self.p
        lines = [("총평가",with_unit(fmt(p.total),p.unit),HI), (self.diff,"",tint(p.delta))]
        if p.note:
            lines.append((p.note,"",HI))
        for i,(title,value) in enumerate(self.metrics):
            lines.append((title,with_unit(fmt(value,i>=2),p.unit),tint(value) if i>=2 else HI))
        lines.append(("오늘 확인할 것","",ACCENT))
        for title,detail,alert in p.checks:
            lines.append((title,"",ALERT if alert else HI))
            if detail:
                lines.append((detail,"",MID))
        if p.holdings:
            lines.append(("보유 종목","",ACCENT))
        for name,q,v,profit,rate,weight in p.holdings:
            lines.extend([(name,with_unit(fmt(v),p.unit),HI),
                          (with_unit(q,"주")+" · "+share(weight),with_unit(fmt(profit,True),p.unit)+"  "+percent(rate),tint(profit))])
        for title,count,items in [("직전 거래일 체결",p.fill_count,p.fills),("미체결 주문",p.open_count,p.orders)]:
            lines.append((title,count,ACCENT))
            lines.extend(("  ".join(row),"",HI) for row in items)
        lines.append((self.status,"",MID))
        graph = sum(v is not None for v in p.series)>1
        self.limit = max(0,len(lines)*44+(176 if graph else 0)-352)
        self.offset = min(self.offset,self.limit)
        for i,(label,value,color) in enumerate(lines):
            y = 170+i*44-self.offset
            if 166 <= y <= 504:
                t(24,y,label,17,174 if value else 398,MID if value else color)
                if value:
                    t(422,y,value,31 if not i else 18,216,color,True)
        if graph:
            self.graph(24,199+len(lines)*44-self.offset,398,84)
        self.box(0,0,446,148,INK)
        self.box(0,522,446,94,INK)
        t(24,48,"오전 브리핑",26,214,HI,False,True)
        t(252,48,"읽기 전용",15,105,ACCENT)
        t(24,108,self.label,15,398,MID)
        self.box(24,140,398,1)
        self.box(24,526,398,1)
        t(24,551,"아래로 넘기면 상세 기록을 볼 수 있어요" if self.offset<self.limit else "마지막 기록입니다",15,398,MID)
        t(24,588,"Esc  닫기    Ctrl+L  대화    ← →  계좌    ↑ ↓  이동",14,398,ACCENT)
        t(418,48,"×",28,36,MID,True)
