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
    "디자인 파일 없이, 루온의 기본 모양으로 발표 자료(PPT)를 바로 만든다. 사용자가 '디자인 없이', '그냥 빨리'라고 하거나 "
    "미리캔버스 디자인을 쓸 수 없을 때만 쓴다. 보통은 미리캔버스 디자인으로 만든다(read_slide_design, fill_slide_design). "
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


# ---- 미리캔버스 디자인으로 만들기 -------------------------------------------
#
# 미리캔버스에서 고른 디자인을 PPTX로 내려받으면, 그 파일의 장들을 틀로 삼아 글만 바꿔 넣는다.
# 그림, 색, 글꼴, 배치는 디자인 그대로 남는다.

import copy
import urllib.parse
import webbrowser
from pathlib import Path

DESIGN_SITE = "https://www.miricanvas.com/ko/template/presentation"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def design_folders() -> list[Path]:
    """디자인 파일을 찾아볼 곳. 내려받은 파일은 보통 다운로드 폴더에 있다."""
    home = Path.home()
    return [home / "Downloads", home / "Desktop", home / "Documents"]


def find_design(text: str = "") -> Path | None:
    """말한 이름이 들어간 pptx 파일을 찾는다. 이름을 안 주면 가장 최근에 내려받은 것."""
    text = str(text or "").strip().strip('"')
    if text and Path(text).is_file():
        return Path(text)
    wanted = "".join(Path(text).stem.split()).lower() if text else ""
    found = []
    for index, folder in enumerate(design_folders()):
        if not folder.is_dir():
            continue
        if not wanted and index:  # 이름이 없으면 다운로드 폴더만 본다
            break
        for path in list(folder.glob("*.pptx")) + list(folder.glob("*/*.pptx")):
            if path.name.startswith("~$"):
                continue
            if not wanted or wanted in "".join(path.stem.split()).lower():
                found.append(path)
    return max(found, key=lambda p: p.stat().st_mtime) if found else None


def text_boxes(slide) -> list:
    """한 장에서 글이 들어 있는 상자들. 묶음 안의 것도 차례대로 꺼낸다. 이 순서가 상자 번호가 된다."""
    boxes = []

    def visit(shapes):
        for shape in shapes:
            if shape.shape_type == 6:  # 묶음
                visit(shape.shapes)
            elif shape.has_text_frame and shape.text_frame.text.strip():
                boxes.append(shape)

    visit(slide.shapes)
    return boxes


def _font_size(shape):
    sizes = [run.font.size.pt for p in shape.text_frame.paragraphs for run in p.runs if run.font.size]
    return max(sizes) if sizes else None


def outline_design(path: Path) -> str:
    """디자인의 장마다 어떤 글 상자가 있는지 적는다. AI가 이것을 보고 어느 장에 어떤 글을 넣을지 정한다."""
    from pptx import Presentation

    deck = Presentation(str(path))
    lines = [f"디자인 파일: {path} (모두 {len(deck.slides)}장)"]
    for number, slide in enumerate(deck.slides, start=1):
        boxes = text_boxes(slide)
        pictures = sum(1 for shape in slide.shapes if shape.shape_type == 13)
        lines.append(f"{number}장 (글 상자 {len(boxes)}개, 그림 {pictures}개)")
        for index, shape in enumerate(boxes, start=1):
            sample = " / ".join(shape.text_frame.text.split("\n"))
            size = _font_size(shape)
            note = f"{size:g}pt, " if size else ""
            lines.append(f"  [{index}] ({note}{len(sample)}자) {sample[:70]}")
    return "\n".join(lines)


def set_text(shape, text: str) -> None:
    """상자의 글을 바꾼다. 글꼴, 크기, 색은 원래 것을 그대로 쓴다."""
    frame = shape.text_frame
    lines = str(text).split("\n")
    paragraphs = list(frame.paragraphs)
    for index, line in enumerate(lines):
        if index < len(paragraphs):
            paragraph = paragraphs[index]._p
        else:  # 줄이 더 많으면 마지막 줄의 모양을 본떠 늘린다
            paragraph = copy.deepcopy(paragraphs[-1]._p)
            frame._txBody.append(paragraph)
        runs = [child for child in paragraph if child.tag.endswith("}r")]
        for extra in runs[1:] + [child for child in paragraph if child.tag.endswith("}br") or child.tag.endswith("}fld")]:
            paragraph.remove(extra)
        if runs:
            for child in runs[0]:
                if child.tag.endswith("}t"):
                    child.text = line
        else:
            from pptx.text.text import _Paragraph

            _Paragraph(paragraph, frame).add_run().text = line
    for paragraph in paragraphs[len(lines):]:
        frame._txBody.remove(paragraph._p)


def clone_slide(deck, source):
    """디자인의 한 장을 그대로 본뜬 새 장을 맨 뒤에 붙인다."""
    new = deck.slides.add_slide(source.slide_layout)
    for shape in list(new.shapes):
        shape._element.getparent().remove(shape._element)
    ids = {}
    for rel in source.part.rels.values():
        if rel.reltype.endswith("/notesSlide") or rel.reltype.endswith("/slideLayout"):
            continue
        if rel.is_external:
            ids[rel.rId] = new.part.relate_to(rel.target_ref, rel.reltype, is_external=True)
        else:
            ids[rel.rId] = new.part.relate_to(rel.target_part, rel.reltype)
    tree = new.shapes._spTree
    for element in source.shapes._spTree:
        if element.tag.endswith("}nvGrpSpPr") or element.tag.endswith("}grpSpPr"):
            continue
        tree.append(copy.deepcopy(element))
    background = source._element.cSld.find("{http://schemas.openxmlformats.org/presentationml/2006/main}bg")
    if background is not None:
        new._element.cSld.insert(0, copy.deepcopy(background))
    for element in new._element.iter():  # 그림 같은 것들이 새 장의 연결 번호를 가리키게 고친다
        for name, value in list(element.attrib.items()):
            if name.startswith("{" + R_NS + "}") and value in ids:
                element.set(name, ids[value])
    return new


def drop_slide(deck, index: int) -> None:
    slide_ids = deck.slides._sldIdLst
    entry = slide_ids[index]
    deck.part.drop_rel(entry.rId)
    slide_ids.remove(entry)


def fill_design(path: Path, pages: list[dict]) -> tuple[bytes, list[str]]:
    """디자인의 장들을 골라 글을 바꿔 넣은 새 발표 자료를 만든다. (파일 내용, 주의할 점들)을 돌려준다."""
    from pptx import Presentation

    deck = Presentation(str(path))
    originals = list(deck.slides)
    warnings = []
    for number, page in enumerate(pages, start=1):
        source_number = int(page.get("design_slide") or 0)
        if not 1 <= source_number <= len(originals):
            raise ValueError(f"{number}번째 장: 디자인에는 {source_number}장이 없습니다. 1부터 {len(originals)}까지 고를 수 있습니다.")
        slide = clone_slide(deck, originals[source_number - 1])
        boxes = text_boxes(slide)
        for key, text in (page.get("texts") or {}).items():
            try:
                shape = boxes[int(key) - 1]
            except (ValueError, IndexError):
                warnings.append(f"{number}번째 장에 [{key}]번 글 상자가 없어 그 글은 넣지 못했습니다.")
                continue
            before = len(shape.text_frame.text)
            if str(text).strip():
                set_text(shape, str(text))
                if len(str(text)) > max(20, before * 2):
                    warnings.append(f"{number}번째 장 [{key}]번: 원래 {before}자 자리에 {len(str(text))}자를 넣어 넘칠 수 있습니다.")
            else:
                shape._element.getparent().remove(shape._element)  # 빈 글을 주면 그 상자를 뺀다
        if page.get("notes"):
            slide.notes_slide.notes_text_frame.text = str(page["notes"])
    for _ in originals:
        drop_slide(deck, 0)
    buffer = io.BytesIO()
    deck.save(buffer)
    return buffer.getvalue(), warnings


@skill(
    "open_slide_designs",
    "미리캔버스의 발표 자료 디자인(템플릿) 고르는 화면을 브라우저에 연다. 발표 자료에 쓸 디자인 파일이 아직 없을 때 쓴다. "
    "연 뒤에 사용자에게 이렇게 안내한다: 마음에 드는 디자인을 눌러 편집 화면을 열고, 오른쪽 위 '다운로드'에서 'PPTX'를 골라 내려받은 다음 "
    "'다 받았어'라고 말해 달라고. 로그인은 사용자가 직접 한다.",
    {"keyword": {"type": "string", "description": "찾을 주제 한 낱말. 예: '카페', '사업계획', '과학'. 비우면 전체를 보여 준다"}},
)
def open_slide_designs(ctx, keyword=""):
    word = str(keyword or "").strip().split(" ")[0]
    webbrowser.open(DESIGN_SITE + ("/" + urllib.parse.quote(word) if word else ""))
    return "미리캔버스의 발표 자료 디자인 화면을 열었습니다. 사용자가 디자인을 골라 PPTX로 내려받으면 read_slide_design으로 이어 갑니다."


@skill(
    "read_slide_design",
    "미리캔버스에서 내려받은 디자인 파일(.pptx)을 살펴본다. 장마다 어떤 글 상자가 있는지 번호와 함께 알려 준다. "
    "fill_slide_design을 쓰기 전에 반드시 먼저 부른다. design을 비우면 다운로드 폴더에서 가장 최근에 받은 pptx를 쓴다.",
    {"design": {"type": "string", "description": "디자인 파일의 이름 일부나 전체 경로. 비우면 가장 최근에 내려받은 것"}},
)
def read_slide_design(ctx, design=""):
    path = find_design(design)
    if path is None:
        return ("디자인 파일(.pptx)을 찾지 못했습니다. open_slide_designs로 미리캔버스를 열어 디자인을 고르고 "
                "PPTX로 내려받도록 안내하세요.")
    try:
        return outline_design(path)
    except ImportError:
        return "발표 자료 기능에 필요한 부품(python-pptx)이 설치되어 있지 않습니다. 사용자에게 업데이트.bat을 실행해 달라고 안내하세요."


@skill(
    "fill_slide_design",
    "미리캔버스 디자인의 장들을 틀로 삼아, 글만 사용자의 내용으로 바꾼 발표 자료를 만든다. 그림·색·글꼴·배치는 디자인 그대로다. "
    "먼저 read_slide_design으로 장과 글 상자 번호를 확인한다. 만들 장마다 디자인의 몇 번째 장을 쓸지 고르고(같은 장을 여러 번 써도 된다), "
    "그 장의 글 상자 번호마다 새 글을 준다. 디자인에 들어 있던 예시 글이 남지 않도록 글 상자를 빠짐없이 채우고, 필요 없는 상자는 빈 글을 줘서 뺀다. "
    "새 글은 원래 글과 비슷한 길이로 쓴다. 너무 길면 상자 밖으로 넘친다.",
    {
        "title": {"type": "string", "description": "발표 제목. 작업물의 이름이 된다"},
        "design": {"type": "string", "description": "read_slide_design이 알려 준 디자인 파일 경로"},
        "pages": {
            "type": "array",
            "description": "만들 장들. 순서대로",
            "items": {
                "type": "object",
                "properties": {
                    "design_slide": {"type": "integer", "description": "틀로 쓸 디자인의 장 번호"},
                    "texts": {"type": "object", "description": "글 상자 번호 → 새 글. 예: {\"1\": \"카페 창업 제안\", \"2\": \"2027년 1월\"}",
                              "additionalProperties": {"type": "string"}},
                    "notes": {"type": "string", "description": "발표할 때 말할 내용"},
                },
                "required": ["design_slide", "texts"],
            },
        },
    },
    ["title", "design", "pages"],
)
def fill_slide_design(ctx, title, design, pages):
    path = find_design(design)
    if path is None:
        return "그 디자인 파일을 찾지 못했습니다. read_slide_design으로 파일 경로를 다시 확인하세요."
    if not isinstance(pages, list) or not pages:
        return "pages에는 만들 장 목록을 넣어야 합니다."
    try:
        deck, warnings = fill_design(path, pages)
    except ImportError:
        return "발표 자료 기능에 필요한 부품(python-pptx)이 설치되어 있지 않습니다. 사용자에게 업데이트.bat을 실행해 달라고 안내하세요."
    except ValueError as error:
        return str(error)
    meta = works.save(ctx.config.data_path, title, "slides", {"slides.pptx": deck}, "slides.pptx",
                      note=f"{len(pages)}장 · 디자인 {path.stem[:20]}")
    shown = works.present(ctx, meta)
    result = f"디자인 '{path.stem}'으로 발표 자료 {len(pages)}장을 저장했습니다. {shown}"
    if warnings:
        result += "\n주의: " + " ".join(warnings[:6])
    return result
