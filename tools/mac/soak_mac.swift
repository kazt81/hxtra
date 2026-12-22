// soak_mac.swift - play a test signal into an HX Stomp and record its return for hours, through one duplex Core Audio unit.
//   swiftc -O tools/mac/soak_mac.swift -o build/soak_mac
//   ./build/soak_mac serial:SERIAL SECONDS OUTDIR LEVEL [--play 5,6] [--record 1,2] [--signal sine:751] [--chunk 60]
// DEVICE is a name the device's name contains, or serial:SERIAL for the one device whose Core Audio UID carries that
// USB serial. SECONDS 0 runs until "quit" or the end of standard input. LEVEL is the signal's peak (linear, 0..1).
// Signals, on the --play channels (1-based), every other output channel silent:
//   sine:F           a sine of F Hz
//   noise:ON:OFF     fixed-seed white noise, on for ON seconds and off for OFF seconds
//   f32:PATH         a mono raw 32-bit float file, looped; refused if its peak is above 1
// The --record channels go to OUTDIR/chunk-NNNNNN.wav (32-bit float, --chunk seconds each; written as .part and renamed
// when complete). OUTDIR/events.jsonl gets one JSON object a line, "t" in host nanoseconds (mach_absolute_time, the
// clock Python's time.monotonic_ns() reads): the start, an anchor each second (file frame, device sample time),
// gaps in the device's sample times on either side, frames this program dropped, the device's overload notices,
// input stalls, the device going away, each chunk, "mark" lines from standard input, and the end.
// Exit status: 0 done, 2 usage, 1 no device or a Core Audio error, 4 the device went away.
import AudioToolbox
import CoreAudio
import Foundation
import Synchronization

func say(_ s: String) { FileHandle.standardError.write((s + "\n").data(using: .utf8)!) }

let argv = CommandLine.arguments
let usage = "usage: soak_mac DEVICE-NAME|serial:SERIAL SECONDS OUTDIR LEVEL [--play CH,..] [--record CH,..] "
    + "[--signal sine:F|noise:ON:OFF|f32:PATH] [--chunk SECONDS]"
guard argv.count >= 5, let seconds = Double(argv[2]), let level = Float(argv[4]), level >= 0, level <= 1 else {
    say(usage); exit(2)
}
let want = argv[1], outDir = argv[3]
var playChans = [4, 5], recChans = [0, 1], signalSpec = "sine:751", chunkSeconds = 60.0
var ai = 5
while ai < argv.count {
    guard ai + 1 < argv.count else { say(usage); exit(2) }
    let v = argv[ai + 1]
    let chans = v.split(separator: ",").compactMap { Int($0) }.map { $0 - 1 }
    switch argv[ai] {
    case "--play": playChans = chans
    case "--record": recChans = chans
    case "--signal": signalSpec = v
    case "--chunk": chunkSeconds = Double(v) ?? 0
    default: say(usage); exit(2)
    }
    ai += 2
}
guard !recChans.isEmpty, chunkSeconds >= 1 else { say(usage); exit(2) }

// ---- the clock ------------------------------------------------------------------------------------------------
var timebase = mach_timebase_info_data_t()
mach_timebase_info(&timebase)
@inline(__always) func hostNs(_ ticks: UInt64) -> UInt64 { ticks * UInt64(timebase.numer) / UInt64(timebase.denom) }
@inline(__always) func nowNs() -> UInt64 { hostNs(mach_absolute_time()) }

// ---- the signal -----------------------------------------------------------------------------------------------
enum Signal { case sine(Double), noise(Double, Double), file([Float]) }
func parseSignal(_ s: String) -> Signal? {
    let f = s.split(separator: ":", maxSplits: 1).map(String.init)
    switch f.first {
    case "sine": return f.count == 2 ? Double(f[1]).map { .sine($0) } : nil
    case "noise":
        let g = f.count == 2 ? f[1].split(separator: ":").compactMap { Double($0) } : []
        return g.count == 2 ? .noise(g[0], g[1]) : nil
    case "f32":
        guard f.count == 2, let d = FileManager.default.contents(atPath: f[1]), d.count >= 4 else { return nil }
        let x = d.withUnsafeBytes { Array($0.bindMemory(to: Float.self)) }
        guard x.allSatisfy({ $0.isFinite && abs($0) <= 1 }) else { say("f32: the file's peak is above 1 or not finite"); exit(2) }
        return .file(x)
    default: return nil
    }
}
guard let signal = parseSignal(signalSpec) else { say("bad --signal \(signalSpec)"); say(usage); exit(2) }

// ---- the device -----------------------------------------------------------------------------------------------
func stringProperty(_ id: AudioObjectID, _ selector: AudioObjectPropertySelector) -> String? {
    var addr = AudioObjectPropertyAddress(mSelector: selector, mScope: kAudioObjectPropertyScopeGlobal,
                                          mElement: kAudioObjectPropertyElementMain)
    var value: Unmanaged<CFString>?
    var size = UInt32(MemoryLayout<Unmanaged<CFString>?>.size)
    guard AudioObjectGetPropertyData(id, &addr, 0, nil, &size, &value) == noErr else { return nil }
    return value?.takeRetainedValue() as String?
}

func channelCount(_ id: AudioObjectID, _ scope: AudioObjectPropertyScope) -> Int {
    var addr = AudioObjectPropertyAddress(mSelector: kAudioDevicePropertyStreamConfiguration, mScope: scope,
                                          mElement: kAudioObjectPropertyElementMain)
    var size: UInt32 = 0
    guard AudioObjectGetPropertyDataSize(id, &addr, 0, nil, &size) == noErr, size > 0 else { return 0 }
    let raw = UnsafeMutableRawPointer.allocate(byteCount: Int(size), alignment: 16)
    defer { raw.deallocate() }
    guard AudioObjectGetPropertyData(id, &addr, 0, nil, &size, raw) == noErr else { return 0 }
    let abl = UnsafeMutableAudioBufferListPointer(raw.assumingMemoryBound(to: AudioBufferList.self))
    return abl.reduce(0) { $0 + Int($1.mNumberChannels) }
}

func devices() -> [(id: AudioDeviceID, name: String, uid: String)] {
    var addr = AudioObjectPropertyAddress(mSelector: kAudioHardwarePropertyDevices, mScope: kAudioObjectPropertyScopeGlobal,
                                          mElement: kAudioObjectPropertyElementMain)
    var size: UInt32 = 0
    AudioObjectGetPropertyDataSize(AudioObjectID(kAudioObjectSystemObject), &addr, 0, nil, &size)
    var ids = [AudioDeviceID](repeating: 0, count: Int(size) / MemoryLayout<AudioDeviceID>.size)
    AudioObjectGetPropertyData(AudioObjectID(kAudioObjectSystemObject), &addr, 0, nil, &size, &ids)
    return ids.compactMap { id in
        guard channelCount(id, kAudioDevicePropertyScopeInput) > 0, channelCount(id, kAudioDevicePropertyScopeOutput) > 0,
              let n = stringProperty(id, kAudioObjectPropertyName) else { return nil }
        return (id, n, stringProperty(id, kAudioDevicePropertyDeviceUID) ?? "")
    }
}

// A USB audio device's UID is AppleUSBAudioEngine:LINE 6:HX Stomp:<USB serial>:2,3; the serial may carry spaces
func uidSerial(_ uid: String) -> String? {
    let f = uid.components(separatedBy: ":")
    return f.count > 3 ? f[3].trimmingCharacters(in: .whitespacesAndNewlines) : nil
}

func pick(_ want: String) -> (id: AudioDeviceID, name: String, uid: String) {
    let all = devices()
    let have = all.map { "\($0.name) (\($0.uid))" }.joined(separator: ", ")
    let hits: [(id: AudioDeviceID, name: String, uid: String)]
    if want.hasPrefix("serial:") {
        let serial = want.dropFirst("serial:".count).trimmingCharacters(in: .whitespacesAndNewlines)
        guard !serial.isEmpty else { say("no USB serial after serial:"); exit(2) }
        hits = all.filter { uidSerial($0.uid) == serial }
    } else {
        hits = Array(all.filter { $0.name.contains(want) }.prefix(1))
    }
    guard hits.count == 1 else {
        say((hits.isEmpty ? "no duplex audio device like '\(want)'" : "several duplex audio devices like '\(want)'") + "; have: " + have)
        exit(1)
    }
    return hits[0]
}

let picked = pick(want)
var dev = picked.id
let nIn = channelCount(dev, kAudioDevicePropertyScopeInput), nOut = channelCount(dev, kAudioDevicePropertyScopeOutput)
guard recChans.allSatisfy({ $0 >= 0 && $0 < nIn }), playChans.allSatisfy({ $0 >= 0 && $0 < nOut }) else {
    say("the device has \(nIn) input and \(nOut) output channels"); exit(2)
}

// ---- shared state between the audio thread and the writer -------------------------------------------------------
struct Event { var kind: Int32; var a: Int64; var b: Int64; var c: Int64; var t: UInt64 }
let EV_ANCHOR: Int32 = 1, EV_IN_GAP: Int32 = 2, EV_OUT_GAP: Int32 = 3, EV_DROP: Int32 = 4

final class Shared: @unchecked Sendable {
    let nrec: Int
    let capFrames: Int
    let ring: UnsafeMutablePointer<Float>
    let head = Atomic<Int>(0)            // frames written by the input callback (total)
    let tail = Atomic<Int>(0)            // frames taken by the writer (total)
    let evCap = 4096
    let events: UnsafeMutablePointer<Event>
    let evHead = Atomic<Int>(0)
    let evTail = Atomic<Int>(0)
    let lastInputNs = Atomic<UInt64>(0)
    let dropped = Atomic<Int>(0)
    var expectIn: Double = -1, expectOut: Double = -1
    var nextAnchor = 0
    var outFrames = 0
    var noiseState: UInt32 = 0x9e3779b9
    var abl: UnsafeMutableAudioBufferListPointer
    let maxFrames = 8192
    let rate: Double

    init(nrec: Int, seconds: Int, rate: Double) {
        self.nrec = nrec
        self.rate = rate
        capFrames = Int(rate) * seconds
        ring = .allocate(capacity: capFrames * nrec)
        events = .allocate(capacity: evCap)
        abl = AudioBufferList.allocate(maximumBuffers: nIn)
        for i in 0..<nIn {
            abl[i] = AudioBuffer(mNumberChannels: 1, mDataByteSize: UInt32(maxFrames * 4),
                                 mData: UnsafeMutableRawPointer.allocate(byteCount: maxFrames * 4, alignment: 16))
        }
    }

    func post(_ e: Event) {                // audio thread only
        let h = evHead.load(ordering: .relaxed)
        if h - evTail.load(ordering: .acquiring) >= evCap { return }
        events[h % evCap] = e
        evHead.store(h + 1, ordering: .releasing)
    }
}

// ---- Core Audio ---------------------------------------------------------------------------------------------
func check(_ st: OSStatus, _ what: String) {
    if st != noErr { say("\(what): OSStatus \(st)"); exit(1) }
}

var desc = AudioComponentDescription(componentType: kAudioUnitType_Output, componentSubType: kAudioUnitSubType_HALOutput,
                                     componentManufacturer: kAudioUnitManufacturer_Apple, componentFlags: 0, componentFlagsMask: 0)
guard let comp = AudioComponentFindNext(nil, &desc) else { say("no HAL output unit"); exit(1) }
var auOpt: AudioUnit?
check(AudioComponentInstanceNew(comp, &auOpt), "AudioComponentInstanceNew")
let au = auOpt!
var one: UInt32 = 1
check(AudioUnitSetProperty(au, kAudioOutputUnitProperty_EnableIO, kAudioUnitScope_Input, 1, &one, 4), "enable input")
check(AudioUnitSetProperty(au, kAudioOutputUnitProperty_EnableIO, kAudioUnitScope_Output, 0, &one, 4), "enable output")
check(AudioUnitSetProperty(au, kAudioOutputUnitProperty_CurrentDevice, kAudioUnitScope_Global, 0, &dev,
                           UInt32(MemoryLayout<AudioDeviceID>.size)), "select the device")
var devFmt = AudioStreamBasicDescription()
var fsize = UInt32(MemoryLayout<AudioStreamBasicDescription>.size)
check(AudioUnitGetProperty(au, kAudioUnitProperty_StreamFormat, kAudioUnitScope_Input, 1, &devFmt, &fsize), "input format")
let rate = devFmt.mSampleRate
func floatFormat(_ ch: Int) -> AudioStreamBasicDescription {
    AudioStreamBasicDescription(mSampleRate: rate, mFormatID: kAudioFormatLinearPCM,
                                mFormatFlags: kAudioFormatFlagIsFloat | kAudioFormatFlagIsPacked | kAudioFormatFlagIsNonInterleaved,
                                mBytesPerPacket: 4, mFramesPerPacket: 1, mBytesPerFrame: 4, mChannelsPerFrame: UInt32(ch),
                                mBitsPerChannel: 32, mReserved: 0)
}
var inClient = floatFormat(nIn), outClient = floatFormat(nOut)
check(AudioUnitSetProperty(au, kAudioUnitProperty_StreamFormat, kAudioUnitScope_Output, 1, &inClient, fsize), "input client format")
check(AudioUnitSetProperty(au, kAudioUnitProperty_StreamFormat, kAudioUnitScope_Input, 0, &outClient, fsize), "output client format")

let shared = Shared(nrec: recChans.count, seconds: 20, rate: rate)
let recIdx = recChans, playIdx = playChans, lvl = level, sig = signal

let inputProc: AURenderCallback = { refCon, flags, ts, _, frames, _ in
    let s = Unmanaged<Shared>.fromOpaque(refCon).takeUnretainedValue()
    let n = Int(frames)
    guard n <= s.maxFrames else { return noErr }
    for i in 0..<s.abl.count { s.abl[i].mDataByteSize = UInt32(n * 4) }
    let st = AudioUnitRender(au, flags, ts, 1, frames, s.abl.unsafeMutablePointer)
    let host = hostNs(ts.pointee.mHostTime)
    s.lastInputNs.store(host, ordering: .relaxed)
    if st != noErr { return st }
    let sampleTime = ts.pointee.mSampleTime
    let h = s.head.load(ordering: .relaxed)
    if s.expectIn >= 0 && sampleTime != s.expectIn {
        s.post(Event(kind: EV_IN_GAP, a: Int64(s.expectIn), b: Int64(sampleTime), c: Int64(h), t: host))
    }
    s.expectIn = sampleTime + Double(n)
    if h >= s.nextAnchor {
        s.post(Event(kind: EV_ANCHOR, a: Int64(h), b: Int64(sampleTime), c: 0, t: host))
        s.nextAnchor = h + Int(s.rate)
    }
    if h + n - s.tail.load(ordering: .acquiring) > s.capFrames {
        _ = s.dropped.add(n, ordering: .relaxed)
        s.post(Event(kind: EV_DROP, a: Int64(h), b: Int64(sampleTime), c: Int64(n), t: host))
        return noErr
    }
    for (k, c) in recIdx.enumerated() {
        let src = s.abl[c].mData!.assumingMemoryBound(to: Float.self)
        for f in 0..<n { s.ring[((h + f) % s.capFrames) * s.nrec + k] = src[f] }
    }
    s.head.store(h + n, ordering: .releasing)
    return noErr
}

let renderProc: AURenderCallback = { refCon, _, ts, _, frames, data in
    let s = Unmanaged<Shared>.fromOpaque(refCon).takeUnretainedValue()
    let n = Int(frames)
    let bufs = UnsafeMutableAudioBufferListPointer(data!)
    let sampleTime = ts.pointee.mSampleTime
    if s.expectOut >= 0 && sampleTime != s.expectOut {
        s.post(Event(kind: EV_OUT_GAP, a: Int64(s.expectOut), b: Int64(sampleTime), c: Int64(s.outFrames),
                     t: hostNs(ts.pointee.mHostTime)))
    }
    s.expectOut = sampleTime + Double(n)
    for b in bufs { memset(b.mData, 0, Int(b.mDataByteSize)) }
    guard let first = playIdx.first, first < bufs.count else { s.outFrames += n; return noErr }
    let out0 = bufs[first].mData!.assumingMemoryBound(to: Float.self)
    for f in 0..<n {
        let k = s.outFrames + f
        var v: Float
        switch sig {
        case .sine(let hz):
            v = Float(sin(2 * Double.pi * hz * Double(k) / s.rate))
        case .noise(let on, let off):
            s.noiseState ^= s.noiseState << 13; s.noiseState ^= s.noiseState >> 17; s.noiseState ^= s.noiseState << 5
            let t = Double(k) / s.rate
            let gate = t.truncatingRemainder(dividingBy: on + off) < on
            v = gate ? Float(Double(s.noiseState) / Double(UInt32.max) * 2 - 1) : 0
        case .file(let x):
            v = x[k % x.count]
        }
        out0[f] = v * lvl
    }
    for c in playIdx.dropFirst() where c < bufs.count {
        memcpy(bufs[c].mData!, out0, n * 4)
    }
    s.outFrames += n
    return noErr
}

let ref = Unmanaged.passUnretained(shared).toOpaque()
var inCb = AURenderCallbackStruct(inputProc: inputProc, inputProcRefCon: ref)
var outCb = AURenderCallbackStruct(inputProc: renderProc, inputProcRefCon: ref)
check(AudioUnitSetProperty(au, kAudioOutputUnitProperty_SetInputCallback, kAudioUnitScope_Global, 0, &inCb,
                           UInt32(MemoryLayout<AURenderCallbackStruct>.size)), "input callback")
check(AudioUnitSetProperty(au, kAudioUnitProperty_SetRenderCallback, kAudioUnitScope_Input, 0, &outCb,
                           UInt32(MemoryLayout<AURenderCallbackStruct>.size)), "render callback")

// ---- the event log ------------------------------------------------------------------------------------------
try? FileManager.default.createDirectory(atPath: outDir, withIntermediateDirectories: true)
let evPath = outDir + "/events.jsonl"
FileManager.default.createFile(atPath: evPath, contents: nil)
guard let evFile = FileHandle(forWritingAtPath: evPath) else { say("cannot write \(evPath)"); exit(1) }
let logLock = NSLock()
func log(_ obj: [String: Any]) {
    var o = obj
    if o["t"] == nil { o["t"] = nowNs() }
    guard let d = try? JSONSerialization.data(withJSONObject: o, options: [.sortedKeys]) else { return }
    logLock.lock(); evFile.write(d); evFile.write("\n".data(using: .utf8)!); logLock.unlock()
}

// ---- chunk files --------------------------------------------------------------------------------------------
final class Chunk {
    let index: Int, firstFrame: Int, path: String
    let handle: FileHandle
    var frames = 0
    init?(index: Int, firstFrame: Int, channels: Int, rate: Double) {
        self.index = index; self.firstFrame = firstFrame
        path = String(format: "%@/chunk-%06d", outDir, index)
        FileManager.default.createFile(atPath: path + ".part", contents: nil)
        guard let h = FileHandle(forWritingAtPath: path + ".part") else { return nil }
        handle = h
        h.write(Chunk.header(frames: 0, channels: channels, rate: rate))
    }
    static func header(frames: Int, channels: Int, rate: Double) -> Data {
        var d = Data()
        func u32(_ v: UInt32) { var x = v.littleEndian; d.append(Data(bytes: &x, count: 4)) }
        func u16(_ v: UInt16) { var x = v.littleEndian; d.append(Data(bytes: &x, count: 2)) }
        let bytes = UInt32(frames * channels * 4)
        d.append("RIFF".data(using: .ascii)!); u32(36 + bytes); d.append("WAVE".data(using: .ascii)!)
        d.append("fmt ".data(using: .ascii)!); u32(16); u16(3); u16(UInt16(channels)); u32(UInt32(rate))
        u32(UInt32(rate) * UInt32(channels) * 4); u16(UInt16(channels * 4)); u16(32)
        d.append("data".data(using: .ascii)!); u32(bytes)
        return d
    }
    func close(channels: Int, rate: Double) {
        handle.seek(toFileOffset: 0)
        handle.write(Chunk.header(frames: frames, channels: channels, rate: rate))
        handle.closeFile()
        try? FileManager.default.moveItem(atPath: path + ".part", toPath: path + ".wav")
    }
}

let chunkFrames = Int(chunkSeconds * rate)
var chunk: Chunk? = nil
var chunkIndex = 0
var written = 0
let writeBuf = UnsafeMutablePointer<Float>.allocate(capacity: shared.capFrames * shared.nrec)

func drainEvents() {
    let t = shared.evTail.load(ordering: .relaxed), h = shared.evHead.load(ordering: .acquiring)
    for i in t..<h {
        let e = shared.events[i % shared.evCap]
        switch e.kind {
        case EV_ANCHOR: log(["ev": "anchor", "frame": e.a, "sample_time": e.b, "t": e.t])
        case EV_IN_GAP: log(["ev": "input_gap", "expected": e.a, "got": e.b, "frame": e.c, "t": e.t])
        case EV_OUT_GAP: log(["ev": "output_gap", "expected": e.a, "got": e.b, "out_frame": e.c, "t": e.t])
        case EV_DROP: log(["ev": "dropped", "frame": e.a, "sample_time": e.b, "frames": e.c, "t": e.t])
        default: break
        }
    }
    shared.evTail.store(h, ordering: .releasing)
}

func drainAudio(final: Bool) {
    let t = shared.tail.load(ordering: .relaxed), h = shared.head.load(ordering: .acquiring)
    var at = t
    while at < h {
        if chunk == nil {
            chunk = Chunk(index: chunkIndex, firstFrame: written, channels: shared.nrec, rate: rate)
            if chunk == nil { say("cannot write chunk \(chunkIndex)"); exit(1) }
        }
        let room = chunkFrames - chunk!.frames
        let take = min(room, h - at)
        for f in 0..<take {
            let src = ((at + f) % shared.capFrames) * shared.nrec
            for k in 0..<shared.nrec { writeBuf[f * shared.nrec + k] = shared.ring[src + k] }
        }
        chunk!.handle.write(Data(bytesNoCopy: writeBuf, count: take * shared.nrec * 4, deallocator: .none))
        chunk!.frames += take; written += take; at += take
        shared.tail.store(at, ordering: .releasing)
        if chunk!.frames == chunkFrames { closeChunk() }
    }
    if final, chunk != nil { closeChunk() }
}

func closeChunk() {
    guard let c = chunk else { return }
    c.close(channels: shared.nrec, rate: rate)
    log(["ev": "chunk", "index": c.index, "first_frame": c.firstFrame, "frames": c.frames, "file": c.path + ".wav"])
    chunk = nil
    chunkIndex += 1
}

// ---- listeners ----------------------------------------------------------------------------------------------
let gone = Atomic<Bool>(false)
var overloadAddr = AudioObjectPropertyAddress(mSelector: kAudioDeviceProcessorOverload, mScope: kAudioObjectPropertyScopeGlobal,
                                              mElement: kAudioObjectPropertyElementMain)
AudioObjectAddPropertyListenerBlock(dev, &overloadAddr, DispatchQueue.global()) { _, _ in log(["ev": "overload"]) }
var aliveAddr = AudioObjectPropertyAddress(mSelector: kAudioDevicePropertyDeviceIsAlive, mScope: kAudioObjectPropertyScopeGlobal,
                                           mElement: kAudioObjectPropertyElementMain)
AudioObjectAddPropertyListenerBlock(dev, &aliveAddr, DispatchQueue.global()) { _, _ in
    var alive: UInt32 = 1
    var sz = UInt32(4)
    var a = aliveAddr
    if AudioObjectGetPropertyData(dev, &a, 0, nil, &sz, &alive) != noErr || alive == 0 {
        log(["ev": "device_gone"]); gone.store(true, ordering: .relaxed)
    }
}

let quit = Atomic<Bool>(false)
Thread.detachNewThread {
    while let line = readLine() {
        if line == "quit" { quit.store(true, ordering: .relaxed); return }
        if line.hasPrefix("mark ") { log(["ev": "mark", "text": String(line.dropFirst(5))]) }
    }
    if seconds == 0 { quit.store(true, ordering: .relaxed) }
}

// ---- run ----------------------------------------------------------------------------------------------------
check(AudioUnitInitialize(au), "AudioUnitInitialize")
let startNs = nowNs()
log(["ev": "start", "device": picked.name, "uid": picked.uid, "rate": rate, "inputs": nIn, "outputs": nOut,
     "record": recChans.map { $0 + 1 }, "play": playChans.map { $0 + 1 }, "signal": signalSpec, "level": Double(level),
     "chunk_frames": chunkFrames, "timebase": [Int(timebase.numer), Int(timebase.denom)], "t": startNs])
check(AudioOutputUnitStart(au), "AudioOutputUnitStart")
say("soak_mac: \(picked.name) (\(picked.uid)) at \(Int(rate)) Hz; \(signalSpec) peak \(level) on \(playChans.map { $0 + 1 }); "
    + "recording \(recChans.map { $0 + 1 }) into \(outDir)")

var stalled = false
var status: Int32 = 0
while true {
    Thread.sleep(forTimeInterval: 0.05)
    drainEvents()
    drainAudio(final: false)
    let now = nowNs()
    let last = shared.lastInputNs.load(ordering: .relaxed)
    if now > startNs + 3_000_000_000 {
        let quiet = last == 0 || now > last + 2_000_000_000
        if quiet && !stalled { log(["ev": "input_stall", "last": last]); stalled = true }
        if !quiet && stalled { log(["ev": "input_resumed"]); stalled = false }
    }
    if gone.load(ordering: .relaxed) { status = 4; break }
    if quit.load(ordering: .relaxed) { break }
    if seconds > 0 && Double(now - startNs) / 1e9 >= seconds { break }
}
AudioOutputUnitStop(au)
Thread.sleep(forTimeInterval: 0.1)
drainEvents()
drainAudio(final: true)
log(["ev": "end", "frames": written, "dropped": shared.dropped.load(ordering: .relaxed), "out_frames": shared.outFrames,
     "status": Int(status)])
evFile.closeFile()
exit(status)
