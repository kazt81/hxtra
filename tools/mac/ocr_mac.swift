// ocr_mac.swift - the text on a picture of the HX Stomp's screen, with macOS's Vision, for tools/hx_devtest.py.
// Reads a PNG path a line on stdin and writes a JSON line a picture: {"lines": [{"text", "conf", "box": [x, y, w, h],
// "words": [{"text", "box"}]}]}, each box in fractions of the picture from its top left. Built into build/ocr_mac on first use.
import AppKit
import Foundation
import Vision

while let path = readLine() {
    var lines: [[String: Any]] = []
    if let img = NSImage(contentsOfFile: path), let cg = img.cgImage(forProposedRect: nil, context: nil, hints: nil) {
        let req = VNRecognizeTextRequest()
        req.recognitionLevel = .accurate
        req.usesLanguageCorrection = false      // block names and values are not words
        try? VNImageRequestHandler(cgImage: cg).perform([req])
        for o in req.results ?? [] {
            guard let c = o.topCandidates(1).first else { continue }
            let b = o.boundingBox               // Vision's origin is the bottom left
            var words: [[String: Any]] = []
            let t = c.string                    // its words split at spaces, so a value like Dim/Brt or -14.0dB stays whole
            var i = t.startIndex
            while let s = t[i...].firstIndex(where: { !$0.isWhitespace }) {
                i = t[s...].firstIndex(where: { $0.isWhitespace }) ?? t.endIndex
                if let wb = (try? c.boundingBox(for: s..<i))??.boundingBox {
                    words.append(["text": String(t[s..<i]), "box": [wb.minX, 1 - wb.maxY, wb.width, wb.height]])
                }
            }
            lines.append(["text": c.string, "conf": c.confidence, "box": [b.minX, 1 - b.maxY, b.width, b.height], "words": words])
        }
    }
    let data = try! JSONSerialization.data(withJSONObject: ["lines": lines])
    print(String(data: data, encoding: .utf8)!)
    fflush(stdout)
}
