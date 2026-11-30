import Foundation

/// The IRA HTTP API for this Mac's person: ask (streamed), transcribe, speak,
/// and answer a proposed action.
///
/// It signs in with the device token: a paired device may talk to Ira for its
/// person, with at most their ask, voice and actions permissions
/// (docs/devices.md). The app uses it when live voice is not available.
public final class AskClient: @unchecked Sendable {
    public struct Failure: LocalizedError, Equatable {
        public let message: String
        public let status: Int?
        public init(_ message: String, status: Int? = nil) {
            self.message = message
            self.status = status
        }
        public var errorDescription: String? { message }
        public var signedOut: Bool { status == 401 }
    }

    public let server: String
    private let session: URLSession
    private let token: @Sendable () -> String?

    public init(server: String, session: URLSession = .shared, token: @escaping @Sendable () -> String?) {
        self.server = server
        self.session = session
        self.token = token
    }

    private func request(_ path: String, method: String = "GET", json: JSONValue? = nil, body: Data? = nil,
                         contentType: String? = nil, timeout: TimeInterval = 60) throws -> URLRequest {
        guard let url = URL(string: server + path) else { throw Failure("bad server address") }
        var request = URLRequest(url: url, timeoutInterval: timeout)
        request.httpMethod = method
        request.setValue(IraApp.userAgent, forHTTPHeaderField: "User-Agent")
        if let token = token() {
            request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        }
        if let json {
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            request.httpBody = Data(json.encoded().utf8)
        } else if let body {
            request.setValue(contentType ?? "application/octet-stream", forHTTPHeaderField: "Content-Type")
            request.httpBody = body
        }
        return request
    }

    static func detail(_ data: Data, status: Int) -> String {
        if let detail = JSONValue.parse(data)?["detail"]?.stringValue { return detail }
        return "the server answered HTTP \(status)"
    }

    private func send(_ request: URLRequest) async throws -> Data {
        try await sendFor(request).data
    }

    /// The answer and its headers, for a route that pages with them.
    private func sendFor(_ request: URLRequest) async throws -> (data: Data, response: HTTPURLResponse?) {
        let data: Data
        let response: URLResponse
        do {
            (data, response) = try await session.data(for: request)
        } catch {
            throw Failure("could not reach \(server): \(Pairing.reason(error))")
        }
        let status = (response as? HTTPURLResponse)?.statusCode ?? 0
        guard (200..<300).contains(status) else {
            throw Failure(AskClient.detail(data, status: status), status: status)
        }
        return (data, response as? HTTPURLResponse)
    }

    /// `GET /v1/info`: the assistant's name, voice providers and the caller's permissions.
    public func info() async throws -> JSONValue {
        JSONValue.parse(try await send(try request("/v1/info"))) ?? .null
    }

    /// `GET /v1/conversations`: the person's recent conversations, newest first.
    public func conversations(limit: Int = 30) async throws -> [ConversationSummary] {
        let rows = JSONValue.parse(try await send(try request("/v1/conversations?limit=\(limit)")))?.arrayValue ?? []
        return rows.compactMap(ConversationSummary.init)
    }

    /// `GET /v1/conversations/{id}`: one conversation, as the lines the window shows.
    public func conversation(_ id: String) async throws -> [ConversationLine] {
        let path = "/v1/conversations/" + (id.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed) ?? id)
        return ConversationHistory.lines(JSONValue.parse(try await send(try request(path))) ?? .null)
    }

    public func transcribe(wav: Data) async throws -> String {
        let data = try await send(try request("/v1/voice/transcribe", method: "POST", body: wav, contentType: "audio/wav"))
        return JSONValue.parse(data)?["text"]?.stringValue ?? ""
    }

    public func speak(_ text: String) async throws -> Data {
        try await send(try request("/v1/voice/speak", method: "POST", json: ["text": .string(text), "shorten": true]))
    }

    public func approve(actionID: String) async throws -> JSONValue {
        let id = actionID.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed) ?? actionID
        return JSONValue.parse(try await send(try request("/v1/actions/\(id)/approve", method: "POST", json: [:]))) ?? .null
    }

    /// Confirm a Tier 3 action with the person's PIN, typed in the app (never spoken).
    /// Returns the outcome: `executed`, `failed`, `wrong_pin`, `locked`...
    public func confirm(actionID: String, pin: String) async throws -> JSONValue {
        try await confirm(actionID: actionID, body: ["pin": .string(pin)])
    }

    /// Confirm with this device's signature after Touch ID, instead of the PIN.
    public func confirm(actionID: String, deviceID: Int, signature: Data) async throws -> JSONValue {
        try await confirm(actionID: actionID, body: [
            "device_id": .number(Double(deviceID)), "signature": .string(ApprovalSignature.base64url(signature)),
        ])
    }

    private func confirm(actionID: String, body: JSONValue) async throws -> JSONValue {
        let id = actionID.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed) ?? actionID
        let request = try request("/v1/actions/\(id)/confirm", method: "POST", json: body)
        let data: Data
        let response: URLResponse
        do {
            (data, response) = try await session.data(for: request)
        } catch {
            throw Failure("could not reach \(server): \(Pairing.reason(error))")
        }
        let status = (response as? HTTPURLResponse)?.statusCode ?? 0
        guard let outcome = JSONValue.parse(data), outcome["status"] != nil else {
            throw Failure(AskClient.detail(data, status: status), status: status)
        }
        return outcome
    }

    // MARK: Approvals

    /// `GET /v1/me/approvals`: open approval windows (of every device of this person).
    public func approvals() async throws -> JSONValue {
        JSONValue.parse(try await send(try request("/v1/me/approvals", timeout: 15))) ?? .null
    }

    /// Stop one approval window, or all of them: a device may stop one, never open one.
    public func stopApproval(_ id: String?) async throws {
        let path = id.map { "/v1/me/approvals/" + ($0.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed) ?? $0) }
        _ = try await send(try request(path ?? "/v1/me/approvals", method: "DELETE", timeout: 15))
    }

    /// Enrol this device's approval key (SubjectPublicKeyInfo, DER), with the person's PIN.
    public func enrolApprovalKey(publicKey: Data, pin: String) async throws -> JSONValue {
        let body: JSONValue = ["public_key": .string(publicKey.base64EncodedString()), "algorithm": "ES256", "pin": .string(pin)]
        return JSONValue.parse(try await send(try request("/v1/me/approval-keys", method: "POST", json: body, timeout: 30))) ?? .null
    }

    public func removeApprovalKey(deviceID: Int) async throws {
        _ = try await send(try request("/v1/me/approval-keys/\(deviceID)", method: "DELETE", timeout: 15))
    }

    // MARK: Modes (docs/design/modes.md)

    /// `GET /v1/me/mode`. A server without modes answers 404.
    public func mode() async throws -> ModeState {
        try ModeState.parse(JSONValue.parse(try await send(try request("/v1/me/mode", timeout: 15))) ?? .null)
            ?? { throw Failure("the server's mode was not one Ira knows") }()
    }

    /// `PUT /v1/me/mode`: the person chose a mode here.
    public func setMode(_ mode: IraMode) async throws -> ModeState {
        let data = try await send(try request("/v1/me/mode", method: "PUT", json: ["mode": .string(mode.rawValue)], timeout: 15))
        return ModeState.parse(JSONValue.parse(data) ?? .null) ?? ModeState(mode: mode, source: "hand")
    }

    /// `PUT /v1/me/mode/daily`: "Roz khud karo", Market mode by itself at each open (or off).
    public func setMarketDaily(_ on: Bool) async throws {
        _ = try await send(try request("/v1/me/mode/daily", method: "PUT", json: ["market": .bool(on)], timeout: 15))
    }

    /// `GET /v1/me/market`: the price feed. 404 when the server has none, 502 when it is down.
    public func market() async throws -> MarketFeed {
        guard let feed = MarketFeed.parse(JSONValue.parse(try await send(try request("/v1/me/market", timeout: 10))) ?? .null) else {
            throw Failure("the market feed sent no indices", status: 502)
        }
        return feed
    }

    /// `GET /v1/me/devices`: the person's paired devices, and which are connected now.
    public func devices() async throws -> [PairedDevice] {
        PairedDevice.parse(JSONValue.parse(try await send(try request("/v1/me/devices", timeout: 15))) ?? .null)
    }

    /// `GET /v1/me/activity`: what Ira did for the person lately, newest first, no contents.
    public func activity(limit: Int = 20) async throws -> [ServerActivity] {
        ServerActivity.parse(JSONValue.parse(try await send(try request("/v1/me/activity?limit=\(limit)", timeout: 15))) ?? .null)
    }

    // MARK: Your feed (docs/api.md): the feed's owner only; anyone else gets 404

    /// `GET /v1/me/feed/categories`: the categories with their counts. 404: no feed for this person.
    public func feedCategories() async throws -> [FeedCategory] {
        FeedCategory.list(JSONValue.parse(try await send(try request("/v1/me/feed/categories", timeout: 15))) ?? .null)
    }

    /// `GET /v1/me/feed`: a page of items, newest first, and whether older ones remain.
    public func feed(category: String?, section: String?, before: FeedItem? = nil, limit: Int = 50) async throws -> (items: [FeedItem], hasMore: Bool) {
        let path = "/v1/me/feed?" + AskClient.query(AskClient.feedQuery(category: category, section: section, before: before, limit: limit))
        let (data, response) = try await sendFor(try request(path, timeout: 20))
        let items = (JSONValue.parse(data)?.arrayValue ?? []).compactMap(FeedItem.init)
        return (items, response?.value(forHTTPHeaderField: "X-Has-More")?.lowercased() == "true")
    }

    static func feedQuery(category: String?, section: String?, before: FeedItem?, limit: Int) -> [(String, String)] {
        var pairs: [(String, String)] = [("limit", String(limit))]
        if let category { pairs.append(("category", category)) }
        if let section { pairs.append(("section", section)) }
        if let before {
            pairs.append(("before", String(before.at)))
            pairs.append(("before_id", String(before.id)))
        }
        return pairs
    }

    /// A query string with every value escaped, "+", "&" and "=" too: names may hold them.
    static func query(_ pairs: [(String, String)]) -> String {
        var allowed = CharacterSet.alphanumerics
        allowed.insert(charactersIn: "-._~")
        return pairs.map { name, value in
            "\(name)=\(value.addingPercentEncoding(withAllowedCharacters: allowed) ?? "")"
        }.joined(separator: "&")
    }

    /// `PUT /v1/me/feed/read`: read up to an item; every client of the person hears it.
    public func markFeedRead(_ mark: FeedReadMark) async throws -> FeedCounts? {
        FeedCounts(JSONValue.parse(try await send(try request("/v1/me/feed/read", method: "PUT", json: mark.json, timeout: 15))))
    }

    /// `PUT /v1/me/feed/{id}/ack`: "Theek hai" to a high item.
    public func ackFeed(_ id: Int) async throws -> FeedCounts? {
        FeedCounts(JSONValue.parse(try await send(try request("/v1/me/feed/\(id)/ack", method: "PUT", timeout: 15))))
    }

    /// `POST /v1/ask/stream`: each server-sent event as JSON, in order. With `category`, asked
    /// from inside that feed category: the answer goes to the category's own conversation.
    public func askStream(_ text: String, conversationID: String?, category: String? = nil, section: String? = nil) -> AsyncThrowingStream<JSONValue, Error> {
        AsyncThrowingStream { continuation in
            let task = Task {
                do {
                    var body: [String: JSONValue] = ["text": .string(text)]
                    if let conversationID { body["conversation_id"] = .string(conversationID) }
                    if let category {
                        body["category"] = .string(category)
                        if let section { body["section"] = .string(section) }
                    }
                    let request = try self.request("/v1/ask/stream", method: "POST", json: .object(body), timeout: 180)
                    let (bytes, response) = try await self.session.bytes(for: request)
                    let status = (response as? HTTPURLResponse)?.statusCode ?? 0
                    guard (200..<300).contains(status) else {
                        var data = Data()
                        for try await byte in bytes {
                            data.append(byte)
                            if data.count > 4096 { break }
                        }
                        throw Failure(AskClient.detail(data, status: status), status: status)
                    }
                    var parser = SSEParser()
                    for try await line in bytes.lines {
                        for event in parser.line(line) { continuation.yield(event) }
                    }
                    for event in parser.finish() { continuation.yield(event) }
                    continuation.finish()
                } catch let failure as Failure {
                    continuation.finish(throwing: failure)
                } catch is CancellationError {
                    continuation.finish()
                } catch {
                    continuation.finish(throwing: Failure("could not reach \(self.server): \(Pairing.reason(error))"))
                }
            }
            continuation.onTermination = { _ in task.cancel() }
        }
    }
}

/// Server-sent events: `data:` lines, an event per blank line. IRA sends one JSON
/// object per event.
public struct SSEParser: Sendable {
    private var data: [String] = []

    public init() {}

    /// Feed one line (without its line break); returns the events it completed.
    public mutating func line(_ line: String) -> [JSONValue] {
        if line.isEmpty { return finish() }
        if line.hasPrefix(":") { return [] }
        if line.hasPrefix("data:") {
            var value = String(line.dropFirst(5))
            if value.hasPrefix(" ") { value.removeFirst() }
            // URLSession's `lines` drops blank lines, so a data line also ends the
            // event before it: IRA never splits one event over several lines.
            let finished = finish()
            data.append(value)
            return finished
        }
        return []
    }

    /// The event in progress, if any.
    public mutating func finish() -> [JSONValue] {
        guard !data.isEmpty else { return [] }
        let text = data.joined(separator: "\n")
        data.removeAll()
        return JSONValue.parse(text).map { [$0] } ?? []
    }
}
