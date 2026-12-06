import AppKit
import Foundation
import QuartzCore

// MARK: - Corner dot model
//
// This part holds the decisions only. It reads no hardware and draws nothing,
// so `selftest` can check it on any Mac.

// The state of the mic dot.
enum MicDot: Equatable {
    case hidden
    case live
    case muted
    case talkingWhileMuted
}

// The state of the game dot.
enum GameDot: Equatable {
    case hidden
    // A game runs, but it is not in front. The keybinds are on.
    case running
    // A game is in front. The keybinds are off.
    case keybindsOff
}

// A game profile wins over a running game. The game dot hides only when no
// game runs.
func gameDot(keybindsOff: Bool, gameRunning: Bool) -> GameDot {
    if keybindsOff { return .keybindsOff }
    return gameRunning ? .running : .hidden
}

// What the dots show. The game dot has three states. The mic dot has four
// states.
struct DotsState: Equatable {
    var game: GameDot
    var mic: MicDot

    var anyVisible: Bool { game != .hidden || mic != .hidden }
}

// The mic dot shows only while the user is in a voice channel. A talking user
// matters only while Discord is muted.
func dotsState(game: GameDot, voice: DiscordVoice?, talking: Bool) -> DotsState {
    guard let voice, voice.channelID != nil else {
        return DotsState(game: game, mic: .hidden)
    }
    let mic: MicDot = voice.muted ? (talking ? .talkingWhileMuted : .muted) : .live
    return DotsState(game: game, mic: mic)
}

// The index of the screen for the dots. The rects use CG coordinates, as
// `CGDisplayBounds` gives them. The game uses the screen with the largest
// overlap. The dots go on the first other screen. If there is no game, only
// one screen, or no overlap, the dots go on the main screen.
func dotsScreen(screens: [CGRect], main: Int, game: CGRect?) -> Int {
    guard let game, screens.count > 1 else { return main }
    var gameScreen: Int?
    var largest: CGFloat = 0
    for (index, screen) in screens.enumerated() {
        let overlap = screen.intersection(game)
        let area = overlap.isNull ? 0 : overlap.width * overlap.height
        if area > largest {
            largest = area
            gameScreen = index
        }
    }
    guard let gameScreen else { return main }
    return screens.indices.first { $0 != gameScreen } ?? main
}

// MARK: - Corner dot panel
//
// The panel shows the dots in the top-right corner of a screen, below the menu
// bar. It takes no clicks and no focus. It shows over full-screen apps and on
// every Space. The game dot is at the left, and the mic dot is at the right.

// Each color comes from a hex value, so the dots look the same on each Mac.
private func color(_ hex: UInt32) -> CGColor {
    CGColor(
        srgbRed: CGFloat((hex >> 16) & 0xff) / 255,
        green: CGFloat((hex >> 8) & 0xff) / 255,
        blue: CGFloat(hex & 0xff) / 255,
        alpha: 1)
}

private let gameColor = color(0x34c759)
private let liveColor = color(0xff9f0a)
private let mutedColor = color(0x8e8e93)
private let talkingColor = color(0xff3b30)

final class DotsOverlay {
    private let dot: CGFloat = 8
    private let gap: CGFloat = 6
    private let padding: CGFloat = 5
    // The distance from the right edge of the screen, and below the menu bar.
    private let right: CGFloat = 10
    private let below: CGFloat = 6

    private let panel: NSPanel
    private let gameLayer = CALayer()
    private let micLayer = CALayer()
    // What the panel shows now, for the log. Nil while it is hidden.
    private var shown: (state: DotsState, screen: String)?

    init() {
        panel = NSPanel(
            contentRect: .zero, styleMask: [.borderless, .nonactivatingPanel],
            backing: .buffered, defer: false)
        panel.isOpaque = false
        panel.backgroundColor = .clear
        panel.hasShadow = false
        panel.ignoresMouseEvents = true
        // The menu app is never active. A panel that hides on deactivate would
        // never show.
        panel.hidesOnDeactivate = false
        panel.isReleasedWhenClosed = false
        // This level is above full-screen apps.
        panel.level = .screenSaver
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary, .ignoresCycle]

        let view = NSView()
        view.wantsLayer = true
        view.layer?.backgroundColor = CGColor(gray: 0, alpha: 0.55)
        view.layer?.cornerRadius = (dot + padding * 2) / 2
        for layer in [gameLayer, micLayer] {
            layer.cornerRadius = dot / 2
            view.layer?.addSublayer(layer)
        }
        panel.contentView = view
    }

    // Show the dots of `state` on `screen`. If no dot shows, hide the panel.
    func show(_ state: DotsState, on screen: NSScreen) {
        guard state.anyVisible else {
            hide()
            return
        }
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        style(gameLayer, state.game)
        style(micLayer, state.mic)

        // A hidden dot takes no space, so the other dot stays at the right edge.
        let visible = [gameLayer, micLayer].filter { !$0.isHidden }
        let count = CGFloat(visible.count)
        let width = padding * 2 + dot * count + gap * (count - 1)
        let height = padding * 2 + dot
        for (index, layer) in visible.enumerated() {
            let x = padding + CGFloat(index) * (dot + gap)
            layer.frame = CGRect(x: x, y: padding, width: dot, height: dot)
            layer.contentsScale = screen.backingScaleFactor
        }
        CATransaction.commit()

        let frame = screen.frame
        let menuBar = max(frame.maxY - screen.visibleFrame.maxY, NSStatusBar.system.thickness)
        let origin = NSPoint(x: frame.maxX - width - right, y: frame.maxY - menuBar - height - below)
        panel.setFrame(NSRect(origin: origin, size: NSSize(width: width, height: height)), display: true)
        panel.orderFrontRegardless()

        let name = screen.localizedName
        if shown?.state != state || shown?.screen != name {
            log("dots: game \(state.game), mic \(state.mic) on \(name)")
            shown = (state, name)
        }
    }

    func hide() {
        panel.orderOut(nil)
        if shown != nil {
            log("dots: hidden")
            shown = nil
        }
    }

    // Make the mic dot grow and shrink again over 1 s. It marks a change of
    // the mute state.
    func pulseMic() {
        let pulse = CABasicAnimation(keyPath: "transform.scale")
        pulse.fromValue = 1
        pulse.toValue = 1.6
        pulse.duration = 0.5
        pulse.autoreverses = true
        pulse.timingFunction = CAMediaTimingFunction(name: .easeInEaseOut)
        micLayer.add(pulse, forKey: "pulse")
    }

    // A game in front is a filled green dot. A game that runs behind other
    // apps is a green ring.
    private func style(_ layer: CALayer, _ game: GameDot) {
        layer.isHidden = game == .hidden
        layer.borderColor = gameColor
        layer.borderWidth = game == .running ? 1.5 : 0
        layer.backgroundColor = game == .keybindsOff ? gameColor : nil
    }

    // A live mic is a filled orange dot. A muted mic is a gray ring. A user who
    // talks while muted gets a red ring.
    private func style(_ layer: CALayer, _ mic: MicDot) {
        layer.isHidden = mic == .hidden
        layer.borderWidth = 1.5
        switch mic {
        case .hidden:
            break
        case .live:
            layer.backgroundColor = liveColor
            layer.borderWidth = 0
        case .muted:
            layer.backgroundColor = nil
            layer.borderColor = mutedColor
        case .talkingWhileMuted:
            layer.backgroundColor = nil
            layer.borderColor = talkingColor
        }
    }
}

// The bounds of the largest window of `pid` on screen, in CG coordinates. Only
// normal windows count (layer 0). Window bounds need no Screen Recording
// permission.
func gameWindowBounds(pid: pid_t) -> CGRect? {
    guard let windows = CGWindowListCopyWindowInfo(.optionOnScreenOnly, kCGNullWindowID) as? [[String: Any]] else {
        return nil
    }
    var best: CGRect?
    for window in windows {
        guard (window[kCGWindowOwnerPID as String] as? pid_t) == pid,
              (window[kCGWindowLayer as String] as? Int) == 0,
              let dict = window[kCGWindowBounds as String] as? NSDictionary,
              let bounds = CGRect(dictionaryRepresentation: dict)
        else { continue }
        if bounds.width * bounds.height > (best.map { $0.width * $0.height } ?? 0) {
            best = bounds
        }
    }
    return best
}
