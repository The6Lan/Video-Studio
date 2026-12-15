import Foundation
import Vision
import AppKit

// 用法: ocr <图片路径> [输出txt]
let args = CommandLine.arguments
guard args.count >= 2 else {
    print("用法: ocr <image> [out.txt]")
    exit(1)
}
let path = args[1]
guard let img = NSImage(contentsOfFile: path),
      let cg = img.cgImage(forProposedRect: nil, context: nil, hints: nil) else {
    FileHandle.standardError.write("无法读取图片: \(path)\n".data(using: .utf8)!)
    exit(2)
}

let request = VNRecognizeTextRequest()
request.recognitionLevel = .accurate
request.recognitionLanguages = ["zh-Hans", "en-US"]
request.usesLanguageCorrection = true

let handler = VNImageRequestHandler(cgImage: cg, options: [:])
do {
    try handler.perform([request])
} catch {
    FileHandle.standardError.write("OCR 失败: \(error)\n".data(using: .utf8)!)
    exit(3)
}

guard let obs = request.results else { exit(0) }

// 按纵向位置排序（从上到下），同一行内按横向
struct Line { let text: String; let y: CGFloat; let x: CGFloat }
var lines: [Line] = []
for o in obs {
    guard let top = o.topCandidates(1).first else { continue }
    let bb = o.boundingBox
    lines.append(Line(text: top.string, y: 1 - bb.origin.y, x: bb.origin.x))
}
lines.sort { a, b in
    if abs(a.y - b.y) < 0.012 { return a.x < b.x }
    return a.y < b.y
}

let out = lines.map { $0.text }.joined(separator: "\n")
if args.count >= 3 {
    try? out.write(toFile: args[2], atomically: true, encoding: .utf8)
}
print(out)
