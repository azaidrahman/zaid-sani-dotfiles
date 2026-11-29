import AVFoundation
import AppKit
import CoreAudio

// wow-fish
//
// Fishing mode for World of Warcraft. While it runs, it listens to the audio
// of the game only, and shows a panel in the middle of the screen when the
// bobber splashes. Karabiner runs it on hyper+F2. A second run stops the
// first run.
//
//   wow-fish [--limit <minutes>]
//   wow-fish --demo
//   wow-fish --replay <recording>
//
// --replay runs the rules over a recording and prints the time of each
// splash, without the game. It does not know the key pushes, so it also
// prints the cast sounds that the live binary ignores. Use it to tune the
// rules.
//
// Two rules look for the splash. Each rule sends the audio through its own
// filter, and measures the level in windows of 50 ms. If enough windows of
// the last second (20 windows) are above the threshold of the rule, it is a
// splash. The windows do not need to be in a row, because a quiet splash
// comes in short parts with gaps.
//
//   loud   above 4 kHz, -40 dBFS, 6 windows. Most splashes are loud noise
//          with much energy above 4 kHz.
//   quiet  1 to 2 kHz, -35 dBFS, 4 windows. Some splashes are quieter, and
//          above 4 kHz they are as loud as other sounds of the game. At 1 to
//          2 kHz they are about 6 dB louder than those sounds.
//
// Three recordings (27 minutes, 74 loots) gave these results: the two rules
// found 66 splashes, and fired on no other sound. Of the 8 other loots, 5
// had no splash sound at all. Many values near these values gave the same
// result.
//
// The binary ignores the first 3 seconds after each key push of wow-key (it
// reads the log of wow-key), because of the cast sound. After a splash, it
// ignores the next 6 seconds.
//
// Each splash goes to ~/Library/Logs/wow-fish.log, with the rule and its peak
// level. A sound that had 2 windows or more above the threshold, but not
// enough, also goes to the log. Use the log to tune the rules.
//
// The splash panel takes the keyboard, without a change of the active app
// (a nonactivating panel). Space or Return runs wow-key, which loots and
// casts again, and then the focus goes back to the app that was active. Any
// other key closes the panel, and that key is lost. The panel also closes
// after 8 seconds, or when wow-key pushes the key for another reason, for
// example a double-tap of Right Shift.
//
// The binary stops when the game quits, or after --limit minutes (default
// 180).
//
// First-run permission: macOS asks for permission to record the audio of
// other apps. Without it, the tap gives silence and no splash shows.

let gamePrefix = "com.blizzard.worldofwarcraft"
let pidFile = "/tmp/wow-fish.pid"
let logFile = ("~/Library/Logs/wow-fish.log" as NSString).expandingTildeInPath
let keyLog = ("~/Library/Logs/wow-key.log" as NSString).expandingTildeInPath

let windowSeconds = 0.05
let windowsPerSecond = 20
let castIgnore: TimeInterval = 3
let wowKey = ("~/.config/karabiner/scripts/wow-key" as NSString).expandingTildeInPath
let fishPanelSeconds = 8.0
let splashIgnore: TimeInterval = 6

func log(_ message: String) {
    let line = "\(ISO8601DateFormatter().string(from: Date())) \(message)\n"
    if let handle = FileHandle(forWritingAtPath: logFile) {
        handle.seekToEndOfFile()
        handle.write(Data(line.utf8))
        handle.closeFile()
    } else {
        FileManager.default.createFile(atPath: logFile, contents: Data(line.utf8))
    }
}

func flag(_ name: String) -> Double? {
    guard let i = CommandLine.arguments.firstIndex(of: name),
          i + 1 < CommandLine.arguments.count
    else { return nil }
    return Double(CommandLine.arguments[i + 1])
}

let limit = (flag("--limit") ?? 180) * 60

// The pid of the active run. The name check makes sure that a stale pid file
// never stops an unrelated process that got the pid.
func runningPid() -> pid_t? {
    guard let raw = try? String(contentsOfFile: pidFile, encoding: .utf8),
          let pid = pid_t(raw.trimmingCharacters(in: .whitespacesAndNewlines)),
          pid != getpid(), kill(pid, 0) == 0
    else { return nil }
    var name = [CChar](repeating: 0, count: 256)
    proc_name(pid, &name, UInt32(name.count))
    return String(cString: name) == "wow-fish" ? pid : nil
}

// Toggle: if a run is active, stop it. --demo and --replay leave it alone.
let isTool = CommandLine.arguments.contains("--demo") || CommandLine.arguments.contains("--replay")
if !isTool, let pid = runningPid() {
    kill(pid, SIGTERM)
    exit(0)
}

let app = NSApplication.shared
app.setActivationPolicy(.accessory)
NSApp.appearance = NSAppearance(named: .darkAqua)

// MARK: - Panel

// The same colours and fonts as timer-hud.
let hudAccent = NSColor(srgbRed: 0.04, green: 0.52, blue: 1.0, alpha: 1.0)
let hudGreen = NSColor(srgbRed: 0.19, green: 0.82, blue: 0.35, alpha: 1.0)

func hudGray(_ white: CGFloat, _ alpha: CGFloat) -> NSColor {
    NSColor(srgbRed: white, green: white, blue: white, alpha: alpha)
}

func hudFont(ofSize size: CGFloat, weight: NSFont.Weight) -> NSFont {
    let name = weight == .medium ? "SFProText-Medium" : "SFProText-Regular"
    return NSFont(name: name, size: size) ?? .systemFont(ofSize: size, weight: weight)
}

func screenUnderPointer() -> NSScreen? {
    let p = NSEvent.mouseLocation
    return NSScreen.screens.first { NSMouseInRect(p, $0.frame, false) } ?? NSScreen.main
}

var shownPanel: NSPanel?
var hideWork: DispatchWorkItem?

// A panel that can become the key window, so that it gets the keys. With
// .nonactivatingPanel, the app that was active stays active.
final class KeyPanel: NSPanel {
    var onKey: ((NSEvent) -> Void)?
    override var canBecomeKey: Bool { true }
    override func keyDown(with event: NSEvent) { onKey?(event) }
}

func hidePanel() {
    hideWork?.cancel()
    shownPanel?.orderOut(nil)
    shownPanel = nil
}

// Show a panel in the middle of the screen under the pointer, then fade it.
// If onKey is set, the panel takes the keyboard and sends each key to onKey.
func show(title: String, detail: String, dot: NSColor, big: Bool, seconds: Double,
          onKey: ((NSEvent) -> Void)? = nil) {
    shownPanel?.orderOut(nil)
    hideWork?.cancel()

    let width: CGFloat = big ? 390 : 260
    let height: CGFloat = big ? 96 : 62
    let root = NSView(frame: NSRect(x: 0, y: 0, width: width, height: height))
    root.wantsLayer = true
    root.layer?.backgroundColor = hudGray(0.1, 0.92).cgColor
    root.layer?.cornerRadius = 16
    root.layer?.borderWidth = big ? 2 : 0
    root.layer?.borderColor = dot.cgColor

    let dotSize: CGFloat = big ? 14 : 10
    let dotView = NSView(frame: NSRect(x: 20, y: height - (big ? 38 : 26), width: dotSize, height: dotSize))
    dotView.wantsLayer = true
    dotView.layer?.backgroundColor = dot.cgColor
    dotView.layer?.cornerRadius = dotSize / 2
    root.addSubview(dotView)

    let titleLabel = NSTextField(labelWithString: title)
    titleLabel.font = hudFont(ofSize: big ? 26 : 15, weight: .medium)
    titleLabel.textColor = .white
    titleLabel.frame = NSRect(x: 20 + dotSize + 12, y: height - (big ? 48 : 32),
                              width: width - dotSize - 52, height: big ? 34 : 20)
    root.addSubview(titleLabel)

    let detailLabel = NSTextField(labelWithString: detail)
    detailLabel.font = hudFont(ofSize: big ? 13 : 11, weight: .regular)
    detailLabel.textColor = hudGray(0.7, 1)
    detailLabel.frame = NSRect(x: 20 + dotSize + 12, y: big ? 16 : 10,
                               width: width - dotSize - 52, height: 17)
    root.addSubview(detailLabel)

    let panel: NSPanel
    if let onKey {
        let keyPanel = KeyPanel(contentRect: root.frame, styleMask: [.borderless, .nonactivatingPanel],
                                backing: .buffered, defer: false)
        keyPanel.onKey = onKey
        panel = keyPanel
    } else {
        panel = NSPanel(contentRect: root.frame, styleMask: [.borderless, .nonactivatingPanel],
                        backing: .buffered, defer: false)
    }
    panel.isOpaque = false
    panel.backgroundColor = .clear
    panel.level = .screenSaver
    panel.hasShadow = true
    panel.ignoresMouseEvents = true
    panel.collectionBehavior = [.canJoinAllSpaces, .stationary, .fullScreenAuxiliary]
    panel.contentView = root
    if let screen = screenUnderPointer() {
        let f = screen.frame
        panel.setFrameOrigin(NSPoint(x: f.midX - width / 2, y: f.midY - height / 2))
    }
    panel.alphaValue = 1
    if onKey != nil {
        panel.makeKeyAndOrderFront(nil)
    } else {
        panel.orderFrontRegardless()
    }
    shownPanel = panel

    let work = DispatchWorkItem {
        NSAnimationContext.runAnimationGroup({ ctx in
            ctx.duration = 0.3
            panel.animator().alphaValue = 0
        }, completionHandler: {
            panel.orderOut(nil)
            if shownPanel === panel { shownPanel = nil }
        })
    }
    hideWork = work
    DispatchQueue.main.asyncAfter(deadline: .now() + seconds, execute: work)
}

func stop(_ reason: String) -> Never {
    log("fishing mode off: \(reason)")
    try? FileManager.default.removeItem(atPath: pidFile)
    exit(0)
}

func stopWithPanel(_ reason: String, detail: String) {
    show(title: "Fishing mode off", detail: detail, dot: hudGray(0.5, 1), big: false, seconds: 1)
    DispatchQueue.main.asyncAfter(deadline: .now() + 1.4) { stop(reason) }
}

// The splash panel. Space or Return (also on the keypad) loots and casts
// again. In the demo, it shows a panel instead.
func showFishPanel(demo: Bool) {
    show(title: "Fish on!", detail: "Space: loot and cast again · other keys close",
         dot: hudGreen, big: true, seconds: fishPanelSeconds) { event in
        hidePanel()
        guard [49, 36, 76].contains(event.keyCode) else { return }
        if demo {
            show(title: "Demo: Space works", detail: "wow-key would loot and cast again",
                 dot: hudAccent, big: false, seconds: 1.5)
            return
        }
        let process = Process()
        process.executableURL = URL(fileURLWithPath: wowKey)
        process.arguments = ["--key", "f19"]
        do { try process.run() } catch { log("could not run wow-key: \(error)") }
    }
}

func makeRules(rate: Double) -> [Rule] {
    let frames50ms = Int(rate * windowSeconds)
    return [
        Rule(name: "loud", filters: [Biquad(highPass: true, cutoff: 4000, sampleRate: rate)],
             threshold: -40, windowsNeeded: 6, windowFrames: frames50ms),
        Rule(name: "quiet", filters: [Biquad(highPass: true, cutoff: 1000, sampleRate: rate),
                                      Biquad(highPass: false, cutoff: 2000, sampleRate: rate)],
             threshold: -35, windowsNeeded: 4, windowFrames: frames50ms),
    ]
}

// In --replay mode, the rules put each splash here, not on the main queue.
var replayHits: [(String, Float)]? = nil

if let i = CommandLine.arguments.firstIndex(of: "--replay"), i + 1 < CommandLine.arguments.count {
    let path = CommandLine.arguments[i + 1]
    guard let file = try? AVAudioFile(forReading: URL(fileURLWithPath: path)),
          let buffer = AVAudioPCMBuffer(pcmFormat: file.processingFormat, frameCapacity: 48000)
    else {
        FileHandle.standardError.write(Data("wow-fish: cannot read \(path)\n".utf8))
        exit(1)
    }
    let replayFormat = file.processingFormat   // float, one buffer for each channel
    var replayRules = makeRules(rate: replayFormat.sampleRate)
    let channelCount = Int(replayFormat.channelCount)
    var frame = 0
    replayHits = []
    while (try? file.read(into: buffer)) != nil, buffer.frameLength > 0, let channels = buffer.floatChannelData {
        for k in 0..<Int(buffer.frameLength) {
            var mono: Float = 0
            for c in 0..<channelCount { mono += channels[c][k] }
            mono /= Float(channelCount)
            for r in replayRules.indices { replayRules[r].feed(mono) }
            frame += 1
            if let hits = replayHits, !hits.isEmpty {
                for (rule, peak) in hits {
                    print(String(format: "%.2f\t%@\t%.1f", Double(frame) / replayFormat.sampleRate, rule, peak))
                }
                replayHits = []
            }
        }
    }
    exit(0)
}

// --demo shows each panel one time, without the game and without audio.
if CommandLine.arguments.contains("--demo") {
    show(title: "Fishing mode on", detail: "hyper+F2 to stop", dot: hudAccent, big: false, seconds: 1.2)
    DispatchQueue.main.asyncAfter(deadline: .now() + 2) { showFishPanel(demo: true) }
    DispatchQueue.main.asyncAfter(deadline: .now() + 2 + fishPanelSeconds + 1) {
        show(title: "Fishing mode off", detail: "hyper+F2 to start again", dot: hudGray(0.5, 1),
             big: false, seconds: 1)
    }
    DispatchQueue.main.asyncAfter(deadline: .now() + 2 + fishPanelSeconds + 2.5) { exit(0) }
    app.run()
}

// MARK: - Game and permission checks

guard let game = NSWorkspace.shared.runningApplications.first(where: {
    $0.bundleIdentifier?.hasPrefix(gamePrefix) == true
}) else {
    show(title: "WoW is not running", detail: "Fishing mode needs the game", dot: hudGray(0.5, 1),
         big: false, seconds: 1.5)
    DispatchQueue.main.asyncAfter(deadline: .now() + 1.9) { exit(0) }
    app.run()
    exit(0)
}

try? "\(getpid())".write(toFile: pidFile, atomically: true, encoding: .utf8)

// MARK: - Audio tap

func fail(_ message: String, _ err: OSStatus) -> Never {
    log("\(message) (\(err))")
    try? FileManager.default.removeItem(atPath: pidFile)
    exit(1)
}

var gamePid = game.processIdentifier
var address = AudioObjectPropertyAddress(
    mSelector: kAudioHardwarePropertyTranslatePIDToProcessObject,
    mScope: kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain)
var processObject = AudioObjectID(kAudioObjectUnknown)
var size = UInt32(MemoryLayout<AudioObjectID>.size)
var err = AudioObjectGetPropertyData(AudioObjectID(kAudioObjectSystemObject), &address,
                                     UInt32(MemoryLayout<pid_t>.size), &gamePid, &size, &processObject)
guard err == noErr, processObject != kAudioObjectUnknown else { fail("no audio object for the game", err) }

let tapDescription = CATapDescription(stereoMixdownOfProcesses: [processObject])
tapDescription.uuid = UUID()
tapDescription.muteBehavior = .unmuted
tapDescription.isPrivate = true
var tapID = AudioObjectID(kAudioObjectUnknown)
err = AudioHardwareCreateProcessTap(tapDescription, &tapID)
guard err == noErr else { fail("could not make the tap", err) }

// The aggregate device uses the clock of the default output device.
address.mSelector = kAudioHardwarePropertyDefaultSystemOutputDevice
var outputDevice = AudioObjectID(0)
size = UInt32(MemoryLayout<AudioObjectID>.size)
AudioObjectGetPropertyData(AudioObjectID(kAudioObjectSystemObject), &address, 0, nil, &size, &outputDevice)
address.mSelector = kAudioDevicePropertyDeviceUID
var uidRef: Unmanaged<CFString>?
size = UInt32(MemoryLayout<Unmanaged<CFString>?>.size)
err = AudioObjectGetPropertyData(outputDevice, &address, 0, nil, &size, &uidRef)
guard err == noErr, let outputUID = uidRef?.takeRetainedValue() as String? else {
    fail("no default output device", err)
}

let aggregateDescription: [String: Any] = [
    kAudioAggregateDeviceNameKey: "wow-fish",
    kAudioAggregateDeviceUIDKey: UUID().uuidString,
    kAudioAggregateDeviceMainSubDeviceKey: outputUID,
    kAudioAggregateDeviceIsPrivateKey: true,
    kAudioAggregateDeviceIsStackedKey: false,
    kAudioAggregateDeviceTapAutoStartKey: true,
    kAudioAggregateDeviceSubDeviceListKey: [[kAudioSubDeviceUIDKey: outputUID]],
    kAudioAggregateDeviceTapListKey: [[kAudioSubTapDriftCompensationKey: true,
                                       kAudioSubTapUIDKey: tapDescription.uuid.uuidString]],
]
var aggregateID = AudioObjectID(kAudioObjectUnknown)
err = AudioHardwareCreateAggregateDevice(aggregateDescription as CFDictionary, &aggregateID)
guard err == noErr else { fail("could not make the aggregate device", err) }

address.mSelector = kAudioTapPropertyFormat
var streamFormat = AudioStreamBasicDescription()
size = UInt32(MemoryLayout<AudioStreamBasicDescription>.size)
err = AudioObjectGetPropertyData(tapID, &address, 0, nil, &size, &streamFormat)
guard err == noErr, let format = AVAudioFormat(streamDescription: &streamFormat) else {
    fail("no tap format", err)
}

// A biquad filter (RBJ Audio EQ Cookbook), Q = 0.707.
struct Biquad {
    var b0, b1, b2, a1, a2: Float
    var x1: Float = 0, x2: Float = 0, y1: Float = 0, y2: Float = 0

    init(highPass: Bool, cutoff: Double, sampleRate: Double) {
        let w0 = 2 * Double.pi * cutoff / sampleRate
        let alpha = sin(w0) / (2 * 0.707)
        let c = cos(w0)
        let a0 = 1 + alpha
        b0 = Float((highPass ? (1 + c) / 2 : (1 - c) / 2) / a0)
        b1 = Float((highPass ? -(1 + c) : 1 - c) / a0)
        b2 = b0
        a1 = Float(-2 * c / a0)
        a2 = Float((1 - alpha) / a0)
    }

    mutating func run(_ x: Float) -> Float {
        let y = b0 * x + b1 * x1 + b2 * x2 - a1 * y1 - a2 * y2
        x2 = x1; x1 = x; y2 = y1; y1 = y
        return y
    }
}

// One rule. It runs on the audio queue, and sends its results to main.
struct Rule {
    let name: String
    var filters: [Biquad]
    let threshold: Float
    let windowsNeeded: Int
    let windowFrames: Int
    var sum: Float = 0
    var count = 0
    var recent: [Bool] = []   // the last windowsPerSecond windows: above the threshold or not
    var above = 0             // the number of true values in recent
    var soundMax = 0          // the largest value of above since above was 0
    var soundPeak: Float = -120
    var fired = false

    mutating func feed(_ x: Float) {
        var y = x
        for i in filters.indices { y = filters[i].run(y) }
        sum += y * y
        count += 1
        guard count == windowFrames else { return }
        let db = sum > 1e-12 ? 10 * log10(sum / Float(count)) : -120
        sum = 0
        count = 0

        let hit = db > threshold
        recent.append(hit)
        if hit { above += 1 }
        if recent.count > windowsPerSecond, recent.removeFirst() { above -= 1 }
        if hit { soundPeak = max(soundPeak, db) }
        soundMax = max(soundMax, above)

        if hit && above >= windowsNeeded && !fired {
            fired = true
            let (rule, peak) = (name, soundPeak)
            if replayHits != nil {
                replayHits?.append((rule, peak))
            } else {
                DispatchQueue.main.async { heard(rule: rule, peak: peak) }
            }
        }
        if above == 0 {
            if !fired && soundMax >= 2 && replayHits == nil {
                let (rule, peak, windows) = (name, soundPeak, soundMax)
                DispatchQueue.main.async {
                    log(String(format: "%@: not enough, %d windows in 1 s, peak %.1f dB", rule, windows, peak))
                }
            }
            soundMax = 0
            soundPeak = -120
            fired = false
        }
    }
}

var rules = makeRules(rate: format.sampleRate)

let queue = DispatchQueue(label: "wow-fish.audio")
var procID: AudioDeviceIOProcID?
err = AudioDeviceCreateIOProcIDWithBlock(&procID, aggregateID, queue) { _, input, _, _, _ in
    guard let buffer = AVAudioPCMBuffer(pcmFormat: format, bufferListNoCopy: input, deallocator: nil),
          let channels = buffer.floatChannelData
    else { return }
    let frames = Int(buffer.frameLength)
    let channelCount = Int(format.channelCount)
    let interleaved = format.isInterleaved
    for i in 0..<frames {
        var mono: Float = 0
        for c in 0..<channelCount {
            mono += interleaved ? channels[0][i * channelCount + c] : channels[c][i]
        }
        mono /= Float(channelCount)
        for r in rules.indices { rules[r].feed(mono) }
    }
}
guard err == noErr else { fail("could not make the IO proc", err) }
err = AudioDeviceStart(aggregateID, procID)
guard err == noErr else { fail("could not start the tap", err) }

func cleanUp() {
    AudioDeviceStop(aggregateID, procID)
    if let procID { AudioDeviceDestroyIOProcID(aggregateID, procID) }
    AudioHardwareDestroyAggregateDevice(aggregateID)
    AudioHardwareDestroyProcessTap(tapID)
}

// MARK: - Arming

var lastPush = Date.distantPast
var lastSplash = Date.distantPast

func heard(rule: String, peak: Float) {
    let now = Date()
    if now.timeIntervalSince(lastPush) < castIgnore {
        log(String(format: "%@: ignored %.1f dB, within %.0f s of a key push", rule, peak, castIgnore))
        return
    }
    if now.timeIntervalSince(lastSplash) < splashIgnore { return }
    lastSplash = now
    log(String(format: "%@: splash %.1f dB", rule, peak))
    showFishPanel(demo: false)
}

// Read new lines of the wow-key log. A "pushed" line is a cast or a loot.
var keyLogOffset = (try? FileManager.default.attributesOfItem(atPath: keyLog)[.size] as? UInt64) ?? 0
let keyLogTimer = DispatchSource.makeTimerSource(queue: .main)
keyLogTimer.schedule(deadline: .now(), repeating: .milliseconds(50))
keyLogTimer.setEventHandler {
    guard let handle = FileHandle(forReadingAtPath: keyLog) else { return }
    defer { handle.closeFile() }
    let end = handle.seekToEndOfFile()
    if end < keyLogOffset { keyLogOffset = 0 }
    guard end > keyLogOffset else { return }
    handle.seek(toFileOffset: keyLogOffset)
    let text = String(decoding: handle.readDataToEndOfFile(), as: UTF8.self)
    keyLogOffset = end
    if text.contains("pushed") {
        lastPush = Date()
        // The catch is looted, so the splash panel is not necessary now.
        if shownPanel is KeyPanel { hidePanel() }
    }
}
keyLogTimer.resume()

// MARK: - Stop conditions

signal(SIGTERM, SIG_IGN)
let termSource = DispatchSource.makeSignalSource(signal: SIGTERM, queue: .main)
termSource.setEventHandler {
    cleanUp()
    stopWithPanel("second run", detail: "hyper+F2 to start again")
}
termSource.resume()

NSWorkspace.shared.notificationCenter.addObserver(
    forName: NSWorkspace.didTerminateApplicationNotification, object: nil, queue: .main
) { note in
    let quit = note.userInfo?[NSWorkspace.applicationUserInfoKey] as? NSRunningApplication
    guard quit?.processIdentifier == game.processIdentifier else { return }
    cleanUp()
    stopWithPanel("the game quit", detail: "The game quit")
}

DispatchQueue.main.asyncAfter(deadline: .now() + limit) {
    cleanUp()
    stopWithPanel("time limit", detail: "The time limit ended")
}

log(String(format: "fishing mode on: %.0f Hz, rules loud and quiet", format.sampleRate))
show(title: "Fishing mode on", detail: "hyper+F2 to stop", dot: hudAccent, big: false, seconds: 1.2)
app.run()
