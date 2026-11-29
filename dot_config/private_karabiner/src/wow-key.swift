import AppKit
import ApplicationServices

// wow-key
//
// Pushes a key in World of Warcraft from outside the game, then goes back.
// Karabiner runs it on a double-tap of Right Shift outside the game, for the
// fishing bind on F19:
//
//   1. Read the state of the game from two small screenshots (see below).
//   2. Keep the focused window and the pointer position.
//   3. Focus the game and push the key.
//   4. If you were fishing before step 3, the push looted the catch. Wait
//      until the cast bar goes away, wait for the recast delay, and push the
//      key again to cast again.
//   5. Focus the window from step 2, and put the pointer back.
//
//   wow-key [--key <name>] [--recast-delay <seconds>]
//   wow-key --state
//   wow-key --calibrate
//
// The default key is F19, and the default recast delay is 1 second. If the
// game does not run, the binary does nothing. While a run is active, a new
// run exits at once, so repeated taps do not stack runs.
//
// The state of the game:
//
//   fishing  The cast bar shows, with the fishing pole icon. Loot and cast
//            again.
//   casting  The cast bar shows, with another icon, for example cooking.
//            Push nothing.
//   eating   The food buff (fork and knife) is in the buff row. Eating shows
//            no cast bar. Push nothing, because a cast stops the meal.
//   idle     None of the above. Push the key one time, to cast.
//
// The game stays visible on its monitor while another app has the focus, so
// the binary reads the state before step 3. A test recording gave these
// values:
//
//   fishing pole icon  5.8 while fishing, 31 or more for other pictures
//   gold border        both lines gold while the bar shows
//   food icon          37 or more for other buffs
//
// The reference pictures are in ~/.local/state/wow-key/: castbar.png for
// the fishing pole icon (castBarIcon), food.png for the center of the food
// icon. --calibrate saves a new castbar.png. Run it while you fish, for
// example after a move of the cast bar. Without castbar.png, the binary
// pushes the key one time only. Without food.png, it does not look for the
// food buff. Each check writes its values to the log. --state prints the
// state and exits.
//
// The screenshots need the Screen Recording permission. Without it, macOS
// gives a picture without the game. Then the state is idle, and the binary
// pushes the key one time only.
//
// Use F13 or F16 to F20 for a bind that only this binary pushes. No keyboard
// has these keys. Do not use F14 or F15, because macOS uses them for the
// brightness of the display. The key events pass the global hotkeys of
// macOS, so the key must not be a hotkey in another app.
//
// The key events go to the HID event tap, the same path as a real keyboard.
// Karabiner reads the devices below that tap, so the events do not come back
// to the Right Shift rule.
//
// AeroSpace moves the pointer to the center of a window that gets the focus
// (on-focus-changed). Thus the binary puts the pointer back after it focuses
// the first window again.
//
// First-run permission: needs Accessibility (System Settings → Privacy &
// Security → Accessibility), because the binary posts key events. The binary
// opens the system prompt on the first run. A new build is a new binary, so
// macOS can ask again after a change to this file.

let gamePrefix = "com.blizzard.worldofwarcraft"
let aerospace = "/opt/homebrew/bin/aerospace"
let lockFile = "/tmp/wow-key.lock"
let logFile = ("~/Library/Logs/wow-key.log" as NSString).expandingTildeInPath

// Rectangles are in points from the top-left corner of the main display.
// The game is on the main display.
let stateDir = ("~/.local/state/wow-key" as NSString).expandingTildeInPath

// The cast bar. The fishing pole icon is at the left end. The bar has a
// gold line at the top (rows 11 and 12) and at the bottom (rows 38 and 39).
let castBarArea = CGRect(x: 790, y: 735, width: 340, height: 50)
let castBarIcon = CGRect(x: 20, y: 14, width: 26, height: 24)   // in castBarArea
let goldRows = [11, 12, 38, 39]
let goldColors = [(92, 78, 57), (100, 84, 60), (63, 57, 46), (57, 52, 42)]   // RGB of each row
let goldTolerance = 18
let goldColumns = 60..<300
let castBarReference = stateDir + "/castbar.png"
let castBarLimit = 15.0

// The buff row, at the left of the minimap.
let buffArea = CGRect(x: 1370, y: 0, width: 250, height: 40)
let foodReference = stateDir + "/food.png"
let foodLimit = 22.0

// Virtual key codes from HIToolbox Events.h.
let keyCodes: [String: CGKeyCode] = [
    "f1": 0x7A, "f2": 0x78, "f3": 0x63, "f4": 0x76, "f5": 0x60, "f6": 0x61,
    "f7": 0x62, "f8": 0x64, "f9": 0x65, "f10": 0x6D, "f11": 0x67, "f12": 0x6F,
    "f13": 0x69, "f14": 0x6B, "f15": 0x71, "f16": 0x6A, "f17": 0x40, "f18": 0x4F,
    "f19": 0x50, "f20": 0x5A,
]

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

func flag(_ name: String) -> String? {
    guard let i = CommandLine.arguments.firstIndex(of: name),
          i + 1 < CommandLine.arguments.count
    else { return nil }
    return CommandLine.arguments[i + 1]
}

func aero(_ arguments: [String]) -> String? {
    let process = Process()
    process.executableURL = URL(fileURLWithPath: aerospace)
    process.arguments = arguments
    let pipe = Pipe()
    process.standardOutput = pipe
    process.standardError = FileHandle.nullDevice
    do { try process.run() } catch { return nil }
    let data = pipe.fileHandleForReading.readDataToEndOfFile()
    process.waitUntilExit()
    guard process.terminationStatus == 0 else { return nil }
    return String(decoding: data, as: UTF8.self)
        .trimmingCharacters(in: .whitespacesAndNewlines)
}

func frontmostPid() -> pid_t? {
    NSWorkspace.shared.frontmostApplication?.processIdentifier
}

// Wait until the app is in front, for tries × 20 ms at most. NSWorkspace updates
// frontmostApplication from notifications, so the run loop must run.
func waitForFront(_ pid: pid_t, tries: Int = 50) -> Bool {
    for _ in 0..<tries {
        if frontmostPid() == pid { return true }
        RunLoop.current.run(until: Date(timeIntervalSinceNow: 0.02))
    }
    return frontmostPid() == pid
}

func press(_ code: CGKeyCode) {
    let source = CGEventSource(stateID: .hidSystemState)
    for down in [true, false] {
        let event = CGEvent(keyboardEventSource: source, virtualKey: code, keyDown: down)
        // The event must not carry the flags of a key that is held down.
        event?.flags = []
        event?.post(tap: .cghidEventTap)
        if down { usleep(30_000) }
    }
}

// Focus a window by its AeroSpace ID, and make sure that its app is in
// front. AeroSpace does not see a window in macOS full screen, for example
// the game. Then AeroSpace still thinks that the first window has the focus,
// and a focus command for that window does nothing. In both cases, open the
// app. macOS ignores NSRunningApplication.activate() from a background
// process, but it obeys `open`.
//
// If AeroSpace is out of date (trustAero is false), open the app first, and
// then focus the window with AeroSpace. That order does not wait for a focus
// command that does nothing.
@discardableResult
func focus(window: String?, app: NSRunningApplication?, trustAero: Bool = true) -> Bool {
    guard let app else { return false }
    let pid = app.processIdentifier
    if trustAero, let window, aero(["focus", "--window-id", window]) != nil,
       waitForFront(pid, tries: 15) { return true }
    guard let bundle = app.bundleIdentifier else { return false }
    let process = Process()
    process.executableURL = URL(fileURLWithPath: "/usr/bin/open")
    process.arguments = ["-b", bundle]
    try? process.run()
    process.waitUntilExit()
    let inFront = waitForFront(pid)
    if !trustAero, let window { _ = aero(["focus", "--window-id", window]) }
    return inFront
}

// An RGBA picture.
struct Picture {
    let width: Int, height: Int
    let pixels: [UInt8]

    func rgb(_ x: Int, _ y: Int) -> (Int, Int, Int) {
        let i = (y * width + x) * 4
        return (Int(pixels[i]), Int(pixels[i + 1]), Int(pixels[i + 2]))
    }
}

// Read a picture file, and draw it at its own size in RGBA.
func readPicture(_ path: String) -> Picture? {
    guard let source = CGImageSourceCreateWithURL(URL(fileURLWithPath: path) as CFURL, nil),
          let image = CGImageSourceCreateImageAtIndex(source, 0, nil)
    else { return nil }
    let w = image.width, h = image.height
    var pixels = [UInt8](repeating: 0, count: w * h * 4)
    let drawn = pixels.withUnsafeMutableBytes { buffer -> Bool in
        guard let context = CGContext(data: buffer.baseAddress, width: w, height: h,
                                      bitsPerComponent: 8, bytesPerRow: w * 4,
                                      space: CGColorSpaceCreateDeviceRGB(),
                                      bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)
        else { return false }
        context.draw(image, in: CGRect(x: 0, y: 0, width: w, height: h))
        return true
    }
    return drawn ? Picture(width: w, height: h, pixels: pixels) : nil
}

func screencapture(_ r: CGRect, to path: String) -> Bool {
    let process = Process()
    process.executableURL = URL(fileURLWithPath: "/usr/sbin/screencapture")
    process.arguments = ["-x", "-t", "png",
                         "-R\(Int(r.minX)),\(Int(r.minY)),\(Int(r.width)),\(Int(r.height))", path]
    do { try process.run() } catch { return false }
    process.waitUntilExit()
    return process.terminationStatus == 0
}

// Take a screenshot of a rectangle of the screen.
func capture(_ r: CGRect) -> Picture? {
    let path = NSTemporaryDirectory() + "wow-key-\(getpid()).png"
    defer { try? FileManager.default.removeItem(atPath: path) }
    guard screencapture(r, to: path), let picture = readPicture(path),
          picture.width == Int(r.width), picture.height == Int(r.height)
    else { return nil }
    return picture
}

let castBarReferencePicture = readPicture(castBarReference)
let foodReferencePicture = readPicture(foodReference)

// The mean difference of the RGB values of the fishing pole icon.
func iconDifference(_ bar: Picture, _ reference: Picture) -> Double {
    let ox = Int(castBarIcon.minX), oy = Int(castBarIcon.minY)
    var total = 0
    for y in 0..<reference.height {
        for x in 0..<reference.width {
            let a = bar.rgb(ox + x, oy + y), b = reference.rgb(x, y)
            total += abs(a.0 - b.0) + abs(a.1 - b.1) + abs(a.2 - b.2)
        }
    }
    return Double(total) / Double(reference.width * reference.height * 3)
}

// True if most pixels of each gold row have the color of that row of the
// border. A test for "a warm color" is not sufficient: a wood floor or a map
// behind the bar also passes it. In the test recording and the screenshots,
// this rule found the border in each picture with the bar, and in no other
// picture.
func goldBorderShows(_ bar: Picture) -> Bool {
    zip(goldRows, goldColors).allSatisfy { y, color in
        let gold = goldColumns.filter { x in
            let (r, g, b) = bar.rgb(x, y)
            return abs(r - color.0) <= goldTolerance && abs(g - color.1) <= goldTolerance
                && abs(b - color.2) <= goldTolerance
        }.count
        return Double(gold) > 0.8 * Double(goldColumns.count)
    }
}

// The timer of a buff draws a yellow line across its icon. Skip it.
func isYellow(_ c: (Int, Int, Int)) -> Bool { c.0 > 170 && c.1 > 140 && c.2 < 90 }

// The best match of the food icon in the buff row. The match uses a round
// mask, because the corners of the template show the background.
func foodDifference(_ row: Picture, _ reference: Picture) -> Double {
    let n = reference.width
    let center = Double(n - 1) / 2
    var mask: [(Int, Int)] = []
    for y in 0..<n {
        for x in 0..<n where hypot(Double(x) - center, Double(y) - center) <= Double(n) / 2 - 1.5 {
            mask.append((x, y))
        }
    }
    var best = Double.infinity
    for oy in 0...(row.height - n) {
        for ox in 0...(row.width - n) {
            var total = 0, count = 0
            for (x, y) in mask {
                let a = row.rgb(ox + x, oy + y), b = reference.rgb(x, y)
                if isYellow(a) || isYellow(b) { continue }
                total += abs(a.0 - b.0) + abs(a.1 - b.1) + abs(a.2 - b.2)
                count += 3
            }
            if count > 0 { best = min(best, Double(total) / Double(count)) }
        }
    }
    return best
}

enum GameState: String { case fishing, casting, eating, idle }

// Read the state of the game. The food check runs only if no cast bar shows.
func readState(checkFood: Bool = true) -> GameState {
    var notes: [String] = []
    defer { log("state: " + notes.joined(separator: ", ")) }
    if let bar = capture(castBarArea) {
        let border = goldBorderShows(bar)
        notes.append("border \(border ? "gold" : "none")")
        if let reference = castBarReferencePicture {
            let difference = iconDifference(bar, reference)
            notes.append(String(format: "icon %.1f", difference))
            if difference < castBarLimit { notes.append("fishing"); return .fishing }
        }
        if border { notes.append("casting"); return .casting }
    } else {
        notes.append("no screenshot of the cast bar")
    }
    if checkFood, let reference = foodReferencePicture, let row = capture(buffArea) {
        let difference = foodDifference(row, reference)
        notes.append(String(format: "food %.1f", difference))
        if difference < foodLimit { notes.append("eating"); return .eating }
    }
    notes.append("idle")
    return .idle
}

// Read the cast bar again and again, until fishing starts or stops.
func waitForFishing(_ wanted: Bool, seconds: Double) -> Bool {
    let end = Date(timeIntervalSinceNow: seconds)
    while Date() < end {
        if (readState(checkFood: false) == .fishing) == wanted { return true }
        usleep(100_000)
    }
    return false
}

// --- Main ---

if CommandLine.arguments.contains("--calibrate") {
    try? FileManager.default.createDirectory(atPath: stateDir, withIntermediateDirectories: true)
    let r = castBarIcon.offsetBy(dx: castBarArea.minX, dy: castBarArea.minY)
    guard screencapture(r, to: castBarReference) else {
        FileHandle.standardError.write(Data("wow-key: the screenshot failed\n".utf8))
        exit(1)
    }
    print("wow-key: saved \(castBarReference)")
    exit(0)
}

if CommandLine.arguments.contains("--state") {
    print(readState().rawValue)
    exit(0)
}

let keyName = (flag("--key") ?? "f19").lowercased()
let recastDelay = flag("--recast-delay").flatMap(Double.init).map { max(0, $0) } ?? 1
guard let keyCode = keyCodes[keyName] else {
    FileHandle.standardError.write(Data("wow-key: unknown key \(keyName)\n".utf8))
    exit(2)
}

// One run at a time. The kernel releases the lock when the process exits.
let lock = open(lockFile, O_CREAT | O_RDWR, 0o644)
guard lock >= 0, flock(lock, LOCK_EX | LOCK_NB) == 0 else { exit(0) }

guard let game = NSWorkspace.shared.runningApplications.first(where: {
    $0.bundleIdentifier?.hasPrefix(gamePrefix) == true
}) else {
    log("the game does not run")
    exit(0)
}

// Check the permission after the game check, so that a tap without the game
// never opens the prompt.
let promptKey = kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String
guard AXIsProcessTrustedWithOptions([promptKey: true] as CFDictionary) else {
    log("Accessibility not granted; system prompt opened")
    exit(1)
}

let previousApp = NSWorkspace.shared.frontmostApplication
let previousWindow = aero(["list-windows", "--focused", "--format", "%{window-id}"])
let pointer = CGEvent(source: nil)?.location
let gameWindow = aero(["list-windows", "--monitor", "all", "--app-bundle-id", game.bundleIdentifier ?? "",
                       "--format", "%{window-id}"])?
    .split(separator: "\n").first.map(String.init)

// Read the state before the focus change, so that it adds no time in the game.
let state = readState()
if state == .casting || state == .eating {
    log("\(state.rawValue), so no push")
    exit(0)
}

// If the game is already in front, push the key and do not change the focus.
let wasInFront = previousApp?.processIdentifier == game.processIdentifier
if !wasInFront {
    guard focus(window: gameWindow, app: game) else {
        log("the game did not come to the front")
        focus(window: previousWindow, app: previousApp)
        exit(1)
    }
    // The game reads keys a short time after it gets the focus.
    usleep(100_000)
}

press(keyCode)
log("pushed \(keyName)")

// The push looted the catch, or stopped the cast. Cast again.
if state == .fishing {
    if waitForFishing(false, seconds: 2.5) {
        usleep(UInt32(recastDelay * 1_000_000))
        press(keyCode)
        log("pushed \(keyName) to cast again")
        if !waitForFishing(true, seconds: 1.5) { log("no cast bar after the new cast") }
    } else {
        log("the cast bar did not go away, so no new cast")
    }
}

if !wasInFront {
    usleep(50_000)
    // AeroSpace does not see the game when it is in macOS full screen. Then
    // AeroSpace still thinks that the first window has the focus.
    if !focus(window: previousWindow, app: previousApp, trustAero: gameWindow != nil) {
        log("could not focus \(previousApp?.bundleIdentifier ?? "the first app") again")
    }
    // Wait for the pointer move of AeroSpace, then put the pointer back.
    usleep(150_000)
    if let pointer { CGWarpMouseCursorPosition(pointer) }
}
