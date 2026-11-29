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
//
// Two rules look for the splash. Each rule sends the audio through its own
// filter, and measures the level in windows of 50 ms. A burst starts when a
// window is above the threshold of the rule. It ends when a window is more
// than 4 dB below the threshold. A burst with enough windows above the
// threshold is a splash.
//
//   loud   above 4 kHz, -40 dBFS, 8 windows. Most splashes are loud noise
//          with much energy above 4 kHz.
//   quiet  1 to 2 kHz, -33 dBFS, 6 windows. Some splashes are quieter, and
//          above 4 kHz they are as loud as other sounds of the game. At 1 to
//          2 kHz they are about 6 dB louder than those sounds.
//
// Two recordings (7 minutes, 19 catches) gave these results: the loud rule
// found 17 splashes, the two rules together found all 19, and neither rule
// fired on another sound. The quiet rule had only 2 examples, so its values
// are a first guess.
//
// The binary ignores the first 3 seconds after each key push of wow-key (it
// reads the log of wow-key), because of the cast sound. After a splash, it
// ignores the next 6 seconds.
//
// Each splash goes to ~/Library/Logs/wow-fish.log, with the rule and its peak
// level. Each burst of 2 windows or more that is too short also goes to the
// log. Use the log to tune the rules.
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
let hysteresis: Float = 4
let castIgnore: TimeInterval = 3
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

// Toggle: if a run is active, stop it.
if let pid = runningPid() {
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

// Show a panel in the middle of the screen under the pointer, then fade it.
func show(title: String, detail: String, dot: NSColor, big: Bool, seconds: Double) {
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

    let panel = NSPanel(contentRect: root.frame, styleMask: [.borderless, .nonactivatingPanel],
                        backing: .buffered, defer: false)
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
    panel.orderFrontRegardless()
    shownPanel = panel

    let work = DispatchWorkItem {
        NSAnimationContext.runAnimationGroup({ ctx in
            ctx.duration = 0.3
            panel.animator().alphaValue = 0
        }, completionHandler: {
            panel.orderOut(nil)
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

// --demo shows each panel one time, without the game and without audio.
if CommandLine.arguments.contains("--demo") {
    show(title: "Fishing mode on", detail: "hyper+F2 to stop", dot: hudAccent, big: false, seconds: 1.2)
    DispatchQueue.main.asyncAfter(deadline: .now() + 2) {
        show(title: "Fish on!", detail: "Double-tap Right Shift to loot and cast again", dot: hudGreen, big: true, seconds: 2.5)
    }
    DispatchQueue.main.asyncAfter(deadline: .now() + 5.5) {
        show(title: "Fishing mode off", detail: "hyper+F2 to start again", dot: hudGray(0.5, 1),
             big: false, seconds: 1)
    }
    DispatchQueue.main.asyncAfter(deadline: .now() + 7) { exit(0) }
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
    var above = 0
    var burstPeak: Float = -120

    mutating func feed(_ x: Float) {
        var y = x
        for i in filters.indices { y = filters[i].run(y) }
        sum += y * y
        count += 1
        guard count == windowFrames else { return }
        let db = sum > 1e-12 ? 10 * log10(sum / Float(count)) : -120
        sum = 0
        count = 0
        if db > threshold {
            above += 1
            burstPeak = max(burstPeak, db)
            if above == windowsNeeded {
                let (rule, peak) = (name, burstPeak)
                DispatchQueue.main.async { heard(rule: rule, peak: peak) }
            }
        } else if db < threshold - hysteresis, burstPeak > -120 {
            if above >= 2 && above < windowsNeeded {
                let (rule, peak, windows) = (name, burstPeak, above)
                DispatchQueue.main.async {
                    log(String(format: "%@: short burst, %d windows, peak %.1f dB", rule, windows, peak))
                }
            }
            above = 0
            burstPeak = -120
        }
    }
}

let rate = format.sampleRate
let frames50ms = Int(rate * windowSeconds)
var rules = [
    Rule(name: "loud", filters: [Biquad(highPass: true, cutoff: 4000, sampleRate: rate)],
         threshold: -40, windowsNeeded: 8, windowFrames: frames50ms),
    Rule(name: "quiet", filters: [Biquad(highPass: true, cutoff: 1000, sampleRate: rate),
                                  Biquad(highPass: false, cutoff: 2000, sampleRate: rate)],
         threshold: -33, windowsNeeded: 6, windowFrames: frames50ms),
]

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
    show(title: "Fish on!", detail: "Double-tap Right Shift to loot and cast again", dot: hudGreen, big: true, seconds: 2.5)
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
    if text.contains("pushed") { lastPush = Date() }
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
