#!/usr/bin/env python3
"""
crop_images.py — 从"长图"里抠出内嵌照片
思路：白底黑字的图文页里，照片是"成片的非白色区域"；文字笔画很细，成不了大片。
用法: crop_images.py <图片目录> <输出目录>
"""
import sys
from pathlib import Path
import numpy as np
from PIL import Image


def find_photo_boxes(im, grid=160, white_thr=238, min_fill=0.72, min_w=0.18, min_h=0.12):
    """返回原图坐标系下的候选矩形列表（按面积降序）"""
    W, H = im.size
    gh0 = max(40, int(grid * H / W))
    g = np.asarray(im.convert("RGB").resize((grid, gh0))).astype(np.int16)
    gh, gw = g.shape[0], g.shape[1]
    # 非白：任一通道明显低于白，或三通道差异大（彩色）
    mn = g.min(axis=2)
    mx = g.max(axis=2)
    non_white = (mn < white_thr - 8) | ((mx - mn) > 18)

    seen = np.zeros((gh, gw), dtype=bool)
    boxes = []
    for y in range(gh):
        for x in range(gw):
            if not non_white[y, x] or seen[y, x]:
                continue
            stack = [(x, y)]
            seen[y, x] = True
            x0 = x1 = x
            y0 = y1 = y
            cnt = 0
            while stack:
                cx, cy = stack.pop()
                cnt += 1
                x0, x1 = min(x0, cx), max(x1, cx)
                y0, y1 = min(y0, cy), max(y1, cy)
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    nx, ny = cx + dx, cy + dy
                    if 0 <= nx < gw and 0 <= ny < gh and non_white[ny, nx] and not seen[ny, nx]:
                        seen[ny, nx] = True
                        stack.append((nx, ny))
            rw, rh = x1 - x0 + 1, y1 - y0 + 1
            fill = cnt / (rw * rh)
            if rw / gw < min_w or rh / gh < min_h:
                continue          # 太窄/太矮（文字行）
            if fill < min_fill:
                continue          # 形状散（文字段）
            if rh / gh > 0.9:
                continue          # 整页（多半没找到真正的图）
            boxes.append((x0 / gw * W, y0 / gh * H, (x1 + 1) / gw * W, (y1 + 1) / gh * H, cnt))
    boxes.sort(key=lambda b: -(b[4]))
    return boxes[:3]


def main():
    src = Path(sys.argv[1]).expanduser()
    out = Path(sys.argv[2]).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    for f in sorted(src.glob("*.jpg")) + sorted(src.glob("*.png")):
        im = Image.open(f).convert("RGB")
        boxes = find_photo_boxes(im)
        for i, (x0, y0, x1, y1, _) in enumerate(boxes, 1):
            pad = 8
            crop = im.crop((max(0, int(x0 - pad)), max(0, int(y0 - pad)),
                            min(im.width, int(x1 + pad)), min(im.height, int(y1 + pad))))
            dst = out / f"{f.stem}_img{i}.jpg"
            crop.save(dst, "JPEG", quality=90, optimize=True)
        print(f"{f.name}: {len(boxes)} 张图")


if __name__ == "__main__":
    main()
