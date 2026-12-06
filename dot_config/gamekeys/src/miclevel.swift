import Accelerate
import AVFoundation
import CoreAudio
import Foundation

// MARK: - Talk while muted
//
// Discord sends no speaking events while the user is muted. Thus the menu
// measures the level of the microphone itself. It listens only while the user
// is in voice and muted, and the corner dots are on. It uses the same input
// device as Discord.

// The detector says "talking" after the level stays at or above `threshold`
// for `onset` seconds. It says "not talking" after the level stays below
// `threshold` for `release` seconds. A short noise thus does not flash the dot.
struct TalkDetector {
    var threshold = -40.0
    var onset = 0.3
    var release = 1.0
    private(set) var talking = false
    private var loudSince: TimeInterval?
    private var quietSince: TimeInterval?

    mutating func feed(db: Double, at t: TimeInterval) -> Bool {
        if db >= threshold {
            quietSince = nil
            let start = loudSince ?? t
            loudSince = start
            if !talking && t - start >= onset { talking = true }
        } else {
            loudSince = nil
            let start = quietSince ?? t
            quietSince = start
            if talking && t - start >= release { talking = false }
        }
        return talking
    }
}

// True when the menu must listen to the microphone.
func shouldListen(voice: DiscordVoice?, dotsOn: Bool) -> Bool {
    guard dotsOn, let voice, voice.channelID != nil else { return false }
    return voice.muted
}

// An audio device that has input streams.
struct InputDevice {
    let id: AudioDeviceID
    let uid: String
    let name: String
}

// Find the device that Discord uses. Discord gives an ID and a name. The ID
// can be a CoreAudio UID or the value "default". If the ID is "default", use
// the default input of macOS. A device with the same name must not win.
// Else try the UID first, then the name. Nil means "use the default input".
func pickInputDevice(id: String, name: String, in devices: [InputDevice]) -> InputDevice? {
    guard id != "default" else { return nil }
    return devices.first { $0.uid == id } ?? devices.first { $0.name == name }
}

// Read the input devices from CoreAudio. This reads properties only. It
// starts no audio and asks for no permission.
func audioInputDevices() -> [InputDevice] {
    var address = AudioObjectPropertyAddress(
        mSelector: kAudioHardwarePropertyDevices,
        mScope: kAudioObjectPropertyScopeGlobal,
        mElement: kAudioObjectPropertyElementMain)
    var size: UInt32 = 0
    let system = AudioObjectID(kAudioObjectSystemObject)
    guard AudioObjectGetPropertyDataSize(system, &address, 0, nil, &size) == noErr else { return [] }
    var ids = [AudioDeviceID](repeating: 0, count: Int(size) / MemoryLayout<AudioDeviceID>.size)
    guard AudioObjectGetPropertyData(system, &address, 0, nil, &size, &ids) == noErr else { return [] }
    return ids.compactMap { id in
        guard hasInputStreams(id),
              let uid = deviceString(id, kAudioDevicePropertyDeviceUID),
              let name = deviceString(id, kAudioObjectPropertyName) else { return nil }
        return InputDevice(id: id, uid: uid, name: name)
    }
}

private func hasInputStreams(_ id: AudioDeviceID) -> Bool {
    var address = AudioObjectPropertyAddress(
        mSelector: kAudioDevicePropertyStreams,
        mScope: kAudioObjectPropertyScopeInput,
        mElement: kAudioObjectPropertyElementMain)
    var size: UInt32 = 0
    return AudioObjectGetPropertyDataSize(id, &address, 0, nil, &size) == noErr && size > 0
}

private func deviceString(_ id: AudioDeviceID, _ selector: AudioObjectPropertySelector) -> String? {
    var address = AudioObjectPropertyAddress(
        mSelector: selector,
        mScope: kAudioObjectPropertyScopeGlobal,
        mElement: kAudioObjectPropertyElementMain)
    var value: Unmanaged<CFString>?
    var size = UInt32(MemoryLayout<Unmanaged<CFString>?>.size)
    let status = withUnsafeMutablePointer(to: &value) {
        AudioObjectGetPropertyData(id, &address, 0, nil, &size, $0)
    }
    guard status == noErr, let value else { return nil }
    return value.takeRetainedValue() as String
}

// Listen to one input device and say when the user talks. Use it on the main
// queue only. `onTalking` runs on the main queue.
final class MicMonitor {
    var onTalking: ((Bool) -> Void)?
    private(set) var talking = false

    private var engine: AVAudioEngine?
    // True from `start` until `stop`, also when the engine did not start.
    // A repeated `start` with the same device then does nothing.
    private var active = false
    private var device: (id: String, name: String)?
    private var detector = TalkDetector()
    // A level from an old tap can come after a restart. The tap sends its
    // generation with each level, and the monitor ignores old generations.
    private var generation = 0
    private var configObserver: NSObjectProtocol?

    func start(device new: (id: String, name: String)?) {
        if active && new?.id == device?.id && new?.name == device?.name { return }
        if active {
            log("mic: the Discord input changed, restart")
            stop()
        }
        active = true
        device = new
        startEngine()
    }

    func stop() {
        guard active else { return }
        active = false
        device = nil
        stopEngine()
        log("mic: stopped")
    }

    private func startEngine() {
        let engine = AVAudioEngine()
        let input = engine.inputNode
        if let device {
            if let found = pickInputDevice(id: device.id, name: device.name, in: audioInputDevices()) {
                if input.withAudioUnit({ unit in setCurrentDevice(copy unit, found.id) }) {
                    log("mic: listening on \(found.name)")
                } else {
                    log("mic: could not select \(found.name), listening on the default input")
                }
            } else {
                log("mic: no input matches Discord's \(device.name), listening on the default input")
            }
        } else {
            log("mic: Discord gave no input, listening on the default input")
        }

        // Use the input format. After a change of the device, the output
        // format keeps the format of the old device, and a tap with it fails
        // with error -10868 (format not supported).
        let format = input.inputFormat(forBus: 0)
        guard format.sampleRate > 0, format.channelCount > 0 else {
            log("mic: the input has no channels, not listening")
            return
        }
        generation += 1
        let gen = generation
        let ref = WeakMain(self)
        // This block runs on an audio thread. It only computes the level and
        // sends it to the main queue. It does no logging and takes no lock.
        do {
            try input.installAudioTap(onBus: 0, bufferSize: 4096, format: format) { buffer, when in
                guard buffer.frameLength > 0 else { return }
                // Use the loudest channel. An interface can have the mic on
                // any of its inputs.
                var loudest: Float = 0
                for c in 0..<Int(buffer.format.channelCount) {
                    guard case .float(let samples) = buffer.channelData(c) else { continue }
                    var rms: Float = 0
                    samples.withUnsafeBufferPointer { p in
                        if let base = p.baseAddress, p.count > 0 { vDSP_rmsqv(base, 1, &rms, vDSP_Length(p.count)) }
                    }
                    loudest = max(loudest, rms)
                }
                let db = 20 * log10(Double(max(loudest, 1e-9)))
                let t = when.isHostTimeValid
                    ? AVAudioTime.seconds(forHostTime: when.hostTime)
                    : ProcessInfo.processInfo.systemUptime
                DispatchQueue.main.async { ref.value?.level(db, at: t, generation: gen) }
            }
            try engine.start()
        } catch {
            log("mic: could not start: \(error.localizedDescription)")
            input.removeTap(onBus: 0)
            return
        }
        self.engine = engine
        // A device that goes away stops the engine. Start it again on the same
        // device, or on the default input.
        configObserver = NotificationCenter.default.addObserver(
            forName: .AVAudioEngineConfigurationChange, object: engine, queue: .main
        ) { [weak self] _ in
            guard let self, self.active, let engine = self.engine, !engine.isRunning else { return }
            log("mic: the audio configuration changed, restart")
            self.stopEngine()
            self.startEngine()
        }
    }

    private func stopEngine() {
        if let configObserver { NotificationCenter.default.removeObserver(configObserver) }
        configObserver = nil
        if let engine {
            engine.inputNode.removeTap(onBus: 0)
            engine.stop()
        }
        engine = nil
        generation += 1
        detector = TalkDetector()
        if talking {
            talking = false
            onTalking?(false)
        }
    }

    private func level(_ db: Double, at t: TimeInterval, generation gen: Int) {
        guard gen == generation, active else { return }
        let now = detector.feed(db: db, at: t)
        if now != talking {
            talking = now
            onTalking?(now)
        }
    }

    private func setCurrentDevice(_ unit: AudioUnit?, _ id: AudioDeviceID) -> Bool {
        guard let unit else { return false }
        var id = id
        let status = AudioUnitSetProperty(
            unit, kAudioOutputUnitProperty_CurrentDevice, kAudioUnitScope_Global, 0,
            &id, UInt32(MemoryLayout<AudioDeviceID>.size))
        return status == noErr
    }
}

// The tap block runs on an audio thread, so it must be Sendable. This box
// carries a weak reference to the monitor through the tap. Only the main queue
// reads the reference.
private final class WeakMain<T: AnyObject>: @unchecked Sendable {
    weak var value: T?
    init(_ value: T) { self.value = value }
}
