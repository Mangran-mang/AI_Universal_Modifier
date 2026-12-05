"""生成应用图标（assets/app.ico 与 assets/app.png）。

用代码画而不是塞一个二进制文件，方便以后调整配色或形状。
图形含义：上方三条长短不一的横线代表"一组数值"，
下方一条滑轨加圆点代表"把数值调到想要的位置"。

用法::

    python tools/make_icon.py
"""

from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets"
CANVAS = 1024
ICO_SIZES = (16, 24, 32, 48, 64, 128, 256)

TOP_COLOR = (79, 70, 229)
BOTTOM_COLOR = (124, 58, 237)
KNOB_INNER = (79, 70, 229)


def _gradient(size: int) -> Image.Image:
    """生成从主色到辅色的竖直渐变，返回图像。"""
    image = Image.new("RGB", (1, size))
    draw = ImageDraw.Draw(image)
    for y in range(size):
        ratio = y / max(1, size - 1)
        color = tuple(
            round(top + (bottom - top) * ratio)
            for top, bottom in zip(TOP_COLOR, BOTTOM_COLOR, strict=True)
        )
        draw.point((0, y), fill=color)
    return image.resize((size, size), Image.Resampling.BILINEAR)


def _rounded_mask(size: int, radius: int) -> Image.Image:
    """生成圆角矩形蒙版，返回灰度图像。"""
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, size - 1, size - 1), radius, fill=255)
    return mask


def render(canvas: int = CANVAS) -> Image.Image:
    """绘制图标主图，返回 RGBA 图像。"""
    scale = canvas / CANVAS
    background = _gradient(canvas).convert("RGBA")
    background.putalpha(_rounded_mask(canvas, round(220 * scale)))
    layer = Image.new("RGBA", (canvas, canvas), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)

    def box(x0: float, y0: float, x1: float, y1: float) -> tuple[float, ...]:
        """按比例换算坐标，返回像素坐标。"""
        return (x0 * scale, y0 * scale, x1 * scale, y1 * scale)

    # 三条数值行，长度递减，透明度递增
    for index, (right, alpha) in enumerate(((640, 110), (520, 140), (400, 170))):
        top = 250 + index * 96
        draw.rounded_rectangle(
            box(192, top, right, top + 46),
            radius=round(23 * scale),
            fill=(255, 255, 255, alpha),
        )

    # 滑轨
    draw.rounded_rectangle(
        box(192, 610, 832, 680),
        radius=round(35 * scale),
        fill=(255, 255, 255, 235),
    )
    # 滑轨上的位置点
    draw.ellipse(box(596, 566, 764, 724), fill=(255, 255, 255, 255))
    draw.ellipse(box(650, 620, 710, 680), fill=(*KNOB_INNER, 255))

    background.alpha_composite(layer)
    return background


def main() -> int:
    """生成 ico 与 png，返回退出码。"""
    ASSETS.mkdir(parents=True, exist_ok=True)
    master = render()
    icon_path = ASSETS / "app.ico"
    preview_path = ASSETS / "app.png"
    master.save(icon_path, format="ICO", sizes=[(size, size) for size in ICO_SIZES])
    master.resize((512, 512), Image.Resampling.LANCZOS).save(preview_path, format="PNG")
    print(f"已生成：{icon_path}（{icon_path.stat().st_size / 1024:.1f} KB）")
    print(f"已生成：{preview_path}（{preview_path.stat().st_size / 1024:.1f} KB）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
