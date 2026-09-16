"""Generate deterministic synthetic PNG fixtures for vision cases."""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).resolve().parents[1] / "inputs" / "vision"


def f(size, bold=False):
    path = Path("C:/Windows/Fonts") / ("arialbd.ttf" if bold else "arial.ttf")
    return ImageFont.truetype(str(path), size) if path.exists() else ImageFont.load_default()


def new(title):
    image = Image.new("RGB", (900, 520), "white")
    draw = ImageDraw.Draw(image)
    draw.text((30, 22), title, fill="black", font=f(30, True))
    return image, draw


def save(image, name): image.save(OUT / name, "PNG", optimize=True)


def chart():
    image, draw = new("Weekly Concrete Volume (m3)")
    for i, (week, value) in enumerate((("W1",70),("W2",120),("W3",170),("W4",140))):
        x, baseline, height = 100+i*175, 440, value*2
        draw.rectangle((x,baseline-height,x+90,baseline), fill="#3269a8")
        draw.text((x+22,baseline-height-34), str(value), fill="black", font=f(24))
        draw.text((x+24,baseline+12), week, fill="black", font=f(24))
    save(image, "VIS-01.png")


def schedule():
    image, draw = new("Synthetic Room Schedule")
    rows = (("Room","Area m2","Finish"),("Lobby","84.5","Stone"),("Office","126.0","Carpet"),("Meeting","42.5","Carpet"),("Store","18.0","Vinyl"))
    xs, top, height = (35,325,555,865), 80, 78
    for i in range(6): draw.line((xs[0],top+i*height,xs[-1],top+i*height), fill="black", width=2)
    for x in xs: draw.line((x,top,x,top+5*height), fill="black", width=2)
    for row, values in enumerate(rows):
        for col, value in enumerate(values): draw.text((xs[col]+14,top+row*height+22), value, fill="black", font=f(24,row==0))
    save(image, "VIS-02.png")


def plan():
    image, draw = new("Level 1 Diagram - Not to Scale")
    rooms = (((50,90,390,430),"Office A",(155,240)),((390,90,850,285),"Office B",(550,175)),((390,285,680,430),"Meeting",(480,345)),((680,285,850,430),"Store",(725,345)))
    for box, label, pos in rooms:
        draw.rectangle(box, fill="#e8f1fa", outline="black", width=4); draw.text(pos, label, fill="black", font=f(25))
    draw.line((50,430,50,492), fill="#cc3333", width=12); draw.text((70,458), "Main entry", fill="black", font=f(23,True))
    save(image, "VIS-03.png")


def site():
    image, draw = new("Site Photo Annotation (Synthetic)"); draw.rectangle((50,90,850,405), fill="#d9d0bd")
    for box, label, color in (((110,180,290,350),"Zone A","#999999"),((360,150,550,350),"Zone B","#777777"),((640,205,795,350),"Zone C","#aaaaaa")):
        draw.rectangle(box, fill=color); draw.text((box[0]+25,box[1]-40), label, fill="#aa0000", font=f(24,True))
    draw.text((60,445), "Observation marker: temporary materials stored in Zone B", fill="black", font=f(23)); save(image, "VIS-04.png")


def dashboard():
    image, draw = new("Cost Variance Dashboard (USD)")
    rows = (("Concrete","+1,600"),("Masonry","-650"),("Finishes","+2,550"),("MEP","-800"),("Net variance","+2,700"))
    for i, (label, value) in enumerate(rows):
        draw.text((60,105+i*70), label, fill="black", font=f(25,i==4)); draw.text((310,105+i*70), value, fill="black", font=f(25,i==4))
    draw.ellipse((610,150,840,380), fill="#f1b24a", outline="#9a670f", width=3); draw.text((660,240), "+2,700", fill="black", font=f(30,True)); save(image, "VIS-05.png")


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True); chart(); schedule(); plan(); site(); dashboard()
