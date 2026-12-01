"""Render original Simplified Chinese tutorial illustrations (authoring only).

Pillow and a Chinese TrueType/TTC font are needed to regenerate the artwork.
No game artwork is read. The installer and normal package build use the
already-rendered, zlib-compressed ARGB32 mip chains.
"""
import argparse
from functools import lru_cache
from pathlib import Path
import zlib
from PIL import Image, ImageDraw, ImageFont, ImageOps

ROOT = Path(__file__).resolve().parents[1]
W, H = 1024, 512
INK, PANEL, EDGE = "#101f2c", "#172f3f", "#365365"
WHITE, MUTED, GOLD, MINT, ORANGE = "#f8f2df", "#a9c7cb", "#ffd57b", "#72e1b3", "#ff9a66"
PAGES = [
    ("认识界面", "带有黄色 C 标记的是你的船长。看看天空，就能分辨昼夜。", "画面右下角显示手头的金币。"),
    ("生命与士气", "生命值归零会丧命；饱食度归零也会饿死。", "士气同样要紧。别等船员闹起哗变才想起发薪。"),
    ("移动船长", "用鼠标左键点击地面。船长会走向你点的位置。", "绿色标记指示船长的目的地。"),
    ("指挥船员", "用鼠标右键点击地面，船员就会向橙色标记集合。", "船员头上的绿色笑脸表示心情好，愿意听从指挥。"),
    ("船长指令", "船长的指令栏在画面下方。", "战斗结束后，你可以劫掠敌船，也可以夺船据为己有。"),
    ("进店与交谈", "酒馆里有愿意出海的海盗。武器店则出售兵器。", "让船长走到柜台前，按空格键与店主交谈。"),
    ("雇用船员", "在酒馆名单中选中一名海盗，点击「雇用」。先看清雇价。", "「开除」可以遣散船员。「我的船员」可查看现有成员。"),
    ("船员名册", "点击船员头像，打开这名海盗的档案。头像旁显示等级和生命百分比。", "有些栏位需要提升船长等级才会开放。例如标有 40 级的栏位。"),
    ("查看船员档案", "档案列出身世、等级、经验、生命值、饱食度和士气。", "往下看，还能找到属性、装备、技能和钩索登船设置。"),
    ("培养船员", "用训练点提升属性。学习新技能要先去书店买技能书，再花训练点学习。", "船员不高兴时，记得发薪。放着不管，小心他们造反。"),
    ("补给与采购", "食品店供应口粮，书店出售可以教给船员的技能书。", "要扩建或装备船只，去船具店购买部件。"),
    ("木筏与海面", "木筏就是你的起点。小心海水，没有学会游泳的船员落水会有危险。", "按空格键打开游戏菜单。"),
    ("打开造船界面", "按空格键打开菜单，选择「船只建造」。", "进入后就能调整船体，布置船上的物品。"),
    ("放置船体部件", "先选船体、装饰、食物或杂项，再选要放置的部件。", "绿色圆点是可放置的位置。造好后按空格键返回游戏。"),
    ("指挥登船", "左键点甲板，让船长上船。", "再用右键点甲板，召集其余船员。两种指令分开下达。"),
    ("航向新地点", "打开「世界地图」。黄色 C 是你的位置，点击另一个地点选为目的地。", "确认距离后，点击「驶向目的地」出航。"),
]


class Page:
    def __init__(self, font, bold):
        self.image = Image.new("RGB", (W, H), INK)
        self.d = ImageDraw.Draw(self.image)
        self.font_path, self.bold_path = font, bold

    @lru_cache(maxsize=32)
    def font(self, size, bold=False):
        return ImageFont.truetype(str(self.bold_path if bold else self.font_path), size)

    def text(self, xy, text, size=23, color=WHITE, bold=False, anchor="lt"):
        self.d.text(xy, text, font=self.font(size, bold), fill=color, anchor=anchor)

    def box(self, x, y, w, h, fill, outline=None, width=2):
        self.d.rectangle((x, y, x+w-1, y+h-1), fill=fill, outline=outline, width=width)

    def textblock(self, x, y, content, limit):
        line = ""
        for c in content:
            candidate = line+c
            if line and self.d.textlength(candidate, font=self.font(26)) > limit:
                if c in "。，、；！？：）」。":
                    line = candidate
                    c = ""
                elif line[-1] in "「（":
                    c = line[-1] + c
                    line = line[:-1]
                self.text((x,y), line, 26)
                y += 38
                line = c
            else:
                line = candidate
        if line:
            self.text((x,y),line,26)
            y += 38
        return y

    def label(self, x, y, text, color=GOLD, size=22):
        w = int(self.d.textlength(text, font=self.font(size, True))) + 20
        self.box(x,y,w,size+17,INK,EDGE)
        self.text((x+10,y+7),text,size,color,True)

    def button(self, x, y, w, text, active=False):
        self.box(x,y,w,43, "#625534" if active else "#203d4f", GOLD if active else EDGE)
        self.text((x+w//2,y+22),text,21,GOLD if active else WHITE,True,"mm")

    def pirate(self, x, y, captain=False, scale=4):
        sprite=["  KKKK  "," KKKKKT ","KKKKKKKK","  TTTT  ","  TKTK  ","  TTTT  "," BBWWW  ","TBWWWWBT","  RRRR  ","  B  B  "]
        cols={"K":"#202632","T":"#e8ab78","B":"#36556a","W":"#e6dec5","R":"#b95348"}
        for j,row in enumerate(sprite):
            for i,px in enumerate(row):
                if px in cols:self.box(x+i*scale,y+j*scale,scale,scale,cols[px])
        if captain:
            self.box(x+scale*2,y-24,27,23,GOLD)
            self.text((x+scale*2+13,y-12),"C",18,INK,True,"mm")

    def shore(self):
        self.box(36,130,594,233,"#355970")
        self.box(36,306,594,64,"#28596a")
        self.box(36,306,594,5,"#83c6ba")
        self.box(36,290,594,15,"#b09c69")
        self.box(36,285,594,6,"#93ad79")
        for x,y,w in [(43,219,49),(78,198,60),(122,210,62),(160,233,64),(199,216,80),
                      (340,225,92),(415,207,70),(465,218,90),(560,201,70)]:
            self.box(x,y,w,285-y,"#305354")
            self.box(x+8,y-8,w-14,10,"#42685d")
        for x,y,w in [(42,331,64),(221,350,75),(381,321,52),(519,343,65)]:
            self.box(x,y,w,3,"#397382")

    def raft(self, x=140, y=302, length=230):
        self.box(x,y,length,12,"#d9aa66")
        self.box(x+4,y+12,length-8,13,"#815742")
        self.box(x+14,y+25,length-28,8,"#493c40")
        for u in range(x+18,x+length-4,32):self.box(u,y,3,11,"#795541")

    def ocean(self):
        self.box(36,130,594,174,"#365a70")
        self.box(36,304,594,66,"#28596a")
        self.box(36,304,594,5,"#86cdbc")
        self.box(496,277,134,26,"#738765")
        self.box(510,264,120,13,"#82996d")
        for x in [45,230,476]:self.box(x,338,76,3,"#417c87")

    def marker(self, x,y, color):
        self.d.ellipse((x-14,y-7,x+14,y+7),fill=color,outline=INK,width=2)

    def menu(self, selected):
        for i,name in enumerate(("我的船员","世界地图","船只建造","设置")):
            self.button(56,162+i*49,171,name,name==selected)

    def town(self, shops):
        self.shore()
        w=155 if len(shops)==3 else 222
        start=54 if len(shops)==3 else 69
        gap=32
        for i,title in enumerate(shops):
            x=start+i*(w+gap)
            self.box(x,199,w,87,"#8b6050")
            self.box(x-5,190,w+10,13,"#b28a63")
            self.box(x+14,230,43,55,"#3d3942")
            self.box(x+w-59,237,38,27,"#d8b969")
            self.box(x+w-43,237,5,27,"#725341")
            self.label(x+8,148,title,WHITE,19)

    def sheet(self, highlight=False):
        self.box(53,144,560,212,"#182833",EDGE)
        self.pirate(73,187)
        self.text((130,161),"霍克",27,WHITE,True)
        self.text((130,204),"等级 2    经验 0    训练点 1",19,MUTED)
        self.button(463,157,132,"发薪",highlight)
        self.box(67,241,526,2,EDGE)
        self.text((76,256),"力量   14       体质   22       灵巧   21",20,GOLD)
        self.text((76,288),"近战武器   小刀",20)
        self.text((76,319),"技能   基础攻击  0 级",20,MINT)

    def figure(self,n):
        if n in (1,3,4,5):
            self.shore()
            self.pirate(109,244,True)
        if n==1:
            self.d.ellipse((502,140,558,196),fill=GOLD)
            self.label(356,148,"天空与昼夜")
            self.label(54,320,"船长标记 C",MINT)
            self.label(434,320,"600 金币")
        elif n==2:
            for i,(s,c,v) in enumerate((("生命值",MINT,0.8),("饱食度",ORANGE,0.92),("士气",GOLD,0.83))):
                y=161+i*66
                self.text((60,y),s,25,c,True)
                self.box(177,y+2,408,24,"#0e232e")
                self.box(177,y+2,round(408*v),24,c)
        elif n in (3,4):
            color=MINT if n==3 else ORANGE
            if n==4:
                self.pirate(217,245)
                self.label(189,181,"心情好",MINT,18)
            self.marker(473,284,color)
            self.label(396,183,"鼠标左键" if n==3 else "鼠标右键",color)
            self.d.line((472,228,472,264), fill=color,width=3)
            for x in range(289,452,21):self.box(x,279,9,3,color)
        elif n==5:
            self.button(200,317,149,"劫掠敌船",True)
            self.button(365,317,149,"夺取敌船")
            self.label(203,182,"船长指令",GOLD)
        elif n in (6,11):
            self.town(("酒馆","武器店") if n==6 else ("食品店","书店","船具店"))
            if n==6:self.label(181,316,"空格键    与店主交谈")
        elif n==7:
            self.button(54,147,115,"雇用",True);self.button(175,147,115,"开除")
            for i,(name,job,fee) in enumerate((("霍克","水手","292"),("布罗克","牧师","292"),("雷蒙德","战士","236"))):
                y=195+i*50;self.box(54,y,554,44,"#244353")
                self.text((68,y+9),name,20,WHITE,True);self.text((168,y+9),job,20,MUTED)
                self.text((331,y+9),fee+" 金币",20,GOLD);self.button(490,y,118,"雇用",i==0)
        elif n==8:
            for i,(name,detail) in enumerate((("霍克","2 级"),("鲁索","4 级"),("未开放","40 级"))):
                x=58+i*184;self.box(x,162,166,165,"#254252",EDGE)
                if i<2:
                    self.pirate(x+65,184,scale=4);self.text((x+83,291),"生命 100%",19,MINT,False,"mm")
                else:self.text((x+83,209),"锁",29,GOLD,True,"mm")
                self.text((x+83,253),name,24,WHITE,True,"mm")
                self.text((x+83,315),detail,19,MUTED,False,"mm")
        elif n in (9,10):self.sheet(n==10)
        elif n in (12,15):
            self.ocean();self.raft(79,290,245);self.pirate(528,222,True)
            if n==12:
                self.label(135,197,"木筏");self.label(349,325,"海水",MUTED)
            else:
                self.marker(148,288,MINT);self.marker(261,288,ORANGE)
                self.label(57,173,"左键：船长",MINT,19)
                self.label(200,173,"右键：船员",ORANGE,19)
        elif n==13:
            self.ocean();self.raft(315,291,205);self.menu("船只建造")
        elif n==14:
            self.ocean();self.raft(275,291,240)
            for i,title in enumerate(("船体","装饰","食物","杂项")):self.button(58,146+i*48,145,title,i==0)
            for x in [263,310,357,404,451,498,537]:self.marker(x,280,MINT)
            self.label(290,188,"绿色圆点：可放置",MINT,20)
        elif n==16:
            self.menu("世界地图")
            self.box(275,146,330,204,"#1d475b",EDGE)
            for i in range(5):
                for j in range(3):
                    x=313+i*57;y=173+j*43
                    self.box(x-12,y-12,24,24,"#3c6571")
                    self.text((x,y),"?",18,MUTED,True,"mm")
            self.box(413,204,28,26,GOLD);self.text((427,216),"C",18,INK,True,"mm")
            self.box(470,204,28,26,ORANGE);self.text((484,215),"×",21,INK,True,"mm")
            self.button(328,297,223,"驶向目的地",True)

    def render(self,n,page):
        title,first,second=page
        self.box(0,0,1024,7,GOLD)
        self.text((37,32),"船长手册",21,MINT,True)
        self.text((37,64),title,42,WHITE,True)
        self.text((987,57),f"{n:02d} / 16",23,MUTED,True,"ra")
        self.box(36,129,594,242,PANEL,EDGE)
        self.figure(n)
        y=self.textblock(661,144,first,331)
        self.box(663,y+9,53,3,EDGE)
        end=self.textblock(661,y+30,second,331)
        if end>495: raise ValueError(f"Tutorial text overflows page {n}")
        # Centre the spread vertically, including the short single-step lessons.
        content_bottom=max(371,end)
        margin=max(0,(H-content_bottom-37)//2)
        final=Image.new("RGB",(W,H),INK)
        final.paste(self.image.crop((0,0,W,7)),(0,0))
        final.paste(self.image.crop((0,8,W,content_bottom+2)),(0,8+margin))
        return final


def encode_levels(image):
    raw=[]
    while True:
        flipped=ImageOps.flip(image)
        r,g,b=flipped.split()
        raw.append(Image.merge("RGBA",(Image.new("L",flipped.size,255),r,g,b)).tobytes())
        if image.size==(1,1): break
        image=image.resize(tuple(max(1,v//2) for v in image.size),Image.Resampling.BOX)
    return zlib.compress(b"".join(raw),9)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--font",type=Path,default=Path("C:/Windows/Fonts/msyh.ttc"))
    p.add_argument("--bold",type=Path,default=Path("C:/Windows/Fonts/msyhbd.ttc"))
    p.add_argument("--output",type=Path,default=ROOT/"translations"/"tutorial-art")
    p.add_argument("--preview",type=Path)
    args=p.parse_args()
    args.output.mkdir(parents=True,exist_ok=True)
    if args.preview: args.preview.mkdir(parents=True,exist_ok=True)
    for n,info in enumerate(PAGES,1):
        page=Page(args.font,args.bold)
        bitmap=page.render(n,info)
        (args.output/f"{n:02}.argb.z").write_bytes(encode_levels(bitmap))
        if args.preview:bitmap.save(args.preview/f"{n:02}.png")
        page.font.cache_clear()


if __name__=="__main__":
    main()
