"""Write a checked plot rendering as editable SVG/PDF or a raster image."""

from contextlib import closing
from hashlib import sha256
from io import BytesIO
from math import ceil, isfinite
from pathlib import Path
from tempfile import NamedTemporaryFile
from unicodedata import bidirectional, combining, normalize
from xml.etree import ElementTree

from .import_preview import ImportCommandError
from .media_display import _publish_new_file


SVG_LIMIT = 20 * 1024 * 1024
_SVG = "{http://www.w3.org/2000/svg}"
_SVG_TAGS = {_SVG + tag for tag in ("svg", "g", "path", "line", "polygon", "rect", "circle", "text")}
_SVG_ATTRIBUTES = {
    "id", "width", "height", "viewBox", "transform", "x", "y", "x1", "x2", "y1", "y2", "cx", "cy", "r",
    "d", "text-anchor", "points", "fill", "fill-opacity", "fill-rule", "stroke", "stroke-width", "opacity", "font-size", "font-family",
}
_EXTENSIONS = {"svg": {".svg"}, "pdf": {".pdf"}, "png": {".png"}, "tiff": {".tif", ".tiff"}}
_FONT = "PetroLabSans"
_FONT_FILE = Path(__file__).with_name("assets") / "DejaVuSans.ttf"


def checked_svg(data):
    if len(data) > SVG_LIMIT:
        raise ImportCommandError("PUBLICATION_FIGURE_TOO_LARGE", "SVG превышает 20 МиБ.")
    try:
        content = data.decode("utf-8-sig")
        if "<!DOCTYPE" in content.upper() or "<!ENTITY" in content.upper():
            raise ElementTree.ParseError("declaration")
        root = ElementTree.fromstring(content)
        if root.tag != _SVG + "svg":
            raise ElementTree.ParseError("namespace")
        for node in root.iter():
            if (node.tag not in _SVG_TAGS or set(node.attrib) - _SVG_ATTRIBUTES
                    or node.get("fill-rule") not in (None, "evenodd", "nonzero")
                    or any("url(" in "".join(value.casefold().split()) for value in node.attrib.values())):
                raise ElementTree.ParseError("element or attribute")
        if any(child.tag not in {_SVG + "g", _SVG + "text"} for child in root) or any(
                len(node) for group in root for node in group):
            raise ElementTree.ParseError("nested groups")
        if any(node.tag in {_SVG + "g", _SVG + "svg"} for group in root for node in group):
            raise ElementTree.ParseError("nested groups")
    except (UnicodeDecodeError, ElementTree.ParseError) as error:
        raise ImportCommandError("PUBLICATION_FIGURE_UNSUPPORTED", "SVG не соответствует редактируемому векторному профилю PetroLab.") from error
    return root


def _render_pdf(root, size):
    from reportlab.graphics import renderPDF
    from reportlab.pdfgen.canvas import Canvas
    from svglib.svglib import register_font, svg2rlg

    _, registered = register_font(_FONT, str(_FONT_FILE))
    if not registered:
        raise RuntimeError("Missing plot export font")
    for label in root.iter(_SVG + "text"):
        label.set("font-family", _FONT)
    ElementTree.register_namespace("", _SVG[1:-1])
    drawing = svg2rlg(BytesIO(ElementTree.tostring(root, encoding="utf-8")))
    drawing.initialFontName = _FONT
    target = BytesIO()
    canvas = Canvas(target, pagesize=size, invariant=1, pageCompression=1, initialFontName=_FONT, pdfVersion=(1, 4))
    canvas.scale(size[0] / drawing.width, size[1] / drawing.height)
    renderPDF.draw(drawing, canvas, 0, 0)
    canvas.showPage()
    canvas.save()
    return target.getvalue()


def _outline_svg_text(root):
    from fontTools.pens.svgPathPen import SVGPathPen
    from fontTools.pens.transformPen import TransformPen
    from fontTools.ttLib import TTFont

    def unsupported():
        return ImportCommandError("PLOT_EXPORT_OUTLINE_TEXT",
                                  "В подписи есть символы или настройки, которые нельзя перевести в кривые. Сохраните SVG с текстом.")

    with TTFont(_FONT_FILE) as font:
        glyphs = font.getGlyphSet()
        cmap = font.getBestCmap()
        kerning = font["kern"].kernTables[0].kernTable
        em = font["head"].unitsPerEm
        for parent in (root, *root.findall(_SVG + "g")):
            children = []
            for label in parent:
                if label.tag != _SVG + "text":
                    children.append(label)
                    continue
                text = normalize("NFC", label.text or "")
                anchor = label.get("text-anchor", "start")
                if (anchor not in {"start", "middle", "end"} or
                        any(ord(char) not in cmap or combining(char) or bidirectional(char) in {"R", "AL", "AN"}
                            for char in text)):
                    raise unsupported()
                try:
                    x = float(label.get("x", 0))
                    y = float(label.get("y", 0))
                    size = float(label.get("font-size", 16))
                except ValueError as error:
                    raise unsupported() from error
                if not all(map(isfinite, (x, y, size))) or size <= 0:
                    raise unsupported()
                advance = 0
                pen = SVGPathPen(glyphs)
                previous = None
                for char in text:
                    name = cmap[ord(char)]
                    advance += kerning.get((previous, name), 0)
                    glyphs[name].draw(TransformPen(pen, (1, 0, 0, 1, advance, 0)))
                    advance += glyphs[name].width
                    previous = name
                scale = size / em
                x -= {"start": 0, "middle": .5, "end": 1}[anchor] * advance * scale
                if not isfinite(x):
                    raise unsupported()
                transform = f"matrix({scale:.12g} 0 0 {-scale:.12g} {x:.12g} {y:.12g})"
                attributes = {key: value for key, value in label.attrib.items()
                              if key not in {"font-family", "font-size", "text-anchor", "transform", "x", "y"}}
                path = ElementTree.Element(_SVG + "path", {**attributes, "d": pen.getCommands(),
                    "transform": f'{label.get("transform", "")} {transform}'.strip()})
                if path.get("d"):
                    if parent is root:
                        group = ElementTree.Element(_SVG + "g")
                        group.append(path)
                        children.append(group)
                    else:
                        children.append(path)
            parent[:] = children
    ElementTree.register_namespace("", _SVG[1:-1])
    data = ElementTree.tostring(root, encoding="utf-8")
    checked_svg(data)
    return data


def _render_raster(pdf, target, format_name, dpi):
    from pypdfium2 import PdfDocument

    with PdfDocument(pdf) as document:
        with closing(document[0]) as page, closing(page.render(scale=dpi / 72)) as bitmap:
            with bitmap.to_pil() as image:
                options = {"compression": "tiff_lzw"} if format_name == "tiff" else {}
                image.save(target, format=format_name.upper(), dpi=(dpi, dpi), **options)


def _write_plot(target, svg, format_name, width_mm, dpi, outline_text=False):
    if not isinstance(svg, str) or not isinstance(format_name, str) or format_name not in _EXTENSIONS:
        raise ValueError("plot_export")
    data = svg.encode("utf-8")
    root = checked_svg(data)
    if type(outline_text) is not bool or (outline_text and format_name != "svg"):
        raise ValueError("outline_text")
    if outline_text:
        data = _outline_svg_text(root)
    raster = format_name in {"tiff", "png"}
    if format_name != "svg":
        if width_mm not in (90, 180) or (raster and dpi not in (300, 500, 600, 1000)):
            raise ValueError("plot_export_dimensions")
        try:
            origin_x, origin_y, width, height = map(float, root.get("viewBox", "").split())
        except ValueError as error:
            raise ImportCommandError("PLOT_EXPORT_DIMENSIONS", "Не удалось определить границы экспортируемых панелей.") from error
        if origin_x != 0 or origin_y != 0 or not (isfinite(width) and isfinite(height) and width > 0 and height > 0):
            raise ImportCommandError("PLOT_EXPORT_DIMENSIONS", "Не удалось определить границы экспортируемых панелей.")
        points = width_mm * 72 / 25.4
        size = (points, points * (height / width))
        if not isfinite(size[1]) or size[1] > 14_400 or (raster and ceil(points * dpi / 72) * ceil(size[1] * dpi / 72) > 45_000_000):
            raise ImportCommandError("PLOT_EXPORT_TOO_LARGE", "Фигура слишком велика. Уменьшите число панелей, ширину или dpi.")
        data = _render_pdf(root, size)
    if raster:
        _render_raster(data, target, format_name, dpi)
    else:
        target.write(data)


def render_plot(svg, format_name, width_mm=None, dpi=None):
    target = BytesIO()
    _write_plot(target, svg, format_name, width_mm, dpi)
    return target.getvalue()


def export_plot(svg, format_name, output_path, width_mm=None, dpi=None, outline_text=False):
    if not isinstance(format_name, str) or format_name not in _EXTENSIONS:
        raise ValueError("plot_export")
    if not isinstance(output_path, str) or Path(output_path).suffix.lower() not in _EXTENSIONS[format_name]:
        raise ImportCommandError("PLOT_EXPORT_EXTENSION", "Расширение файла должно совпадать с выбранным форматом.")
    destination = Path(output_path)
    temporary = None
    try:
        if destination.exists():
            raise FileExistsError(destination)
        with NamedTemporaryFile(dir=destination.parent, suffix=".plot.tmp", delete=False) as stream:
            temporary = Path(stream.name)
            _write_plot(stream, svg, format_name, width_mm, dpi, outline_text)
        digest = sha256()
        with temporary.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        _publish_new_file(temporary, destination)
    except FileExistsError as error:
        raise ImportCommandError("EXPORT_FILE_EXISTS", "Файл уже существует. Выберите другое имя.") from error
    except ImportCommandError:
        raise
    except (OSError, RuntimeError, TypeError, AttributeError, ImportError) as error:
        raise ImportCommandError("EXPORT_FAILED", "Не удалось сохранить графики в выбранном формате.") from error
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return {"output_path": str(destination), "sha256": digest.hexdigest()}
