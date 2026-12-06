import AppKit
import Foundation

// MARK: - Discord protocol model
//
// This part holds the rules of the Discord local RPC protocol. It opens no
// socket and makes no network call, so `selftest` can check it on any Mac.

// An RPC frame has a 4-byte opcode, a 4-byte length, and then the JSON text.
// Both numbers are little-endian.
func encodeFrame(op: UInt32, json: Data) -> Data {
    var frame = Data()
    withUnsafeBytes(of: op.littleEndian) { frame.append(contentsOf: $0) }
    withUnsafeBytes(of: UInt32(json.count).littleEndian) { frame.append(contentsOf: $0) }
    frame.append(json)
    return frame
}

// A socket can give half a frame, or many frames, in one read. The decoder
// keeps the bytes of a partial frame until the next call.
struct FrameDecoder {
    // Discord sends small frames. A longer frame means that the stream is
    // bad. Then `append` throws, and the client drops the connection.
    static let maxLength = 1 << 20

    struct TooLong: Error, CustomStringConvertible {
        let length: Int
        var description: String { "a frame of \(length) bytes is too long" }
    }

    private var buffer = Data()

    mutating func append(_ data: Data) throws -> [(op: UInt32, json: Data)] {
        buffer.append(data)
        var frames: [(op: UInt32, json: Data)] = []
        while buffer.count >= 8 {
            let bytes = [UInt8](buffer.prefix(8))
            let op = readLE(bytes, at: 0)
            let length = Int(readLE(bytes, at: 4))
            guard length <= Self.maxLength else {
                buffer = Data()
                throw TooLong(length: length)
            }
            guard buffer.count >= 8 + length else { break }
            let start = buffer.startIndex + 8
            frames.append((op: op, json: Data(buffer[start..<start + length])))
            buffer = Data(buffer.dropFirst(8 + length))
        }
        return frames
    }

    private func readLE(_ bytes: [UInt8], at offset: Int) -> UInt32 {
        (0..<4).reduce(UInt32(0)) { $0 | UInt32(bytes[offset + $1]) << UInt32(8 * $1) }
    }
}

// The voice state of the user. The self flags come from the voice settings
// of the client. The server flags come from the voice state of the channel.
struct DiscordVoice: Equatable {
    var channelID: String?
    var selfMute = false
    var selfDeaf = false
    var serverMute = false
    var serverDeaf = false
    var suppress = false

    // The user can not be heard if any one of these flags is set.
    var muted: Bool { selfMute || selfDeaf || serverMute || serverDeaf || suppress }

    init(channelID: String?, muted: Bool) {
        self.channelID = channelID
        self.selfMute = muted
    }
}

// Change the voice state for one message from Discord. Each message has an
// event name (`evt`), a command name (`cmd`), and a `data` object. Only an
// event has the command `DISPATCH`. A reply to `SUBSCRIBE` can also name an
// event, but it holds no state. A reply with the event `ERROR` holds no state.
func applyDiscord(evt: String?, cmd: String, data: [String: Any]?, userID: String, to voice: inout DiscordVoice) {
    guard evt != "ERROR" else { return }
    let evt = cmd == "DISPATCH" ? evt : nil

    if cmd == "GET_VOICE_SETTINGS" || evt == "VOICE_SETTINGS_UPDATE" {
        if let mute = data?["mute"] as? Bool { voice.selfMute = mute }
        if let deaf = data?["deaf"] as? Bool { voice.selfDeaf = deaf }
    }

    if evt == "VOICE_CHANNEL_SELECT" {
        // A null channel ID means that the user left voice.
        voice.channelID = data?["channel_id"] as? String
        clearServerFlags(&voice)
    }

    if cmd == "GET_SELECTED_VOICE_CHANNEL" {
        guard let data else {
            voice.channelID = nil
            clearServerFlags(&voice)
            return
        }
        voice.channelID = data["id"] as? String
        // The top-level `mute` of an entry is a local mute by this user of
        // that person. It does not matter here. Only `voice_state` counts.
        // The reply is the full list. If the user is not in it, no server
        // flag holds.
        let entries = data["voice_states"] as? [[String: Any]] ?? []
        let entry = entries.first(where: { userIDOf($0) == userID })
        applyServerState(entry?["voice_state"] as? [String: Any], to: &voice)
    }

    if evt == "VOICE_STATE_UPDATE" || evt == "VOICE_STATE_CREATE" {
        if let data, userIDOf(data) == userID {
            applyServerState(data["voice_state"] as? [String: Any], to: &voice)
        }
    }
}

private func userIDOf(_ entry: [String: Any]) -> String? {
    (entry["user"] as? [String: Any])?["id"] as? String
}

private func clearServerFlags(_ voice: inout DiscordVoice) {
    voice.serverMute = false
    voice.serverDeaf = false
    voice.suppress = false
}

private func applyServerState(_ state: [String: Any]?, to voice: inout DiscordVoice) {
    voice.serverMute = state?["mute"] as? Bool ?? false
    voice.serverDeaf = state?["deaf"] as? Bool ?? false
    voice.suppress = state?["suppress"] as? Bool ?? false
}

// What the client does after `AUTHENTICATE` returns an error.
enum AuthErrorStep: Equatable {
    case refresh         // get a new token, then authenticate again
    case waitForRefresh  // a refresh failed a short time ago; try again later
    case stop            // a new token failed too; wait for the user
}

// A token that is new (from a refresh or from `AUTHORIZE`) and still fails
// will not work after one more refresh. Then the client stops refreshing.
// While it is stopped (`blocked`), it only tries the same token again, at a
// slow interval. The stop ends when that token works, when the user connects
// Discord again, or when the credentials file changes.
func afterAuthenticateError(freshToken: Bool, blocked: Bool, refreshAllowed: Bool) -> AuthErrorStep {
    if freshToken || blocked { return .stop }
    return refreshAllowed ? .refresh : .waitForRefresh
}

// The status while AUTHENTICATE fails and the refresh fails too. Both paths
// of that loop use this text, so the status stays the same and logs once.
func authFailureStatus(auth: String, refresh: String) -> String {
    "authentication failed: \(auth) (\(refresh))"
}

// MARK: - Credentials
//
// The file holds the client secret and the tokens. Only the user can read it.
// The access token lasts about 7 days.

struct DiscordCredentials: Codable {
    var clientID: String
    var clientSecret: String
    var accessToken: String
    var refreshToken: String
    var expiresAt: Date

    // Refresh the token when less than one hour is left.
    func needsRefresh(now: Date) -> Bool {
        expiresAt.timeIntervalSince(now) < 3600
    }

    // The path comes from the environment at the time of use.
    static var path: String {
        let env = ProcessInfo.processInfo.environment
        let data = env["XDG_DATA_HOME"].flatMap { $0.isEmpty ? nil : $0 }
            ?? NSHomeDirectory() + "/.local/share"
        return data + "/gamekeys/discord.json"
    }

    static func load() -> DiscordCredentials? {
        guard let data = FileManager.default.contents(atPath: path) else { return nil }
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .iso8601
        return try? decoder.decode(DiscordCredentials.self, from: data)
    }

    // The temporary file has mode 0600 from the start. The rename then
    // replaces the old file in one step. The file never has wider rights.
    func save() throws {
        let encoder = JSONEncoder()
        encoder.dateEncodingStrategy = .iso8601
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
        let json = try encoder.encode(self)

        let target = Self.path
        let dir = (target as NSString).deletingLastPathComponent
        try FileManager.default.createDirectory(
            atPath: dir, withIntermediateDirectories: true,
            attributes: [.posixPermissions: 0o700])

        let temp = dir + "/.discord.json.\(getpid()).tmp"
        unlink(temp)
        let fd = open(temp, O_WRONLY | O_CREAT | O_EXCL, 0o600)
        guard fd >= 0 else { throw POSIXError(POSIXErrorCode(rawValue: errno) ?? .EIO) }
        do {
            try json.withUnsafeBytes { raw in
                var offset = 0
                while offset < raw.count {
                    let n = write(fd, raw.baseAddress! + offset, raw.count - offset)
                    guard n > 0 else { throw POSIXError(POSIXErrorCode(rawValue: errno) ?? .EIO) }
                    offset += n
                }
            }
            fsync(fd)
            close(fd)
        } catch {
            close(fd)
            unlink(temp)
            throw error
        }
        guard rename(temp, target) == 0 else {
            let code = POSIXErrorCode(rawValue: errno) ?? .EIO
            unlink(temp)
            throw POSIXError(code)
        }
    }
}

// MARK: - Client
//
// The client keeps one connection to the local Discord app. It reads the voice
// state and tells the menu each change. It never changes the state of Discord.
//
// All socket work and all state of the client stay on its own serial queue.
// `onChange` and the `inputDevice` property are on the main queue.

// If a voice state subscription fails with a scope error, add the scope that
// the error names here. Then run `gamekeys discord-setup` again.
private let discordScopes = ["rpc", "rpc.voice.read"]
private let discordTokenURL = URL(string: "https://discord.com/api/oauth2/token")!
private let discordRedirect = "http://127.0.0.1"

// The error text of a failed step. It never holds a secret or a token.
struct DiscordError: Error, CustomStringConvertible {
    let description: String
}

// The temporary directory of the user. An app that LaunchServices opens can
// lack the TMPDIR variable, so ask the system.
func darwinTempDir() -> String {
    let size = confstr(_CS_DARWIN_USER_TEMP_DIR, nil, 0)
    guard size > 0 else { return NSTemporaryDirectory() }
    var buffer = [CChar](repeating: 0, count: size)
    guard confstr(_CS_DARWIN_USER_TEMP_DIR, &buffer, size) > 0 else { return NSTemporaryDirectory() }
    return String(cString: buffer)
}

// Connect to a Unix socket. Return the descriptor, or nil.
func connectUnixSocket(_ path: String) -> Int32? {
    var addr = sockaddr_un()
    let bytes = Array(path.utf8)
    guard bytes.count < MemoryLayout.size(ofValue: addr.sun_path) else { return nil }
    let fd = socket(AF_UNIX, SOCK_STREAM, 0)
    guard fd >= 0 else { return nil }
    // A write to a closed socket must give an error, not stop the process.
    var one: Int32 = 1
    setsockopt(fd, SOL_SOCKET, SO_NOSIGPIPE, &one, socklen_t(MemoryLayout<Int32>.size))
    // A write never waits more than 5 s. The client then drops the connection.
    var limit = timeval(tv_sec: 5, tv_usec: 0)
    setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &limit, socklen_t(MemoryLayout<timeval>.size))
    addr.sun_family = sa_family_t(AF_UNIX)
    withUnsafeMutableBytes(of: &addr.sun_path) { raw in
        raw.copyBytes(from: bytes)
        raw[bytes.count] = 0
    }
    let size = socklen_t(MemoryLayout<sockaddr_un>.size)
    let result = withUnsafePointer(to: &addr) {
        $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { Darwin.connect(fd, $0, size) }
    }
    guard result == 0 else {
        close(fd)
        return nil
    }
    return fd
}

// A form body for the token endpoint. Each value is percent-encoded.
private func formBody(_ fields: [String: String]) -> Data {
    let allowed = CharacterSet(charactersIn:
        "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-._~")
    let pairs = fields.sorted { $0.key < $1.key }.map { key, value in
        "\(key)=\(value.addingPercentEncoding(withAllowedCharacters: allowed) ?? "")"
    }
    return Data(pairs.joined(separator: "&").utf8)
}

// The text of an `ERROR` reply, for example "4006 Not authenticated".
private func errorText(_ data: [String: Any]?) -> String {
    let code = data?["code"].map { "\($0) " } ?? ""
    return code + (data?["message"] as? String ?? "unknown error")
}

final class DiscordClient {
    // Gets the voice state and a one-line status for the menu. The voice is
    // nil while the client has no authenticated connection.
    var onChange: ((DiscordVoice?, String) -> Void)?
    // The input device of Discord. Nil while the client has no connection.
    private(set) var inputDevice: (id: String, name: String)?

    private struct Authorize {
        let clientID: String
        let clientSecret: String
        let completion: ((Result<String, DiscordError>) -> Void)?
    }

    private enum Phase { case idle, connecting, ready }

    private let retryDelay: TimeInterval = 5
    // A failed token refresh waits this long before the next try.
    private let refreshDelay: TimeInterval = 30
    // While the client is stopped after a failed new token, it tries the same
    // token again at this interval. It never refreshes then.
    private let blockedRetryDelay: TimeInterval = 300
    // The longest wait for an answer from Discord, and for the approval of
    // the user in the prompt of `AUTHORIZE`.
    private let answerTimeout: TimeInterval = 15
    private let approvalTimeout: TimeInterval = 300

    private let queue = DispatchQueue(label: "com.zaid.gamekeys.discord")

    // The state below is only for the queue of the client.
    private var phase = Phase.idle
    private var stopped = false
    // Each connection gets a new number. A late callback of an old
    // connection sees a different number and does nothing.
    private var generation = 0
    private var timeoutID = 0
    private var fd: Int32 = -1
    private var source: DispatchSourceRead?
    private var decoder = FrameDecoder()
    private var pending: [String: (String?, [String: Any]?) -> Void] = [:]
    private var authorizing: Authorize?
    private var creds: DiscordCredentials?
    private var refreshed = false
    private var refreshNotBefore = Date.distantPast
    private var refreshFailure = "token refresh failed"
    // The AUTHENTICATE error of this attempt, if a refresh runs because of it.
    private var authFailure: String?
    // After a stop (see `afterAuthenticateError`): the access token in the
    // file at that time, and the status. The client only sends AUTHENTICATE
    // with this token, every 5 minutes. It never refreshes it. A success, a
    // new token in the file, or `reauthorize` ends the stop.
    private var blockedToken: String?
    private var blockedReason = ""
    // The last note in the log. The same note again goes to the log only
    // after the client has a full connection between them.
    private var lastNote: String?
    private var userID = ""
    private var voice = DiscordVoice(channelID: nil, muted: false)
    private var device: (id: String, name: String)?
    private var stateChannel: String?
    private var synced = false
    private var pushToTalkLogged = false
    private var line = ""
    private var published: (voice: DiscordVoice?, line: String, device: (id: String, name: String)?)?

    func start() {
        queue.async {
            self.stopped = false
            self.attempt()
        }
    }

    func stop() {
        queue.async {
            self.stopped = true
            self.teardown()
            self.phase = .idle
        }
    }

    // Run the `AUTHORIZE` flow again, with the client ID and the secret from
    // the credentials file. Discord shows a prompt to the user. Call it on
    // the main queue.
    func reauthorize() {
        guard let stored = DiscordCredentials.load() else {
            log("discord: no credentials file at \(DiscordCredentials.path), so Connect Discord stops")
            let alert = NSAlert()
            alert.messageText = "Discord is not set up"
            alert.informativeText = "Run this command in a terminal, then try again:\n\ngamekeys discord-setup"
            NSApp.activate()
            alert.runModal()
            return
        }
        authorize(clientID: stored.clientID, clientSecret: stored.clientSecret)
    }

    // Open a new connection and run `AUTHORIZE`. On success, save the new
    // credentials, then continue as a normal connection. The completion gets
    // the user name, on the queue of the client.
    func authorize(clientID: String, clientSecret: String,
                   completion: ((Result<String, DiscordError>) -> Void)? = nil) {
        queue.async {
            self.authorizing?.completion?(.failure(DiscordError(description: "a new authorization started")))
            self.authorizing = Authorize(clientID: clientID, clientSecret: clientSecret, completion: completion)
            self.stopped = false
            self.attempt()
        }
    }

    // The credentials file can change, for example after `discord-setup`.
    // Connect again at once if the client has no connection, or if the file
    // holds a different token. While the client is stopped, only a new token
    // starts an attempt at once. The slow retry of the stop stays as it is.
    func credentialsMayHaveChanged() {
        queue.async {
            guard !self.stopped, self.phase != .connecting else { return }
            if self.phase == .ready {
                guard let stored = DiscordCredentials.load(),
                      stored.accessToken != self.creds?.accessToken else { return }
                log("discord: the credentials file changed, so connect again")
            } else if let blocked = self.blockedToken,
                      DiscordCredentials.load()?.accessToken == blocked {
                return
            }
            self.attempt()
        }
    }

    // MARK: Connection

    private func attempt() {
        teardown()
        phase = .connecting
        refreshed = false
        authFailure = nil
        if let auth = authorizing {
            openSocket(clientID: auth.clientID)
            return
        }
        guard let stored = DiscordCredentials.load() else {
            return fail("not set up (run gamekeys discord-setup)")
        }
        if let blocked = blockedToken, stored.accessToken != blocked {
            blockedToken = nil
            log("discord: the credentials file has a new token, so try again")
        }
        creds = stored
        // While the client is stopped, it only tries the stored token. It
        // never refreshes it and never writes the file.
        if blockedToken == nil, stored.needsRefresh(now: Date()) {
            refresh { self.openSocket(clientID: stored.clientID) }
        } else {
            openSocket(clientID: stored.clientID)
        }
    }

    private func openSocket(clientID: String) {
        let dir = darwinTempDir()
        let paths = (0...9).map { (dir as NSString).appendingPathComponent("discord-ipc-\($0)") }
        guard let socket = paths.lazy.compactMap(connectUnixSocket).first else {
            return fail("Discord not running")
        }
        fd = socket
        let source = DispatchSource.makeReadSource(fileDescriptor: socket, queue: queue)
        source.setEventHandler { [weak self] in self?.readAvailable() }
        source.setCancelHandler { close(socket) }
        source.resume()
        self.source = source
        armTimeout(answerTimeout)
        send(op: 0, ["v": 1, "client_id": clientID])
    }

    // Close the connection and forget its state. Each late callback of the
    // old connection then does nothing.
    private func teardown() {
        generation += 1
        timeoutID += 1
        source?.cancel()
        source = nil
        fd = -1
        decoder = FrameDecoder()
        pending = [:]
        userID = ""
        voice = DiscordVoice(channelID: nil, muted: false)
        device = nil
        stateChannel = nil
        synced = false
        pushToTalkLogged = false
    }

    // Stop the connection, tell the menu why, and try again after `delay`
    // (5 s if nil).
    private func fail(_ reason: String, retryAfter delay: TimeInterval? = nil) {
        teardown()
        phase = .idle
        if let auth = authorizing {
            authorizing = nil
            auth.completion?(.failure(DiscordError(description: reason)))
        }
        emit(nil, reason)
        let gen = generation
        queue.asyncAfter(deadline: .now() + (delay ?? retryDelay)) { [weak self] in
            guard let self, !self.stopped, self.generation == gen, self.phase == .idle else { return }
            self.attempt()
        }
    }

    private func armTimeout(_ seconds: TimeInterval, _ reason: String = "no answer from Discord") {
        timeoutID += 1
        let id = timeoutID
        queue.asyncAfter(deadline: .now() + seconds) { [weak self] in
            guard let self, self.timeoutID == id, self.phase == .connecting else { return }
            self.fail(reason)
        }
    }

    private func readAvailable() {
        guard fd >= 0 else { return }
        var buffer = [UInt8](repeating: 0, count: 65_536)
        let count = read(fd, &buffer, buffer.count)
        if count == 0 { return fail("Discord closed the connection") }
        if count < 0 {
            if errno == EAGAIN || errno == EINTR { return }
            return fail("read failed: \(String(cString: strerror(errno)))")
        }
        let frames: [(op: UInt32, json: Data)]
        do {
            frames = try decoder.append(Data(buffer[0..<count]))
        } catch {
            return fail("bad data from Discord: \(error)")
        }
        // A frame can end the connection. Then skip the frames after it.
        let gen = generation
        for frame in frames where generation == gen {
            handle(op: frame.op, json: frame.json)
        }
    }

    private func send(op: UInt32, _ payload: [String: Any]) {
        guard fd >= 0, let json = try? JSONSerialization.data(withJSONObject: payload) else { return }
        let frame = encodeFrame(op: op, json: json)
        let socket = fd
        let ok = frame.withUnsafeBytes { raw -> Bool in
            var offset = 0
            while offset < raw.count {
                let n = write(socket, raw.baseAddress! + offset, raw.count - offset)
                if n < 0 && errno == EINTR { continue }
                guard n > 0 else { return false }
                offset += n
            }
            return true
        }
        if !ok { fail("write failed: \(String(cString: strerror(errno)))") }
    }

    // Send a command. The reply goes to `reply` with its event and data.
    private func command(_ name: String, args: [String: Any] = [:], evt: String? = nil,
                         reply: @escaping (String?, [String: Any]?) -> Void) {
        guard fd >= 0 else { return }
        let nonce = UUID().uuidString
        var message: [String: Any] = ["cmd": name, "args": args, "nonce": nonce]
        if let evt { message["evt"] = evt }
        pending[nonce] = reply
        send(op: 1, message)
    }

    private func handle(op: UInt32, json: Data) {
        let message = (try? JSONSerialization.jsonObject(with: json)) as? [String: Any] ?? [:]
        switch op {
        case 1:
            let cmd = message["cmd"] as? String ?? ""
            let evt = message["evt"] as? String
            let data = message["data"] as? [String: Any]
            if cmd == "DISPATCH" {
                event(evt ?? "", data)
            } else if let nonce = message["nonce"] as? String, let reply = pending.removeValue(forKey: nonce) {
                reply(evt, data)
            }
        case 2:
            fail("Discord closed the connection: \(message["message"] as? String ?? "no reason")")
        case 3:
            // A ping. Send the same data back as a pong.
            send(op: 4, message)
        default:
            break
        }
    }

    private func event(_ evt: String, _ data: [String: Any]?) {
        switch evt {
        case "READY":
            ready()
        case "ERROR":
            fail("Discord error: \(errorText(data))")
        default:
            apply(evt: evt, cmd: "DISPATCH", data: data)
        }
    }

    // MARK: Authorization

    // The handshake is done. Get a code if `AUTHORIZE` runs, then
    // authenticate.
    private func ready() {
        guard phase == .connecting, userID.isEmpty else { return }
        guard let auth = authorizing else { return authenticate() }
        emit(nil, "waiting for approval in Discord")
        armTimeout(approvalTimeout, "no approval in Discord")
        command("AUTHORIZE", args: ["client_id": auth.clientID, "scopes": discordScopes]) { evt, data in
            guard evt != "ERROR", let code = data?["code"] as? String else {
                return self.fail("authorization failed: \(errorText(data))")
            }
            self.armTimeout(self.answerTimeout)
            self.requestToken(clientID: auth.clientID, secret: auth.clientSecret, fields: [
                "grant_type": "authorization_code", "code": code, "redirect_uri": discordRedirect,
            ], oldRefresh: nil) { result in
                switch result {
                case .failure(let error):
                    self.fail("token exchange failed: \(error)")
                case .success(let fresh):
                    do {
                        try fresh.save()
                    } catch {
                        return self.fail("could not save the credentials: \(error.localizedDescription)")
                    }
                    log("discord: saved new credentials to \(DiscordCredentials.path)")
                    self.creds = fresh
                    self.refreshNotBefore = .distantPast
                    self.blockedToken = nil
                    self.authenticate()
                }
            }
        }
    }

    private func authenticate() {
        guard let creds else { return fail("not set up (run gamekeys discord-setup)") }
        command("AUTHENTICATE", args: ["access_token": creds.accessToken]) { evt, data in
            if evt == "ERROR" {
                // The log must never show the token, also if Discord puts it
                // in the error text.
                let text = errorText(data).replacingOccurrences(of: creds.accessToken, with: "<token>")
                // The token can be revoked before its expiry. Refresh it one
                // time, then try again.
                switch afterAuthenticateError(freshToken: self.refreshed || self.authorizing != nil,
                                              blocked: self.blockedToken != nil,
                                              refreshAllowed: Date() >= self.refreshNotBefore) {
                case .refresh:
                    self.note("authentication failed (\(text)), so refresh the token")
                    self.authFailure = text
                    self.refresh { self.authenticate() }
                case .waitForRefresh:
                    self.fail(authFailureStatus(auth: text, refresh: self.refreshFailure))
                case .stop:
                    // A refresh would not help, so do not ask Discord for
                    // tokens again and again. Try the same token again
                    // slowly, and keep the status of the first stop.
                    if self.blockedToken == nil {
                        self.blockedToken = DiscordCredentials.load()?.accessToken ?? creds.accessToken
                        self.blockedReason = "authentication failed: \(text) (use Connect Discord…)"
                    }
                    self.fail(self.blockedReason, retryAfter: self.blockedRetryDelay)
                }
                return
            }
            let user = data?["user"] as? [String: Any]
            guard let id = user?["id"] as? String else {
                return self.fail("authentication failed: no user in the reply")
            }
            if self.blockedToken != nil {
                self.blockedToken = nil
                log("discord: the stored token works again")
            }
            self.userID = id
            let name = user?["username"] as? String ?? id
            if let auth = self.authorizing {
                self.authorizing = nil
                auth.completion?(.success(name))
            }
            self.subscribe()
        }
    }

    // Get a new access token with the refresh token. Then run `next`.
    private func refresh(then next: @escaping () -> Void) {
        guard let old = creds else { return fail("not set up (run gamekeys discord-setup)") }
        // Do not ask Discord again and again for a token that it refused.
        guard Date() >= refreshNotBefore else { return fail(refreshFailure) }
        refreshed = true
        armTimeout(answerTimeout)
        requestToken(clientID: old.clientID, secret: old.clientSecret, fields: [
            "grant_type": "refresh_token", "refresh_token": old.refreshToken,
        ], oldRefresh: old.refreshToken, keepNewToken: true) { result in
            switch result {
            case .failure(let error):
                self.refreshNotBefore = Date() + self.refreshDelay
                self.refreshFailure = "token refresh failed: \(error)"
                // Name both faults if AUTHENTICATE failed first. The next
                // attempt in the backoff (`.waitForRefresh`) shows the same
                // status, so the status does not flip.
                self.fail(self.authFailure.map {
                    authFailureStatus(auth: $0, refresh: self.refreshFailure)
                } ?? self.refreshFailure)
            case .success:
                // `requestToken` has saved the new credentials.
                next()
            }
        }
    }

    // Keep the credentials of a successful refresh, in memory and in the file.
    private func keepRefreshed(_ fresh: DiscordCredentials) {
        creds = fresh
        do {
            try fresh.save()
            note("refreshed the token")
        } catch {
            note("refreshed the token, but could not save it: \(error.localizedDescription)")
        }
    }

    // Post a form to the token endpoint. The result comes back on the queue
    // of the client, and only for the same connection. If `keepNewToken` is
    // true, a new token is saved first, also for an old connection.
    private func requestToken(clientID: String, secret: String, fields: [String: String],
                              oldRefresh: String?, keepNewToken: Bool = false,
                              done: @escaping (Result<DiscordCredentials, DiscordError>) -> Void) {
        var form = fields
        form["client_id"] = clientID
        form["client_secret"] = secret
        var request = URLRequest(url: discordTokenURL, timeoutInterval: answerTimeout)
        request.httpMethod = "POST"
        request.setValue("application/x-www-form-urlencoded", forHTTPHeaderField: "Content-Type")
        request.setValue("gamekeys", forHTTPHeaderField: "User-Agent")
        request.httpBody = formBody(form)
        let gen = generation
        URLSession.shared.dataTask(with: request) { data, response, error in
            let now = Date()
            let result: Result<DiscordCredentials, DiscordError>
            let json = data.flatMap { try? JSONSerialization.jsonObject(with: $0) } as? [String: Any]
            let status = (response as? HTTPURLResponse)?.statusCode ?? 0
            if let error {
                result = .failure(DiscordError(description: error.localizedDescription))
            } else if status != 200 {
                // Only the error code goes in the log, not the body.
                let code = json?["error"] as? String ?? ""
                result = .failure(DiscordError(description: "HTTP \(status) \(code)"))
            } else if let access = json?["access_token"] as? String,
                      let refresh = json?["refresh_token"] as? String ?? oldRefresh,
                      let expiresIn = json?["expires_in"] as? Double {
                result = .success(DiscordCredentials(
                    clientID: clientID, clientSecret: secret, accessToken: access,
                    refreshToken: refresh, expiresAt: now + expiresIn))
            } else {
                result = .failure(DiscordError(description: "the reply has no token"))
            }
            self.queue.async {
                // A refresh makes the old refresh token useless. Thus save the
                // new token before the check of the connection. Only the next
                // step of the connection stops if the connection changed.
                if keepNewToken, case .success(let fresh) = result {
                    self.keepRefreshed(fresh)
                }
                guard self.generation == gen else { return }
                done(result)
            }
        }.resume()
    }

    // MARK: Voice state

    private func subscribe() {
        let core: (String?, [String: Any]?) -> Void = { evt, data in
            if evt == "ERROR" { self.fail("Discord error: \(errorText(data))") }
        }
        command("GET_VOICE_SETTINGS") { evt, data in
            guard evt != "ERROR" else { return core(evt, data) }
            self.apply(evt: nil, cmd: "GET_VOICE_SETTINGS", data: data)
        }
        command("GET_SELECTED_VOICE_CHANNEL") { evt, data in
            guard evt != "ERROR" else { return core(evt, data) }
            // The start state is complete now.
            self.phase = .ready
            self.timeoutID += 1
            self.synced = true
            self.lastNote = nil
            self.apply(evt: nil, cmd: "GET_SELECTED_VOICE_CHANNEL", data: data)
        }
        command("SUBSCRIBE", evt: "VOICE_SETTINGS_UPDATE", reply: core)
        command("SUBSCRIBE", evt: "VOICE_CHANNEL_SELECT", reply: core)
    }

    private func apply(evt: String?, cmd: String, data: [String: Any]?) {
        applyDiscord(evt: evt, cmd: cmd, data: data, userID: userID, to: &voice)
        if cmd == "GET_VOICE_SETTINGS" || evt == "VOICE_SETTINGS_UPDATE" {
            readSettings(data)
        }
        guard synced else { return }
        followChannel(afterSelected: cmd == "GET_SELECTED_VOICE_CHANNEL")
        let state = voice.channelID == nil ? "not in voice" : "in voice, \(voice.muted ? "muted" : "live")"
        emit(voice, "connected, \(state)")
    }

    private func readSettings(_ data: [String: Any]?) {
        if let input = data?["input"] as? [String: Any], let id = input["device_id"] as? String {
            let devices = input["available_devices"] as? [[String: Any]] ?? []
            let name = devices.first { $0["id"] as? String == id }?["name"] as? String ?? id
            device = (id, name)
        }
        let mode = (data?["mode"] as? [String: Any])?["type"] as? String
        if mode == "PUSH_TO_TALK" && !pushToTalkLogged {
            pushToTalkLogged = true
            log("discord: push-to-talk is on; the mic dot shows live whenever Discord is not muted")
        }
    }

    // The server flags come from the voice state events of one channel.
    // When the channel changes, move the subscriptions to the new channel.
    private func followChannel(afterSelected: Bool) {
        let channel = voice.channelID
        guard channel != stateChannel else { return }
        let events = ["VOICE_STATE_UPDATE", "VOICE_STATE_CREATE"]
        if let old = stateChannel {
            for evt in events {
                command("UNSUBSCRIBE", args: ["channel_id": old], evt: evt) { reply, data in
                    if reply == "ERROR" { log("discord: UNSUBSCRIBE \(evt) failed: \(errorText(data))") }
                }
            }
        }
        stateChannel = channel
        guard let channel else { return }
        for evt in events {
            // A scope error shows here. See `discordScopes`.
            command("SUBSCRIBE", args: ["channel_id": channel], evt: evt) { reply, data in
                if reply == "ERROR" { log("discord: SUBSCRIBE \(evt) failed: \(errorText(data))") }
            }
        }
        // An event of a channel change has no voice states. Read them.
        if !afterSelected {
            command("GET_SELECTED_VOICE_CHANNEL") { evt, data in
                guard evt != "ERROR" else {
                    return log("discord: GET_SELECTED_VOICE_CHANNEL failed: \(errorText(data))")
                }
                self.apply(evt: nil, cmd: "GET_SELECTED_VOICE_CHANNEL", data: data)
            }
        }
    }

    // Log a step that is not a status. A loop that never connects then logs
    // its step one time only.
    private func note(_ text: String) {
        guard text != lastNote else { return }
        lastNote = text
        log("discord: \(text)")
    }

    // Tell the menu the state. Log the status line only when it changes.
    private func emit(_ voice: DiscordVoice?, _ status: String) {
        if status != line {
            log("discord: \(status)")
            line = status
        }
        let device = self.device
        if let old = published, old.voice == voice, old.line == status,
           old.device?.id == device?.id, old.device?.name == device?.name {
            return
        }
        published = (voice, status, device)
        DispatchQueue.main.async {
            self.inputDevice = device
            self.onChange?(voice, status)
        }
    }
}

// MARK: - Setup

// Read the client ID and the secret from 1Password, run `AUTHORIZE`, and save
// the credentials. Discord shows a prompt that the user must approve.
func discordSetup() -> Int32 {
    let opPath = "/opt/homebrew/bin/op"
    func opRead(_ field: String) -> String? {
        let ref = "op://Personal Development/discord gamekeys/\(field)"
        // Keep stderr out of the value. A warning of op must not become a
        // part of the secret.
        let result = FileManager.default.isExecutableFile(atPath: opPath)
            ? run(opPath, ["read", ref], stderrInOutput: false)
            : run("/usr/bin/env", ["op", "read", ref], stderrInOutput: false)
        guard result.status == 0 else {
            // Show only stderr. It is an error text of op, not a secret.
            print("could not read \(field) with op: \(result.error)")
            return nil
        }
        guard !result.output.isEmpty else {
            print("could not read \(field) with op: the value is empty")
            return nil
        }
        return result.output
    }
    guard let clientID = opRead("client_id"), let clientSecret = opRead("client_secret") else { return 1 }

    print("Approve the prompt in Discord…")
    let client = DiscordClient()
    let done = DispatchSemaphore(value: 0)
    var outcome: Result<String, DiscordError> = .failure(DiscordError(description: "no result"))
    client.authorize(clientID: clientID, clientSecret: clientSecret) { result in
        outcome = result
        done.signal()
    }
    // The client works on its own queue. This command has no user interface,
    // so the main thread can wait.
    done.wait()
    client.stop()

    switch outcome {
    case .failure(let error):
        print("Discord setup failed: \(error)")
        return 1
    case .success(let name):
        print("connected as \(name)")
        // A running menu then connects with the new credentials.
        DistributedNotificationCenter.default().postNotificationName(
            changedNotification, object: nil, userInfo: nil, deliverImmediately: true)
        return 0
    }
}
