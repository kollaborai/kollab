import CryptoKit
import Foundation
import XCTest
@testable import KollabSeal

final class Issue3536Tests: XCTestCase {
    func fixture() throws -> Data {
        var directory = URL(fileURLWithPath: #filePath)
        while directory.path != "/" {
            directory.deleteLastPathComponent()
            let doc = directory.appendingPathComponent("docs/features/phone-access.md")
            if FileManager.default.fileExists(atPath: doc.path) {
                let text = try String(contentsOf: doc, encoding: .utf8)
                let section = try XCTUnwrap(text.components(separatedBy: "The sealed text is AES-256-GCM").dropFirst().first)
                let block = try XCTUnwrap(section.components(separatedBy: "```text\n").dropFirst().first?.components(separatedBy: "\n```").first)
                return try XCTUnwrap(Data(base64Encoded: block))
            }
        }
        throw CocoaError(.fileNoSuchFile)
    }

    func testDocumentedExampleAndRejections() throws {
        let key = Data(0..<32)
        let sealed = try fixture()
        let message = try openSeal(sealed, key: key)
        XCTAssertEqual(message.title, "Lapis")
        XCTAssertEqual(message.body, "Finished: Fixed the login test.")
        XCTAssertEqual(message.session, "sess_1")
        XCTAssertEqual(message.kind, "finished")
        var changed = sealed
        changed[changed.count - 1] ^= 1
        XCTAssertThrowsError(try openSeal(changed, key: key))
        XCTAssertThrowsError(try openSeal(sealed, key: Data(repeating: 0, count: 32)))
        let wrongVersion = Data(#"{"v":2,"title":"a","body":"b","session":"c","kind":"finished"}"#.utf8)
        let box = try AES.GCM.seal(wrongVersion, using: SymmetricKey(data: key))
        XCTAssertThrowsError(try openSeal(try XCTUnwrap(box.combined), key: key))
    }
}
