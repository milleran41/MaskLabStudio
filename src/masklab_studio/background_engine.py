from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from math import sqrt
from typing import Iterable, Tuple

from PIL import Image, ImageFilter


Color = Tuple[int, int, int]


@dataclass(frozen=True)
class EngineResult:
    image: Image.Image
    engine_name: str


def rembg_available() -> bool:
    try:
        import rembg  # noqa: F401
    except Exception:
        return False
    return True


def remove_background(image: Image.Image, tolerance: int, softness: int) -> EngineResult:
    if rembg_available():
        try:
            return EngineResult(_remove_with_rembg(image), "rembg")
        except Exception:
            pass
    return EngineResult(_remove_by_border_color(image, tolerance, softness), "fast-border")


def _remove_with_rembg(image: Image.Image) -> Image.Image:
    from rembg import remove

    source = image.convert("RGBA")
    output = remove(source)
    if isinstance(output, Image.Image):
        return output.convert("RGBA")
    return Image.open(output).convert("RGBA")


def _remove_by_border_color(image: Image.Image, tolerance: int, softness: int) -> Image.Image:
    source = image.convert("RGBA")
    width, height = source.size
    if width == 0 or height == 0:
        return source

    pixels = source.load()
    bg_color = _estimate_background_color(source)
    remove_mask = Image.new("L", source.size, 0)
    mask_pixels = remove_mask.load()
    visited = bytearray(width * height)
    queue: deque[tuple[int, int]] = deque()

    for x in range(width):
        _seed_if_background(x, 0, width, pixels, mask_pixels, visited, queue, bg_color, tolerance)
        _seed_if_background(
            x, height - 1, width, pixels, mask_pixels, visited, queue, bg_color, tolerance
        )
    for y in range(height):
        _seed_if_background(0, y, width, pixels, mask_pixels, visited, queue, bg_color, tolerance)
        _seed_if_background(
            width - 1, y, width, pixels, mask_pixels, visited, queue, bg_color, tolerance
        )

    while queue:
        x, y = queue.popleft()
        current = pixels[x, y][:3]
        for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
            if nx < 0 or ny < 0 or nx >= width or ny >= height:
                continue
            index = ny * width + nx
            if visited[index]:
                continue
            visited[index] = 1
            neighbor = pixels[nx, ny][:3]
            if _is_background(neighbor, current, bg_color, tolerance):
                mask_pixels[nx, ny] = 255
                queue.append((nx, ny))

    if softness > 0:
        remove_mask = remove_mask.filter(ImageFilter.GaussianBlur(radius=max(1, softness)))

    alpha = Image.new("L", source.size, 255)
    alpha_pixels = alpha.load()
    mask_pixels = remove_mask.load()
    for y in range(height):
        for x in range(width):
            alpha_pixels[x, y] = max(0, 255 - mask_pixels[x, y])

    result = source.copy()
    result.putalpha(alpha)
    return result


def _seed_if_background(
    x: int,
    y: int,
    width: int,
    pixels,
    mask_pixels,
    visited: bytearray,
    queue: deque[tuple[int, int]],
    bg_color: Color,
    tolerance: int,
) -> None:
    index = y * width + x
    if visited[index]:
        return
    visited[index] = 1
    if _color_distance(pixels[x, y][:3], bg_color) <= tolerance:
        mask_pixels[x, y] = 255
        queue.append((x, y))


def _is_background(color: Color, previous: Color, bg_color: Color, tolerance: int) -> bool:
    bg_distance = _color_distance(color, bg_color)
    local_distance = _color_distance(color, previous)
    return bg_distance <= tolerance or (bg_distance <= tolerance * 1.35 and local_distance <= tolerance * 0.55)


def _estimate_background_color(image: Image.Image) -> Color:
    width, height = image.size
    sample_size = max(2, min(width, height, 12))
    samples: list[Color] = []
    boxes = [
        (0, 0, sample_size, sample_size),
        (max(0, width - sample_size), 0, width, sample_size),
        (0, max(0, height - sample_size), sample_size, height),
        (max(0, width - sample_size), max(0, height - sample_size), width, height),
    ]
    pixels = image.load()
    for x1, y1, x2, y2 in boxes:
        for y in range(y1, y2):
            for x in range(x1, x2):
                samples.append(pixels[x, y][:3])
    return _median_color(samples)


def _median_color(colors: Iterable[Color]) -> Color:
    values = list(colors)
    if not values:
        return (255, 255, 255)
    channels = []
    for index in range(3):
        channel = sorted(color[index] for color in values)
        channels.append(channel[len(channel) // 2])
    return (channels[0], channels[1], channels[2])


def _color_distance(a: Color, b: Color) -> float:
    return sqrt(
        (int(a[0]) - int(b[0])) ** 2
        + (int(a[1]) - int(b[1])) ** 2
        + (int(a[2]) - int(b[2])) ** 2
    )

