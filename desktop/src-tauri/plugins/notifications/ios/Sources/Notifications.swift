import Foundation
import ObjectiveC
import Security
import Tauri
import UIKit
import UserNotifications
import WebKit

private struct Opened: Encodable { let session: String?; let approval: String?; let answer: String?; let at: Double? }

final class NotificationsPlugin: Plugin, UNUserNotificationCenterDelegate {
    private var waiting: [Invoke] = []
    private var opened: Opened?
    private var generation = 0
    private var appDelegate: UIApplicationDelegate?
    private let service = "ai.kollabor.kollab.notifications"
    private let account = "seal-key"

    // Without a group iOS takes the first one of `keychain-access-groups`: the one that the extension has too.
    private var query: [String: Any] {
        [kSecClass as String: kSecClassGenericPassword,
         kSecAttrService as String: service,
         kSecAttrAccount as String: account]
    }

    private func key() throws -> Data {
        var q = query
        q[kSecReturnData as String] = true
        var result: CFTypeRef?
        let status = SecItemCopyMatching(q as CFDictionary, &result)
        if status == errSecSuccess, let data = result as? Data, data.count == 32 { return data }
        guard status == errSecItemNotFound else { throw NSError(domain: "notifications", code: Int(status)) }
        var data = Data(count: 32)
        let random = data.withUnsafeMutableBytes { SecRandomCopyBytes(kSecRandomDefault, 32, $0.baseAddress!) }
        guard random == errSecSuccess else { throw NSError(domain: "notifications", code: Int(random)) }
        q = query
        q[kSecValueData as String] = data
        q[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
        let added = SecItemAdd(q as CFDictionary, nil)
        guard added == errSecSuccess else { throw NSError(domain: "notifications", code: Int(added)) }
        return data
    }

    override func load(webview: WKWebView) {
        // The keychain outlives the app. A key from before this install is deleted, at the next start when it fails now.
        let installed = "kollab.notifications.installed"
        if !UserDefaults.standard.bool(forKey: installed) {
            let status = SecItemDelete(query as CFDictionary)
            UserDefaults.standard.set(status == errSecSuccess || status == errSecItemNotFound, forKey: installed)
        }
        let allow = UNNotificationAction(identifier: "allow", title: "Allow once", options: [.foreground])
        let deny = UNNotificationAction(identifier: "deny", title: "Deny", options: [.foreground, .destructive])
        let category = UNNotificationCategory(identifier: "approval", actions: [allow, deny], intentIdentifiers: [])
        UNUserNotificationCenter.current().setNotificationCategories([category])
        UNUserNotificationCenter.current().delegate = self
        guard let delegate = UIApplication.shared.delegate else { return }
        let cls: AnyClass = object_getClass(delegate)!
        let success = #selector(UIApplicationDelegate.application(_:didRegisterForRemoteNotificationsWithDeviceToken:))
        let failure = #selector(UIApplicationDelegate.application(_:didFailToRegisterForRemoteNotificationsWithError:))
        if class_getInstanceMethod(cls, success) == nil {
            let block: @convention(block) (AnyObject, UIApplication, Data) -> Void = { [weak self] _, _, token in
                DispatchQueue.main.async { self?.registered(token) }
            }
            class_addMethod(cls, success, imp_implementationWithBlock(block), "v@:@@")
        }
        if class_getInstanceMethod(cls, failure) == nil {
            let block: @convention(block) (AnyObject, UIApplication, Error) -> Void = { [weak self] _, _, _ in
                DispatchQueue.main.async { self?.finishError() }
            }
            class_addMethod(cls, failure, imp_implementationWithBlock(block), "v@:@@")
        }
        // UIKit remembers which methods a delegate has, so it has to be set again. UIKit also lets go of the delegate it
        // made at that moment, so the plugin holds on to it; without that the app crashes at its first event.
        appDelegate = delegate
        UIApplication.shared.delegate = nil
        UIApplication.shared.delegate = delegate
    }

    @objc func enable(_ invoke: Invoke) {
        DispatchQueue.main.async {
            self.waiting.append(invoke)
            guard self.waiting.count == 1 else { return }
            self.generation += 1
            let generation = self.generation
            UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound]) { allowed, _ in
                // iOS can say false a moment before it saves the Allow of the person. So a no is read again from its settings.
                DispatchQueue.main.asyncAfter(deadline: .now() + (allowed ? 0 : 1)) { self.readAnswer(generation) }
            }
        }
    }

    private func readAnswer(_ generation: Int) {
        UNUserNotificationCenter.current().getNotificationSettings { settings in
            DispatchQueue.main.async {
                guard generation == self.generation else { return }
                switch settings.authorizationStatus {
                case .denied: self.finishDenied()
                case .notDetermined: self.finishError()
                default:
                    // The person may take any time to answer. Only Apple's answer has a limit: without a connection it never comes.
                    DispatchQueue.main.asyncAfter(deadline: .now() + 15) {
                        if generation == self.generation { self.finishError() }
                    }
                    UIApplication.shared.registerForRemoteNotifications()
                }
            }
        }
    }

    private func registered(_ token: Data) {
        guard !waiting.isEmpty else { return }
        do {
            let value = try key().base64EncodedString()
            let hex = token.map { String(format: "%02x", $0) }.joined()
            guard hex.count >= 64 else { finishError(); return }
            let calls = waiting; waiting.removeAll(); generation += 1
            calls.forEach { $0.resolve(["token": hex, "key": value]) }
        } catch { finishError() }
    }
    private func finishError() {
        let calls = waiting; waiting.removeAll(); generation += 1
        calls.forEach { $0.reject("Notifications could not start.") }
    }
    private func finishDenied() {
        let calls = waiting; waiting.removeAll(); generation += 1
        calls.forEach { $0.resolve() }
    }
    // Tauri asks for the commands `open_settings` and `take_opened` by these names.
    @objc func openSettings(_ invoke: Invoke) {
        DispatchQueue.main.async {
            guard let url = URL(string: UIApplication.openNotificationSettingsURLString) else { invoke.reject("Settings unavailable."); return }
            UIApplication.shared.open(url) { ok in if ok { invoke.resolve() } else { invoke.reject("Settings unavailable.") } }
        }
    }
    @objc func forget(_ invoke: Invoke) {
        DispatchQueue.main.async {
            self.finishError()
            let status = SecItemDelete(self.query as CFDictionary)
            UIApplication.shared.unregisterForRemoteNotifications()
            UNUserNotificationCenter.current().removeAllDeliveredNotifications()
            if status == errSecSuccess || status == errSecItemNotFound { invoke.resolve() }
            else { invoke.reject("Could not erase notification key.") }
        }
    }
    @objc func takeOpened(_ invoke: Invoke) {
        DispatchQueue.main.async {
            let opened = self.opened; self.opened = nil
            invoke.resolve(opened ?? Opened(session: nil, approval: nil, answer: nil, at: nil))
        }
    }
    func userNotificationCenter(_ center: UNUserNotificationCenter, willPresent notification: UNNotification, withCompletionHandler completionHandler: @escaping (UNNotificationPresentationOptions) -> Void) { completionHandler([]) }
    func userNotificationCenter(_ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse, withCompletionHandler completionHandler: @escaping () -> Void) {
        if let session = response.notification.request.content.userInfo["session"] as? String {
            let action = response.actionIdentifier
            let answer = action == "allow" || action == "deny" ? action : nil
            let approval = response.notification.request.content.userInfo["approval"] as? String
            let opened = Opened(session: session, approval: approval, answer: answer, at: Date().timeIntervalSince1970 * 1000)
            DispatchQueue.main.async { self.opened = opened; self.trigger("opened", data: ["session": session]) }
        }
        completionHandler()
    }
}

@_cdecl("init_plugin_kollab_notifications")
public func initPlugin() -> Plugin { NotificationsPlugin() }
