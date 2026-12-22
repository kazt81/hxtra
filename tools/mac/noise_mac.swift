// noise_mac.swift - play steady white noise into an audio output's channels on macOS.
//   swiftc -O tools/mac/noise_mac.swift -o build/noise_mac
//   ./build/noise_mac "HX Stomp" 8 5,6 -40
//   ./build/noise_mac serial:1234567 8 5,6 -40      (the HX Stomp with that USB serial, when several are connected)
//   ./build/noise_mac "serial:4294967295@HX Stomp" 8 5,6 -40   (also by product: an HX Stomp and an XL may share a serial)
// Picks the first output device whose name contains the first argument, or with serial:SERIAL the one output device
// whose Core Audio UID carries that USB serial (exactly one, else it stops), and plays, for SECONDS,
// white noise (xorshift32, fixed seed, uniform, so the same signal every run) at RMS LEVEL dBFS
// (default -40) on the listed channels (1-based); every other channel is silent. For transfer
// function measurements with tools/hx_freqresp.py: a low level keeps drive blocks in their linear range.
import AVFoundation
import CoreAudio
import Foundation

let args = CommandLine.arguments
guard args.count >= 4, let seconds = Double(args[2]) else {
    FileHandle.standardError.write("usage: noise_mac DEVICE-NAME|serial:SERIAL[@PRODUCT] SECONDS CH[,CH..] [LEVEL_DBFS]\n".data(using: .utf8)!)
    exit(2)
}
let want = args[1]
let chans = args[3].split(separator: ",").compactMap { Int($0) }.map { $0 - 1 }
let levelDb = args.count > 4 ? Double(args[4]) ?? -40 : -40
let amp = Float(pow(10.0, levelDb / 20.0) * 3.0.squareRoot())   // uniform in [-a, a] has RMS a / sqrt(3)
func say(_ s: String) { FileHandle.standardError.write((s + "\n").data(using: .utf8)!) }

func stringProperty(_ id: AudioObjectID, _ selector: AudioObjectPropertySelector) -> String? {
    var addr = AudioObjectPropertyAddress(mSelector: selector, mScope: kAudioObjectPropertyScopeGlobal,
                                          mElement: kAudioObjectPropertyElementMain)
    var value: Unmanaged<CFString>?
    var size = UInt32(MemoryLayout<Unmanaged<CFString>?>.size)
    guard AudioObjectGetPropertyData(id, &addr, 0, nil, &size, &value) == noErr else { return nil }
    return value?.takeRetainedValue() as String?
}

func outputDevices() -> [(id: AudioDeviceID, name: String, uid: String)] {
    var addr = AudioObjectPropertyAddress(mSelector: kAudioHardwarePropertyDevices,
                                          mScope: kAudioObjectPropertyScopeGlobal,
                                          mElement: kAudioObjectPropertyElementMain)
    var size: UInt32 = 0
    AudioObjectGetPropertyDataSize(AudioObjectID(kAudioObjectSystemObject), &addr, 0, nil, &size)
    var ids = [AudioDeviceID](repeating: 0, count: Int(size) / MemoryLayout<AudioDeviceID>.size)
    AudioObjectGetPropertyData(AudioObjectID(kAudioObjectSystemObject), &addr, 0, nil, &size, &ids)
    var found: [(id: AudioDeviceID, name: String, uid: String)] = []
    for id in ids {
        var outAddr = AudioObjectPropertyAddress(mSelector: kAudioDevicePropertyStreamConfiguration,
                                                 mScope: kAudioDevicePropertyScopeOutput,
                                                 mElement: kAudioObjectPropertyElementMain)
        var osize: UInt32 = 0
        AudioObjectGetPropertyDataSize(id, &outAddr, 0, nil, &osize)
        if let n = stringProperty(id, kAudioObjectPropertyName), osize > UInt32(MemoryLayout<AudioBufferList>.size) - 16 {
            found.append((id, n, stringProperty(id, kAudioDevicePropertyDeviceUID) ?? ""))
        }
    }
    return found
}

// serial-pick begin
// A Core Audio UID is AppleUSBAudioEngine:LINE 6:<product>:<USB serial>:2,3 (the serial may carry spaces). want is what
// follows serial:, SERIAL or SERIAL@PRODUCT; the product (HX Stomp, HX Stomp XL) tells apart units that share a serial.
func uidMatches(_ uid: String, _ want: String) -> Bool {
    let trim = { (s: String) -> String in s.trimmingCharacters(in: .whitespacesAndNewlines) }
    let f = uid.components(separatedBy: ":"), w = want.components(separatedBy: "@")
    guard f.count > 3, w.count <= 2, !trim(w[0]).isEmpty, trim(f[3]) == trim(w[0]) else { return false }
    return w.count == 1 || trim(f[2]) == trim(w[1])
}
// serial-pick end

func pickOutput(_ want: String) -> (id: AudioDeviceID, name: String, uid: String) {
    let outs = outputDevices()
    guard want.hasPrefix("serial:") else {
        guard let d = outs.first(where: { $0.name.contains(want) }) else { say("no audio output like '\(want)'"); exit(1) }
        return d
    }
    let serial = want.dropFirst("serial:".count).trimmingCharacters(in: .whitespacesAndNewlines)
    guard !serial.isEmpty else { say("no USB serial after serial:"); exit(2) }
    let hits = outs.filter { uidMatches($0.uid, serial) }
    guard hits.count == 1 else {
        let have = outs.map { "\($0.name) (\($0.uid))" }.joined(separator: ", ")
        say((hits.isEmpty ? "no audio output with USB serial '\(serial)'" : "several audio outputs with USB serial '\(serial)'")
            + "; have: " + have)
        exit(1)
    }
    return hits[0]
}

let picked = pickOutput(want)
var dev = picked.id
let engine = AVAudioEngine()
let out = engine.outputNode
guard let au = out.audioUnit else { exit(1) }
guard AudioUnitSetProperty(au, kAudioOutputUnitProperty_CurrentDevice, kAudioUnitScope_Global, 0,
                           &dev, UInt32(MemoryLayout<AudioDeviceID>.size)) == noErr else {
    say("could not select the device"); exit(1)
}
let fmt = out.outputFormat(forBus: 0)
let nch = Int(fmt.channelCount), rate = fmt.sampleRate
guard chans.allSatisfy({ $0 >= 0 && $0 < nch }) else { say("the device has \(nch) output channels"); exit(1) }
let layout = AVAudioChannelLayout(layoutTag: kAudioChannelLayoutTag_DiscreteInOrder | UInt32(nch))!
let srcFmt = AVAudioFormat(standardFormatWithSampleRate: rate, channelLayout: layout)
var state: UInt32 = 0x9e3779b9
let src = AVAudioSourceNode(format: srcFmt) {
    _, _, frameCount, abl in
    let bufs = UnsafeMutableAudioBufferListPointer(abl)
    for f in 0..<Int(frameCount) {
        state ^= state << 13; state ^= state >> 17; state ^= state << 5
        let v = (Float(state) / Float(UInt32.max) * 2 - 1) * amp
        for (c, b) in bufs.enumerated() {
            b.mData!.assumingMemoryBound(to: Float.self)[f] = chans.contains(c) ? v : 0
        }
    }
    return noErr
}
engine.attach(src)
engine.connect(src, to: out, format: srcFmt)
do { try engine.start() } catch { say("engine: \(error)"); exit(1) }
say("playing white noise (\(levelDb) dBFS RMS) on channel(s) \(chans.map { $0 + 1 }) of \(nch) at \(Int(rate)) Hz for \(seconds) s on \(picked.name) (\(picked.uid))")
Thread.sleep(forTimeInterval: seconds)
engine.stop()
