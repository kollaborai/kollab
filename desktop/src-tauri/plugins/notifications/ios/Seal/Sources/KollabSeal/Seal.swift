import CryptoKit
import Foundation

public struct NotificationMessage: Decodable {
    public let v: Int
    public let title: String
    public let body: String
    public let session: String
    public let kind: String
    public let approval: String?
}

public enum SealError: Error {
    case invalidKey
    case invalidMessage
}

public func openSeal(_ sealed: Data, key: Data) throws -> NotificationMessage {
    guard key.count == 32 else { throw SealError.invalidKey }
    let box = try AES.GCM.SealedBox(combined: sealed)
    let plaintext = try AES.GCM.open(box, using: SymmetricKey(data: key))
    let message = try JSONDecoder().decode(NotificationMessage.self, from: plaintext)
    guard message.v == 1, !message.title.isEmpty, !message.body.isEmpty,
          !message.session.isEmpty, !message.kind.isEmpty else { throw SealError.invalidMessage }
    return message
}
