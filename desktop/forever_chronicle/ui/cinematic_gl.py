"""The cinematic mode's map drawn by the graphics card (OpenGL) in the window: the map view's viewport is a
QOpenGLWidget, and the costly parts are drawn natively there; everything else keeps drawing with QPainter, which Qt
sends to the graphics card too.

Drawn natively (2026-11-15, the replay at 10x stayed at 9-18 frames a second at 4K drawn by the processor):
- Map pictures (MapPicture): each a texture with mipmaps, kept while drawn (TextureCache). Qt's own texture cache
  holds 256 MB, less than a 4K view of the detailed map needs (a tile at 40 px a world unit is 6.6 MB, the base
  43 MB), so it uploaded the pictures again every frame.
- The route (RouteGL): every line of the range in one buffer on the graphics card, drawn whole each frame in four
  passes (glow, glow core, outlines, lines), each line a capsule (a quad with round ends) at screen width. Its style
  (old route, the trail's steps, the glow, moving dashes on flight paths, the corpse run's dots) is worked out per
  line from its age, so no cached pictures of the old route are needed. The window's multisampling smooths the
  edges, and the depth buffer keeps one polyline (a piece of the route, a step of the trail) from blending over
  itself where its lines meet, as QPainter draws a polyline: per piece one id (later pieces nearer), tested LESS,
  so a road walked twice still looks stronger.
- The time of day (multiplied onto the map) and the spirit world's grey (a pass over the finished picture).

The video export and the tests draw with QPainter on the processor as before (cinematic_fx.RouteItem's layers).
FC_GL=0 turns this off; so does a missing numpy or an OpenGL older than 3.3.
"""

from __future__ import annotations

import math
import os
from contextlib import contextmanager

from PySide6.QtCore import QRectF
from PySide6.QtGui import (QColor, QGuiApplication, QImage, QOffscreenSurface, QOpenGLContext, QPaintEngine, QPaintEvent,
                           QPainter, QSurfaceFormat, QVector2D, QVector3D, QVector4D)
from PySide6.QtWidgets import QGraphicsItem

try:
    import numpy as np
except ImportError:                                 # (optional for the app; without it the processor draws)
    np = None

SAMPLES = int(os.environ.get("FC_GL_SAMPLES", "8"))               # multisampling of the map view (smooth route edges)
TEXTURE_BUDGET = 900 << 20 # bytes of map textures kept; beyond it the least recently drawn go first ...
TEXTURE_IDLE = 600         # ... and any not drawn for this many frames
MIP_BIAS = -0.5            # map pictures a little sharper than plain mipmapping (as crisp as QPainter's drawing)
# GL constants (PySide's functions take plain ints)
GL_TRIANGLES, GL_TRIANGLE_STRIP = 0x0004, 0x0005
GL_FLOAT = 0x1406
GL_BLEND, GL_DEPTH_TEST, GL_CULL_FACE, GL_SCISSOR_TEST, GL_STENCIL_TEST = 0x0BE2, 0x0B71, 0x0B44, 0x0C11, 0x0B90
GL_LESS = 0x0201
GL_ZERO, GL_ONE, GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA, GL_DST_COLOR = 0, 1, 0x0302, 0x0303, 0x0306
GL_DEPTH_BUFFER_BIT, GL_COLOR_BUFFER_BIT = 0x0100, 0x4000
GL_TEXTURE0, GL_TEXTURE_2D = 0x84C0, 0x0DE1
GL_READ_FRAMEBUFFER, GL_DRAW_FRAMEBUFFER, GL_NEAREST = 0x8CA8, 0x8CA9, 0x2600

_available: bool | None = None


def available() -> bool:
    """True where the window's map can be drawn by the graphics card (checked once)."""
    global _available
    if _available is None:
        _available = _probe()
    return _available


def _probe() -> bool:
    if os.environ.get("FC_GL", "1") == "0" or np is None:
        return False
    if QGuiApplication.platformName() in ("offscreen", "minimal"):
        return False
    try:
        context = QOpenGLContext()
        if not context.create():
            return False
        surface = QOffscreenSurface()
        surface.create()
        if not context.makeCurrent(surface):
            return False
        version = context.format().version()
        context.doneCurrent()
        return tuple(version) >= (3, 3) and not context.isOpenGLES()
    except Exception:
        return False


def surface_format() -> QSurfaceFormat:
    fmt = QSurfaceFormat()
    fmt.setSamples(SAMPLES)
    fmt.setDepthBufferSize(24)
    fmt.setStencilBufferSize(8)
    fmt.setSwapInterval(1)
    return fmt


def on_gpu(painter: QPainter) -> bool:
    """True while painter draws through OpenGL (the window's map view)."""
    engine = painter.paintEngine()
    return engine is not None and engine.type() == QPaintEngine.Type.OpenGL2


# -- per-context resources ----------------------------------------------------------------------------------

_VERTEX_HEAD = "#version 330\n"

PICTURE_VS = _VERTEX_HEAD + """
layout(location = 0) in vec2 a_corner;
uniform vec3 u_row0, u_row1;        // item -> device px
uniform vec2 u_size;                // device px of the target
uniform vec4 u_rect;                // the picture's rectangle (item coordinates)
out vec2 v_uv;
void main() {
    vec2 p = u_rect.xy + a_corner * u_rect.zw;
    vec2 d = vec2(dot(u_row0, vec3(p, 1.0)), dot(u_row1, vec3(p, 1.0)));
    gl_Position = vec4(d.x / u_size.x * 2.0 - 1.0, 1.0 - d.y / u_size.y * 2.0, 0.0, 1.0);
    v_uv = a_corner;
}
"""

PICTURE_FS = """#version 330
in vec2 v_uv;
uniform sampler2D u_texture;
uniform float u_opacity;
out vec4 o_color;
void main() {
    vec4 c = texture(u_texture, v_uv);
    o_color = vec4(c.rgb * c.a, c.a) * u_opacity;     // premultiplied
}
"""

FILL_VS = _VERTEX_HEAD + """
layout(location = 0) in vec2 a_corner;
out vec2 v_uv;
void main() {
    gl_Position = vec4(a_corner * 2.0 - 1.0, 0.0, 1.0);
    v_uv = a_corner;
}
"""

FILL_FS = """#version 330
uniform vec4 u_color;
out vec4 o_color;
void main() { o_color = u_color; }
"""

# The spirit world: as QGraphicsColorizeEffect (Qt's colorize filter): grey (qGray's weights), screened with the tint,
# mixed with the picture by strength.
GREY_FS = """#version 330
in vec2 v_uv;
uniform sampler2D u_texture;
uniform vec3 u_tint;
uniform float u_strength;
out vec4 o_color;
void main() {
    vec4 c = texture(u_texture, v_uv);
    float g = dot(c.rgb, vec3(11.0, 16.0, 5.0) / 32.0);
    vec3 screened = vec3(g) + u_tint - vec3(g) * u_tint;
    o_color = vec4(mix(c.rgb, screened, u_strength), 1.0);
}
"""

ROUTE_VS = _VERTEX_HEAD + """
layout(location = 0) in vec3 a_corner;   // x: 0 at the line's start, 1 at its end; y, z: offset along / across
layout(location = 1) in vec4 a_line;     // start x, y, end x, y (scene)
layout(location = 2) in vec4 a_info;     // end time (relative), distance from its piece's start to the line's
                                         // start (scene), piece id, flags (1 flight path, 2 corpse run)
layout(location = 3) in vec4 a_color;
uniform vec3 u_row0, u_row1;             // scene -> device px
uniform vec2 u_size;
uniform float u_scale;                   // device px per scene unit
uniform int u_pass;                      // 0 glow, 1 glow core, 2 outlines, 3 lines
uniform float u_t, u_trail, u_glow, u_phase;
uniform vec4 u_outline;                  // the trail's outline colour
out vec4 v_color;
out float v_along, v_across, v_half;
out vec3 v_dash;                         // dash, gap (pen widths; dash 0: solid), offset
void main() {
    float age = u_t - a_info.x;
    float flags = a_info.w;
    bool taxi = mod(flags, 2.0) >= 1.0;
    bool ghost = flags >= 2.0;
    bool trail = age < u_trail;
    float step = min(7.0, floor(age / u_trail * 8.0));
    float k = 1.0 - (step + 0.5) / 8.0;
    float width;
    float alpha;
    vec3 rgb = a_color.rgb;
    float sub = trail ? 1.0 + step : 0.0;
    v_dash = vec3(0.0);
    if (u_pass < 2) {
        float g = min(3.0, floor(age / u_glow * 4.0));
        float kg = 1.0 - g / 4.0;
        width = u_pass == 0 ? 18.0 : 10.0;
        alpha = floor((u_pass == 0 ? 26.0 : 46.0) * kg);
        sub = g;
    } else if (u_pass == 2) {
        if (trail) { width = 5.0 + 3.0 * k; alpha = floor(90.0 + 120.0 * k); rgb = u_outline.rgb; }
        else { width = 5.0; alpha = 90.0; rgb = vec3(0.0); }
    } else {
        if (trail) { width = 3.0 + 1.8 * k; alpha = floor(130.0 + 125.0 * k); }
        else { width = 3.0; alpha = 120.0; }
        if (taxi) {
            float offset = trail ? 3.8 - mod(u_phase, 3.8) : 0.0;
            v_dash = vec3(2.2, 1.6, offset);
        } else if (ghost) {
            v_dash = vec3(0.1, 2.2, 0.0);
        }
    }
    v_color = vec4(rgb, alpha / 255.0);
    float half_w = width * 0.5;
    vec2 p0 = vec2(dot(u_row0, vec3(a_line.xy, 1.0)), dot(u_row1, vec3(a_line.xy, 1.0)));
    vec2 p1 = vec2(dot(u_row0, vec3(a_line.zw, 1.0)), dot(u_row1, vec3(a_line.zw, 1.0)));
    vec2 d = p1 - p0;
    float len = length(d);
    vec2 dir = len > 1e-6 ? d / len : vec2(1.0, 0.0);
    vec2 nrm = vec2(-dir.y, dir.x);
    vec2 p = mix(p0, p1, a_corner.x) + (dir * a_corner.y + nrm * a_corner.z) * half_w;
    v_along = a_info.y * u_scale + a_corner.x * len + a_corner.y * half_w;
    v_across = a_corner.z * half_w;
    v_half = half_w;
    float id = float(u_pass) * 1048576.0 + a_info.z * 16.0 + sub + 1.0;
    float depth = 1.0 - id / 8388608.0;
    gl_Position = vec4(p.x / u_size.x * 2.0 - 1.0, 1.0 - p.y / u_size.y * 2.0, depth * 2.0 - 1.0, 1.0);
}
"""

ROUTE_FS = """#version 330
in vec4 v_color;
in float v_along, v_across, v_half;
in vec3 v_dash;
out vec4 o_color;
void main() {
    float a = v_color.a;
    if (v_dash.x > 0.0) {                // dashes and dots with round ends, as QPainter's round-capped dash pattern
        float w = 2.0 * v_half;
        float period = v_dash.x + v_dash.y;
        float m = mod(v_along / w + v_dash.z, period);
        float off = m <= v_dash.x ? 0.0 : min(m - v_dash.x, period - m);
        if (off > 0.0) {
            float r = length(vec2(off * w, v_across));
            a *= clamp(v_half + 0.5 - r, 0.0, 1.0);
            if (a <= 0.002) discard;
        }
    }
    o_color = vec4(v_color.rgb * a, a);
}
"""


def _capsule() -> list[float]:
    """The template of one line: a quad and a half disc at each end (4 slices), as triangles of (x, along, across)."""
    arc = 4
    tris: list[tuple] = [((0, 0, -1), (1, 0, -1), (1, 0, 1)), ((0, 0, -1), (1, 0, 1), (0, 0, 1))]
    for end, start, sign in ((0, 90, 1), (1, -90, 1)):
        pts = []
        for i in range(arc + 1):
            a = math.radians(start + 180 * i / arc)
            pts.append((end, round(math.cos(a), 6), round(math.sin(a), 6)))
        for i in range(arc):
            tris.append(((end, 0, 0), pts[i], pts[i + 1]))
    return [c for tri in tris for v in tri for c in v]


CAPSULE = _capsule()
CAPSULE_VERTICES = len(CAPSULE) // 3
LINE_FLOATS = 12           # per line: a_line (4), a_info (4), a_color (4)


class _Resources:
    """Programs, buffers and textures of one OpenGL context (the window's map view)."""

    def __init__(self, context: QOpenGLContext):
        from PySide6.QtOpenGL import QOpenGLBuffer, QOpenGLShader, QOpenGLShaderProgram, QOpenGLVertexArrayObject
        self.context = context
        self.gl = context.extraFunctions()
        self.frame = 0

        def program(vs: str, fs: str) -> QOpenGLShaderProgram:
            p = QOpenGLShaderProgram()
            if not (p.addShaderFromSourceCode(QOpenGLShader.ShaderTypeBit.Vertex, vs)
                    and p.addShaderFromSourceCode(QOpenGLShader.ShaderTypeBit.Fragment, fs) and p.link()):
                raise RuntimeError(p.log())
            return p

        self.picture = program(PICTURE_VS, PICTURE_FS)
        self.fill = program(FILL_VS, FILL_FS)
        self.grey = program(FILL_VS, GREY_FS)
        self.route = program(ROUTE_VS, ROUTE_FS)
        self.quad = QOpenGLBuffer(QOpenGLBuffer.Type.VertexBuffer)
        self.quad.create()
        self.quad.bind()
        data = np.array([0, 0, 1, 0, 0, 1, 1, 1], np.float32).tobytes()
        self.quad.allocate(data, len(data))
        self.quad.release()
        self.capsule = QOpenGLBuffer(QOpenGLBuffer.Type.VertexBuffer)
        self.capsule.create()
        self.capsule.bind()
        data = np.array(CAPSULE, np.float32).tobytes()
        self.capsule.allocate(data, len(data))
        self.capsule.release()
        self.quad_vao = QOpenGLVertexArrayObject()
        self.quad_vao.create()
        self.quad_vao.bind()
        self.quad.bind()
        self.gl.glEnableVertexAttribArray(0)
        self.picture.setAttributeBuffer(0, GL_FLOAT, 0, 2, 0)    # (PySide's glVertexAttribPointer takes no offsets)
        self.quad.release()
        self.quad_vao.release()
        self.textures: dict[int, list] = {}         # image cacheKey -> [texture, last frame drawn, bytes]
        self.texture_bytes = 0
        self.grey_target = None                     # (QOpenGLFramebufferObject) the picture copied for the grey pass
        self.routes: dict[int, object] = {}         # id(RouteGL) -> its buffers in this context
        self.trash: list = []                       # buffers of routes let go, destroyed when next current

    def texture(self, image: QImage):
        from PySide6.QtOpenGL import QOpenGLTexture
        key = image.cacheKey()
        entry = self.textures.get(key)
        if entry is None:
            if image.format() != QImage.Format.Format_RGBA8888:
                image = image.convertToFormat(QImage.Format.Format_RGBA8888)
            texture = QOpenGLTexture(image, QOpenGLTexture.MipMapGeneration.GenerateMipMaps)
            texture.setMinMagFilters(QOpenGLTexture.Filter.LinearMipMapLinear, QOpenGLTexture.Filter.Linear)
            texture.setWrapMode(QOpenGLTexture.WrapMode.ClampToEdge)
            texture.setLevelofDetailBias(MIP_BIAS)
            size = image.width() * image.height() * 4 * 4 // 3
            entry = self.textures[key] = [texture, self.frame, size]
            self.texture_bytes += size
        entry[1] = self.frame
        return entry[0]

    def new_frame(self) -> None:
        """Lets go of textures not drawn for a while, and of the least recently drawn over the budget."""
        self.frame += 1
        while self.trash:
            self.trash.pop().destroy()
        if self.frame % 30:
            return
        old = [(e[1], k) for k, e in self.textures.items() if self.frame - e[1] > TEXTURE_IDLE]
        if self.texture_bytes > TEXTURE_BUDGET:
            old = sorted((e[1], k) for k, e in self.textures.items() if self.frame - e[1] > 2)
        for _, key in old:
            if self.texture_bytes <= TEXTURE_BUDGET and self.frame - self.textures[key][1] <= TEXTURE_IDLE:
                break
            texture, _, size = self.textures.pop(key)
            texture.destroy()
            self.texture_bytes -= size

    def release(self) -> None:
        for texture, _, _ in self.textures.values():
            texture.destroy()
        self.textures.clear()
        for buffers in list(self.routes.values()) + self.trash:
            buffers.destroy()
        self.routes.clear()
        self.trash.clear()
        self.grey_target = None


_resources: dict[int, _Resources] = {}


def resources() -> _Resources | None:
    """The current context's resources (made on first use; None if they cannot be)."""
    context = QOpenGLContext.currentContext()
    if context is None:
        return None
    key = id(context)
    found = _resources.get(key)
    if found is None:
        try:
            found = _resources[key] = _Resources(context)
        except Exception:
            return None

        def gone(key=key) -> None:
            res = _resources.pop(key, None)
            if res is not None and QOpenGLContext.currentContext() is not None:
                res.release()

        context.aboutToBeDestroyed.connect(gone)
    return found


@contextmanager
def native(painter: QPainter):
    """OpenGL calls between QPainter's (yields the resources; None if there are none)."""
    painter.beginNativePainting()
    try:
        yield resources()
    finally:
        painter.endNativePainting()


def _device(painter: QPainter, transform=None) -> tuple[QVector3D, QVector3D, QVector2D, float]:
    """(rows of the item -> device px transform, device size, device px per item unit)."""
    t = transform if transform is not None else painter.combinedTransform()
    dpr = painter.device().devicePixelRatioF()
    view = painter.viewport()
    row0 = QVector3D(t.m11() * dpr, t.m21() * dpr, t.dx() * dpr)
    row1 = QVector3D(t.m12() * dpr, t.m22() * dpr, t.dy() * dpr)
    size = QVector2D(view.width() * dpr, view.height() * dpr)
    return row0, row1, size, math.hypot(t.m11(), t.m12()) * dpr


# -- map pictures -------------------------------------------------------------------------------------------

def gpu_image(image: QImage) -> QImage:
    """A picture as the graphics card takes it (converted in a worker thread, so uploading it does not)."""
    return image.convertToFormat(QImage.Format.Format_RGBA8888)


class MapPicture(QGraphicsItem):
    """A picture of the map (QGraphicsPixmapItem's place on the graphics card): a texture with mipmaps, drawn
    smooth. Position, scale, opacity and visibility as any item."""

    def __init__(self, image: QImage):
        super().__init__()
        self.image = image if image.format() == QImage.Format.Format_RGBA8888 else gpu_image(image)
        self.rect = QRectF(0, 0, image.width(), image.height())

    def boundingRect(self) -> QRectF:
        return self.rect

    def paint(self, painter: QPainter, option, widget=None) -> None:
        if not on_gpu(painter):
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            painter.drawImage(self.rect, self.image)
            return
        row0, row1, size, _ = _device(painter)
        opacity = painter.opacity()
        with native(painter) as res:
            if res is None:
                return
            gl = res.gl
            texture = res.texture(self.image)
            gl.glEnable(GL_BLEND)
            gl.glBlendFunc(GL_ONE, GL_ONE_MINUS_SRC_ALPHA)
            p = res.picture
            p.bind()
            p.setUniformValue("u_row0", row0)
            p.setUniformValue("u_row1", row1)
            p.setUniformValue("u_size", size)
            p.setUniformValue("u_rect", QVector4D(self.rect.x(), self.rect.y(), self.rect.width(), self.rect.height()))
            p.setUniformValue1f("u_opacity", opacity)
            p.setUniformValue1i("u_texture", 0)
            gl.glActiveTexture(GL_TEXTURE0)
            texture.bind()
            res.quad_vao.bind()
            gl.glDrawArrays(GL_TRIANGLE_STRIP, 0, 4)
            res.quad_vao.release()
            texture.release()
            p.release()


def multiply(painter: QPainter, color: QColor) -> None:
    """The whole target multiplied by color (the time of day over the map)."""
    with native(painter) as res:
        if res is None:
            return
        gl = res.gl
        gl.glEnable(GL_BLEND)
        gl.glBlendFunc(GL_DST_COLOR, GL_ZERO)
        p = res.fill
        p.bind()
        p.setUniformValue("u_color", QVector4D(color.redF(), color.greenF(), color.blueF(), 1.0))
        res.quad_vao.bind()
        gl.glDrawArrays(GL_TRIANGLE_STRIP, 0, 4)
        res.quad_vao.release()
        p.release()


def grey(painter: QPainter, framebuffer: int, tint: QColor, strength: float) -> None:
    """The finished picture drained of colour (the spirit world): copied out of the view's framebuffer, drawn back
    grey."""
    from PySide6.QtOpenGL import QOpenGLFramebufferObject
    dpr = painter.device().devicePixelRatioF()
    view = painter.viewport()
    w, h = round(view.width() * dpr), round(view.height() * dpr)
    with native(painter) as res:
        if res is None or w <= 0 or h <= 0:
            return
        gl = res.gl
        target = res.grey_target
        if target is None or target.width() != w or target.height() != h:
            target = res.grey_target = QOpenGLFramebufferObject(w, h)
        gl.glBindFramebuffer(GL_READ_FRAMEBUFFER, framebuffer)
        gl.glBindFramebuffer(GL_DRAW_FRAMEBUFFER, target.handle())
        gl.glBlitFramebuffer(0, 0, w, h, 0, 0, w, h, GL_COLOR_BUFFER_BIT, GL_NEAREST)
        gl.glBindFramebuffer(GL_READ_FRAMEBUFFER, framebuffer)
        gl.glBindFramebuffer(GL_DRAW_FRAMEBUFFER, framebuffer)
        gl.glDisable(GL_BLEND)
        p = res.grey
        p.bind()
        p.setUniformValue("u_tint", QVector3D(tint.redF(), tint.greenF(), tint.blueF()))
        p.setUniformValue1f("u_strength", strength)
        p.setUniformValue1i("u_texture", 0)
        gl.glActiveTexture(GL_TEXTURE0)
        gl.glBindTexture(GL_TEXTURE_2D, target.texture())
        res.quad_vao.bind()
        gl.glDrawArrays(GL_TRIANGLE_STRIP, 0, 4)
        res.quad_vao.release()
        gl.glBindTexture(GL_TEXTURE_2D, 0)
        p.release()


# -- route --------------------------------------------------------------------------------------------------

class _RouteBuffers:
    """A RouteGL's lines in one context: the lines (static), the lines up to the marker (a few, each frame)."""

    HEADS = 8

    def __init__(self, res: _Resources, lines: bytes):
        from PySide6.QtOpenGL import QOpenGLBuffer, QOpenGLVertexArrayObject
        self.lines = QOpenGLBuffer(QOpenGLBuffer.Type.VertexBuffer)
        self.lines.create()
        self.lines.bind()
        self.lines.allocate(lines, max(4, len(lines)))
        self.lines.release()
        self.heads = QOpenGLBuffer(QOpenGLBuffer.Type.VertexBuffer)
        self.heads.setUsagePattern(QOpenGLBuffer.UsagePattern.DynamicDraw)
        self.heads.create()
        self.heads.bind()
        self.heads.allocate(self.HEADS * LINE_FLOATS * 4)
        self.heads.release()
        self.vao = QOpenGLVertexArrayObject()
        self.vao.create()
        self.vao.bind()
        gl = res.gl
        res.capsule.bind()
        gl.glEnableVertexAttribArray(0)
        res.route.setAttributeBuffer(0, GL_FLOAT, 0, 3, 0)
        res.capsule.release()
        for loc in (1, 2, 3):
            gl.glEnableVertexAttribArray(loc)
            gl.glVertexAttribDivisor(loc, 1)
        self.vao.release()
        self.bound: tuple | None = None             # (buffer, first line) the instance attributes point at

    def point_at(self, program, buffer, first: int) -> None:
        if self.bound == (id(buffer), first):
            return
        buffer.bind()
        stride = LINE_FLOATS * 4
        base = first * stride
        for loc, offset in ((1, 0), (2, 16), (3, 32)):
            program.setAttributeBuffer(loc, GL_FLOAT, base + offset, 4, stride)
        buffer.release()
        self.bound = (id(buffer), first)

    def destroy(self) -> None:
        self.vao.destroy()
        self.lines.destroy()
        self.heads.destroy()


class RouteGL:
    """The route of a RouteItem (its segments, pieces and colours) as lines for the graphics card, sorted by the
    time they end: the lines drawn by time t are the first count(t)."""

    def __init__(self, segs, pieces, ghost: QColor, outline: QColor, trail: float, glow: float):
        self.trail, self.glow = trail, glow
        self.outline = outline
        rows, keys, self.seg_rows = [], [], []
        ghost_rgb = ghost.rgb()
        for k, (times, pts, taxi, _runs, line_colors) in enumerate(segs):
            xy = np.array([(p.x(), p.y()) for p in pts], np.float64).reshape(-1, 2)
            ts = np.asarray(times, np.float64)
            seg_rows = np.full(len(pts), -1, np.int64)
            self.seg_rows.append(seg_rows)
            for n, (first, last, color, _box) in enumerate(pieces[k][0]):
                if last <= first:
                    continue
                a, b = xy[first:last], xy[first + 1:last + 1]
                length = np.hypot(*(b - a).T)
                dist0 = np.concatenate(([0.0], np.cumsum(length)[:-1]))
                flags = (1 if taxi else 0) + (2 if color.rgb() == ghost_rgb else 0)
                block = np.empty((last - first, 13), np.float64)
                block[:, 0:2], block[:, 2:4] = a, b
                block[:, 4] = ts[first + 1:last + 1]
                block[:, 5] = dist0
                block[:, 6] = len(keys)
                block[:, 7] = flags
                block[:, 8:12] = (color.redF(), color.greenF(), color.blueF(), 1.0)
                block[:, 12] = np.arange(first + 1, last + 1)    # the line's end point (seg_rows)
                rows.append((k, first, block))
                keys.append((k, n))
        if rows:
            table = np.concatenate([b for _, _, b in rows])
            seg_of = np.concatenate([np.full(len(b), k, np.int64) for k, _, b in rows])
        else:
            table = np.zeros((0, 13), np.float64)
            seg_of = np.zeros(0, np.int64)
        order = np.argsort(table[:, 4], kind="stable")
        table, seg_of = table[order], seg_of[order]
        # Piece ids in the order they are drawn (later pieces nearer, see the depth test).
        _, first_seen = np.unique(table[:, 6], return_index=True)
        rank = np.empty(len(first_seen), np.int64)
        rank[np.argsort(first_seen)] = np.arange(len(first_seen))
        if len(table):
            table[:, 6] = rank[table[:, 6].astype(np.int64)]
        for row, (k, i) in enumerate(zip(seg_of, table[:, 12].astype(np.int64))):
            self.seg_rows[k][i] = row
        self.t0 = float(table[0, 4]) if len(table) else 0.0
        self.times = table[:, 4].copy()
        out = table[:, :12].astype(np.float32)
        out[:, 4] = (table[:, 4] - self.t0).astype(np.float32)
        self.table = out
        self.data = out.tobytes()
        self.count = len(out)

    def drawn(self, t: float) -> int:
        return int(np.searchsorted(self.times, t, "right"))

    def head(self, k: int, n: int, start, head, t: float):
        """The line from point n-1 of segment k to the marker (head), as a row (None if there is none)."""
        row = self.seg_rows[k][n] if n < len(self.seg_rows[k]) else -1
        if row < 0:
            return None
        line = self.table[row].copy()
        line[0:4] = (start.x(), start.y(), head.x(), head.y())
        line[4] = t - self.t0
        return line

    def draw(self, painter: QPainter, t: float, heads: list, phase: float) -> None:
        count = self.drawn(t)
        glow_from = int(np.searchsorted(self.times, t - self.glow, "right"))
        heads = heads[:_RouteBuffers.HEADS]
        if count == 0 and not heads:
            return
        row0, row1, size, scale = _device(painter)
        with native(painter) as res:
            if res is None:
                return
            gl = res.gl
            buffers = res.routes.get(id(self))
            if buffers is None:
                buffers = res.routes[id(self)] = _RouteBuffers(res, self.data)
            if heads:
                data = np.array(heads, np.float32).tobytes()
                buffers.heads.bind()
                buffers.heads.write(0, data, len(data))
                buffers.heads.release()
            p = res.route
            p.bind()
            p.setUniformValue("u_row0", row0)
            p.setUniformValue("u_row1", row1)
            p.setUniformValue("u_size", size)
            p.setUniformValue1f("u_scale", scale)
            p.setUniformValue1f("u_t", t - self.t0)
            p.setUniformValue1f("u_trail", self.trail)
            p.setUniformValue1f("u_glow", self.glow)
            p.setUniformValue1f("u_phase", phase)
            o = self.outline
            p.setUniformValue("u_outline", QVector4D(o.redF(), o.greenF(), o.blueF(), 1.0))
            gl.glDisable(GL_CULL_FACE)
            gl.glEnable(GL_DEPTH_TEST)
            gl.glDepthFunc(GL_LESS)
            gl.glDepthMask(True)
            gl.glClear(GL_DEPTH_BUFFER_BIT)
            gl.glEnable(GL_BLEND)
            buffers.vao.bind()
            for pass_ in range(4):
                p.setUniformValue1i("u_pass", pass_)
                gl.glBlendFunc(GL_ONE, GL_ONE if pass_ < 2 else GL_ONE_MINUS_SRC_ALPHA)
                first = glow_from if pass_ < 2 else 0
                if count > first:
                    buffers.point_at(p, buffers.lines, first)
                    gl.glDrawArraysInstanced(GL_TRIANGLES, 0, CAPSULE_VERTICES, count - first)
                if heads:
                    buffers.point_at(p, buffers.heads, 0)
                    gl.glDrawArraysInstanced(GL_TRIANGLES, 0, CAPSULE_VERTICES, len(heads))
            buffers.vao.release()
            gl.glDisable(GL_DEPTH_TEST)
            gl.glBlendFunc(GL_ONE, GL_ONE_MINUS_SRC_ALPHA)
            p.release()

    def forget(self) -> None:
        """Lets go of its buffers (destroyed at the next frame, when the view's context is current)."""
        for res in _resources.values():
            buffers = res.routes.pop(id(self), None)
            if buffers is not None:
                res.trash.append(buffers)


def new_frame(painter: QPainter) -> None:
    """Called once a frame before the map is drawn: tidies the context's textures and buffers."""
    with native(painter) as res:
        if res is not None:
            res.new_frame()


def viewport(view):
    """The OpenGL viewport for a QGraphicsView. The view paints it through its own paint events; grabbing it
    (grab_view) draws the view once more into it, since grabFramebuffer only runs paintGL."""
    from PySide6.QtOpenGLWidgets import QOpenGLWidget

    class _Viewport(QOpenGLWidget):
        def __init__(self):
            super().__init__()
            self.grabbing = False
            self.setFormat(surface_format())

        def paintGL(self) -> None:
            if self.grabbing:                       # (QGraphicsView.render crashes in PySide on the items' options)
                view.paintEvent(QPaintEvent(self.rect()))

    return _Viewport()


def grab_view(view) -> QImage:
    """What an OpenGL view shows now."""
    port = view.viewport()
    port.grabbing = True
    try:
        return port.grabFramebuffer()
    finally:
        port.grabbing = False
