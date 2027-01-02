import SwiftUI
import BackgroundTasks
import Security
import SwiftMail

struct PendingPush: Codable, Identifiable {
    var id = UUID()
    let uid: UInt32
    let endpoint: String
    let channel: String
    let includesBody: Bool
    let title: String
    let body: String
    var tries = 0
    var after = Date.distantPast

    func compatible(_ a: Account) -> Bool {
        endpoint == a.endpoint && channel == a.channel && (!includesBody || (a.includeBody ?? true))
    }
}

struct Account: Codable, Identifiable {
    var id = UUID()
    var email = ""
    var host = ""
    var password = ""
    var channel = "Webhook"
    var endpoint = ""
    var enabled = true
    var validity: UInt32 = 0
    var last: UInt32 = 0
    var status = "等待首次检查"
    var filter: String?
    var includeBody: Bool? = false
    var sent: Int?
    var receipts: [String]?
    var outbox: [PendingPush]?
    var held: Int { (outbox ?? []).filter { !$0.compatible(self) || $0.tries >= 5 }.count }

    func matches(_ sender: String, _ title: String) -> Bool {
        let words = (filter ?? "").components(separatedBy: CharacterSet(charactersIn: ",，"))
            .map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }.filter { !$0.isEmpty }
        let text = sender + " " + title
        return words.isEmpty || words.contains { text.localizedCaseInsensitiveContains($0) }
    }

    mutating func record(_ uid: UInt32, _ outcome: String) {
        let stamp = Date.now.formatted(date: .abbreviated, time: .shortened)
        let entry = stamp + "   " + outcome + "   #" + String(uid)
        receipts = [entry] + Array((receipts ?? []).prefix(29))
    }

    var ready: Bool {
        email.contains("@") && !password.isEmpty && host.contains(".") &&
        host.allSatisfy { $0.isLetter || $0.isNumber || $0 == "." || $0 == "-" } &&
        endpoint.hasPrefix("https://") && URL(string: endpoint)?.host != nil
    }
}

enum Vault {
    static var query: [String: Any] {
        [kSecClass as String: kSecClassGenericPassword,
         kSecAttrService as String: Bundle.main.bundleIdentifier!,
         kSecAttrAccount as String: "mailboxes"]
    }
    static func load() throws -> [Account] {
        var q = query
        q[kSecReturnData as String] = true
        var item: CFTypeRef?
        let code = SecItemCopyMatching(q as CFDictionary, &item)
        if code == errSecItemNotFound { return [] }
        guard code == errSecSuccess, let data = item as? Data else { throw Failure.storage }
        return try JSONDecoder().decode([Account].self, from: data)
    }
    static func save(_ accounts: [Account]) throws {
        let attrs: [String: Any] = [
            kSecValueData as String: try JSONEncoder().encode(accounts),
            kSecAttrAccessible as String: kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
        ]
        var code = SecItemUpdate(query as CFDictionary, attrs as CFDictionary)
        if code == errSecItemNotFound {
            code = SecItemAdd(query.merging(attrs) { _, new in new } as CFDictionary, nil)
        }
        guard code == errSecSuccess else { throw Failure.storage }
    }
}
enum Failure: Error { case storage, mail, push }

final class DirectOnly: NSObject, URLSessionTaskDelegate {
    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest, completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(nil)
    }
}

func deliver(_ a: Account, _ title: String, _ body: String) async throws {
    guard a.ready, let url = URL(string: a.endpoint) else { throw Failure.push }
    var payload: [String: Any] = ["title":title, "body":body]
    if a.channel == "飞书" {
        payload = ["msg_type":"text", "content":["text":title + "\n" + body]]
    } else if ["企业微信","钉钉"].contains(a.channel) {
        payload = ["msgtype":"text", "text":["content":title + "\n" + body]]
    }
    var req = URLRequest(url: url, timeoutInterval: 10)
    req.httpMethod = "POST"
    req.setValue("application/json", forHTTPHeaderField: "Content-Type")
    req.httpBody = try JSONSerialization.data(withJSONObject: payload)
    let session = URLSession(configuration: .ephemeral, delegate: DirectOnly(), delegateQueue: nil)
    defer { session.invalidateAndCancel() }
    let (data, response) = try await session.data(for: req)
    guard let http = response as? HTTPURLResponse, (200...299).contains(http.statusCode) else { throw Failure.push }
    if a.channel != "Webhook" {
        let result = try JSONSerialization.jsonObject(with: data) as? [String: Any]
        let keys = a.channel == "Bark" ? ["code"] : (a.channel == "飞书" ? ["code","StatusCode"] : ["errcode"])
        let codes = keys.compactMap { result?[$0] }
        guard !codes.isEmpty else { throw Failure.push }
        for value in codes {
            guard let n = value as? NSNumber, CFGetTypeID(n) != CFBooleanGetTypeID(),
                  n.doubleValue == (a.channel == "Bark" ? 200 : 0) else { throw Failure.push }
        }
    }
}

@MainActor final class Monitor: ObservableObject {
    @Published var accounts: [Account] = []
    @Published var busy = false
    @Published var warning = ""
    func store(_ next: [Account]) -> Bool {
        do {
            try Vault.save(next)
            accounts = next
            warning = ""
            return true
        } catch { warning = "无法保存，请检查钥匙串。"; return false }
    }
    func edit(_ input: Account, remove: Bool = false) -> Bool {
        guard !busy else { return false }
        var a = input
        var next = accounts
        if let i = next.firstIndex(where: { $0.id == a.id }) {
            let old = next.remove(at: i)
            if old.email == a.email && old.host == a.host {
                a.validity = old.validity
                a.last = old.last
                a.receipts = old.receipts
                a.sent = old.sent
                a.outbox = old.outbox
            } else if !remove && !(old.outbox ?? []).isEmpty {
                warning = "有待发任务，请另加邮箱"
                return false
            } else { a.last = 0; a.validity = 0; a.receipts = nil; a.sent = 0 }
        }
        a.status = "等待检查"
        if !remove { next.append(a) }
        return store(next)
    }
    func manage(_ id: UUID, discard: Bool) {
        guard !busy, let i = accounts.firstIndex(where: { $0.id == id }) else { return }
        let a = accounts[i]
        var next = accounts
        var q = a.outbox ?? []
        if discard {
            q.removeAll { !$0.compatible(a) || $0.tries >= 5 }
        } else {
            for j in q.indices where q[j].compatible(a) {
                q[j].tries = 0
                q[j].after = .distantPast
            }
        }
        next[i].outbox = q
        if store(next) && !discard { Task { await self.check() } }
    }

    private func attempt(_ i: Int, _ item: PendingPush) async throws -> Bool {
        try Task.checkCancellation()
        guard item.compatible(accounts[i]),
              let j = accounts[i].outbox?.firstIndex(where: { $0.id == item.id }) else { return false }
        do {
            try await deliver(accounts[i], item.title, item.body)
        } catch {
            try Task.checkCancellation()
            var failed = item
            failed.tries += 1
            failed.after = Date.now.addingTimeInterval(60 * pow(2.0, Double(failed.tries - 1)))
            accounts[i].outbox?[j] = failed
            accounts[i].record(item.uid, failed.tries >= 5 ? "失败已暂停" : "失败待重试")
            try Vault.save(accounts)
            return false
        }
        accounts[i].outbox?.remove(at: j)
        accounts[i].record(item.uid, "通道已接收")
        let total = accounts[i].sent ?? 0
        accounts[i].sent = total + 1
        try Vault.save(accounts)
        return true
    }

    func check() async {
        guard !busy else { return }
        busy = true
        defer { busy = false }
        do { accounts = try Vault.load(); warning = "" }
        catch { warning = "无法读取钥匙串，请解锁后重试。"; return }
        for i in accounts.indices where accounts[i].enabled {
            if Task.isCancelled { return }
            let result: String
            do { result = try await sync(i) }
            catch Failure.push { result = "推送失败，下次重试" }
            catch Failure.storage { warning = "保存进度失败"; return }
            catch { result = "检查失败，请核对网络、主机及授权码" }
            accounts[i].status = Date.now.formatted(date: .abbreviated, time: .shortened) + "  " + result
            if !store(accounts) { return }
        }
    }
    private func sync(_ i: Int) async throws -> String {
        let a = accounts[i]
        let due = (a.outbox ?? []).filter { $0.compatible(a) && $0.tries < 5 && $0.after <= Date.now }
        for item in due.prefix(3) { _ = try await attempt(i, item) }
        let imap = IMAPServer(host: a.host, port: 993)
        defer { Task { try? await imap.disconnect() } }
        try await imap.connect()
        try await imap.login(username: a.email, password: a.password)
        let box = try await imap.selectMailbox("INBOX")
        let next = box.uidNext.value
        let validity = box.uidValidity.value
        guard next > 0, validity > 0 else { throw Failure.mail }
        if a.validity != validity {
            if a.validity > 0 { accounts[i].record(next - 1, "邮箱序号已重置，请核对收件箱") }
            accounts[i].validity = validity
            accounts[i].last = next - 1
            return "已连接，开始监听新邮件"
        }
        guard a.last < next - 1 else { return "暂无新邮件" }
        let upper = a.last + min(512, next - 1 - a.last)
        let range = SwiftMail.UID(a.last + 1)...SwiftMail.UID(upper)
        let wantsBody = a.includeBody ?? true
        let options: FetchMessageInfoOptions = wantsBody ? [.envelope, .size, .bodyStructure] : [.envelope]
        let infos = try await imap.fetchMessageInfos(uidRange: range, options: options)
        guard infos.allSatisfy({ $0.uid != nil }) else { throw Failure.mail }
        if infos.isEmpty { accounts[i].last = upper }
        var count = 0, skipped = 0
        for info in infos.sorted(by: { ($0.uid?.value ?? 0) < ($1.uid?.value ?? 0) }).prefix(20) {
            try Task.checkCancellation()
            if (accounts[i].outbox?.count ?? 0) >= 100 { return "待发已满，请处理暂停任务" }
            guard let uid = info.uid?.value, uid > accounts[i].last, uid <= upper else { continue }
            let sender = info.from ?? "未知发件人"
            let title = info.subject ?? "无主题"
            guard a.matches(sender, title) else {
                accounts[i].last = uid
                accounts[i].record(uid, "已过滤")
                try Vault.save(accounts)
                skipped += 1
                continue
            }
            var preview = ""
            if wantsBody, let size = info.size, size < 1048576 {
                let identifier = SwiftMail.UID(uid)
                var parts = info.parts
                if parts.isEmpty { parts = try await imap.fetchStructure(identifier) }
                let structure = SwiftMail.Message(header: info, parts: parts)
                if var part = structure.findTextBodyPart() ?? structure.findHtmlBodyPart() {
                    part.data = try await imap.fetchPart(section: part.section, of: identifier)
                    let plain = part.textContent ?? ""
                    let text = part.contentType.lowercased().hasPrefix("text/html")
                        ? plain.replacingOccurrences(of: "<[^>]+>", with: " ", options: .regularExpression)
                        : plain
                    preview = String(text.prefix(500))
                }
            }
            try Task.checkCancellation()
            let item = PendingPush(uid: uid, endpoint: a.endpoint, channel: a.channel,
                includesBody: wantsBody, title: title, body: preview.isEmpty ? sender : sender + "\n" + preview)
            if accounts[i].outbox == nil { accounts[i].outbox = [] }
            accounts[i].outbox?.append(item)
            accounts[i].last = uid
            try Vault.save(accounts)
            if try await attempt(i, item) { count += 1 }
        }
        return "转发 \(count) 封 · 过滤 \(skipped) 封"
    }
}

let taskName = "cn.mailrelay.pocket.refresh"
@MainActor func schedule(_ monitor: Monitor) {
    let request = BGAppRefreshTaskRequest(identifier: taskName)
    request.earliestBeginDate = Date(timeIntervalSinceNow: 900)
    do { try BGTaskScheduler.shared.submit(request) }
    catch { monitor.warning = "后台刷新不可用，请检查系统设置。" }
}

@main struct RelayApp: App {
    @StateObject private var monitor = Monitor()
    @Environment(\.scenePhase) private var phase
    var body: some Scene {
        WindowGroup {
            Home(monitor: monitor)
                .onChange(of: phase) { _, next in
                    if next == .background { schedule(monitor) }
                }
                .task(id: phase) {
                    guard phase == .active else { return }
                    while !Task.isCancelled {
                        await monitor.check()
                        try? await Task.sleep(for: .seconds(60))
                    }
                }
        }
        .backgroundTask(.appRefresh(taskName)) {
            await monitor.check()
            await schedule(monitor)
        }
    }
}

struct Home: View {
    @ObservedObject var monitor: Monitor
    @State private var editing: Account?
    @State private var discardID: UUID?
    var body: some View {
        NavigationStack {
            List {
                if monitor.accounts.isEmpty && !monitor.busy {
                    ContentUnavailableView("连接你的邮箱", systemImage: "envelope.badge",
                        description: Text("添加 IMAP 邮箱和通知通道，首次连接只记录起点。"))
                }
                Section {
                    Button { Task { await monitor.check() } } label: {
                        Label(monitor.busy ? "正在检查…" : "立即检查", systemImage: "arrow.clockwise")
                    }.disabled(monitor.busy)
                    Button { editing = Account() } label: { Label("添加邮箱", systemImage: "plus.circle") }
                } header: { Text("iOS  /  v1.0") }
                footer: { Text("前台每分钟检查一次，后台刷新时间由 iOS 决定。") }
                if !monitor.warning.isEmpty { Text(monitor.warning).foregroundStyle(.orange) }
                ForEach(monitor.accounts) { a in
                    Button { editing = a } label: {
                        VStack(alignment: .leading, spacing: 7) {
                            Text(a.enabled ? "● 已启用 · " + a.channel : "已暂停").font(.caption)
                            Text(a.email).font(.headline).foregroundStyle(.primary)
                            Text(a.status).font(.footnote)
                                .foregroundStyle(a.status.contains("失败") ? Color.red : Color.secondary)
                            Text("累计送达 \(a.sent ?? 0) 封 · " + ((a.includeBody ?? true) ? "含正文摘要" : "仅发件人与主题"))
                                .font(.footnote).foregroundStyle(.secondary)
                        }.padding(.vertical, 6)
                    }
                    if let jobs = a.outbox, !jobs.isEmpty {
                        Text("待发 \(jobs.count) 封 · 暂停 \(a.held) 封").foregroundStyle(.orange)
                        Button("重试当前地址的任务") { monitor.manage(a.id, discard: false) }
                            .disabled(monitor.busy || !a.enabled)
                        if a.held > 0 {
                            Button("处理暂停任务") { discardID = a.id }.disabled(monitor.busy)
                        }
                    }
                }
            }
            .confirmationDialog("可恢复原地址或正文权限后重试。丢弃会永久移除暂停任务。",
                isPresented: Binding(get: { discardID != nil }, set: { if !$0 { discardID = nil } }),
                presenting: discardID) { id in
                Button("丢弃暂停任务", role: .destructive) { monitor.manage(id, discard: true) }
            }
            .navigationTitle("多邮箱转发助手")
            .refreshable { await monitor.check() }
            .sheet(item: $editing) { a in Editor(monitor: monitor, account: a) }
        }
    }
}
struct Editor: View {
    @ObservedObject var monitor: Monitor
    @State var account: Account
    @State private var result = ""
    @State private var deleting = false
    @Environment(\.dismiss) var dismiss
    init(monitor: Monitor, account: Account) {
        self.monitor = monitor
        _account = State(initialValue: account)
    }
    var body: some View {
        NavigationStack {
            Form {
                Section("收件箱 · TLS 993") {
                    TextField("邮箱地址", text: $account.email).keyboardType(.emailAddress)
                    TextField("IMAP 主机，如 imap.qq.com", text: $account.host)
                    SecureField("IMAP 授权码", text: $account.password)
                }
                Section {
                    Picker("推送通道", selection: $account.channel) {
                        ForEach(["Webhook","Bark","飞书","企业微信","钉钉"], id: \.self) { Text($0) }
                    }
                    SecureField("HTTPS 推送完整地址", text: $account.endpoint)
                    Button("测试推送") {
                        Task {
                            do { try await deliver(account,"多邮箱转发助手","iOS v1.0 测试通知"); result = "已发送" }
                            catch { result = "发送失败，请检查通道与地址" }
                        }
                    }.disabled(!account.ready)
                    if !result.isEmpty { Text(result) }
                } footer: { Text("发件人和主题会发送至所填地址。正文可能含验证码，请仅使用可信通道。") }
                Section {
                    TextField("发件人或主题关键词", text: Binding(
                        get: { account.filter ?? "" }, set: { account.filter = $0 }))
                    Toggle("附带正文摘要", isOn: Binding(
                        get: { account.includeBody ?? true }, set: { account.includeBody = $0 }))
                } header: { Text("过滤与隐私") }
                footer: { Text("留空转发全部新邮件。多个关键词用逗号分开，命中任意一个即可。") }
                if let entries = monitor.accounts.first(where: { $0.id == account.id })?.receipts, !entries.isEmpty {
                    DisclosureGroup("最近处理记录") {
                        ForEach(entries.indices, id: \.self) { i in
                            Text(entries[i]).font(.footnote).monospacedDigit()
                        }
                    }
                }
                Toggle("启用转发", isOn: $account.enabled)
                if !monitor.warning.isEmpty { Text(monitor.warning) }
                if monitor.accounts.contains(where: { $0.id == account.id }) {
                    Button("删除邮箱",role:.destructive) { deleting = true }.disabled(monitor.busy)
                }
            }
            .autocorrectionDisabled().textInputAutocapitalization(.never)
            .navigationTitle("邮箱与推送").navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement:.cancellationAction) { Button("取消") { dismiss() } }
                ToolbarItem(placement:.confirmationAction) {
                    Button("保存") {
                        if monitor.edit(account) { dismiss(); Task { await monitor.check() } }
                    }.disabled(!account.ready || monitor.busy)
                }
            }
            .confirmationDialog("删除此邮箱的本机配置和所有待发任务？", isPresented:$deleting) {
                Button("删除",role:.destructive) { if monitor.edit(account,remove:true) { dismiss() } }
            }
        }
    }
}
