// Reads the text of a PDF page by page with PDFKit, the PDF engine that is part of macOS.
// Used only as a fallback for protected (AES-encrypted) PDFs that can be opened without a password,
// which the bundled Python reader cannot decrypt. Reads the file, never writes it. Prints JSON.
//   swift pdftext.swift /path/to/file.pdf
import Foundation
import PDFKit

guard CommandLine.arguments.count > 1, let doc = PDFDocument(url: URL(fileURLWithPath: CommandLine.arguments[1])) else {
    print("{\"error\": \"The file could not be opened as a PDF\"}")
    exit(0)
}
if doc.isLocked && !doc.unlock(withPassword: "") {
    print("{\"error\": \"The PDF needs a password to be opened\"}")
    exit(0)
}
var pages: [[String: String]] = []
for i in 0..<doc.pageCount {
    let p = doc.page(at: i)
    pages.append(["label": p?.label ?? "", "text": p?.string ?? ""])
}
var outline: [[String: Any]] = []
func walk(_ node: PDFOutline, _ level: Int) {
    for i in 0..<node.numberOfChildren {
        guard let c = node.child(at: i) else { continue }
        if let label = c.label, let page = c.destination?.page {
            outline.append(["level": level, "title": label, "page_index": doc.index(for: page)])
        }
        walk(c, level + 1)
    }
}
if let root = doc.outlineRoot { walk(root, 0) }
var out: [String: Any] = ["pages": pages, "outline": outline, "copying_allowed": doc.allowsCopying]
if let a = doc.documentAttributes {
    if let t = a[PDFDocumentAttribute.titleAttribute] as? String { out["title"] = t }
    if let t = a[PDFDocumentAttribute.authorAttribute] as? String { out["author"] = t }
}
let data = try! JSONSerialization.data(withJSONObject: out, options: [])
FileHandle.standardOutput.write(data)
