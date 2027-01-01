import SwiftUI
import WebKit
import CryptoKit
import Security
import LocalAuthentication
import UserNotifications

@main
struct AccountIsland: App {
    @Environment(\.scenePhase) private var phase
    var body: some Scene {
        WindowGroup {
            ZStack {
                IslandPage()
                if phase != .active {
                    Color(uiColor: .systemBackground).ignoresSafeArea()
                    Label("号屿", systemImage: "lock.fill").font(.title3)
                }
            }
        }
    }
}

struct IslandPage: UIViewControllerRepresentable {
    func makeUIViewController(context: Context) -> IslandController { IslandController() }
    func updateUIViewController(_ view: IslandController, context: Context) {}
}

enum Issue: String, Error {
    case storage = "本机记录无法读写，请保留备份并检查设备空间。"
    case canceled = "系统验证未通过，操作已取消。"
    case file = "文件保存失败，请重试。"
    case unsupported = "当前操作不可用。"
}

// Serialize file access. A missing key for an existing file is a hard error.
actor LocalVault {
    private func key(create: Bool) throws -> SymmetricKey {
        let query: [String:Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: Bundle.main.bundleIdentifier! + ".records",
            kSecAttrAccount as String: "vault-v1"
        ]
        var read = query
        read[kSecReturnData as String] = true
        var result: CFTypeRef?
        let status = SecItemCopyMatching(read as CFDictionary, &result)
        if status == errSecSuccess, let bytes = result as? Data, bytes.count == 32 {
            return SymmetricKey(data: bytes)
        }
        guard create && status == errSecItemNotFound else { throw Issue.storage }
        let key = SymmetricKey(size: .bits256)
        var item = query
        item[kSecValueData as String] = key.withUnsafeBytes { Data($0) }
        item[kSecAttrAccessible as String] = kSecAttrAccessibleWhenUnlockedThisDeviceOnly
        guard SecItemAdd(item as CFDictionary, nil) == errSecSuccess else { throw Issue.storage }
        return key
    }
    private func location() throws -> URL {
        let base = try FileManager.default.url(for: .applicationSupportDirectory,
            in: .userDomainMask, appropriateFor: nil, create: true)
        var dir = base.appendingPathComponent("AccountIsland", isDirectory: true)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        var flags = URLResourceValues()
        flags.isExcludedFromBackup = true
        try dir.setResourceValues(flags)
        return dir.appendingPathComponent("records.bin")
    }
    func read() throws -> String {
        let file = try location()
        guard FileManager.default.fileExists(atPath: file.path) else { return "" }
        let box = try AES.GCM.SealedBox(combined: Data(contentsOf: file))
        let plain = try AES.GCM.open(box, using: key(create: false))
        guard let text = String(data: plain, encoding: .utf8) else { throw Issue.storage }
        return text
    }
    func save(_ raw: String) throws {
        let data = Data(raw.utf8)
        guard data.count <= 16_000_000,
              let json = try JSONSerialization.jsonObject(with: data) as? [String:Any],
              json["version"] as? Int == 3,
              ["accounts","bindings","categories"].allSatisfy({ json[$0] is [Any] }) else { throw Issue.storage }
        let file = try location()
        let key = try key(create: !FileManager.default.fileExists(atPath: file.path))
        guard let box = try AES.GCM.seal(data, using: key).combined else { throw Issue.storage }
        try box.write(to: file, options: [.atomic, .completeFileProtection])
    }
}

@MainActor
final class IslandController: UIViewController, WKNavigationDelegate, WKScriptMessageHandlerWithReply, UIDocumentPickerDelegate {
    private let vault = LocalVault()
    private let defaults = UserDefaults.standard
    private let center = UNUserNotificationCenter.current()
    private var exportPending: CheckedContinuation<Bool,Never>?
    private var transferDirectory: URL?
    private var refreshID = UUID()
    private var page: WKWebView!
    private var homepage: URL { Bundle.main.url(forResource:"ui", withExtension:"html")! }

    override func viewDidLoad() {
        super.viewDidLoad()
        let config = WKWebViewConfiguration()
        config.userContentController.addScriptMessageHandler(self, contentWorld:.page, name:"island")
        page = WKWebView(frame:.zero, configuration:config)
        page.navigationDelegate = self
        page.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(page)
        NSLayoutConstraint.activate([
            page.leadingAnchor.constraint(equalTo:view.leadingAnchor),
            page.trailingAnchor.constraint(equalTo:view.trailingAnchor),
            page.topAnchor.constraint(equalTo:view.topAnchor),
            page.bottomAnchor.constraint(equalTo:view.bottomAnchor)
        ])
        page.loadFileURL(homepage, allowingReadAccessTo:homepage)
    }
    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy)->Void) {
        decisionHandler(action.request.url == homepage && action.targetFrame?.isMainFrame == true ? .allow : .cancel)
    }
    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage,
                               replyHandler: @escaping (Any?,String?)->Void) {
        guard message.frameInfo.isMainFrame, message.webView === page,
              message.frameInfo.request.url == homepage,
              let request = message.body as? [String:String],
              let action = request["action"], let value = request["value"] else {
            replyHandler(nil, Issue.unsupported.rawValue)
            return
        }
        Task { @MainActor in
            do { let response = try await dispatch(action,value); replyHandler(response,nil) }
            catch let issue as Issue { replyHandler(nil,issue.rawValue) }
            catch { replyHandler(nil,Issue.storage.rawValue) }
        }
    }
    private func authenticate(_ reason: String) async throws {
        let context = LAContext()
        let verified = try? await context.evaluatePolicy(.deviceOwnerAuthentication,
                                                        localizedReason:String(reason.prefix(120)))
        guard verified == true else { throw Issue.canceled }
    }
    private func dispatch(_ action: String,_ value: String) async throws -> Any {
        switch action {
        case "load": return try await vault.read()
        case "write": try await vault.save(value)
        case "verify": try await authenticate(value)
        case "copy":
            try await authenticate("复制到剪贴板")
            UIPasteboard.general.setItems([["public.utf8-plain-text":value]],
                options:[.localOnly:true,.expirationDate:Date().addingTimeInterval(30)])
        case "external":
            guard let url = URL(string:value), ["https","http"].contains(url.scheme?.lowercased() ?? ""),
                  url.host != nil, url.user == nil, url.password == nil else { throw Issue.unsupported }
            return await UIApplication.shared.open(url)
        case "export": return try await saveAs(value)
        case "tray-state":
            let settings = await center.notificationSettings()
            return defaults.bool(forKey:"reminders") && settings.authorizationStatus == .authorized
        case "tray":
            var enabled = false
            if value == "1" { enabled = try await center.requestAuthorization(options:[.alert,.sound]) }
            defaults.set(enabled,forKey:"reminders")
            if !enabled { refreshID = UUID(); center.removeAllPendingNotificationRequests() }
            return enabled
        case "reminder-time":
            if !value.isEmpty {
                guard value.range(of:"^([01][0-9]|2[0-3]):[0-5][0-9]$",options:.regularExpression) != nil else { throw Issue.unsupported }
                defaults.set(value,forKey:"time")
                try await refreshReminders()
            }
            return defaults.string(forKey:"time") ?? "09:00"
        case "alerts": try await refreshReminders()
        default: throw Issue.unsupported
        }
        return true
    }
    private func saveAs(_ raw: String) async throws -> Bool {
        guard exportPending == nil, presentedViewController == nil,
              let request = try JSONSerialization.jsonObject(with:Data(raw.utf8)) as? [String:String],
              let name = request["filename"], name == (name as NSString).lastPathComponent,
              let text = request["text"], text.utf8.count <= 21_400_000 else { throw Issue.file }
        if name.hasSuffix(".json") { try await authenticate("导出明文账号备份") }
        else if !(name.hasSuffix(".haoyu") && text.hasPrefix("HAOYU-1\n")) &&
                !(name.hasSuffix(".ics") && text.hasPrefix("BEGIN:VCALENDAR")) { throw Issue.file }
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString,isDirectory:true)
        try FileManager.default.createDirectory(at:dir,withIntermediateDirectories:false)
        transferDirectory = dir
        defer { try? FileManager.default.removeItem(at:dir); transferDirectory = nil }
        let file = dir.appendingPathComponent(name)
        try Data(text.utf8).write(to:file, options:[.atomic,.completeFileProtection])
        return await withCheckedContinuation { continuation in
            exportPending = continuation
            let picker = UIDocumentPickerViewController(forExporting:[file],asCopy:true)
            picker.delegate = self
            present(picker, animated:true)
        }
    }
    func documentPickerWasCancelled(_ picker: UIDocumentPickerViewController) {
        exportPending?.resume(returning:false); exportPending = nil
    }
    func documentPicker(_ picker: UIDocumentPickerViewController,didPickDocumentsAt urls:[URL]) {
        exportPending?.resume(returning:!urls.isEmpty); exportPending = nil
    }
    private func refreshReminders() async throws {
        guard defaults.bool(forKey:"reminders") else { return }
        let token = UUID()
        refreshID = token
        let raw = try await vault.read()
        guard token == refreshID else { return }
        let clock = (defaults.string(forKey:"time") ?? "09:00").split(separator:":").compactMap { Int($0) }
        let fmt = DateFormatter()
        fmt.locale = Locale(identifier:"en_US_POSIX")
        fmt.dateFormat = "yyyy-MM-dd"
        let calendar = Calendar(identifier:.gregorian)
        let now = Date()
        var dates = Set<Date>()
        if !raw.isEmpty, let root = try JSONSerialization.jsonObject(with:Data(raw.utf8)) as? [String:Any],
           let accounts = root["accounts"] as? [[String:Any]], clock.count == 2 {
            for a in accounts {
                guard let days = a["remind"] as? Int, days >= 0,
                      let key = a["date"] as? String, let date = fmt.date(from:key),
                      let end = calendar.date(bySettingHour:clock[0],minute:clock[1],second:0,of:date),
                      let start = calendar.date(byAdding:.day,value: -days,to:end), end > now else { continue }
                if start > now { dates.insert(start) }
                dates.insert(end)
            }
        }
        center.removeAllPendingNotificationRequests()
        for date in dates.sorted().prefix(60) {
            guard refreshID == token else { return }
            let content = UNMutableNotificationContent()
            content.title = "号屿 · 续费提醒"
            content.body = "有会员即将到期，请打开号屿查看并自行到官方平台续费。"
            content.sound = .default
            let parts = calendar.dateComponents([.year,.month,.day,.hour,.minute],from:date)
            let trigger = UNCalendarNotificationTrigger(dateMatching:parts,repeats:false)
            try await center.add(UNNotificationRequest(identifier:"due-\(date.timeIntervalSince1970)",content:content,trigger:trigger))
        }
    }
}
