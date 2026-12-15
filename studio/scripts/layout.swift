import Foundation
import Vision
import AppKit
import CoreGraphics

// 用法: layout <image> <outDir> <pageNo>
// 输出: <outDir>/page<N>.json（文本块 + 图片区域）+ <outDir>/p<N>_img<k>.jpg（抠出的插图）

let args = CommandLine.arguments
guard args.count >= 4 else {
    print("用法: layout <image> <outDir> <pageNo>")
    exit(1)
}
let path = args[1], outDir = args[2], pageNo = args[3]
try? FileManager.default.createDirectory(atPath: outDir, withIntermediateDirectories: true)

guard let img = NSImage(contentsOfFile: path),
      let cg = img.cgImage(forProposedRect: nil, context: nil, hints: nil) else {
    FileHandle.standardError.write("无法读取: \(path)\n".data(using: .utf8)!)
    exit(2)
}
let W = CGFloat(cg.width), H = CGFloat(cg.height)

let req = VNRecognizeTextRequest()
req.recognitionLevel = .accurate
req.recognitionLanguages = ["zh-Hans", "en-US"]
req.usesLanguageCorrection = true

let handler = VNImageRequestHandler(cgImage: cg, options: [:])
try? handler.perform([req])
let obs = req.results ?? []

// 文本块（Vision 坐标：原点左下，y 向上）
struct Block { let text: String; let x: CGFloat; let y: CGFloat; let w: CGFloat; let h: CGFloat; let conf: Float }
var blocks: [Block] = []
for o in obs {
    guard let c = o.topCandidates(1).first else { continue }
    let bb = o.boundingBox
    blocks.append(Block(text: c.string, x: bb.minX, y: 1 - bb.maxY, w: bb.width, h: bb.height, conf: c.confidence))
}

// 粗网格：标记文本覆盖的格子
let GW = 120, GH = 160
var grid = [Bool](repeating: false, count: GW * GH)
for b in blocks {
    let x0 = max(0, Int(b.x * CGFloat(GW)) - 1)
    let x1 = min(GW - 1, Int((b.x + b.w) * CGFloat(GW)) + 1)
    let y0 = max(0, Int(b.y * CGFloat(GH)) - 1)
    let y1 = min(GH - 1, Int((b.y + b.h) * CGFloat(GH)) + 1)
    if x1 < x0 || y1 < y0 { continue }
    for gy in y0...y1 { for gx in x0...x1 { grid[gy * GW + gx] = true } }
}

// 连通域：找非文本区域
var seen = [Bool](repeating: false, count: GW * GH)
var regions: [(Int, Int, Int, Int, Int)] = []   // x0,y0,x1,y1,area
for gy in 0..<GH {
    for gx in 0..<GW {
        let idx = gy * GW + gx
        if grid[idx] || seen[idx] { continue }
        var stack = [(gx, gy)], minX = gx, maxX = gx, minY = gy, maxY = gy, area = 0
        seen[idx] = true
        while let (cx, cy) = stack.popLast() {
            area += 1
            minX = min(minX, cx); maxX = max(maxX, cx)
            minY = min(minY, cy); maxY = max(maxY, cy)
            for (dx, dy) in [(1,0),(-1,0),(0,1),(0,-1)] {
                let nx = cx + dx, ny = cy + dy
                if nx < 0 || ny < 0 || nx >= GW || ny >= GH { continue }
                let ni = ny * GW + nx
                if grid[ni] || seen[ni] { continue }
                seen[ni] = true
                stack.append((nx, ny))
            }
        }
        regions.append((minX, minY, maxX, maxY, area))
    }
}

// 候选图片区域：面积够大、不是边缘细条
var cands: [(CGFloat, CGFloat, CGFloat, CGFloat, Int)] = []
for r in regions {
    let (x0, y0, x1, y1, area) = r
    let rw = x1 - x0 + 1, rh = y1 - y0 + 1
    if area < 400 { continue }                    // 太小
    let fill = Double(area) / Double(rw * rh)
    if fill < 0.55 { continue }                   // 形状太散
    if rw < 25 || rh < 25 { continue }            // 太细
    // 换算到像素坐标
    let px0 = CGFloat(x0) / CGFloat(GW) * W
    let py0 = CGFloat(y0) / CGFloat(GH) * H
    let px1 = CGFloat(x1 + 1) / CGFloat(GW) * W
    let py1 = CGFloat(y1 + 1) / CGFloat(GH) * H
    cands.append((px0, py0, px1, py1, area))
}
cands.sort { $0.4 > $1.4 }

// 裁出前 3 个最大的独立图片区域
var crops: [[String: Any]] = []
let pad: CGFloat = 6
for (i, c) in cands.prefix(3).enumerated() {
    let x0 = max(0, c.0 - pad), y0 = max(0, c.1 - pad)
    let x1 = min(W, c.2 + pad), y1 = min(H, c.3 + pad)
    let rect = CGRect(x: x0, y: y0, width: x1 - x0, height: y1 - y0)
    guard let sub = cg.cropping(to: rect) else { continue }
    let rep = NSBitmapImageRep(cgImage: sub)
    guard let data = rep.representation(using: .jpeg, properties: [.compressionFactor: 0.9]) else { continue }
    let outPath = "\(outDir)/p\(pageNo)_img\(i + 1).jpg"
    try? data.write(to: URL(fileURLWithPath: outPath))
    crops.append(["file": outPath, "w": Int(x1 - x0), "h": Int(y1 - y0), "area": c.4])
}

let out: [String: Any] = [
    "page": Int(pageNo) ?? 0,
    "size": [Int(W), Int(H)],
    "blocks": blocks.map { ["text": $0.text, "x": $0.x, "y": $0.y, "w": $0.w, "h": $0.h, "conf": $0.conf] },
    "crops": crops,
]
let json = try! JSONSerialization.data(withJSONObject: out, options: [.prettyPrinted])
try? json.write(to: URL(fileURLWithPath: "\(outDir)/page\(pageNo).json"))
print("page \(pageNo): 文本块 \(blocks.count)，抠出图 \(crops.count)")
