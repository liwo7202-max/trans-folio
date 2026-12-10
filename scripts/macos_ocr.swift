import Foundation
import Vision
import ImageIO

// Native macOS Vision OCR helper: accepts one or more image paths (or directories of PNGs).
// Single image path -> outputs JSON array of boxes.
// --batch <dir>     -> outputs JSON object mapping filename -> array of boxes.
struct Box: Codable {
    let text: String
    let confidence: Float
    let x1: Int
    let y1: Int
    let x2: Int
    let y2: Int
}

func ocrImage(path: String) -> [Box] {
    let url = URL(fileURLWithPath: path)
    guard let source = CGImageSourceCreateWithURL(url as CFURL, nil),
          let cgImage = CGImageSourceCreateImageAtIndex(source, 0, nil) else {
        fputs("Failed to load image: \(path)\n", stderr)
        return []
    }
    let imgW = Double(cgImage.width)
    let imgH = Double(cgImage.height)
    var results: [Box] = []

    let request = VNRecognizeTextRequest { req, err in
        if let err = err {
            fputs("Vision OCR error on \(path): \(err)\n", stderr)
            return
        }
        guard let observations = req.results as? [VNRecognizedTextObservation] else { return }
        for obs in observations {
            guard let cand = obs.topCandidates(1).first else { continue }
            let bb = obs.boundingBox
            let x1 = Int(round(bb.origin.x * imgW))
            let x2 = Int(round((bb.origin.x + bb.size.width) * imgW))
            let y1 = Int(round((1.0 - (bb.origin.y + bb.size.height)) * imgH))
            let y2 = Int(round((1.0 - bb.origin.y) * imgH))
            results.append(Box(text: cand.string, confidence: cand.confidence, x1: x1, y1: y1, x2: x2, y2: y2))
        }
    }
    request.recognitionLevel = .accurate
    request.recognitionLanguages = ["en-US"]
    request.usesLanguageCorrection = false

    let handler = VNImageRequestHandler(cgImage: cgImage, options: [:])
    do {
        try handler.perform([request])
    } catch {
        fputs("Failed to perform OCR on \(path): \(error)\n", stderr)
    }

    results.sort { a, b in
        if abs(a.y1 - b.y1) > 12 { return a.y1 < b.y1 }
        return a.x1 < b.x1
    }
    return results
}

let args = CommandLine.arguments
guard args.count >= 2 else {
    fputs("Usage: macos_ocr <image_path> | macos_ocr --batch <dir> [out.json]\n", stderr)
    exit(1)
}

let encoder = JSONEncoder()
encoder.outputFormatting = [.prettyPrinted, .sortedKeys]

if args[1] == "--batch", args.count >= 3 {
    let dirURL = URL(fileURLWithPath: args[2])
    let fm = FileManager.default
    let files = (try? fm.contentsOfDirectory(atPath: dirURL.path))?.filter { $0.hasSuffix(".png") }.sorted() ?? []
    var mapping: [String: [Box]] = [:]
    for f in files {
        let full = dirURL.appendingPathComponent(f).path
        mapping[f] = ocrImage(path: full)
    }
    if let data = try? encoder.encode(mapping) {
        if args.count >= 4 {
            try? data.write(to: URL(fileURLWithPath: args[3]))
            print("[OK] Batch OCR finished for \(files.count) images -> \(args[3])")
        } else if let s = String(data: data, encoding: .utf8) {
            print(s)
        }
    }
} else {
    let boxes = ocrImage(path: args[1])
    if let data = try? encoder.encode(boxes), let s = String(data: data, encoding: .utf8) {
        print(s)
    }
}
