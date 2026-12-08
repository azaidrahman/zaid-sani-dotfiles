import AppKit

// The corner card: a small floating card for punch, for the focus sound, and
// for YouTube Music.
//
// The card has three sections. From the top, they are the punch section, the
// focus section, and the music section. A section shows only when it has
// content, and the card hides when no section has content. The card grows up
// from its corner. Thus the music section does not move when a section above
// it shows.
//
// The punch section shows the open punch session: the focus or the topic,
// the end time, the time that remains, and a bar. A pause is amber. After
// the end of the timebox the section shows the time past the end, with a
// plus sign. With no session, the section shows "No punch running" and the
// full card gets a red outline. This red look shows only from Monday to
// Friday, from 08:00 to 17:00, and only on a Mac that had input in the last
// 5 minutes.
//
// The music section is the mini player for YouTube Music for Desktop
// (YTMDesktop2). It shows the album art, the title, the artist, and the
// position of the current track.
//
// The focus section shows the focus sound that the command "ytm-focus"
// plays: the title, the mood, and the volume.
//
// When the pointer is on the card, the card becomes almost transparent, and
// clicks go through it. Hold Option to make it solid again. Then each
// section shows its buttons, and you can drag the card.
//
// The card goes on the second monitor from the left. AeroSpace numbers the
// monitors in the same order, so this is AeroSpace monitor 2. The card is a
// non-activating panel, and AeroSpace does not manage it. Thus the card
// stays on the screen when you change the workspace. The position is kept
// as an offset from the bottom-right corner of the monitor.
//
// If only one monitor is connected, the card is hidden. Then the program
// shows the punch session in a pill on the notch, with the same states.
//
// The LaunchAgent com.zaid.corner-card starts this program at login.
//
// Usage:
//   corner-card                           Run the card.
//   corner-card toggle|show|hide|reset    Send a command to the card.
//   corner-card decide <options>          Print the look of the punch section.
//   corner-card snapshot <png> <options>  Draw the card into a PNG file.
//   corner-card presses <press>...        Print the answer to each press.
//   corner-card buttons <kind>            Print the buttons of one look.
//
// "hide" keeps the music section hidden until "show" or "toggle". "reset"
// puts the card back in the bottom-right corner. "ytm mini" runs these
// commands. They do not change the punch section.
//
// "decide" and "snapshot" are for tests. They open no window. Their options:
//   --state <file>|none    The state file of punch.
//   --now <time>           The time, for example 2026-12-07T10:20:00.
//   --idle <seconds>       The time since the last input.
//   --off <date>           The date in the "off for today" file.
//   --hidden               The hide flag of the punch section is set.
// "snapshot" also takes --music (show a music section), --focus (show a
// focus section), --active (show the buttons), and --pill (draw the pill, not
// the card).
// "decide" prints one line with these fields, with a tab between them:
// kind, title, detail, clock, progress, outline.
// "presses" is also for tests. It tells which presses on the buttons of the
// punch section count. See the struct Presses.
// "buttons" is also for tests. It prints each button of one look as its word
// and its command. See the function buttonPlan.
// "focus <file>" is also for tests. It prints the title and the detail of the
// focus sound in a state file, or "none".
//
// Punch data: the program reads ~/.local/state/punch.json one time each
// second. It starts no other program to do that. punch.py writes the file.
// The file ~/.local/state/punch-pill.hidden hides the session, and
// ~/.local/state/punch-off-day holds the date of "off for today".
//
// Focus data: the program reads ~/.local/state/focus.json one time each
// second. The command "ytm-focus" writes the file.
//
// Music data: the program reads the Local API at http://127.0.0.1:13091 one
// time each second. If ${XDG_DATA_HOME:-~/.local/share}/ytm/token exists,
// the program sends the token. "ytm pair" makes the token.

let home = NSHomeDirectory()
let statePath = home + "/.local/state/punch.json"
let sectionFlagPath = home + "/.local/state/punch-pill.hidden"
let offDayPath = home + "/.local/state/punch-off-day"
let focusPath = home + "/.local/state/focus.json"

func fail(_ text: String) -> Never {
    FileHandle.standardError.write((text + "\n").data(using: .utf8)!)
    exit(2)
}

// MARK: - Punch: the session and its look

// punch.py writes each time as a local time with no time zone. The seconds
// can have a fraction. ISO8601DateFormatter refuses these strings.
func formatter(_ format: String) -> DateFormatter {
    let f = DateFormatter()
    f.locale = Locale(identifier: "en_US_POSIX")
    f.timeZone = .current
    f.dateFormat = format
    return f
}

let isoFraction = formatter("yyyy-MM-dd'T'HH:mm:ss.SSSSSS")
let isoPlain = formatter("yyyy-MM-dd'T'HH:mm:ss")
let dayFormat = formatter("yyyy-MM-dd")
let hourMinute = formatter("HH:mm")

func parseTime(_ value: Any?) -> Date? {
    guard let s = value as? String else { return nil }
    return isoFraction.date(from: s) ?? isoPlain.date(from: s)
}

struct Session {
    var topic: String
    var focus: String
    var start: Date
    var plannedEnd: Date
    var minutes: Double
    // The seconds of the pauses that are closed.
    var pausedSeconds: Double
    var pausedAt: Date?
    var scoreDue: Date?
}

// punch.py replaces the state file in one step, so a read gets a full file
// or no file. A file that does not parse counts as no session.
func readSession(_ path: String) -> Session? {
    guard let data = FileManager.default.contents(atPath: path),
          let d = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
          let topic = d["topic"] as? String,
          let start = parseTime(d["start"]),
          let end = parseTime(d["planned_end"])
    else { return nil }
    var paused = 0.0
    for p in d["pauses"] as? [[String: Any]] ?? [] {
        if let from = parseTime(p["from"]), let to = parseTime(p["to"]) {
            paused += to.timeIntervalSince(from)
        }
    }
    return Session(
        topic: topic,
        focus: d["focus"] as? String ?? "",
        start: start,
        plannedEnd: end,
        minutes: (d["minutes"] as? NSNumber)?.doubleValue ?? end.timeIntervalSince(start) / 60,
        pausedSeconds: paused,
        pausedAt: parseTime(d["paused_at"]),
        scoreDue: parseTime(d["score_due"]))
}

// 83 -> "1:23", 3723 -> "1:02:03"
func clock(_ t: Double) -> String {
    let s = max(0, Int(t)), h = s / 3600, m = s / 60 % 60, sec = s % 60
    return h > 0 ? String(format: "%d:%02d:%02d", h, m, sec) : String(format: "%d:%02d", m, sec)
}

enum Kind: String { case running, paused, over, idle, none }

struct PunchLook {
    var kind = Kind.none
    var title = ""
    var detail = ""
    var clock = ""
    // The part of the timebox that is work time, from 0 to 1.
    var progress = 0.0
    // The red outline of the full card.
    var outline = false
}

// The red look shows in work hours only.
let workStartHour = 8
let workEndHour = 17
// A Mac with no input for this time is not in use, and it shows no red look.
let idleLimit = 300.0

func inWorkHours(_ now: Date) -> Bool {
    let c = Calendar.current.dateComponents([.weekday, .hour], from: now)
    guard let weekday = c.weekday, let hour = c.hour else { return false }
    // Weekday 1 is Sunday, and weekday 7 is Saturday.
    return (2...6).contains(weekday) && hour >= workStartHour && hour < workEndHour
}

// Decide the look of the punch section. This function reads nothing, so a
// test can call it with each state.
//   session   The open session, or nil.
//   idle      The seconds since the last input on this Mac.
//   offDay    The date of "off for today", or nil.
//   hidden    The user hid the session. The red look ignores this flag.
func decide(session: Session?, now: Date, idle: Double, offDay: String?, hidden: Bool) -> PunchLook {
    guard let s = session else {
        let off = offDay == dayFormat.string(from: now)
        guard inWorkHours(now), idle < idleLimit, !off else { return PunchLook() }
        return PunchLook(kind: .idle, title: "No punch running", detail: "Hold ⌥ to start", outline: true)
    }
    if hidden { return PunchLook() }
    let title = s.focus.isEmpty ? s.topic : s.focus
    // A pause stops the work time.
    let work = (s.pausedAt ?? now).timeIntervalSince(s.start) - s.pausedSeconds
    let total = s.minutes * 60
    let progress = total > 0 ? min(1, max(0, work / total)) : 0
    // The keeper does not end a session while a pause is open. Thus the
    // pause look wins over the end of the timebox.
    if let pausedAt = s.pausedAt {
        return PunchLook(kind: .paused, title: title,
                         detail: "paused since \(hourMinute.string(from: pausedAt))",
                         clock: "paused", progress: progress)
    }
    let left = s.plannedEnd.timeIntervalSince(now)
    if s.scoreDue != nil || left <= 0 {
        return PunchLook(kind: .over, title: title,
                         detail: "ended \(hourMinute.string(from: s.plannedEnd))",
                         clock: "+" + clock(-left), progress: 1)
    }
    return PunchLook(kind: .running, title: title,
                     detail: "until \(hourMinute.string(from: s.plannedEnd))",
                     clock: clock(left), progress: progress)
}

// The options of "decide" and "snapshot".
struct TestOptions {
    var look = PunchLook()
    var music = false
    var focus = false
    var active = false
    var pill = false
}

func testOptions(_ words: [String]) -> TestOptions {
    var out = TestOptions()
    var session: Session?
    var now = Date()
    var idle = 0.0
    var offDay: String?
    var hidden = false
    var i = 0
    func value() -> String {
        i += 1
        guard i < words.count else { fail("corner-card: \(words[i - 1]) needs a value") }
        return words[i]
    }
    while i < words.count {
        switch words[i] {
        case "--state":
            let path = value()
            session = path == "none" ? nil : readSession(path)
        case "--now":
            guard let t = parseTime(value()) else { fail("corner-card: --now is not a time") }
            now = t
        case "--idle":
            guard let n = Double(value()) else { fail("corner-card: --idle is not a number") }
            idle = n
        case "--off": offDay = value()
        case "--hidden": hidden = true
        case "--music": out.music = true
        case "--focus": out.focus = true
        case "--active": out.active = true
        case "--pill": out.pill = true
        default: fail("corner-card: unknown option \(words[i])")
        }
        i += 1
    }
    out.look = decide(session: session, now: now, idle: idle, offDay: offDay, hidden: hidden)
    return out
}

// The rules for a press on a button of the punch section. They stop a press
// that the user did not intend:
//   - New buttons take no press in the first second. The buttons change when
//     the session changes, and a late press must not hit the new button that
//     is then below the pointer.
//   - After a press that runs a command, the buttons take no press for 2
//     seconds. The command needs that time to change the session.
//   - Discard asks one time more. The second press counts only from 0.5
//     seconds to 3 seconds after the first press. Thus a double-click does
//     not discard a session.
// The times are seconds on one clock. This struct reads no clock, so a test
// can call it with each time.
struct Presses {
    enum Answer: String { case ignore, arm, fire, run }

    let shownAt: Double
    var ranAt: Double?
    var armedAt: Double?

    static let settle = 1.0
    static let busy = 2.0
    static let confirmFrom = 0.5
    static let confirmUntil = 3.0

    init(shownAt: Double) { self.shownAt = shownAt }

    mutating func press(discard: Bool, at now: Double) -> Answer {
        if now - shownAt < Presses.settle { return .ignore }
        if let ran = ranAt, now - ran < Presses.busy { return .ignore }
        guard discard else {
            ranAt = now
            return .run
        }
        if let armed = armedAt, now - armed <= Presses.confirmUntil {
            if now - armed < Presses.confirmFrom { return .ignore }
            armedAt = nil
            ranAt = now
            return .fire
        }
        armedAt = now
        return .arm
    }
}

// The buttons of the punch section for each kind of look: the word on the
// button, and the command that it runs. "panel" opens the panel of punch.
// Each other command is a command of punch.py. "discard" asks one time more.
func buttonPlan(_ kind: Kind) -> [(word: String, command: String)] {
    switch kind {
    case .running:
        return [("End", "end"), ("Pause", "pause"), ("Discard", "discard"), ("Open", "panel")]
    case .paused:
        return [("End", "end"), ("Resume", "resume"), ("Discard", "discard"), ("Open", "panel")]
    case .over:
        return [("Score", "panel"), ("Discard", "discard")]
    case .idle:
        return [("Start", "panel"), ("Off for today", "off-today")]
    case .none:
        return []
    }
}

// MARK: - Focus: the sound and its look

struct FocusSound {
    var title: String
    var mood: String
    var paused: Bool
    var volume: Int

    var detail: String { paused ? "paused" : "\(mood) · \(volume)%" }
}

// The command "ytm-focus" replaces the state file in one step. The file holds
// the process ID of the player. If that process does not run, the file is
// old, and no sound plays.
func readFocus(_ path: String) -> FocusSound? {
    guard let data = FileManager.default.contents(atPath: path),
          let d = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
          let title = d["title"] as? String,
          let pid = (d["pid"] as? NSNumber)?.int32Value, pid > 0,
          // Signal 0 only tests that the process exists.
          kill(pid, 0) == 0
    else { return nil }
    return FocusSound(
        title: title,
        mood: d["mood"] as? String ?? "",
        paused: d["paused"] as? Bool ?? false,
        volume: (d["volume"] as? NSNumber)?.intValue ?? 0)
}

let args = Array(CommandLine.arguments.dropFirst())

// "focus" prints the sound of one state file.
if args.first == "focus" {
    guard args.count == 2 else { fail("usage: corner-card focus <file>") }
    print(readFocus(args[1]).map { "\($0.title)\t\($0.detail)" } ?? "none")
    exit(0)
}

// "buttons" prints the buttons of one kind of look.
if args.first == "buttons" {
    guard args.count == 2, let kind = Kind(rawValue: args[1]) else {
        fail("usage: corner-card buttons running|paused|over|idle|none")
    }
    print(buttonPlan(kind).map { "\($0.word)=\($0.command)" }.joined(separator: " "))
    exit(0)
}

// "presses" answers each press on buttons that showed at second 0. A press
// is "d@<seconds>" for Discard, or "p@<seconds>" for each other button.
if args.first == "presses" {
    var presses = Presses(shownAt: 0)
    let answers = args.dropFirst().map { word -> String in
        let parts = word.split(separator: "@")
        guard parts.count == 2, let at = Double(parts[1]) else { fail("corner-card: bad press \(word)") }
        return presses.press(discard: parts[0] == "d", at: at).rawValue
    }
    print(answers.joined(separator: " "))
    exit(0)
}

// "decide" comes before the views, so that it makes no window.
if args.first == "decide" {
    let look = testOptions(Array(args.dropFirst())).look
    print([look.kind.rawValue, look.title, look.detail, look.clock,
           String(format: "%.2f", look.progress), look.outline ? "red" : "none"]
        .joined(separator: "\t"))
    exit(0)
}

// MARK: - Music: the Local API

let commandName = Notification.Name("com.zaid.corner-card.command")
let commands: Set = ["toggle", "show", "hide", "reset"]
// The settings keep the domain of the old mini player. Thus the saved
// position and the hide setting of the music section survive, and ytm-ui
// reads the hide setting from the same place.
let defaults = UserDefaults(suiteName: "com.zaid.ytm-mini")!

// The port must be a number. Then a bad YTM_PORT cannot send the token to
// a host other than 127.0.0.1.
let port: Int = {
    guard let p = Int(ProcessInfo.processInfo.environment["YTM_PORT"] ?? ""), (1...65535).contains(p) else {
        return 13091
    }
    return p
}()
let base = "http://127.0.0.1:\(port)"
let tokenPath: String = {
    let env = ProcessInfo.processInfo.environment
    let data = env["XDG_DATA_HOME"].flatMap { $0.isEmpty ? nil : $0 }
        ?? (home as NSString).appendingPathComponent(".local/share")
    return (data as NSString).appendingPathComponent("ytm/token")
}()

struct PlayerState {
    var id: String
    var playing: Bool
    var progress: Double
    var duration: Double
    var liked: Bool
    var accent: NSColor?
}

let session: URLSession = {
    let config = URLSessionConfiguration.ephemeral
    config.timeoutIntervalForRequest = 2
    config.requestCachePolicy = .reloadIgnoringLocalCacheData
    return URLSession(configuration: config)
}()

// The token can change after "ytm pair", so read the file for each request.
func request(_ method: String, _ path: String, body: String? = nil) -> URLRequest {
    var req = URLRequest(url: URL(string: base + path)!)
    req.httpMethod = method
    if let token = try? String(contentsOfFile: tokenPath, encoding: .utf8)
        .trimmingCharacters(in: .whitespacesAndNewlines), !token.isEmpty {
        req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
    }
    if let body = body {
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = body.data(using: .utf8)
    }
    return req
}

// The reason of the last failed request, for the log.
var lastFailure = ""

// The completion handler runs on the main thread. It gets nil on any error.
func call(_ method: String, _ path: String, body: String? = nil, _ done: @escaping (Data?) -> Void) {
    session.dataTask(with: request(method, path, body: body)) { data, response, error in
        let status = (response as? HTTPURLResponse)?.statusCode ?? 0
        let ok = error == nil && status / 100 == 2
        DispatchQueue.main.async {
            if !ok {
                lastFailure = error.map { "\(path): \($0.localizedDescription)" } ?? "\(path): HTTP \(status)"
            }
            done(ok ? data : nil)
        }
    }.resume()
}

// The LaunchAgent sends stdout to ~/Library/Logs/corner-card.log.
let stamp = formatter("yyyy-MM-dd HH:mm:ss")

func note(_ text: String) {
    print("\(stamp.string(from: Date())) \(text)")
    fflush(stdout)
}

func json(_ data: Data?) -> [String: Any]? {
    guard let data = data else { return nil }
    return (try? JSONSerialization.jsonObject(with: data)) as? [String: Any]
}

// "#a8603c" -> NSColor
func color(hex: String?) -> NSColor? {
    guard var s = hex, s.hasPrefix("#") else { return nil }
    s.removeFirst()
    guard s.count == 6, let v = UInt32(s, radix: 16) else { return nil }
    return NSColor(srgbRed: CGFloat((v >> 16) & 0xff) / 255,
                   green: CGFloat((v >> 8) & 0xff) / 255,
                   blue: CGFloat(v & 0xff) / 255, alpha: 1)
}

func parseState(_ d: [String: Any]) -> PlayerState? {
    guard let id = d["id"] as? String, !id.isEmpty else { return nil }
    return PlayerState(
        id: id,
        playing: d["playing"] as? Bool ?? false,
        progress: d["progress"] as? Double ?? 0,
        duration: d["duration"] as? Double ?? 0,
        liked: d["liked"] as? Bool ?? false,
        accent: color(hex: d["accent"] as? String))
}

// MARK: - Views

// The card never becomes the key window. A button in a window that is not
// the key window ignores the first click, unless it accepts the first mouse.
final class Button: NSButton {
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    // The card moves when you drag its background. Do not move it when a
    // drag starts on a button.
    override var mouseDownCanMoveWindow: Bool { false }

    var action_: (() -> Void)?

    // A button with a symbol, for the music section.
    convenience init(symbol: String, size: CGFloat, _ action: @escaping () -> Void) {
        self.init(frame: .zero)
        isBordered = false
        bezelStyle = .regularSquare
        imagePosition = .imageOnly
        contentTintColor = .white
        symbolConfiguration = .init(pointSize: size, weight: .semibold)
        // A shadow keeps the white symbol clear on light album art.
        let glow = NSShadow()
        glow.shadowColor = NSColor(white: 0, alpha: 0.6)
        glow.shadowBlurRadius = 6
        shadow = glow
        setSymbol(symbol)
        action_ = action
        target = self
        self.action = #selector(fire)
    }

    // A button with a word, for the punch section.
    convenience init(word: String, _ action: @escaping () -> Void) {
        self.init(frame: .zero)
        isBordered = false
        bezelStyle = .regularSquare
        wantsLayer = true
        layer?.cornerRadius = 8
        layer?.backgroundColor = NSColor(white: 1, alpha: 0.18).cgColor
        setWord(word)
        action_ = action
        target = self
        self.action = #selector(fire)
    }

    func setSymbol(_ name: String) {
        image = NSImage(systemSymbolName: name, accessibilityDescription: name)
    }

    func setWord(_ word: String) {
        attributedTitle = NSAttributedString(string: word, attributes: [
            .foregroundColor: NSColor.white,
            .font: NSFont.systemFont(ofSize: 12, weight: .semibold),
        ])
    }

    @objc func fire() { action_?() }
}

let width: CGFloat = 300
let musicHeight: CGFloat = 300
let punchHeight: CGFloat = 76
let focusHeight: CGFloat = 52
let margin: CGFloat = 12
let inset: CGFloat = 14
let innerWidth = width - 2 * inset
let barHeight: CGFloat = 3

let amber = NSColor(srgbRed: 1.0, green: 0.72, blue: 0.2, alpha: 1)
let red = NSColor(srgbRed: 1.0, green: 0.27, blue: 0.23, alpha: 1)

final class RootView: NSView {
    override var mouseDownCanMoveWindow: Bool { true }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
}

// The root holds the sections. Its round corners cut each section.
let root = RootView(frame: NSRect(x: 0, y: 0, width: width, height: musicHeight + focusHeight + punchHeight))
root.wantsLayer = true
root.layer?.cornerRadius = 14
root.layer?.masksToBounds = true

let background = NSColor(white: 0.08, alpha: 1)
root.layer?.backgroundColor = background.cgColor

func label(size: CGFloat, weight: NSFont.Weight, alpha: CGFloat) -> NSTextField {
    let l = NSTextField(labelWithString: "")
    l.font = .systemFont(ofSize: size, weight: weight)
    l.textColor = NSColor(white: 1, alpha: alpha)
    l.lineBreakMode = .byTruncatingTail
    l.cell?.truncatesLastVisibleLine = true
    return l
}

// MARK: The music section

let musicView = NSView(frame: NSRect(x: 0, y: 0, width: width, height: musicHeight))
musicView.wantsLayer = true
musicView.layer?.backgroundColor = background.cgColor
musicView.layer?.masksToBounds = true

// The album art fills the section. The text goes on a dark gradient at the
// bottom of the art.
let artLayer = CALayer()
artLayer.frame = musicView.bounds
artLayer.contentsGravity = .resizeAspectFill
artLayer.masksToBounds = true
musicView.layer?.addSublayer(artLayer)

let shade = CAGradientLayer()
shade.frame = CGRect(x: 0, y: 0, width: width, height: 130)
shade.colors = [NSColor(white: 0, alpha: 0.85).cgColor, NSColor(white: 0, alpha: 0).cgColor]
shade.startPoint = CGPoint(x: 0.5, y: 0)
shade.endPoint = CGPoint(x: 0.5, y: 1)
musicView.layer?.addSublayer(shade)

let timeWidth: CGFloat = 84
let textGroup = NSView(frame: NSRect(x: inset, y: 24, width: innerWidth, height: 40))
let titleLabel = label(size: 15, weight: .semibold, alpha: 1)
titleLabel.frame = NSRect(x: 0, y: 19, width: innerWidth, height: 20)
let artistLabel = label(size: 12, weight: .regular, alpha: 0.7)
artistLabel.frame = NSRect(x: 0, y: 1, width: innerWidth - timeWidth - 6, height: 16)
let timeLabel = NSTextField(labelWithString: "")
timeLabel.font = .monospacedDigitSystemFont(ofSize: 11, weight: .medium)
timeLabel.textColor = NSColor(white: 1, alpha: 0.6)
timeLabel.alignment = .right
timeLabel.frame = NSRect(x: innerWidth - timeWidth, y: 1, width: timeWidth, height: 16)
textGroup.addSubview(titleLabel)
textGroup.addSubview(artistLabel)
textGroup.addSubview(timeLabel)

let barTrack = CALayer()
barTrack.frame = CGRect(x: inset, y: 14, width: innerWidth, height: barHeight)
barTrack.backgroundColor = NSColor(white: 1, alpha: 0.25).cgColor
barTrack.cornerRadius = barHeight / 2
let barFill = CALayer()
barFill.backgroundColor = NSColor.white.cgColor
barFill.cornerRadius = barHeight / 2
barTrack.addSublayer(barFill)

// The control group darkens the art and holds the buttons. It shows only
// while Option is held.
let controlGroup = NSView(frame: musicView.bounds)
controlGroup.wantsLayer = true
controlGroup.layer?.backgroundColor = NSColor(white: 0, alpha: 0.6).cgColor
controlGroup.alphaValue = 0
controlGroup.isHidden = true

var current: PlayerState?

func send(_ path: String, body: String? = nil) {
    call("POST", path, body: body) { _ in poll() }
}

let prevButton = Button(symbol: "backward.fill", size: 20) { send("/track/prev") }
let playButton = Button(symbol: "play.fill", size: 30) { send("/track/toggle-play-state") }
let nextButton = Button(symbol: "forward.fill", size: 20) { send("/track/next") }
// The API sets the like state. It does not toggle it.
let likeButton = Button(symbol: "heart", size: 18) {
    send("/track/like", body: (current?.liked ?? false) ? "false" : "true")
}

do {
    let buttons = [prevButton, playButton, nextButton]
    let slot: CGFloat = 70
    let left = (width - slot * CGFloat(buttons.count)) / 2
    // Center the buttons in the part of the art above the text.
    let mid = 70 + (musicHeight - 70 - 56) / 2
    for (i, b) in buttons.enumerated() {
        b.frame = NSRect(x: left + CGFloat(i) * slot, y: mid, width: slot, height: 56)
        controlGroup.addSubview(b)
    }
    likeButton.frame = NSRect(x: width - 44, y: controlGroup.bounds.height - 44, width: 36, height: 36)
    controlGroup.addSubview(likeButton)
}

// The control group goes below the text, so the text stays bright.
musicView.addSubview(controlGroup)
musicView.layer?.addSublayer(barTrack)
musicView.addSubview(textGroup)

// MARK: The punch section

let punchView = NSView(frame: NSRect(x: 0, y: musicHeight, width: width, height: punchHeight))
punchView.wantsLayer = true
punchView.layer?.backgroundColor = NSColor(white: 0.12, alpha: 1).cgColor

let clockWidth: CGFloat = 86
let punchTitle = label(size: 15, weight: .semibold, alpha: 1)
punchTitle.frame = NSRect(x: inset, y: 44, width: innerWidth - clockWidth - 8, height: 20)
let punchClock = NSTextField(labelWithString: "")
punchClock.font = .monospacedDigitSystemFont(ofSize: 15, weight: .semibold)
punchClock.alignment = .right
punchClock.frame = NSRect(x: width - inset - clockWidth, y: 44, width: clockWidth, height: 20)
let punchDetail = label(size: 12, weight: .regular, alpha: 0.7)
punchDetail.frame = NSRect(x: inset, y: 25, width: innerWidth, height: 16)
punchView.addSubview(punchTitle)
punchView.addSubview(punchClock)
punchView.addSubview(punchDetail)

let punchTrack = CALayer()
punchTrack.frame = CGRect(x: inset, y: 12, width: innerWidth, height: barHeight)
punchTrack.backgroundColor = NSColor(white: 1, alpha: 0.25).cgColor
punchTrack.cornerRadius = barHeight / 2
let punchFill = CALayer()
punchFill.cornerRadius = barHeight / 2
punchTrack.addSublayer(punchFill)
punchView.layer?.addSublayer(punchTrack)

// The buttons of the punch section. They show only while Option is held.
let punchControls = NSView(frame: punchView.bounds)
punchControls.wantsLayer = true
// The text of the section must not show through the buttons.
punchControls.layer?.backgroundColor = NSColor(white: 0.07, alpha: 1).cgColor
punchControls.alphaValue = 0
punchControls.isHidden = true
punchView.addSubview(punchControls)

// MARK: The focus section

let focusView = NSView(frame: NSRect(x: 0, y: musicHeight, width: width, height: focusHeight))
focusView.wantsLayer = true
focusView.layer?.backgroundColor = NSColor(white: 0.16, alpha: 1).cgColor

let focusDetailWidth: CGFloat = 92
let focusIcon = NSImageView(frame: NSRect(x: inset, y: (focusHeight - 18) / 2, width: 18, height: 18))
focusIcon.image = NSImage(systemSymbolName: "waveform", accessibilityDescription: "focus sound")
focusIcon.contentTintColor = NSColor(white: 1, alpha: 0.7)
let focusTitle = label(size: 13, weight: .semibold, alpha: 1)
focusTitle.frame = NSRect(
    x: inset + 26, y: (focusHeight - 18) / 2,
    width: innerWidth - 26 - focusDetailWidth - 8, height: 18)
let focusDetail = label(size: 12, weight: .regular, alpha: 0.7)
focusDetail.alignment = .right
focusDetail.frame = NSRect(
    x: width - inset - focusDetailWidth, y: (focusHeight - 16) / 2,
    width: focusDetailWidth, height: 16)
focusView.addSubview(focusIcon)
focusView.addSubview(focusTitle)
focusView.addSubview(focusDetail)

// The buttons of the focus section. They show only while Option is held.
let focusControls = NSView(frame: focusView.bounds)
focusControls.wantsLayer = true
// The text of the section must not show through the buttons.
focusControls.layer?.backgroundColor = NSColor(white: 0.07, alpha: 1).cgColor
focusControls.alphaValue = 0
focusControls.isHidden = true
focusView.addSubview(focusControls)

root.addSubview(musicView)
root.addSubview(focusView)
root.addSubview(punchView)

// The red outline goes around the full card. It is the last subview, so it
// is above the two sections. Clicks go through it.
final class OutlineView: NSView {
    override func hitTest(_ point: NSPoint) -> NSView? { nil }
}

let outline = OutlineView(frame: root.bounds)
outline.wantsLayer = true
outline.layer?.borderColor = red.cgColor
outline.layer?.borderWidth = 3
outline.layer?.cornerRadius = 14
outline.isHidden = true
root.addSubview(outline)

// Start a program and do not wait for it. When it ends, read the session
// again, so the card shows the result at once.
func start(_ path: String, _ arguments: [String]) {
    let p = Process()
    p.executableURL = URL(fileURLWithPath: path)
    p.arguments = arguments
    p.standardOutput = FileHandle.nullDevice
    p.standardError = FileHandle.nullDevice
    p.terminationHandler = { _ in
        DispatchQueue.main.async {
            refreshFocus()
            refreshPunch()
        }
    }
    do {
        try p.run()
    } catch {
        note("failed to start \(path): \(error.localizedDescription)")
    }
}

// The buttons run the same commands as the panel of punch.
func punch(_ command: String) {
    let found = ["/opt/homebrew/bin/uv", home + "/.local/bin/uv", "/usr/local/bin/uv"]
        .first { FileManager.default.isExecutableFile(atPath: $0) }
    guard let uv = found else { return note("uv not found, so \"punch \(command)\" did not run") }
    start(uv, ["run", "--managed-python", "--quiet", home + "/.config/punch/punch.py", command])
}

// The panel is the Alfred UI of punch. It opens on the screen that fits the
// state: the start, the live screen, or the score.
func openPanel() {
    start(home + "/.local/bin/punch-panel", [])
}

// The buttons of the focus section run the command "ytm-focus".
func focusCommand(_ words: [String]) {
    start(home + "/.local/bin/ytm-focus", words)
}

let focusToggle = Button(word: "Pause") { focusCommand(["toggle"]) }

do {
    let buttons = [
        focusToggle,
        Button(word: "Vol −") { focusCommand(["vol", "down"]) },
        Button(word: "Vol +") { focusCommand(["vol", "up"]) },
        Button(word: "Stop") { focusCommand(["stop"]) },
    ]
    let gap: CGFloat = 8
    let each = (innerWidth - gap * CGFloat(buttons.count - 1)) / CGFloat(buttons.count)
    for (i, b) in buttons.enumerated() {
        b.frame = NSRect(
            x: inset + CGFloat(i) * (each + gap), y: (focusHeight - 30) / 2,
            width: each, height: 30)
        focusControls.addSubview(b)
    }
}

var focusSound: FocusSound?

func renderFocus(_ sound: FocusSound?) {
    focusSound = sound
    guard let s = sound else { return }
    focusTitle.stringValue = s.title
    focusDetail.stringValue = s.detail
    focusDetail.textColor = s.paused ? amber : NSColor(white: 1, alpha: 0.7)
    focusToggle.setWord(s.paused ? "Play" : "Pause")
}

// The press rules of the buttons that show now. See Presses.
var presses = Presses(shownAt: 0)

func uptime() -> Double { ProcessInfo.processInfo.systemUptime }

// Make the buttons dim while they take no press, so the user sees that a
// press was read.
func dimButtons(for seconds: Double) {
    let buttons = punchControls.subviews
    buttons.forEach { $0.alphaValue = 0.35 }
    DispatchQueue.main.asyncAfter(deadline: .now() + seconds) {
        buttons.forEach { $0.alphaValue = 1 }
    }
}

// A button of the punch section that runs one action.
func punchButton(_ word: String, _ action: @escaping () -> Void) -> Button {
    Button(word: word) {
        guard presses.press(discard: false, at: uptime()) == .run else { return }
        dimButtons(for: Presses.busy)
        action()
    }
}

// A discard loses the session, so the button asks one time more.
func discardButton() -> Button {
    weak var me: Button?
    let button = Button(word: "Discard") {
        switch presses.press(discard: true, at: uptime()) {
        case .arm:
            me?.setWord("Sure?")
            DispatchQueue.main.asyncAfter(deadline: .now() + Presses.confirmUntil) {
                me?.setWord("Discard")
            }
        case .fire:
            dimButtons(for: Presses.busy)
            punch("discard")
        case .ignore, .run:
            break
        }
    }
    me = button
    return button
}

var buttonKind = Kind.none

func setPunchButtons(_ kind: Kind) {
    guard kind != buttonKind else { return }
    buttonKind = kind
    punchControls.subviews.forEach { $0.removeFromSuperview() }
    let buttons: [Button] = buttonPlan(kind).map { plan in
        switch plan.command {
        case "discard": return discardButton()
        case "panel": return punchButton(plan.word) { openPanel() }
        default: return punchButton(plan.word) { punch(plan.command) }
        }
    }
    let gap: CGFloat = 8
    let each = (innerWidth - gap * CGFloat(max(buttons.count - 1, 0))) / CGFloat(max(buttons.count, 1))
    for (i, b) in buttons.enumerated() {
        b.frame = NSRect(x: inset + CGFloat(i) * (each + gap), y: (punchHeight - 32) / 2, width: each, height: 32)
        punchControls.addSubview(b)
    }
    presses = Presses(shownAt: uptime())
    dimButtons(for: Presses.settle)
}

var punchLook = PunchLook()

func renderPunch(_ look: PunchLook) {
    punchLook = look
    punchTitle.stringValue = look.title
    punchDetail.stringValue = look.detail
    punchClock.stringValue = look.clock
    let tint: NSColor = look.kind == .paused ? amber : look.kind == .over ? red : .white
    punchTitle.textColor = look.kind == .idle ? red : .white
    punchClock.textColor = tint
    CATransaction.begin()
    CATransaction.setDisableActions(true)
    punchTrack.isHidden = look.kind == .idle
    punchFill.backgroundColor = tint.cgColor
    punchFill.frame = CGRect(x: 0, y: 0, width: punchTrack.bounds.width * look.progress, height: barHeight)
    outline.isHidden = !look.outline
    CATransaction.commit()
    setPunchButtons(look.kind)
}

// MARK: - The card panel and its position

final class Panel: NSPanel {
    override var canBecomeKey: Bool { false }
    override var canBecomeMain: Bool { false }
}

let app = NSApplication.shared
app.setActivationPolicy(.accessory)

let cardPanel = Panel(
    contentRect: root.frame,
    styleMask: [.borderless, .nonactivatingPanel],
    backing: .buffered,
    defer: false)
cardPanel.isOpaque = false
cardPanel.backgroundColor = .clear
cardPanel.hasShadow = true
cardPanel.level = .floating
cardPanel.hidesOnDeactivate = false
cardPanel.isMovableByWindowBackground = true
cardPanel.ignoresMouseEvents = true
cardPanel.collectionBehavior = [.canJoinAllSpaces, .stationary, .fullScreenAuxiliary, .ignoresCycle]
cardPanel.appearance = NSAppearance(named: .darkAqua)
cardPanel.contentView = root

// The second monitor from the left, or nil if only one monitor is connected.
func targetScreen() -> NSScreen? {
    let screens = NSScreen.screens.sorted { $0.frame.minX < $1.frame.minX }
    return screens.count >= 2 ? screens[1] : nil
}

// The offset of the bottom-right corner of the card from the bottom-right
// corner of the visible frame of the monitor.
func savedOffset() -> NSPoint {
    guard defaults.object(forKey: "offsetX") != nil else { return NSPoint(x: margin, y: margin) }
    return NSPoint(x: defaults.double(forKey: "offsetX"), y: defaults.double(forKey: "offsetY"))
}

// The sections that show now.
var showsMusic = true
var showsFocus = true
var showsPunch = true
var cardHeight: CGFloat {
    (showsMusic ? musicHeight : 0) + (showsFocus ? focusHeight : 0) + (showsPunch ? punchHeight : 0)
}

var placing = false

// Put the card at its saved place. The bottom edge stays, so the card grows
// up when a section shows.
func place() {
    guard let screen = targetScreen() else { return }
    let vf = screen.visibleFrame
    let off = savedOffset()
    let x = min(max(vf.maxX - off.x - width, vf.minX), vf.maxX - width)
    let y = min(max(vf.minY + off.y, vf.minY), vf.maxY - cardHeight)
    placing = true
    cardPanel.setFrame(NSRect(x: x, y: y, width: width, height: cardHeight), display: true)
    placing = false
}

// Show the sections that have content. The music section is at the bottom,
// and the punch section is at the top.
func arrange(music: Bool, focus: Bool, punch: Bool) {
    showsMusic = music
    showsFocus = focus
    showsPunch = punch
    let size = NSSize(width: width, height: max(cardHeight, 1))
    CATransaction.begin()
    CATransaction.setDisableActions(true)
    root.setFrameSize(size)
    musicView.isHidden = !music
    focusView.isHidden = !focus
    punchView.isHidden = !punch
    let focusY = music ? musicHeight : 0
    focusView.setFrameOrigin(NSPoint(x: 0, y: focusY))
    punchView.setFrameOrigin(NSPoint(x: 0, y: focusY + (focus ? focusHeight : 0)))
    outline.frame = NSRect(origin: .zero, size: size)
    CATransaction.commit()
}

// The card has three looks:
//   rest     The pointer is not on the card. The card is solid.
//   peek     The pointer is on the card. The card is almost transparent,
//            and clicks go through it to the window below.
//   active   The pointer is on the card and Option is held. The card is
//            solid, it takes clicks, and it shows the buttons.
// A window that ignores mouse events gets no mouse-entered events. Thus a
// timer reads the pointer position and the Option key.
enum Look { case rest, peek, active }
var look = Look.rest
let peekAlpha: CGFloat = 0.15

func setLook(_ new: Look) {
    guard new != look else { return }
    look = new
    cardPanel.ignoresMouseEvents = new != .active
    if new == .active {
        controlGroup.isHidden = false
        focusControls.isHidden = false
        punchControls.isHidden = false
    }
    NSAnimationContext.runAnimationGroup({ ctx in
        ctx.duration = 0.15
        cardPanel.animator().alphaValue = new == .peek ? peekAlpha : 1
        controlGroup.animator().alphaValue = new == .active ? 1 : 0
        focusControls.animator().alphaValue = new == .active ? 1 : 0
        punchControls.animator().alphaValue = new == .active ? 1 : 0
    }, completionHandler: {
        if look != .active {
            controlGroup.isHidden = true
            focusControls.isHidden = true
            punchControls.isHidden = true
        }
    })
}

func updateLook() {
    guard cardPanel.isVisible else { return setLook(.rest) }
    // Keep the look while a drag moves the card, because the pointer can
    // leave the frame for a moment.
    if look == .active && NSEvent.pressedMouseButtons != 0 { return }
    let inside = NSMouseInRect(NSEvent.mouseLocation, cardPanel.frame, false)
    let option = NSEvent.modifierFlags.contains(.option)
    setLook(!inside ? .rest : option ? .active : .peek)
}

// MARK: - The notch pill, for one monitor

// The pill sits on the notch. A notched screen reports the menu bar on each
// side of the notch as an auxiliary area, so the notch is the gap between
// the two areas. A screen with no notch gets a simulated notch of the same
// kind at the top centre. The wings are the dark areas that extend the
// notch on each side. They hold the title and the clock.
let simulatedNotchWidth: CGFloat = 200
let simulatedNotchHeight: CGFloat = 32
let wingWidth: CGFloat = 120

let pillView = NSView(frame: .zero)
pillView.wantsLayer = true
// Only the bottom corners are round, so the top edge meets the screen edge.
pillView.layer?.maskedCorners = [.layerMinXMinYCorner, .layerMaxXMinYCorner]

// The title sits in the left wing and the clock in the right wing.
let pillTitle = label(size: 12, weight: .medium, alpha: 0.95)
let pillClock = NSTextField(labelWithString: "")
pillClock.font = .monospacedDigitSystemFont(ofSize: 12, weight: .medium)
pillClock.alignment = .right
pillView.addSubview(pillTitle)
pillView.addSubview(pillClock)

// Above the menu bar, so the pill covers the notch. The level is the one
// that the notch apps use. The pill ignores the mouse, so a click on the
// menu bar beside it still reaches the menu bar.
let pillPanel = NSPanel(
    contentRect: .zero,
    styleMask: [.borderless, .nonactivatingPanel],
    backing: .buffered,
    defer: false)
pillPanel.isOpaque = false
pillPanel.backgroundColor = .clear
pillPanel.level = .mainMenu + 3
pillPanel.hasShadow = false
pillPanel.ignoresMouseEvents = true
pillPanel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary, .ignoresCycle]
pillPanel.appearance = NSAppearance(named: .darkAqua)
pillPanel.contentView = pillView

// Place the pill on the notch of the current screens. The screens change
// when the user docks or undocks, so this runs again on each change.
func placePill() {
    // The notch screen comes first, so the pill follows the built-in
    // display. The first screen has the menu bar, and it is the fallback.
    let notchScreen = NSScreen.screens.first {
        $0.auxiliaryTopLeftArea != nil && $0.auxiliaryTopRightArea != nil
    }
    let screen = notchScreen ?? NSScreen.screens.first
    let sf = screen?.frame ?? NSRect(x: 0, y: 0, width: 1440, height: 900)

    var notchLeft = sf.midX - simulatedNotchWidth / 2
    var notchRight = sf.midX + simulatedNotchWidth / 2
    var pillHeight = simulatedNotchHeight
    if let s = notchScreen, let leftArea = s.auxiliaryTopLeftArea, let rightArea = s.auxiliaryTopRightArea {
        notchLeft = leftArea.maxX
        notchRight = rightArea.minX
        // The safe area top is the height of the notch itself.
        pillHeight = max(s.safeAreaInsets.top, 24)
    }
    let pillWidth = (notchRight - notchLeft) + wingWidth * 2
    let labelY = (pillHeight - 17) / 2

    pillView.frame = NSRect(x: 0, y: 0, width: pillWidth, height: pillHeight)
    pillView.layer?.cornerRadius = pillHeight / 2
    pillTitle.frame = NSRect(x: 12, y: labelY, width: wingWidth - 24, height: 17)
    pillClock.frame = NSRect(x: pillWidth - wingWidth + 12, y: labelY, width: wingWidth - 24, height: 17)
    pillPanel.setFrame(NSRect(x: notchLeft - wingWidth, y: sf.maxY - pillHeight,
                              width: pillWidth, height: pillHeight), display: true)
}

func renderPill(_ look: PunchLook) {
    pillTitle.stringValue = look.kind == .idle ? "No punch" : look.title
    pillClock.stringValue = look.clock
    pillClock.textColor = look.kind == .paused ? amber : look.kind == .over ? red : .white
    // The wings are see-through, so they hide less of the menu bar. The red
    // look makes them red.
    pillView.layer?.backgroundColor = (look.outline
        ? red.withAlphaComponent(0.7) : NSColor.black.withAlphaComponent(0.45)).cgColor
}

// MARK: - Snapshot

// Draw a view into a PNG file, on a gray background. A person or a tool can
// then look at the card with no window on the screen.
func snapshot(_ view: NSView, to path: String) {
    view.layoutSubtreeIfNeeded()
    view.displayIfNeeded()
    CATransaction.flush()
    let pad: CGFloat = 16
    let size = NSSize(width: view.bounds.width + 2 * pad, height: view.bounds.height + 2 * pad)
    guard let rep = NSBitmapImageRep(
        bitmapDataPlanes: nil, pixelsWide: Int(size.width * 2), pixelsHigh: Int(size.height * 2),
        bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
        colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0),
        let context = NSGraphicsContext(bitmapImageRep: rep)
    else { fail("corner-card: failed to make the picture") }
    rep.size = size
    let cg = context.cgContext
    cg.scaleBy(x: 2, y: 2)
    cg.setFillColor(NSColor(white: 0.35, alpha: 1).cgColor)
    cg.fill(CGRect(origin: .zero, size: size))
    cg.translateBy(x: pad, y: pad)
    view.layer?.render(in: cg)
    guard let png = rep.representation(using: .png, properties: [:]) else {
        fail("corner-card: failed to make the PNG data")
    }
    do {
        try png.write(to: URL(fileURLWithPath: path))
    } catch {
        fail("corner-card: failed to write \(path): \(error.localizedDescription)")
    }
}

if args.first == "snapshot" {
    guard args.count >= 2 else { fail("usage: corner-card snapshot <png> [options]") }
    let options = testOptions(Array(args.dropFirst(2)))
    if options.pill {
        placePill()
        renderPill(options.look)
        snapshot(pillView, to: args[1])
        exit(0)
    }
    renderPunch(options.look)
    if options.music {
        titleLabel.stringValue = "The title of the track"
        artistLabel.stringValue = "The artist"
        timeLabel.stringValue = "1:23 / 3:45"
        barFill.frame = CGRect(x: 0, y: 0, width: barTrack.bounds.width * 0.37, height: barHeight)
        musicView.layer?.backgroundColor = background.blended(
            withFraction: 0.35, of: NSColor(srgbRed: 0.66, green: 0.38, blue: 0.24, alpha: 1))?.cgColor
    }
    if options.focus {
        renderFocus(FocusSound(title: "The title of the sound", mood: "water", paused: false, volume: 40))
    }
    arrange(music: options.music, focus: options.focus, punch: options.look.kind != .none)
    cardPanel.setContentSize(root.frame.size)
    if options.active {
        focusControls.isHidden = false
        focusControls.alphaValue = 1
        controlGroup.isHidden = false
        controlGroup.alphaValue = 1
        punchControls.isHidden = false
        punchControls.alphaValue = 1
        // New buttons are dim for a short time. Draw them as they are later.
        punchControls.subviews.forEach { $0.alphaValue = 1 }
    }
    snapshot(root, to: args[1])
    exit(0)
}

// MARK: - Commands

if let word = args.first {
    guard args.count == 1, commands.contains(word) else {
        fail("usage: corner-card [toggle|show|hide|reset]\n"
            + "       corner-card decide|snapshot|presses|buttons <options>")
    }
    DistributedNotificationCenter.default().postNotificationName(
        commandName, object: word, userInfo: nil, deliverImmediately: true)
    exit(0)
}

// Only one card runs. A second card exits, for example when you start the
// program by hand while the LaunchAgent runs it.
let lockPath = (NSTemporaryDirectory() as NSString).appendingPathComponent("corner-card.lock")
let lockFD = open(lockPath, O_CREAT | O_RDWR, 0o600)
if lockFD < 0 || flock(lockFD, LOCK_EX | LOCK_NB) != 0 {
    FileHandle.standardError.write("corner-card: the card already runs\n".data(using: .utf8)!)
    exit(0)
}

// MARK: - Update

var failures = 0
var loadedID: String?

// Show the card on two monitors, or the pill on one monitor.
func updateVisibility() {
    let music = current != nil && !defaults.bool(forKey: "hidden")
    let focus = focusSound != nil
    let punch = punchLook.kind != .none
    let twoMonitors = targetScreen() != nil

    if twoMonitors && (music || focus || punch) {
        if music != showsMusic || focus != showsFocus || punch != showsPunch || !cardPanel.isVisible {
            arrange(music: music, focus: focus, punch: punch)
            place()
            cardPanel.invalidateShadow()
        }
        if !cardPanel.isVisible { cardPanel.orderFrontRegardless() }
    } else if cardPanel.isVisible {
        cardPanel.orderOut(nil)
    }

    if !twoMonitors && punch {
        renderPill(punchLook)
        if !pillPanel.isVisible {
            placePill()
            pillPanel.orderFrontRegardless()
        }
    } else if pillPanel.isVisible {
        pillPanel.orderOut(nil)
    }
}

// Read the state file of the focus sound. This starts no program.
func refreshFocus() {
    renderFocus(readFocus(focusPath))
    updateVisibility()
}

// Read the files of punch and show the session. This starts no program.
func refreshPunch() {
    let offDay = (try? String(contentsOfFile: offDayPath, encoding: .utf8))?
        .trimmingCharacters(in: .whitespacesAndNewlines)
    let idle = CGEventSource.secondsSinceLastEventType(
        .combinedSessionState, eventType: CGEventType(rawValue: ~0)!)
    renderPunch(decide(
        session: readSession(statePath), now: Date(), idle: idle, offDay: offDay,
        hidden: FileManager.default.fileExists(atPath: sectionFlagPath)))
    updateVisibility()
}

func render(_ s: PlayerState) {
    playButton.setSymbol(s.playing ? "pause.fill" : "play.fill")
    likeButton.setSymbol(s.liked ? "heart.fill" : "heart")
    timeLabel.stringValue = s.duration > 0 ? "\(clock(s.progress)) / \(clock(s.duration))" : clock(s.progress)
    let fraction = s.duration > 0 ? min(1, max(0, s.progress / s.duration)) : 0
    CATransaction.begin()
    CATransaction.setAnimationDuration(0.9)
    CATransaction.setAnimationTimingFunction(CAMediaTimingFunction(name: .linear))
    barFill.frame = CGRect(x: 0, y: 0, width: barTrack.bounds.width * fraction, height: barHeight)
    CATransaction.commit()
    // The accent color of the track shows when the track has no album art.
    let tint = s.accent.flatMap { background.blended(withFraction: 0.35, of: $0) } ?? background
    musicView.layer?.backgroundColor = tint.cgColor
    barFill.backgroundColor = (s.accent?.blended(withFraction: 0.45, of: .white) ?? .white).cgColor
    // Dim the art while the track is paused.
    artLayer.opacity = s.playing ? 1 : 0.5
}

// The state gives the track ID but not the title. Read the track info and the
// album art only when the track changes.
func loadTrack(_ id: String) {
    loadedID = id
    call("GET", "/track") { data in
        guard loadedID == id else { return }
        let video = json(data)?["video"] as? [String: Any]
        titleLabel.stringValue = video?["title"] as? String ?? ""
        artistLabel.stringValue = video?["author"] as? String ?? ""
        if video == nil { loadedID = nil }
    }
    call("GET", "/track/thumbnail") { data in
        guard loadedID == id else { return }
        artLayer.contents = data.flatMap { NSImage(data: $0) }
    }
}

// The log records each time the Local API stops or starts to answer. The
// Local API of YTMDesktop2 can stop while the app continues to play. The log
// shows when that happens, so that you can compare it with the system log.
var apiUp: Bool?
var downSince = Date()

func ytmRunning() -> Bool {
    !NSRunningApplication.runningApplications(withBundleIdentifier: "net.venipa.ytmdesktop").isEmpty
}

func poll() {
    call("GET", "/track/state") { data in
        guard let d = json(data) else {
            // One lost reply does not hide the music section.
            failures += 1
            if failures >= 3 {
                current = nil
                loadedID = nil
                updateVisibility()
                if apiUp != false {
                    downSince = Date()
                    note("API down (\(lastFailure)). The app \(ytmRunning() ? "runs" : "does not run").")
                    apiUp = false
                }
            }
            return
        }
        failures = 0
        if apiUp != true {
            let gap = apiUp == false ? " after \(Int(Date().timeIntervalSince(downSince))) seconds" : ""
            note("API up\(gap).")
            apiUp = true
        }
        current = parseState(d)
        if let s = current {
            if s.id != loadedID { loadTrack(s.id) }
            render(s)
        }
        updateVisibility()
    }
}

final class Observer: NSObject {
    // Keep the position after a drag. A drag can end on a different monitor.
    // Then the offset is clamped at the next place().
    @objc func moved(_ note: Notification) {
        guard !placing, let screen = targetScreen() else { return }
        let vf = screen.visibleFrame
        defaults.set(Double(vf.maxX - cardPanel.frame.maxX), forKey: "offsetX")
        defaults.set(Double(cardPanel.frame.minY - vf.minY), forKey: "offsetY")
    }

    // The user docks or undocks. The card and the pill change places.
    @objc func screensChanged(_ note: Notification) {
        place()
        placePill()
        updateVisibility()
    }

    @objc func command(_ note: Notification) {
        switch note.object as? String {
        case "toggle": defaults.set(!defaults.bool(forKey: "hidden"), forKey: "hidden")
        case "show": defaults.set(false, forKey: "hidden")
        case "hide": defaults.set(true, forKey: "hidden")
        case "reset":
            defaults.removeObject(forKey: "offsetX")
            defaults.removeObject(forKey: "offsetY")
            defaults.set(false, forKey: "hidden")
            place()
        default: return
        }
        updateVisibility()
    }
}

let observer = Observer()
NotificationCenter.default.addObserver(
    observer, selector: #selector(Observer.moved(_:)),
    name: NSWindow.didMoveNotification, object: cardPanel)
NotificationCenter.default.addObserver(
    observer, selector: #selector(Observer.screensChanged(_:)),
    name: NSApplication.didChangeScreenParametersNotification, object: nil)
DistributedNotificationCenter.default().addObserver(
    observer, selector: #selector(Observer.command(_:)),
    name: commandName, object: nil, suspensionBehavior: .deliverImmediately)

Timer.scheduledTimer(withTimeInterval: 0.05, repeats: true) { _ in updateLook() }
Timer.scheduledTimer(withTimeInterval: 1, repeats: true) { _ in
    poll()
    refreshFocus()
    refreshPunch()
}
// The card starts with no section. The first read shows what has content.
arrange(music: false, focus: false, punch: false)
poll()
refreshFocus()
refreshPunch()
note("the card runs")
app.run()
