// 画像の文字を macOS の Vision で読み、「画像 x y 確からしさ 文字列」をタブ区切りで出す。x,y は文字の中心。
// 1枚読み終えるごとに「画像 done」を出す。
import AppKit
import Foundation
import Vision

for path in CommandLine.arguments.dropFirst() {
    guard let data = NSImage(contentsOfFile: path),
          let image = data.cgImage(forProposedRect: nil, context: nil, hints: nil) else { continue }
    let request = VNRecognizeTextRequest()
    request.recognitionLanguages = ["ja-JP", "en-US"]
    request.recognitionLevel = .accurate
    request.usesLanguageCorrection = false
    try? VNImageRequestHandler(cgImage: image).perform([request])
    for found in request.results ?? [] {
        guard let text = found.topCandidates(1).first else { continue }
        let b = found.boundingBox
        let x = Int(b.midX * CGFloat(image.width))
        let y = Int((1 - b.midY) * CGFloat(image.height))
        print("\(path)\t\(x)\t\(y)\t\(text.confidence)\t\(text.string)")
    }
    print("\(path)\tdone")
    fflush(stdout)
}
