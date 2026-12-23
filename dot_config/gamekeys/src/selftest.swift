import Foundation

// MARK: - Self test
//
// These checks run on any Mac and touch no hardware. They cover the decisions
// of the corner dots, the Discord model, the token rules, the talk detector,
// and the choice of the input device.

func selftest() -> Bool {
    var failures = 0

    func check(_ name: String, _ got: Any, _ want: Any) {
        let ok = "\(got)" == "\(want)"
        if !ok { failures += 1 }
        print("\(ok ? "ok  " : "FAIL") \(name): got \(got), want \(want)")
    }

    // The game dot is filled in a game profile, an outline while a game runs
    // behind other apps, and hidden without a game.
    check("game dot", [
        gameDot(keybindsOff: false, gameRunning: false),
        gameDot(keybindsOff: false, gameRunning: true),
        gameDot(keybindsOff: true, gameRunning: true),
        gameDot(keybindsOff: true, gameRunning: false),
    ], [GameDot.hidden, .running, .keybindsOff, .keybindsOff])

    // The mic dot follows the Discord voice state. It shows only while the
    // user is in a voice channel.
    let live = DiscordVoice(channelID: "c1", muted: false)
    let muted = DiscordVoice(channelID: "c1", muted: true)
    let away = DiscordVoice(channelID: nil, muted: true)
    check("nothing on", dotsState(game: .hidden, voice: nil, talking: false), DotsState(game: .hidden, mic: .hidden))
    check("game only", dotsState(game: .running, voice: nil, talking: false), DotsState(game: .running, mic: .hidden))
    check("live", dotsState(game: .hidden, voice: live, talking: false).mic, MicDot.live)
    check("muted", dotsState(game: .hidden, voice: muted, talking: false).mic, MicDot.muted)
    check("talking while muted", dotsState(game: .hidden, voice: muted, talking: true).mic, MicDot.talkingWhileMuted)
    check("talking while live is just live", dotsState(game: .hidden, voice: live, talking: true).mic, MicDot.live)
    check("not in voice", dotsState(game: .running, voice: away, talking: true).mic, MicDot.hidden)
    check("anyVisible: none, game outline only", [
        DotsState(game: .hidden, mic: .hidden).anyVisible,
        DotsState(game: .running, mic: .hidden).anyVisible,
    ], [false, true])

    // The dots go on a screen that the game does not use.
    let left = CGRect(x: 0, y: 0, width: 2560, height: 1440)
    let right = CGRect(x: 2560, y: 0, width: 2560, height: 1440)
    check("no game -> main", dotsScreen(screens: [left, right], main: 0, game: nil), 0)
    check("game left -> right", dotsScreen(screens: [left, right], main: 0, game: left.insetBy(dx: 10, dy: 10)), 1)
    check("game right -> left", dotsScreen(screens: [left, right], main: 0, game: right), 0)
    check("one screen", dotsScreen(screens: [left], main: 0, game: left), 0)
    check("game off every screen -> main", dotsScreen(screens: [left, right], main: 1, game: CGRect(x: 9000, y: 0, width: 10, height: 10)), 1)

    // The Discord model. The frame decoder keeps a partial frame.
    var dec = FrameDecoder()
    let f = encodeFrame(op: 1, json: Data(#"{"a":1}"#.utf8))
    check("frame split, first half", ((try? dec.append(f.prefix(5))) ?? []).count, 0)
    let got = (try? dec.append(f.dropFirst(5) + encodeFrame(op: 2, json: Data("{}".utf8)))) ?? []
    check("frame split, then two frames", got.map(\.op), [1, 2])
    // A frame longer than the cap is an error. The client then drops the
    // connection, so the decoder never keeps a large buffer.
    var big = Data()
    withUnsafeBytes(of: UInt32(1).littleEndian) { big.append(contentsOf: $0) }
    withUnsafeBytes(of: UInt32(2 << 20).littleEndian) { big.append(contentsOf: $0) }
    check("frame too long is an error", (try? dec.append(big)) == nil, true)

    var v = DiscordVoice(channelID: nil, muted: false)
    applyDiscord(evt: "VOICE_SETTINGS_UPDATE", cmd: "DISPATCH", data: ["mute": true, "deaf": false], userID: "me", to: &v)
    check("self mute", v.muted, true)
    applyDiscord(evt: nil, cmd: "GET_SELECTED_VOICE_CHANNEL", data: ["id": "c1", "voice_states": [
        ["user": ["id": "me"], "mute": false, "voice_state": ["mute": true, "deaf": false, "suppress": false]]]], userID: "me", to: &v)
    check("channel from selected", v.channelID as Any, Optional("c1") as Any)
    check("server mute from selected", v.serverMute, true)
    var noEntry = v
    applyDiscord(evt: nil, cmd: "GET_SELECTED_VOICE_CHANNEL", data: ["id": "c1", "voice_states": [
        ["user": ["id": "other"], "voice_state": ["mute": true, "deaf": false, "suppress": false]]]], userID: "me", to: &noEntry)
    check("selected without own entry clears server flags", noEntry.serverMute, false)
    applyDiscord(evt: "VOICE_STATE_UPDATE", cmd: "DISPATCH", data: ["user": ["id": "other"], "voice_state": ["mute": false, "deaf": false, "suppress": false]], userID: "me", to: &v)
    check("other user ignored", v.serverMute, true)
    var replies = v
    applyDiscord(evt: "VOICE_CHANNEL_SELECT", cmd: "SUBSCRIBE", data: ["evt": "VOICE_CHANNEL_SELECT"], userID: "me", to: &replies)
    applyDiscord(evt: "ERROR", cmd: "GET_SELECTED_VOICE_CHANNEL", data: ["code": 4006, "message": "x"], userID: "me", to: &replies)
    check("subscribe and error replies change nothing", replies, v)
    applyDiscord(evt: "VOICE_STATE_UPDATE", cmd: "DISPATCH", data: ["user": ["id": "me"], "voice_state": ["mute": false, "deaf": false, "suppress": true]], userID: "me", to: &v)
    check("suppress counts as muted", (v.serverMute, v.suppress), (false, true))
    applyDiscord(evt: "VOICE_CHANNEL_SELECT", cmd: "DISPATCH", data: ["channel_id": NSNull()], userID: "me", to: &v)
    check("left voice", (v.channelID, v.suppress), (nil as String?, false))

    // A token needs a refresh within one hour of its expiry.
    let now = Date(timeIntervalSince1970: 1_000_000)
    func cred(_ exp: TimeInterval) -> DiscordCredentials {
        .init(clientID: "", clientSecret: "", accessToken: "", refreshToken: "", expiresAt: now + exp)
    }
    check("token fresh", cred(86_400).needsRefresh(now: now), false)
    check("token near expiry", cred(1_800).needsRefresh(now: now), true)
    check("token expired", cred(-60).needsRefresh(now: now), true)

    // A refreshed token that still fails stops the client. It does not
    // refresh again every 5 s.
    check("refreshed token fails again -> stop", afterAuthenticateError(freshToken: true, blocked: false, refreshAllowed: true), AuthErrorStep.stop)
    check("blocked token fails again -> stay blocked, no refresh", afterAuthenticateError(freshToken: false, blocked: true, refreshAllowed: true), AuthErrorStep.stop)
    // An old token that fails gets a refresh, or waits for the backoff.
    check("old token fails -> refresh", afterAuthenticateError(freshToken: false, blocked: false, refreshAllowed: true), AuthErrorStep.refresh)
    check("old token fails in backoff -> wait", afterAuthenticateError(freshToken: false, blocked: false, refreshAllowed: false), AuthErrorStep.waitForRefresh)

    // Talk while muted. The level must stay loud for the onset time before
    // the detector says "talking". It must stay quiet for the release time
    // before the detector says "not talking".
    var td = TalkDetector()
    check("quiet", td.feed(db: -60, at: 0), false)
    check("loud, before onset", td.feed(db: -30, at: 0.1), false)
    check("loud, after onset", td.feed(db: -30, at: 0.45), true)
    check("quiet, before release", td.feed(db: -60, at: 1.0), true)
    check("quiet, after release", td.feed(db: -60, at: 2.1), false)
    var blip = TalkDetector()
    _ = blip.feed(db: -30, at: 0); _ = blip.feed(db: -60, at: 0.1)
    check("short blip ignored", blip.feed(db: -30, at: 0.2), false)

    // The mic listens only while the user is in voice and muted, and the
    // corner dots are on.
    let mutedIn = DiscordVoice(channelID: "c1", muted: true)
    check("listen: muted in voice", shouldListen(voice: mutedIn, dotsOn: true), true)
    check("listen: live", shouldListen(voice: DiscordVoice(channelID: "c1", muted: false), dotsOn: true), false)
    check("listen: left voice", shouldListen(voice: DiscordVoice(channelID: nil, muted: true), dotsOn: true), false)
    check("listen: dots off", shouldListen(voice: mutedIn, dotsOn: false), false)
    check("listen: no discord", shouldListen(voice: nil, dotsOn: true), false)

    // The mic uses the input of Discord: the UID first, then the name, else
    // the default input (nil). The ID "default" always means the default
    // input, also if a device has the same name.
    let inputs = [InputDevice(id: 1, uid: "u1", name: "Mic"), InputDevice(id: 2, uid: "u2", name: "Headset")]
    check("pick input by UID, then name, else default",
          [pickInputDevice(id: "u2", name: "Mic", in: inputs)?.uid, pickInputDevice(id: "x", name: "Mic", in: inputs)?.uid,
           pickInputDevice(id: "default", name: "Mic", in: inputs)?.uid, pickInputDevice(id: "x", name: "Other", in: inputs)?.uid],
          ["u2", "u1", nil, nil])

    // A command that runs past its time limit is stopped, so a hung
    // karabiner_cli cannot stop the agent.
    let start = Date()
    let slow = run("/bin/sleep", ["10"], timeout: 0.2)
    check("run stops a command at the time limit",
          [slow.timedOut, Date().timeIntervalSince(start) < 3], [true, true])

    print(failures == 0 ? "all checks passed" : "\(failures) check(s) failed")
    return failures == 0
}
