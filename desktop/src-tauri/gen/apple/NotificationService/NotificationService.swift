import Foundation
import Security
import UserNotifications

final class NotificationService: UNNotificationServiceExtension {
    private var handler: ((UNNotificationContent) -> Void)?
    private var original: UNNotificationContent?

    override func didReceive(_ request: UNNotificationRequest, withContentHandler contentHandler: @escaping (UNNotificationContent) -> Void) {
        handler = contentHandler
        original = request.content
        guard let sealedText = request.content.userInfo["sealed"] as? String,
              let sealed = Data(base64Encoded: sealedText),
              let group = Bundle.main.object(forInfoDictionaryKey: "KollabKeychainGroup") as? String,
              !group.isEmpty else { finish(request.content); return }
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: "ai.kollabor.kollab.notifications",
            kSecAttrAccount as String: "seal-key",
            kSecAttrAccessGroup as String: group,
            kSecReturnData as String: true,
            kSecMatchLimit as String: kSecMatchLimitOne,
        ]
        var result: CFTypeRef?
        guard SecItemCopyMatching(query as CFDictionary, &result) == errSecSuccess,
              let key = result as? Data,
              let message = try? openSeal(sealed, key: key),
              let content = request.content.mutableCopy() as? UNMutableNotificationContent else {
            finish(request.content); return
        }
        content.title = message.title
        content.body = message.body
        content.threadIdentifier = message.session
        content.userInfo = ["session": message.session, "kind": message.kind]
        finish(content)
    }

    override func serviceExtensionTimeWillExpire() {
        if let original { finish(original) }
    }

    private func finish(_ content: UNNotificationContent) {
        let callback = handler
        handler = nil
        original = nil
        callback?(content)
    }
}
