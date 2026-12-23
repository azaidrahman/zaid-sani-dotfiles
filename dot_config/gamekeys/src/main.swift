// gamekeys - turn off the Karabiner keybinds while a game is in front.
//
// The `watch` command runs as an agent. It watches the frontmost app. If the
// app is a game, the agent selects the "Game" profile of Karabiner-Elements.
// That profile has no complex rules, so the hyper key, the layers, and the app
// keys stop. When a different app comes to the front, the agent selects the
// earlier profile again.
//
// An app is a game if its Info.plist puts it in a games category, or if it
// supports Game Mode. macOS uses the same keys to decide on Game Mode, so this
// check also covers Game Mode.
//
// The agent does not change a profile that it did not select. For example,
// while `,guest-mode` holds the "Guest" profile, the agent does nothing.
//
// The `menu` command shows an item in the menu bar. The item shows if the
// keybinds are on or off, and the state of the agent. It can stop, start, or
// restart the agent. The build script also puts this binary in
// ~/Applications/gamekeys.app. That app starts in the `menu` mode, and it is a
// login item that System Settings shows and can remove.
//
// Some games get their own profile. While World of Warcraft is in front, the
// agent selects the "WoW" profile. That profile has only the WoW rules of
// karabiner.edn. See `gameProfilesByBundle`.
//
// The goku script in chezmoi makes the "Game" and "WoW" profiles, from the
// device settings of the main profile.
//
// When the agent selects a game profile, it also sets Caps Lock to off. See
// `capsLockOff`.
//
// Some games also get a monitor to themselves. When World of Warcraft starts,
// the agent waits for its window. It then moves each other window on the
// workspace of the game to the workspace that shows on the other monitor. That
// workspace gets the accordion layout, so the windows overlap and do not split
// the screen. The windows stay there after the game quits. See
// `clearMonitorPrefixes`.
//
// The `menu` app also shows corner dots. A dot is a small mark in a corner
// of a screen. The game dot is an icon of a game controller, and the mic dot is
// an icon of a mic. A slash through the mic means that Discord is muted. The
// dots do not take clicks, and they show on every Space. The game dot shows while a game profile
// is selected. The mic dot shows the mute state of Discord while the user is in
// a voice channel. It also shows when the user talks while Discord is muted.
// The dots go on a screen that the game does not use. See `dots.swift`.
//
// To see the talk while muted, the menu measures the level of the microphone.
// It listens only while the user is in voice and muted, and the corner dots
// are on. See `miclevel.swift`.
//
// The `discord-setup` command connects the menu to Discord one time. It reads
// the client ID and the secret of the Discord app "gamekeys" from 1Password,
// and Discord asks the user for approval. See `discord.swift`.
//
// The `selftest` command runs the checks of `selftest.swift`.

import AppKit
import AVFoundation
import Darwin
import Foundation
import IOKit
import IOKit.hidsystem
import ServiceManagement

// Karabiner-Elements 17 moved the CLI into the app bundle. Use the first path
// that exists. The old path is for an older Karabiner-Elements.
private let cliPaths = [
    "/Applications/Karabiner-Elements.app/Contents/Helpers/karabiner_cli",
    "/Library/Application Support/org.pqrs/Karabiner-Elements/bin/karabiner_cli",
]
private var cli: String {
    cliPaths.first { FileManager.default.isExecutableFile(atPath: $0) } ?? cliPaths[0]
}
private let gameProfile = "Game"
private let mainProfile = "Zaid"
// Some games get their own profile, with rules for that game. The key is a
// prefix of the bundle ID, so it also matches the Classic and PTR clients.
private let gameProfilesByBundle: [(prefix: String, profile: String)] = [
    ("com.blizzard.worldofwarcraft", "WoW"),
]
// Each profile that the agent selects for a game.
let gameProfiles: Set<String> = Set([gameProfile] + gameProfilesByBundle.map(\.profile))
// The agent never replaces these profiles with the "Game" profile.
private let foreignProfiles: Set<String> = ["Guest"]

private let agentLabel = "com.zaid.gamekeys"
private let agentPlist = NSHomeDirectory() + "/Library/LaunchAgents/\(agentLabel).plist"
private let agentTarget = "gui/\(getuid())/\(agentLabel)"
let logPath = NSHomeDirectory() + "/Library/Logs/gamekeys.log"
// The agent posts this notification after it selects a profile. The menu then
// updates its icon at once. `discord-setup` posts it too, so the menu connects
// to Discord again.
let changedNotification = Notification.Name("com.zaid.gamekeys.changed")

var logName = "gamekeys"

func log(_ message: String) {
    let stamp = ISO8601DateFormatter().string(from: Date())
    FileHandle.standardError.write("\(stamp) [\(logName)] \(message)\n".data(using: .utf8)!)
}

// A flag that two threads can read and set.
private final class LockedFlag: @unchecked Sendable {
    private let lock = NSLock()
    private var value = false
    func set() { lock.lock(); value = true; lock.unlock() }
    func get() -> Bool { lock.lock(); defer { lock.unlock() }; return value }
}

// Run a command and wait for it. By default, `output` holds stdout and stderr
// together. If `stderrInOutput` is false, `output` holds only stdout, and
// `error` holds stderr. Use this when stdout is a value, for example a secret.
// If `timeout` is set and the command runs longer, the command is stopped and
// `timedOut` is true. Do not set it for a command that waits for the user.
func run(_ path: String, _ arguments: [String], stderrInOutput: Bool = true,
         timeout: TimeInterval? = nil)
    -> (status: Int32, output: String, error: String, timedOut: Bool) {
    let process = Process()
    process.executableURL = URL(fileURLWithPath: path)
    process.arguments = arguments
    let pipe = Pipe()
    let errorPipe = stderrInOutput ? pipe : Pipe()
    process.standardOutput = pipe
    process.standardError = errorPipe
    do { try process.run() } catch { return (-1, "\(error)", "\(error)", false) }
    // Stop the command when the time is over: SIGTERM first, then SIGKILL one
    // second later. The pipes then close, so the reads below return.
    let timedOut = LockedFlag()
    if let timeout {
        let pid = process.processIdentifier
        DispatchQueue.global().asyncAfter(deadline: .now() + timeout) {
            guard process.isRunning else { return }
            timedOut.set()
            kill(pid, SIGTERM)
            DispatchQueue.global().asyncAfter(deadline: .now() + 1) {
                if process.isRunning { kill(pid, SIGKILL) }
            }
        }
    }
    // Read stderr on another thread. A full stderr pipe then cannot stop the
    // command while this thread reads stdout.
    var errorData = Data()
    let errorRead = DispatchGroup()
    if !stderrInOutput {
        DispatchQueue.global().async(group: errorRead) {
            errorData = errorPipe.fileHandleForReading.readDataToEndOfFile()
        }
    }
    let data = pipe.fileHandleForReading.readDataToEndOfFile()
    errorRead.wait()
    process.waitUntilExit()
    let text = { (data: Data) in
        String(decoding: data, as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines)
    }
    return (process.terminationStatus, text(data), text(errorData), timedOut.get())
}

// MARK: - Karabiner

// karabiner_cli can hang at exit after it did its work. Karabiner-Elements 17
// did this on 2026-12-09: the profile changed, but the command never returned,
// and the agent then stopped. Thus each call has a time limit.
private let cliTimeout: TimeInterval = 5

func currentProfile() -> String? {
    let result = run(cli, ["--show-current-profile-name"], timeout: cliTimeout)
    if result.timedOut { log("karabiner_cli did not return the profile in time") }
    return result.status == 0 ? result.output : nil
}

private func select(_ profile: String) {
    let result = run(cli, ["--select-profile", profile], timeout: cliTimeout)
    // On a time-out, the profile can be selected all the same. Ask Karabiner.
    if result.timedOut {
        log("karabiner_cli did not exit in time (select \(profile)), so it was stopped")
    }
    guard result.status == 0 || (result.timedOut && currentProfile() == profile) else {
        log("could not select the profile \(profile): \(result.output)")
        return
    }
    log("profile -> \(profile)")
    DistributedNotificationCenter.default().postNotificationName(
        changedNotification, object: nil, userInfo: nil, deliverImmediately: true)
}

// The variables of the Right Option app launcher in karabiner.edn. The "WoW"
// profile has the app launcher too. If you open an app from the game, the
// agent selects the earlier profile while you still hold Right Option. That
// profile does not see the release, so "app-launch" stays 1, and each letter
// opens an app. Thus set the variables to 0 after the agent leaves a game.
private let layerVariables = #"{"app-launch":0,"ro-tapped":0}"#

private func clearLayerVariables() {
    let result = run(cli, ["--set-variables", layerVariables], timeout: cliTimeout)
    if result.status != 0 {
        log("could not set the layer variables to 0: \(result.timedOut ? "time-out" : result.output)")
    }
}

// Set Caps Lock to off. In the WoW profile, the Caps key sends Ctrl+Shift, so
// in the game you cannot turn Caps Lock off. If Caps Lock is on, WoW records
// CAPSLOCK in place of the bind that you push. On 2026-12-16, the Caps Lock
// flag of the legacy HID system stayed on while each keyboard showed off, and
// this call cleared it.
private func capsLockOff() {
    let service = IOServiceGetMatchingService(kIOMainPortDefault, IOServiceMatching("IOHIDSystem"))
    guard service != 0 else { log("caps lock: no IOHIDSystem service"); return }
    defer { IOObjectRelease(service) }
    var connect: io_connect_t = 0
    var result = IOServiceOpen(service, mach_task_self_, UInt32(kIOHIDParamConnectType), &connect)
    guard result == KERN_SUCCESS else { log("caps lock: could not open IOHIDSystem (\(result))"); return }
    defer { IOServiceClose(connect) }
    var on = false
    result = IOHIDGetModifierLockState(connect, Int32(kIOHIDCapsLockState), &on)
    guard result == KERN_SUCCESS, on else { return }
    result = IOHIDSetModifierLockState(connect, Int32(kIOHIDCapsLockState), false)
    log(result == KERN_SUCCESS ? "caps lock: was on, set to off" : "caps lock: could not set it to off (\(result))")
}

private func isGame(_ app: NSRunningApplication?) -> Bool {
    guard let url = app?.bundleURL, let info = Bundle(url: url)?.infoDictionary else {
        return false
    }
    if let category = info["LSApplicationCategoryType"] as? String,
       category == "public.app-category.games" || category.hasSuffix("-games") {
        return true
    }
    return info["LSSupportsGameMode"] as? Bool == true
}

// The profile for the app, or nil if the app is not a game.
private func profile(for app: NSRunningApplication?) -> String? {
    guard isGame(app) else { return nil }
    let id = app?.bundleIdentifier ?? ""
    return gameProfilesByBundle.first { id.hasPrefix($0.prefix) }?.profile ?? gameProfile
}

// MARK: - AeroSpace

private let aerospace = "/opt/homebrew/bin/aerospace"
// Each app that gets a monitor to itself when it starts. The key is a prefix
// of the bundle ID, so it also matches the Classic and PTR clients.
private let clearMonitorPrefixes = ["com.blizzard.worldofwarcraft"]
// The game loads for some time before its window shows. Look for the window
// at this interval, for this many times.
private let windowPollInterval: TimeInterval = 1
private let windowPollLimit = 180

struct AeroWindow {
    let id: String
    let workspace: String
    let monitor: String
    let bundle: String
    let layout: String
    let container: String // the layout of the parent container
}

private func aero(_ arguments: [String]) -> (status: Int32, output: String) {
    let result = run(aerospace, arguments)
    if result.status != 0 {
        log("aerospace \(arguments.joined(separator: " ")) failed: \(result.output)")
    }
    return (result.status, result.output)
}

private func aeroWindows() -> [AeroWindow] {
    let format = "%{window-id}|%{workspace}|%{monitor-id}|%{app-bundle-id}|%{window-layout}|%{window-parent-container-layout}"
    let result = aero(["list-windows", "--all", "--format", format])
    guard result.status == 0 else { return [] }
    return result.output.split(separator: "\n").compactMap { line in
        let f = line.split(separator: "|", omittingEmptySubsequences: false)
            .map { $0.trimmingCharacters(in: .whitespaces) }
        guard f.count == 6 else { return nil }
        return AeroWindow(id: f[0], workspace: f[1], monitor: f[2], bundle: f[3],
                          layout: f[4], container: f[5])
    }
}

// The workspace that shows on each monitor, as (workspace, monitor ID).
private func visibleWorkspaces() -> [(workspace: String, monitor: String)] {
    let result = aero(["list-workspaces", "--monitor", "all", "--visible",
                       "--format", "%{workspace}|%{monitor-id}"])
    guard result.status == 0 else { return [] }
    return result.output.split(separator: "\n").compactMap { line in
        let f = line.split(separator: "|").map { $0.trimmingCharacters(in: .whitespaces) }
        return f.count == 2 ? (f[0], f[1]) : nil
    }
}

struct ClearPlan: Equatable {
    let game: String          // the window ID of the game, to focus again
    let destination: String   // the workspace on the other monitor
    let moves: [String]       // the window IDs to move there
}

// Decide what to move. Nil when the game has no window, or when no other
// monitor shows a workspace.
func planClear(windows: [AeroWindow], prefix: String,
               visible: [(workspace: String, monitor: String)]) -> ClearPlan? {
    guard let game = windows.first(where: { $0.bundle.hasPrefix(prefix) }),
          let destination = visible.first(where: { $0.monitor != game.monitor })?.workspace
    else { return nil }
    let moves = windows
        .filter { $0.workspace == game.workspace && !$0.bundle.hasPrefix(prefix) }
        .map(\.id)
    return ClearPlan(game: game.id, destination: destination, moves: moves)
}

// Move the other windows off the monitor of the game. Return false when the
// game has no window yet.
@discardableResult
private func clearMonitor(prefix: String, dryRun: Bool) -> Bool {
    let windows = aeroWindows()
    guard windows.contains(where: { $0.bundle.hasPrefix(prefix) }) else { return false }
    guard let plan = planClear(windows: windows, prefix: prefix, visible: visibleWorkspaces()) else {
        log("\(prefix): no other monitor shows a workspace, so no windows move")
        return true
    }
    log("\(prefix): \(dryRun ? "dry run: would move" : "moving") \(plan.moves.count) window(s) to workspace \(plan.destination)")
    if dryRun {
        for id in plan.moves {
            let w = windows.first { $0.id == id }
            log("  window \(id) \(w?.bundle ?? "?") (\(w?.layout ?? "?"))")
        }
        return true
    }
    guard !plan.moves.isEmpty else { return true }
    for id in plan.moves {
        _ = aero(["move-node-to-workspace", "--window-id", id, plan.destination])
    }
    // A floating window would become tiled under `layout`, so give the layout
    // to a tiled window. Its container is the one that holds the moved windows.
    // AeroSpace reports a failure for a layout that is already set, so skip it.
    let moved = Set(plan.moves)
    if let tiled = aeroWindows().first(where: { moved.contains($0.id) && $0.layout != "floating" }),
       !tiled.container.hasSuffix("accordion") {
        _ = aero(["layout", "accordion", "--window-id", tiled.id])
    }
    _ = aero(["focus", "--window-id", plan.game])
    return true
}

// Look for the window of the game until it shows, then clear its monitor.
private func clearWhenWindowShows(prefix: String, triesLeft: Int = windowPollLimit) {
    if clearMonitor(prefix: prefix, dryRun: false) { return }
    guard triesLeft > 0 else {
        log("\(prefix): no window after \(windowPollLimit) tries, so no windows move")
        return
    }
    DispatchQueue.main.asyncAfter(deadline: .now() + windowPollInterval) {
        clearWhenWindowShows(prefix: prefix, triesLeft: triesLeft - 1)
    }
}

// MARK: - Agent

private final class Watcher {
    // The profile that was active before the agent selected a game profile.
    private var previous: String?

    func update(for app: NSRunningApplication?) {
        guard let current = currentProfile() else { return }
        if let target = profile(for: app) {
            if foreignProfiles.contains(current) {
                log("game in front, but the profile \(current) holds, so no change")
                return
            }
            guard current != target else { return }
            log("game in front: \(app?.bundleIdentifier ?? "?")")
            // From one game to a different game, keep the profile from before
            // the first game.
            if !gameProfiles.contains(current) { previous = current }
            select(target)
            capsLockOff()
        } else {
            if gameProfiles.contains(current) {
                log("not a game in front: \(app?.bundleIdentifier ?? "?")")
            }
            restore(current: current)
        }
    }

    // Select the earlier profile again, but only if a game profile is still
    // active. After a crash, `previous` is empty, so use the main profile.
    func restore(current: String? = currentProfile()) {
        guard let current, gameProfiles.contains(current) else { return }
        select(previous ?? mainProfile)
        previous = nil
        clearLayerVariables()
    }
}

private var signalSources: [DispatchSourceSignal] = []

// Keep the last 2000 lines when the log is larger than 1 MB. launchd holds the
// log open, so cut the file in place. A new file would leave launchd writing
// to the old one.
private func trimLog() {
    guard let size = (try? FileManager.default.attributesOfItem(atPath: logPath))?[.size] as? Int,
          size > 1_000_000,
          let text = try? String(contentsOfFile: logPath, encoding: .utf8),
          let handle = FileHandle(forWritingAtPath: logPath)
    else { return }
    let kept = text.split(separator: "\n").suffix(2000).joined(separator: "\n") + "\n"
    try? handle.truncate(atOffset: 0)
    handle.write(kept.data(using: .utf8)!)
    try? handle.close()
}

private func watch() -> Never {
    trimLog()
    let watcher = Watcher()
    NSWorkspace.shared.notificationCenter.addObserver(
        forName: NSWorkspace.didActivateApplicationNotification,
        object: nil,
        queue: .main
    ) { note in
        let app = note.userInfo?[NSWorkspace.applicationUserInfoKey] as? NSRunningApplication
        watcher.update(for: app)
    }
    NSWorkspace.shared.notificationCenter.addObserver(
        forName: NSWorkspace.didLaunchApplicationNotification,
        object: nil,
        queue: .main
    ) { note in
        let app = note.userInfo?[NSWorkspace.applicationUserInfoKey] as? NSRunningApplication
        let id = app?.bundleIdentifier ?? ""
        guard let prefix = clearMonitorPrefixes.first(where: { id.hasPrefix($0) }) else { return }
        log("\(id) started, so its monitor is cleared when its window shows")
        clearWhenWindowShows(prefix: prefix)
    }

    // A stop of the agent gives the keybinds back.
    for sig in [SIGTERM, SIGINT] {
        signal(sig, SIG_IGN)
        let source = DispatchSource.makeSignalSource(signal: sig, queue: .main)
        source.setEventHandler {
            watcher.restore()
            exit(0)
        }
        source.resume()
        signalSources.append(source)
    }

    log("started")
    watcher.update(for: NSWorkspace.shared.frontmostApplication)
    RunLoop.main.run()
    exit(0)
}

// MARK: - Control of the agent

enum AgentState: Equatable {
    case running(pid: Int32)
    case loaded(lastExit: String) // launchd holds the job, but no process runs
    case stopped                  // launchd does not hold the job
}

// Read the output of `launchctl print`. Only the top-level keys count. The
// nested sections of the output have their own "state" lines, with a deeper
// indent.
private func readAgentState() -> AgentState {
    let result = run("/bin/launchctl", ["print", agentTarget])
    guard result.status == 0 else { return .stopped }
    var state = ""
    var pid: Int32? = nil
    var lastExit = "unknown"
    for line in result.output.split(separator: "\n") {
        guard line.hasPrefix("\t"), !line.hasPrefix("\t\t") else { continue }
        let parts = line.split(separator: "=", maxSplits: 1)
            .map { $0.trimmingCharacters(in: .whitespaces) }
        guard parts.count == 2 else { continue }
        switch parts[0] {
        case "state": state = parts[1]
        case "pid": pid = Int32(parts[1])
        case "last exit code": lastExit = parts[1]
        default: break
        }
    }
    if state == "running", let pid { return .running(pid: pid) }
    return .loaded(lastExit: lastExit)
}

private func agentIsLoaded() -> Bool {
    run("/bin/launchctl", ["print", agentTarget]).status == 0
}

// A bootout returns before the agent stops. Wait for 10 seconds at most.
private func stopAgent() -> Bool {
    guard agentIsLoaded() else { return true }
    _ = run("/bin/launchctl", ["bootout", agentTarget])
    for _ in 0..<100 {
        if !agentIsLoaded() { return true }
        usleep(100_000)
    }
    log("the agent did not stop in 10 seconds")
    return false
}

private func startAgent() -> Bool {
    guard !agentIsLoaded() else { return true }
    let result = run("/bin/launchctl", ["bootstrap", "gui/\(getuid())", agentPlist])
    if result.status != 0 {
        log("could not start the agent: \(result.output)")
        return false
    }
    return true
}

// MARK: - Menu bar item

private final class MenuController: NSObject, NSMenuDelegate {
    private let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
    private let menu = NSMenu()
    private var agent: AgentState = .stopped
    private var profile: String?
    // The agent action that runs now, for example "Restarting". Nil when no
    // action runs. The menu blocks the other agent actions until it is done.
    private var busy: String? = nil
    private var timer: Timer?
    private var overlay = DotsOverlay()
    private let discord = DiscordClient()
    // The voice state from Discord. Nil while Discord has no connection.
    private var voice: DiscordVoice?
    private var discordLine = "starting"
    private let mic = MicMonitor()
    // True while the user talks and Discord is muted. False while the mic
    // does not listen.
    private var talking = false

    override init() {
        super.init()
        menu.delegate = self
        menu.autoenablesItems = false
        item.menu = menu
        refresh()
        discord.onChange = { [weak self] voice, line in self?.discordChanged(voice, line) }
        mic.onTalking = { [weak self] on in
            self?.talking = on
            self?.updateDots()
        }
        discord.start()
        DistributedNotificationCenter.default().addObserver(
            forName: changedNotification, object: nil, queue: .main
        ) { [weak self] _ in
            self?.refresh()
            self?.discord.credentialsMayHaveChanged()
        }
        // A crash, `,guest-mode`, or a launchctl command in a shell raises no
        // notification here. Look again at a fixed interval.
        timer = Timer.scheduledTimer(withTimeInterval: 5, repeats: true) { [weak self] _ in
            self?.refresh()
        }
        // A screen that comes or goes moves the dots to a screen that exists.
        NotificationCenter.default.addObserver(
            forName: NSApplication.didChangeScreenParametersNotification, object: nil, queue: .main
        ) { [weak self] _ in self?.updateDots() }
        // A game that starts or stops shows or hides the game ring at once.
        for name in [NSWorkspace.didLaunchApplicationNotification, NSWorkspace.didTerminateApplicationNotification] {
            NSWorkspace.shared.notificationCenter.addObserver(forName: name, object: nil, queue: .main) { [weak self] _ in
                self?.updateDots()
            }
        }
    }

    func refresh() {
        let oldAgent = agent, oldProfile = profile
        agent = readAgentState()
        profile = currentProfile()
        // Write each change to the log. The log then shows when the agent
        // stopped, and what the menu showed at that time.
        if agent != oldAgent { log("agent: \(agentLine)") }
        if profile != oldProfile { log("keybinds: \(keybindsLine)") }
        updateIcon()
        updateDots()
    }

    // A change of the mute state makes the mic dot pulse one time. A join or a
    // leave of voice does not, because the dot shows or hides then.
    private func discordChanged(_ new: DiscordVoice?, _ line: String) {
        let old = voice
        voice = new
        discordLine = line
        if let old, let new, old.channelID != nil, new.channelID != nil, old.muted != new.muted {
            overlay.pulseMic()
        }
        updateListening()
        updateDots()
        updateIcon()
    }

    // Listen to the mic only while the user is in voice and muted, and the
    // corner dots are on. Never listen without access to the mic. A change of
    // the input device of Discord restarts the mic on the new device.
    func updateListening() {
        if shouldListen(voice: voice, dotsOn: cornerDotsOn),
           AVCaptureDevice.authorizationStatus(for: .audio) == .authorized {
            mic.start(device: discord.inputDevice)
        } else {
            mic.stop()
            talking = false
        }
    }

    // The user can turn the corner dots off in the menu. They are on by default.
    private var cornerDotsOn: Bool {
        UserDefaults.standard.object(forKey: "cornerDots") as? Bool ?? true
    }

    // The game dot is filled in each game profile, and an outline while a
    // game runs behind other apps. While a game runs, the dots go on a screen
    // that its window does not use.
    private func updateDots() {
        guard cornerDotsOn else {
            overlay.hide()
            return
        }
        let screens = NSScreen.screens
        guard !screens.isEmpty else { return }
        let running = runningGame()
        let owner = keybindsOff ? NSWorkspace.shared.frontmostApplication : running
        let game = owner.flatMap { gameWindowBounds(pid: $0.processIdentifier) }
        let bounds = screens.map { screen -> CGRect in
            let number = screen.deviceDescription[NSDeviceDescriptionKey("NSScreenNumber")] as? NSNumber
            return CGDisplayBounds(number?.uint32Value ?? 0)
        }
        // The overlay hides itself when no dot shows.
        let dot = gameDot(keybindsOff: keybindsOff, gameRunning: running != nil)
        let state = dotsState(game: dot, voice: voice, talking: talking)
        overlay.show(state, on: screens[dotsScreen(screens: bounds, main: 0, game: game)])
    }

    // A game that runs, or nil. The game in front comes first.
    private func runningGame() -> NSRunningApplication? {
        let front = NSWorkspace.shared.frontmostApplication
        if isGame(front) { return front }
        return NSWorkspace.shared.runningApplications.first { $0.activationPolicy == .regular && isGame($0) }
    }

    // True in each game profile. The "WoW" profile has a few rules for the
    // game and the two Option layers, but the other keybinds are off there.
    private var keybindsOff: Bool { profile.map(gameProfiles.contains) ?? false }

    private var agentIsRunning: Bool {
        if case .running = agent { return true }
        return false
    }

    // True when the agent runs and Karabiner answers.
    private var healthy: Bool { agentIsRunning && profile != nil }

    // The dot after the controller shows game mode. It is green while a game is
    // in front and the keybinds are off. It is red while the keybinds are on.
    // It is gray when the agent does not run or Karabiner does not answer, and
    // yellow while a menu action runs. The controller is filled in game mode.
    private func updateIcon() {
        guard let button = item.button else { return }
        let name = keybindsOff ? "gamecontroller.fill" : "gamecontroller"
        let image = NSImage(systemSymbolName: name, accessibilityDescription: "gamekeys")
        image?.isTemplate = true
        button.image = image
        button.imagePosition = .imageLeft
        let dot: NSColor
        if busy != nil {
            dot = .systemYellow
        } else if !healthy {
            dot = .systemGray
        } else {
            dot = keybindsOff ? .systemGreen : .systemRed
        }
        button.attributedTitle = NSAttributedString(string: "●", attributes: [
            .foregroundColor: dot,
            .font: NSFont.systemFont(ofSize: 9),
            .baselineOffset: 1,
        ])
        button.toolTip = "Keybinds: \(keybindsLine)\nAgent: \(agentLine)\nDiscord: \(discordLine)"
    }

    private var keybindsLine: String {
        guard let profile else { return "unknown (Karabiner does not answer)" }
        if keybindsOff { return "off (a game is in front, profile \(profile))" }
        return "on (profile \(profile))"
    }

    private var agentLine: String {
        if let busy { return "\(busy)…" }
        switch agent {
        case .running(let pid): return "running (pid \(pid))"
        case .loaded(let lastExit): return "not running (last exit \(lastExit))"
        case .stopped: return "stopped"
        }
    }

    func menuWillOpen(_ menu: NSMenu) {
        log("menu opened (front: \(NSWorkspace.shared.frontmostApplication?.bundleIdentifier ?? "?"))")
    }

    func menuDidClose(_ menu: NSMenu) { log("menu closed") }

    func menuNeedsUpdate(_ menu: NSMenu) {
        refresh()
        menu.removeAllItems()

        menu.addItem(info("Keybinds: \(keybindsLine)"))
        menu.addItem(info("Agent: \(agentLine)"))
        menu.addItem(info("Discord: \(discordLine)"))
        menu.addItem(.separator())

        let restart = action("Restart Agent", #selector(restartAgent))
        restart.isEnabled = busy == nil && agent != .stopped
        menu.addItem(restart)
        let startStop = agent == .stopped
            ? action("Start Agent", #selector(startAgentAction))
            : action("Stop Agent", #selector(stopAgentAction))
        startStop.isEnabled = busy == nil
        if agent != .stopped {
            startStop.toolTip = "The keybinds come back on. The agent stays stopped until you start it or log in again."
        }
        menu.addItem(startStop)
        menu.addItem(.separator())

        let dots = action("Corner Dots", #selector(toggleCornerDots))
        dots.state = cornerDotsOn ? .on : .off
        dots.toolTip = "Show the game profile as a controller icon and the Discord mic as a mic icon in the top-right corner, also over a full-screen game. A slash means muted."
        menu.addItem(dots)
        let connect = action("Connect Discord…", #selector(connectDiscord))
        connect.toolTip = "Ask Discord again for access to the voice state. Discord shows a prompt."
        menu.addItem(connect)
        menu.addItem(.separator())

        let login = action("Open at Login", #selector(toggleLoginItem))
        login.state = SMAppService.mainApp.status == .enabled ? .on : .off
        // Only the app has an identity that System Settings can list.
        login.isEnabled = runsAsApp
        menu.addItem(login)
        menu.addItem(action("Login Items Settings…", #selector(openLoginItems)))
        menu.addItem(.separator())

        menu.addItem(action("Copy Log for Claude", #selector(copyLog)))
        menu.addItem(action("Open Log", #selector(openLog)))
        menu.addItem(action("Quit gamekeys Menu", #selector(quit)))
    }

    private func info(_ title: String) -> NSMenuItem {
        let entry = NSMenuItem(title: title, action: nil, keyEquivalent: "")
        entry.isEnabled = false
        return entry
    }

    private func action(_ title: String, _ selector: Selector) -> NSMenuItem {
        let entry = NSMenuItem(title: title, action: selector, keyEquivalent: "")
        entry.target = self
        return entry
    }

    @objc private func toggleLoginItem() {
        let service = SMAppService.mainApp
        do {
            if service.status == .enabled {
                try service.unregister()
                log("removed the menu from the login items")
            } else {
                try service.register()
                log("added the menu to the login items")
            }
        } catch {
            log("could not change the login item: \(error.localizedDescription)")
            SMAppService.openSystemSettingsLoginItems()
        }
    }

    @objc private func toggleCornerDots() {
        let on = !cornerDotsOn
        UserDefaults.standard.set(on, forKey: "cornerDots")
        log("corner dots \(on ? "on" : "off")")
        updateListening()
        updateDots()
    }

    @objc private func connectDiscord() {
        log("connect Discord from the menu")
        discord.reauthorize()
    }

    @objc private func openLoginItems() {
        SMAppService.openSystemSettingsLoginItems()
    }

    @objc private func restartAgent() {
        runAgentAction("Restarting") { stopAgent() && startAgent() }
    }

    @objc private func startAgentAction() {
        runAgentAction("Starting") { startAgent() }
    }

    @objc private func stopAgentAction() {
        runAgentAction("Stopping") { stopAgent() }
    }

    // A stop waits for the agent, so the work runs off the main thread.
    private func runAgentAction(_ name: String, _ work: @escaping () -> Bool) {
        guard busy == nil else { return }
        busy = name
        updateIcon()
        log("\(name.lowercased()) the agent from the menu")
        DispatchQueue.global(qos: .userInitiated).async {
            let ok = work()
            DispatchQueue.main.async {
                self.busy = nil
                if !ok { log("\(name.lowercased()) the agent failed") }
                self.refresh()
            }
        }
    }

    // Copy a report to the clipboard: the state now, and the end of the log.
    @objc private func copyLog() {
        refresh()
        let front = NSWorkspace.shared.frontmostApplication
        let lines = ((try? String(contentsOfFile: logPath, encoding: .utf8)) ?? "")
            .split(separator: "\n", omittingEmptySubsequences: false)
            .suffix(200)
            .joined(separator: "\n")
        let report = """
        gamekeys report \(ISO8601DateFormatter().string(from: Date()))
        macOS: \(ProcessInfo.processInfo.operatingSystemVersionString)
        keybinds: \(keybindsLine)
        agent: \(agentLine)
        discord: \(discordLine)
        front app: \(front?.bundleIdentifier ?? "?") (game: \(isGame(front)))
        log (\(logPath), last 200 lines):
        \(lines)
        """
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(report, forType: .string)
        log("copied the report to the clipboard")
    }

    @objc private func openLog() {
        NSWorkspace.shared.open(URL(fileURLWithPath: logPath))
    }

    // A quit holds until the next login, or until you open the app again.
    @objc private func quit() {
        NSApp.terminate(nil)
    }
}

private var menuController: MenuController?

private let runsAsApp = Bundle.main.bundleURL.pathExtension == "app"

// Add the app to the login items one time only, at the first start. After that,
// the choice in System Settings or in the menu holds. Without this record, each
// start of the app would undo a removal.
private func registerLoginItemOnce() {
    let key = "loginItemRegistered"
    guard runsAsApp, !UserDefaults.standard.bool(forKey: key) else { return }
    UserDefaults.standard.set(true, forKey: key)
    do {
        try SMAppService.mainApp.register()
        log("added the menu to the login items")
    } catch {
        log("could not add the menu to the login items: \(error.localizedDescription)")
    }
}

// kit stops the custom programs of this Mac. See ~/.config/kit/README.md.
// The app is a login item, so it opens again at each login. While the member
// is off in kit, the app must close at once. This check is the same as the
// helper `kit-is-off`.
private func kitIsOff(_ member: String) -> Bool {
    let custom = ProcessInfo.processInfo.environment["KIT_STATE_DIR"] ?? ""
    let dir = custom.isEmpty ? NSHomeDirectory() + "/.local/state/kit" : custom
    let files = FileManager.default
    return files.fileExists(atPath: dir + "/off") || files.fileExists(atPath: dir + "/off.d/" + member)
}

private func runMenu() -> Never {
    // kit: the member is off, so do not show the menu. Do this before all else.
    if kitIsOff("gamekeys") { exit(0) }
    logName = "gamekeys menu"
    // An app that LaunchServices opens has no stderr. Send it to the log of the
    // agent, so both write one record.
    let fd = open(logPath, O_WRONLY | O_APPEND | O_CREAT, 0o644)
    if fd >= 0 {
        dup2(fd, STDERR_FILENO)
        close(fd)
    }
    registerLoginItemOnce()
    let app = NSApplication.shared
    // An accessory app has a menu bar item, but no Dock icon.
    app.setActivationPolicy(.accessory)
    menuController = MenuController()
    // The mic dot needs access to the mic. Ask one time. After a "no", only
    // System Settings can give access, so do not ask again.
    switch AVCaptureDevice.authorizationStatus(for: .audio) {
    case .notDetermined:
        AVCaptureDevice.requestAccess(for: .audio) { granted in
            DispatchQueue.main.async {
                if granted {
                    menuController?.updateListening()
                } else {
                    log("mic: no access, so the mic dot does not show talk while muted")
                }
            }
        }
    case .authorized:
        break
    default:
        log("mic: no access, so the mic dot does not show talk while muted")
    }
    app.run()
    exit(0)
}

// MARK: - Main

// The app has no arguments, so it starts in the `menu` mode.
switch CommandLine.arguments.dropFirst().first ?? "menu" {
case "watch":
    watch()
case "menu":
    runMenu()
case "clear-monitor":
    // Clear the monitor of a running app now, as the agent does when the game
    // starts. With --dry-run, only show what would move.
    let rest = CommandLine.arguments.dropFirst(2)
    let prefix = rest.first { !$0.hasPrefix("--") } ?? clearMonitorPrefixes[0]
    if !clearMonitor(prefix: prefix, dryRun: rest.contains("--dry-run")) {
        log("\(prefix): no window")
        exit(1)
    }
case "discord-setup":
    exit(discordSetup())
case "selftest":
    exit(selftest() ? 0 : 1)
default:
    FileHandle.standardError.write("usage: gamekeys [watch|menu|discord-setup|selftest|clear-monitor [--dry-run] [bundle-prefix]]\n".data(using: .utf8)!)
    exit(2)
}
