"""발표 자료 스킬: 말로 들은 내용을 파워포인트(.pptx) 파일로 만든다."""

import html
import io

from assistant import works
from assistant.skills import skill

# 화면 비율 16:9. 길이 단위는 EMU(1인치 = 914400).
WIDTH, HEIGHT = 12192000, 6858000
THEMES = {
    "dark": {"back": "0F172A", "title": "FFFFFF", "text": "CBD5E1", "accent": "38BDF8"},
    "light": {"back": "FFFFFF", "title": "0F172A", "text": "334155", "accent": "2563EB"},
    "warm": {"back": "FFF7ED", "title": "431407", "text": "7C2D12", "accent": "EA580C"},
}
FONT = "맑은 고딕"


def build_pptx(title: str, subtitle: str, slides: list[dict], theme: str) -> bytes:
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.util import Emu, Pt

    colors = {name: RGBColor.from_string(value) for name, value in THEMES[theme].items()}
    deck = Presentation()
    deck.slide_width, deck.slide_height = Emu(WIDTH), Emu(HEIGHT)
    blank = deck.slide_layouts[6]

    def new_slide():
        slide = deck.slides.add_slide(blank)
        fill = slide.background.fill
        fill.solid()
        fill.fore_color.rgb = colors["back"]
        return slide

    def write(slide, text, left, top, width, height, size, color, bold=False):
        box = slide.shapes.add_textbox(Emu(left), Emu(top), Emu(width), Emu(height))
        frame = box.text_frame
        frame.word_wrap = True
        run = frame.paragraphs[0].add_run()
        run.text = text
        run.font.size, run.font.bold, run.font.name = Pt(size), bold, FONT
        run.font.color.rgb = color
        return frame

    def bar(slide, left, top, width, height):
        shape = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Emu(left), Emu(top), Emu(width), Emu(height))
        shape.fill.solid()
        shape.fill.fore_color.rgb = colors["accent"]
        shape.line.fill.background()

    margin = 838200
    cover = new_slide()
    bar(cover, margin, 2514600, 1143000, 76200)
    write(cover, title, margin, 2743200, WIDTH - margin * 2, 1371600, 44, colors["title"], bold=True)
    if subtitle:
        write(cover, subtitle, margin, 4114800, WIDTH - margin * 2, 762000, 20, colors["text"])

    for number, item in enumerate(slides, start=1):
        slide = new_slide()
        bar(slide, margin, 609600, 76200, 685800)
        write(slide, str(item.get("title", "")), margin + 228600, 533400, WIDTH - margin * 2 - 228600, 838200, 30, colors["title"], bold=True)
        bullets = [str(b) for b in item.get("bullets") or []][:8]
        if bullets:
            size = 28 if len(bullets) <= 3 else 24 if len(bullets) <= 5 else 18  # 항목이 적으면 크게 써서 장을 채운다
            frame = write(slide, "", margin + 228600, 1828800, WIDTH - margin * 2 - 228600, 4267200, size, colors["text"])
            for index, bullet in enumerate(bullets):
                paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
                run = paragraph.runs[0] if paragraph.runs else paragraph.add_run()
                run.text = "•  " + bullet
                run.font.size, run.font.name = Pt(size), FONT
                run.font.color.rgb = colors["text"]
                paragraph.space_after = Pt(size * 0.7)
        write(slide, str(number + 1), WIDTH - margin - 457200, HEIGHT - 533400, 457200, 304800, 11, colors["text"])
        if item.get("notes"):
            slide.notes_slide.notes_text_frame.text = str(item["notes"])

    buffer = io.BytesIO()
    deck.save(buffer)
    return buffer.getvalue()


def preview_html(title: str, subtitle: str, slides: list[dict], theme: str) -> str:
    """파워포인트가 없는 컴퓨터나 휴대폰에서도 볼 수 있는 미리 보기."""
    c = THEMES[theme]
    cards = [f"<section class='cover'><h1>{html.escape(title)}</h1><p>{html.escape(subtitle)}</p></section>"]
    for item in slides:
        bullets = "".join(f"<li>{html.escape(str(b))}</li>" for b in item.get("bullets") or [])
        notes = f"<aside>발표 메모: {html.escape(str(item['notes']))}</aside>" if item.get("notes") else ""
        cards.append(f"<section><h2>{html.escape(str(item.get('title', '')))}</h2><ul>{bullets}</ul>{notes}</section>")
    return (
        "<!DOCTYPE html><html lang='ko'><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<title>{html.escape(title)}</title><style>"
        "body{margin:0;padding:24px;background:#1e293b;font-family:'Malgun Gothic',sans-serif}"
        f"section{{aspect-ratio:16/9;max-width:960px;margin:0 auto 24px;padding:5%;box-sizing:border-box;background:#{c['back']};"
        f"color:#{c['text']};border-radius:12px;display:flex;flex-direction:column;justify-content:center}}"
        f"h1,h2{{color:#{c['title']};margin:0 0 .6em;border-left:6px solid #{c['accent']};padding-left:.5em}}"
        "h1{font-size:2.4em}h2{font-size:1.7em}li{font-size:1.2em;margin:.5em 0}aside{margin-top:auto;font-size:.85em;opacity:.7}"
        "</style>" + "".join(cards) + "</html>"
    )


@skill(
    "make_slides",
    "발표 자료(PPT)를 만들어 파워포인트 파일로 저장하고 화면에 띄운다. 사업 소개, 제품 제안, 수업 발표 등에 쓴다. "
    "한 장에는 한 가지 이야기만 담고, 항목은 3~5개의 짧은 구절로 쓴다. 문장을 길게 늘어놓지 않는다. "
    "말로 풀어 설명할 내용은 notes(발표 메모)에 적는다. 표지는 title과 subtitle로 자동으로 만들어진다. "
    "같은 이름으로 다시 만들면 고친 내용으로 바뀐다.",
    {
        "title": {"type": "string", "description": "발표 제목. 작업물의 이름이 된다"},
        "subtitle": {"type": "string", "description": "표지의 부제목이나 발표자·날짜"},
        "slides": {
            "type": "array",
            "description": "표지 다음에 올 장들",
            "items": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "이 장의 제목"},
                    "bullets": {"type": "array", "items": {"type": "string"}, "description": "항목들(짧은 구절, 최대 8개)"},
                    "notes": {"type": "string", "description": "발표할 때 말할 내용"},
                },
                "required": ["title"],
            },
        },
        "theme": {"type": "string", "enum": list(THEMES), "description": "색 분위기. dark(기본), light, warm"},
    },
    ["title", "slides"],
)
def make_slides(ctx, title, slides, subtitle="", theme="dark"):
    if not isinstance(slides, list) or not slides:
        return "slides에는 장 목록을 넣어야 합니다."
    theme = theme if theme in THEMES else "dark"
    try:
        deck = build_pptx(title, subtitle, slides, theme)
    except ImportError:
        return "발표 자료 기능에 필요한 부품(python-pptx)이 설치되어 있지 않습니다. 사용자에게 업데이트.bat을 실행해 달라고 안내하세요."
    files = {"slides.pptx": deck, "index.html": preview_html(title, subtitle, slides, theme)}
    meta = works.save(ctx.config.data_path, title, "slides", files, "slides.pptx", note=f"{len(slides) + 1}장")
    shown = works.present(ctx, meta)
    if shown.startswith("저장은 했지만"):  # 파워포인트가 없는 컴퓨터: 미리 보기를 대신 띄운다
        try:
            works.open_path(works.folder_of(ctx.config.data_path, meta) / "index.html")
            shown = "이 컴퓨터에 파워포인트가 없어 브라우저에 미리 보기를 띄웠습니다. 파일은 작업물 폴더에 있습니다."
        except Exception:
            pass
    return f"발표 자료 {len(slides) + 1}장을 저장했습니다. {shown}"
